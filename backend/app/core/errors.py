"""Errores de dominio: un código estable que es también la clave del catálogo de i18n.

    raise DomainError("platform.slug_reserved", {"slug": slug})

La API responde `{"error": {"code", "message", "params"}}` con `message` en el idioma
del request (ver `get_locale`). Los errores de validación de FastAPI (422) salen con el
mismo formato y el código `common.invalid_request`.
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.i18n import get_locale, t


class DomainError(Exception):
    def __init__(
        self,
        code: str,
        params: dict[str, Any] | None = None,
        *,
        status_code: int = 400,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.code = code
        self.params = dict(params or {})
        self.status_code = status_code
        self.headers = dict(headers or {})
        super().__init__(code)

    def message(self, locale: str | None = None) -> str:
        return t(self.code, locale, **self.params)

    def __str__(self) -> str:  # logs y CLI: en inglés
        return self.message("en")


def error_body(code: str, message: str, params: dict[str, Any]) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "params": params}}


async def domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    locale = await get_locale(request)
    return JSONResponse(
        error_body(exc.code, exc.message(locale), exc.params),
        status_code=exc.status_code,
        headers=exc.headers or None,
    )


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Solo los nombres de los campos (sin los valores recibidos: pueden traer contraseñas).
    fields = sorted({".".join(str(p) for p in e.get("loc", ())[1:]) or "body" for e in exc.errors()})
    locale = await get_locale(request)
    params = {"fields": fields}
    return JSONResponse(error_body("common.invalid_request", t("common.invalid_request", locale), params), 422)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
