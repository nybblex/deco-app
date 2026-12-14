"""Cotización pública para el cliente, sin sesión: /q/{token} (página), /q/{token}/accept (POST del
formulario, con redirect) y /q/{token}/pdf. HTML renderizado en el backend (Jinja), el mismo
template para la página y el PDF (WeasyPrint). Sin JavaScript.

- Link revocado o inexistente, reserva cancelada o negocio no activo: la misma página neutra
  con 404 (no dice si existió).
- `noindex, nofollow` (meta y header), `Cache-Control: no-store` y `Referrer-Policy: no-referrer`
  (el token va en la URL: que no salga en el Referer de los links de WhatsApp).
- Rate limit del POST por token y por IP, en memoria del proceso (`quote.accept_limiter`).
"""

import mimetypes
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.concurrency import run_in_threadpool

from app.core.errors import DomainError
from app.core.i18n import parse_accept_language, t
from app.modules.bookings import quote
from app.modules.platform.auth import client_ip

PUBLIC_DIR = Path(__file__).resolve().parent / "public"
FONTS_DIR = PUBLIC_DIR / "fonts"
ASSETS_PATH = "/q/assets"
HEADERS = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
FORM_MAX = 4096

router = APIRouter(include_in_schema=False)
mimetypes.add_type("font/woff2", ".woff2")  # las fuentes de /q/assets (Python no siempre lo conoce)


@lru_cache
def templates() -> Environment:
    return Environment(
        loader=FileSystemLoader(PUBLIC_DIR), autoescape=select_autoescape(default=True, default_for_string=True),
        trim_blocks=True, lstrip_blocks=True,
    )


def _translator(locale: str):
    return lambda key, **params: t(f"quote.{key}", locale, **params)


def render_quote(view: dict[str, Any], *, pdf: bool, base: str = "", **extra: Any) -> str:
    fonts = FONTS_DIR.as_uri() if pdf else f"{ASSETS_PATH}/fonts"
    return templates().get_template("quote.html").render(
        v=view, t=_translator(view["locale"]), pdf=pdf, fonts=fonts, base=base, **extra,
    )


def _html(content: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(content, status_code=status, headers=HEADERS)


def unavailable(request: Request) -> HTMLResponse:
    locale = parse_accept_language(request.headers.get("accept-language"))
    html = templates().get_template("unavailable.html").render(locale=locale, t=_translator(locale))
    return _html(html, 404)


async def pdf_response(view: dict[str, Any]) -> Response:
    data = await run_in_threadpool(quote.render_pdf, render_quote(view, pdf=True))
    headers = {**HEADERS, "Content-Disposition": f'inline; filename="{quote.pdf_filename(view)}"'}
    return Response(data, media_type="application/pdf", headers=headers)


@router.get("/q/{token}")
async def page(token: str, request: Request, accepted: int | None = None) -> Response:
    r = await quote.resolve(token)
    view = await quote.public_view(r) if r else None
    if r is None or view is None:
        return unavailable(request)
    return _html(render_quote(view, pdf=False, base=f"/q/{r.token}", just_accepted=bool(accepted)))


@router.post("/q/{token}/accept")
async def accept(token: str, request: Request) -> Response:
    ip = client_ip(request)
    r = await quote.resolve(token)
    if r is None:
        return unavailable(request)
    base = f"/q/{r.token}"
    body = (await request.body())[:FORM_MAX].decode("utf-8", "replace")
    form = {k: v[0] for k, v in parse_qs(body).items()}
    name = form.get("name", "")
    try:
        quote.accept_limiter.hit(r.token, ip)
        if form.get("agree") != "1":
            raise DomainError("quote.agree_required", status_code=422)
        try:
            version = int(form.get("quote_version", ""))
        except ValueError:
            raise DomainError("quote.version_changed", status_code=409) from None
        await quote.accept(r, quote_version=version, name=name, ip=ip,
                           user_agent=request.headers.get("user-agent"))
    except DomainError as e:
        view = await quote.public_view(r)
        if view is None:
            return unavailable(request)
        html = render_quote(view, pdf=False, base=base, error=e.message(view["locale"]), name=name,
                            reload=e.code == "quote.version_changed")
        response = _html(html, e.status_code)
        response.headers.update(e.headers)
        return response
    return RedirectResponse(f"{base}?accepted=1", status_code=303, headers=HEADERS)


@router.get("/q/{token}/pdf")
async def pdf(token: str, request: Request) -> Response:
    r = await quote.resolve(token)
    view = await quote.public_view(r) if r else None
    if r is None or view is None:
        return unavailable(request)
    return await pdf_response(view)
