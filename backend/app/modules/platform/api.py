"""Endpoints del módulo platform.

- /api/auth/*            login, logout, me, contraseña, invitaciones
- /api/tenants/{slug}    datos del negocio (cualquier miembro)

Equipo del negocio: api_team.py. Administración de plataforma: api_admin.py.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from app.modules.platform import accounts, service
from app.modules.platform import auth as auth_service
from app.modules.platform.auth import AuthUser
from app.modules.platform.deps import (
    ANY_MEMBER,
    CurrentAuth,
    TenantContext,
    require_tenant_roles,
)

# Límite de largo para no pasarle a argon2 cualquier cosa (y no es una contraseña real).
MAX_PASSWORD = 1024

auth_router = APIRouter(prefix="/api/auth", tags=["auth"])
tenants_router = APIRouter(prefix="/api/tenants", tags=["tenants"])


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


# Respuestas tipadas: el OpenAPI las expone y la console genera sus tipos de acá
# (web/src/api, `pnpm api:gen`).


class MeUserOut(BaseModel):
    id: UUID
    email: str
    name: str
    locale: str
    platform_role: str | None


class MeTenantOut(BaseModel):
    id: UUID
    slug: str
    name: str
    access: str  # platform_role (superadmin|admin) o rol de la membresía


class MeOut(BaseModel):
    user: MeUserOut
    tenants: list[MeTenantOut]


class InvitationTenantOut(BaseModel):
    name: str
    slug: str


class InvitationOut(BaseModel):
    tenant: InvitationTenantOut
    role: str
    email: str
    needs_password: bool


class AccountTokenOut(BaseModel):
    email: str
    name: str
    purpose: str  # activate | reset


class TenantOut(BaseModel):
    id: UUID
    slug: str
    name: str
    timezone: str
    default_locale: str
    currency: str
    role: str
    via_platform_role: bool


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
async def login(body: LoginIn, request: Request, response: Response) -> MeOut:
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
async def me(auth: CurrentAuth) -> MeOut:
    return await me_payload(auth.user)


@auth_router.patch("/me")
async def update_me(body: MeUpdateIn, auth: CurrentAuth) -> MeOut:
    user = await auth_service.update_me(auth, body.name, body.locale)
    return await me_payload(user)


@auth_router.post("/password", status_code=204)
async def change_password(body: PasswordIn, auth: CurrentAuth) -> Response:
    await auth_service.change_password(auth, body.current_password, body.new_password)
    return Response(status_code=204)


@auth_router.get("/invitations/{token}")
async def get_invitation(token: str) -> InvitationOut:
    inv = await auth_service.get_invitation(token)
    return {
        "tenant": {"name": inv.tenant_name, "slug": inv.tenant_slug},
        "role": inv.role,
        "email": inv.email,
        "needs_password": inv.needs_password,
    }


@auth_router.post("/invitations/{token}/accept")
async def accept_invitation(token: str, body: AcceptIn, request: Request, response: Response) -> MeOut:
    user, session_token = await auth_service.accept_invitation(request, token, body.name, body.password)
    if session_token is not None:
        await auth_service.revoke_request_session(request)  # sesión de otro usuario, si había
        auth_service.set_session_cookie(response, session_token)
    return await me_payload(user)


class AccountTokenUseIn(BaseModel):
    password: str = Field(max_length=MAX_PASSWORD)


@auth_router.get("/account-tokens/{token}")
async def get_account_token(token: str) -> AccountTokenOut:
    info = await accounts.get_account_token(token)
    return {"email": info.email, "name": info.name, "purpose": info.purpose}


@auth_router.post("/account-tokens/{token}/use")
async def use_account_token(
    token: str, body: AccountTokenUseIn, request: Request, response: Response
) -> MeOut:
    user, session_token = await accounts.use_account_token(request, token, body.password)
    await auth_service.revoke_request_session(request)  # la de la cookie, si era de otro usuario
    auth_service.set_session_cookie(response, session_token)
    return await me_payload(user)


# ----------------------------------------------------------------------- tenants


@tenants_router.get("/{slug}")
async def get_tenant(ctx: Annotated[TenantContext, Depends(require_tenant_roles(ANY_MEMBER))]) -> TenantOut:
    t = ctx.tenant
    return {
        "id": str(t.id), "slug": t.slug, "name": t.name, "timezone": t.timezone,
        "default_locale": t.default_locale, "currency": t.currency,
        "role": ctx.role, "via_platform_role": ctx.via_platform_role,
    }
