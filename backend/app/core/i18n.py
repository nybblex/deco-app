"""Localización de textos para usuarios (es por default, en).

Catálogos JSON planos en app/i18n/{locale}.json con claves con namespace
(`platform.slug_reserved`). Los parámetros van con `{nombre}` (str.format).

Solo para lo que ve un usuario: logs, CLI y textos técnicos van en inglés, sin catálogo.
"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Request

SUPPORTED_LOCALES = ("es", "en")
DEFAULT_LOCALE = "es"

CATALOG_DIR = Path(__file__).resolve().parents[1] / "i18n"


@lru_cache
def catalog(locale: str) -> dict[str, str]:
    return json.loads((CATALOG_DIR / f"{locale}.json").read_text(encoding="utf-8"))


class _Keep(dict):
    """Un parámetro que falta queda como `{nombre}` en vez de romper."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def t(key: str, locale: str | None = None, /, **params: Any) -> str:
    """Texto de `key` en `locale`. Si falta, el de `es`; si tampoco está, la clave misma."""
    loc = locale if locale in SUPPORTED_LOCALES else DEFAULT_LOCALE
    template = catalog(loc).get(key)
    if template is None:
        template = catalog(DEFAULT_LOCALE).get(key)
    if template is None:
        return key
    return template.format_map(_Keep(params))


_LANG_RE = re.compile(r"^\s*([A-Za-z]{1,8}|\*)(?:-[A-Za-z0-9]{1,8})*\s*(?:;\s*q\s*=\s*([0-9.]+))?\s*$")


def parse_accept_language(header: str | None) -> str:
    """Primer idioma soportado de `Accept-Language` según q; si no hay ninguno, `es`."""
    if not header:
        return DEFAULT_LOCALE
    candidates: list[tuple[float, int, str]] = []
    for i, part in enumerate(header.split(",")):
        m = _LANG_RE.match(part)
        if not m:
            continue
        try:
            q = float(m.group(2)) if m.group(2) is not None else 1.0
        except ValueError:
            continue
        lang = m.group(1).lower()
        if q > 0 and lang in SUPPORTED_LOCALES:
            candidates.append((-q, i, lang))
    return min(candidates)[2] if candidates else DEFAULT_LOCALE


async def get_locale(request: Request) -> str:
    """Dependencia de FastAPI: locale del request.

    Con sesión válida, `users.locale`; si no, `Accept-Language` (default `es`). La sesión se
    resuelve una vez por request (queda en `request.state`) con una transacción corta propia.
    """
    # Import diferido: core no depende de los módulos al cargarse.
    from app.modules.platform.auth import resolve_auth

    try:
        auth = await resolve_auth(request)
    except Exception:  # noqa: BLE001  (sin base, el idioma igual tiene que salir)
        auth = None
    if auth is not None and auth.user.locale in SUPPORTED_LOCALES:
        return auth.user.locale
    return parse_accept_language(request.headers.get("accept-language"))
