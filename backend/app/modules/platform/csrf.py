"""CSRF: POST/PUT/PATCH/DELETE en /api/* que traen la cookie de sesión exigen `Origin` igual al
origen de PUBLIC_BASE_URL. Si no coincide (o falta): 403 `auth.bad_origin`.

En desarrollo, EXTRA_ALLOWED_ORIGINS suma orígenes (la console de Vite en :5173). En los
droplets no se define.

Es un middleware ASGI puro (no BaseHTTPMiddleware): no lee el body ni envuelve la respuesta,
así que no interfiere con StreamingResponse. SameSite=Lax ya frena la mayoría de los casos;
esto cubre el resto (subdominios de tenants, navegadores viejos).
"""

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import get_settings
from app.core.errors import error_body
from app.core.i18n import parse_accept_language, t
from app.modules.platform.auth import cookie_settings

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class OriginCheckMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] in UNSAFE_METHODS
            and scope["path"].startswith("/api/")
        ):
            conn = HTTPConnection(scope)
            c = cookie_settings()
            origin = (conn.headers.get("origin") or "").rstrip("/").lower()
            allowed = origin == c.origin or (origin and origin in get_settings().extra_allowed_origins)
            if c.name in conn.cookies and not allowed:
                # Sin base: el idioma sale solo de Accept-Language.
                locale = parse_accept_language(conn.headers.get("accept-language"))
                body = error_body("auth.bad_origin", t("auth.bad_origin", locale), {})
                await JSONResponse(body, status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)
