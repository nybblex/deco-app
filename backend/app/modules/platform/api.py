"""Endpoints del módulo platform.

- /api/auth/*            login, logout, me, contraseña, invitaciones
- /api/tenants/{slug}    datos del negocio (cualquier miembro)
- /api/admin/tenants     listado de negocios (admin, superadmin)
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field

from app.modules.platform import auth as auth_service
from app.modules.platform import service
from app.modules.platform.auth import AuthUser
from app.modules.platform.deps import (
    ANY_MEMBER,
    CurrentAuth,
    TenantContext,
    require_platform_role,
    require_tenant_roles,
)

# Límite de largo para no pasarle a argon2 cualquier cosa (y no es una contraseña real).
MAX_PASSWORD = 1024

auth_router = APIRouter(prefix="/api/auth", tags=["auth"])
tenants_router = APIRouter(prefix="/api/tenants", tags=["tenants"])
admin_router = APIRouter(prefix="/api/admin", tags=["admin"])


# ------------------------------------------------------------------------ modelos


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=MAX_PASSWORD)


class MeUpdateIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    locale: str | None = Field(default=None, max_length=10)


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=MAX_PASSWORD)
    new_password: str = Field(max_length=MAX_PASSWORD)


class AcceptIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, max_length=MAX_PASSWORD)


async def me_payload(user: AuthUser) -> dict[str, Any]:
    tenants = await service.list_user_tenants(user.id)
    return {
        "user": {
            "id": str(user.id), "email": user.email, "name": user.name,
            "locale": user.locale, "platform_role": user.platform_role,
        },
        "tenants": [
            {"id": str(t.tenant_id), "slug": t.slug, "name": t.name, "access": t.access} for t in tenants
        ],
    }


# -------------------------------------------------------------------------- auth


@auth_router.post("/login")
async def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    user, token = await auth_service.login(request, body.email, body.password)
    # Si venía con otra sesión, se revoca: una cookie, una sesión.
    await auth_service.revoke_request_session(request)
    auth_service.set_session_cookie(response, token)
    return await me_payload(user)


@auth_router.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    await auth_service.revoke_request_session(request)
    response = Response(status_code=204)
    auth_service.clear_session_cookie(response)
    return response


@auth_router.get("/me")
async def me(auth: CurrentAuth) -> dict[str, Any]:
    return await me_payload(auth.user)


@auth_router.patch("/me")
async def update_me(body: MeUpdateIn, auth: CurrentAuth) -> dict[str, Any]:
    user = await auth_service.update_me(auth, body.name, body.locale)
    return await me_payload(user)


@auth_router.post("/password", status_code=204)
async def change_password(body: PasswordIn, auth: CurrentAuth) -> Response:
    await auth_service.change_password(auth, body.current_password, body.new_password)
    return Response(status_code=204)


@auth_router.get("/invitations/{token}")
async def get_invitation(token: str) -> dict[str, Any]:
    inv = await auth_service.get_invitation(token)
    return {
        "tenant": {"name": inv.tenant_name, "slug": inv.tenant_slug},
        "role": inv.role,
        "email": inv.email,
        "needs_password": inv.needs_password,
    }


@auth_router.post("/invitations/{token}/accept")
async def accept_invitation(token: str, body: AcceptIn, request: Request, response: Response) -> dict[str, Any]:
    user, session_token = await auth_service.accept_invitation(request, token, body.name, body.password)
    if session_token is not None:
        await auth_service.revoke_request_session(request)  # sesión de otro usuario, si había
        auth_service.set_session_cookie(response, session_token)
    return await me_payload(user)


# ----------------------------------------------------------------------- tenants


def tenant_payload(t: service.TenantInfo) -> dict[str, Any]:
    return {
        "id": str(t.id), "slug": t.slug, "name": t.name, "status": t.status, "timezone": t.timezone,
        "default_locale": t.default_locale, "currency": t.currency, "created_at": t.created_at.isoformat(),
    }


@tenants_router.get("/{slug}")
async def get_tenant(ctx: Annotated[TenantContext, Depends(require_tenant_roles(ANY_MEMBER))]) -> dict[str, Any]:
    t = ctx.tenant
    return {
        "id": str(t.id), "slug": t.slug, "name": t.name, "timezone": t.timezone,
        "default_locale": t.default_locale, "currency": t.currency,
        "role": ctx.role, "via_platform_role": ctx.via_platform_role,
    }


# ------------------------------------------------------------------------- admin


@admin_router.get("/tenants")
async def admin_list_tenants(
    _: Annotated[AuthUser, Depends(require_platform_role("admin", "superadmin"))],
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    items, total = await service.list_tenants(q, limit, offset)
    return {"items": [tenant_payload(t) for t in items], "total": total, "limit": limit, "offset": offset}

