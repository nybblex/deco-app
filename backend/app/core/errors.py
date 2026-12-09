"""Errores de dominio: un código estable que es también la clave del catálogo de i18n.

    raise DomainError("platform.slug_reserved", {"slug": slug})

La API responde `{"error": {"code", "message", "params"}}` con `message` en el idioma
del request (ver `get_locale`).
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.i18n import get_locale, t


class DomainError(Exception):
    def __init__(self, code: str, params: dict[str, Any] | None = None, *, status_code: int = 400) -> None:
        self.code = code
        self.params = dict(params or {})
        self.status_code = status_code
        super().__init__(code)

    def message(self, locale: str | None = None) -> str:
        return t(self.code, locale, **self.params)

    def __str__(self) -> str:  # logs y CLI: en inglés
        return self.message("en")


async def domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    locale = get_locale(request)
    return JSONResponse(
        {"error": {"code": exc.code, "message": exc.message(locale), "params": exc.params}},
        status_code=exc.status_code,
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, domain_error_handler)
