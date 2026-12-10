"""Administración de plataforma: /api/admin/... (lógica en admin.py).

admin y superadmin, salvo los endpoints marcados como solo superadmin.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.modules.platform import admin, service
from app.modules.platform.auth import AuthUser
from app.modules.platform.deps import require_platform_role
from app.modules.platform.schemas import (
    AdminTenantBase,
    AdminTenantDetail,
    AdminTenantPage,
    AdminUserDetail,
    AdminUserOut,
    AdminUserPage,
    BrokerOut,
    OneTimeLinkOut,
    PlatformAuditPage,
    PlatformUserCreatedOut,
    TenantCreatedOut,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])

Admin = Annotated[AuthUser, Depends(require_platform_role("admin", "superadmin"))]
Superadmin = Annotated[AuthUser, Depends(require_platform_role("superadmin"))]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


class TenantCreateIn(BaseModel):
    slug: str = Field(max_length=100)
    name: str = Field(max_length=200)
    timezone: str = Field(default=service.DEFAULT_TIMEZONE, max_length=64)
    default_locale: str = Field(default=service.DEFAULT_LOCALE, max_length=10)
    country: str = Field(default=service.DEFAULT_COUNTRY, max_length=2)
    owner_email: str = Field(max_length=320)
    owner_name: str = Field(max_length=200)


class TenantPatchIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    timezone: str | None = Field(default=None, max_length=64)
    default_locale: str | None = Field(default=None, max_length=10)
    country: str | None = Field(default=None, max_length=2)


class TenantDeleteIn(BaseModel):
    confirm_slug: str = Field(default="", max_length=100)


class BrokerCreateIn(BaseModel):
    email: str = Field(max_length=320)
    name: str = Field(max_length=200)
    tenant_ids: list[UUID] = Field(min_length=1, max_length=200)


class BrokerTenantsIn(BaseModel):
    tenant_ids: list[UUID] = Field(max_length=200)


class UserPatchIn(BaseModel):
    status: str | None = Field(default=None, max_length=20)


class PlatformRoleIn(BaseModel):
    platform_role: str | None = Field(max_length=20)


class PlatformUserIn(BaseModel):
    email: str = Field(max_length=320)
    name: str = Field(max_length=200)
    platform_role: str = Field(max_length=20)


# ======================================================================= negocios


@router.get("/tenants")
async def list_tenants(
    _: Admin,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> AdminTenantPage:
    return await admin.list_tenants(q, status, limit, offset)


@router.post("/tenants", status_code=201)
async def create_tenant(body: TenantCreateIn, actor: Admin) -> TenantCreatedOut:
    created, link = await admin.create_tenant(
        actor, slug=body.slug, name=body.name, timezone=body.timezone, locale=body.default_locale,
        country=body.country, owner_email=body.owner_email, owner_name=body.owner_name,
    )
    detail = await admin.get_tenant_detail(created.tenant_id)
    return {
        "tenant": detail, "owner_invitation_link": link,
        "owner_invitation_expires_at": created.invite_expires_at, "invitation_id": str(created.invitation_id),
    }


@router.get("/tenants/{tenant_id}")
async def get_tenant(tenant_id: UUID, _: Admin) -> AdminTenantDetail:
    return await admin.get_tenant_detail(tenant_id)


@router.patch("/tenants/{tenant_id}")
async def update_tenant(tenant_id: UUID, body: TenantPatchIn, actor: Admin) -> AdminTenantBase:
    return await admin.update_tenant(
        actor, tenant_id, name=body.name, timezone=body.timezone, default_locale=body.default_locale,
        country=body.country,
    )


@router.post("/tenants/{tenant_id}/suspend")
async def suspend_tenant(tenant_id: UUID, actor: Superadmin) -> AdminTenantBase:
    return await admin.set_tenant_status(actor, tenant_id, "suspended")


@router.post("/tenants/{tenant_id}/reactivate")
async def reactivate_tenant(tenant_id: UUID, actor: Superadmin) -> AdminTenantBase:
    return await admin.set_tenant_status(actor, tenant_id, "active")


@router.delete("/tenants/{tenant_id}", status_code=204)
async def delete_tenant(tenant_id: UUID, actor: Superadmin, body: TenantDeleteIn | None = None) -> Response:
    await admin.delete_tenant(actor, tenant_id, body.confirm_slug if body else "")
    return Response(status_code=204)


# ======================================================================= usuarios


@router.get("/users")
async def list_users(
    _: Admin,
    q: Annotated[str | None, Query(max_length=100)] = None,
    platform_role: Annotated[str | None, Query(max_length=20)] = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> AdminUserPage:
    return await admin.list_users(q, platform_role, status, limit, offset)


@router.post("/users/brokers", status_code=201)
async def create_broker(body: BrokerCreateIn, actor: Admin) -> BrokerOut:
    return await admin.create_broker(actor, body.email, body.name, body.tenant_ids)


@router.put("/users/{user_id}/broker-tenants")
async def set_broker_tenants(user_id: UUID, body: BrokerTenantsIn, actor: Admin) -> BrokerOut:
    return await admin.set_broker_tenants(actor, user_id, body.tenant_ids)


@router.post("/users/{user_id}/reset-link", status_code=201)
async def reset_link(user_id: UUID, actor: Admin) -> OneTimeLinkOut:
    return await admin.reset_link(actor, user_id)


@router.get("/users/{user_id}")
async def get_user(user_id: UUID, _: Admin) -> AdminUserDetail:
    """Ficha: datos y accesos (negocios y rol en cada uno)."""
    return await admin.get_user_detail(user_id)


@router.patch("/users/{user_id}")
async def update_user(user_id: UUID, body: UserPatchIn, actor: Admin) -> AdminUserOut:
    if body.status is None:
        return await admin.get_user(user_id)
    return await admin.set_user_status(actor, user_id, body.status)


@router.patch("/users/{user_id}/platform-role")
async def set_platform_role(user_id: UUID, body: PlatformRoleIn, actor: Superadmin) -> AdminUserOut:
    return await admin.set_platform_role(actor, user_id, body.platform_role)


@router.post("/users/platform", status_code=201)
async def create_platform_user(body: PlatformUserIn, actor: Superadmin) -> PlatformUserCreatedOut:
    return await admin.create_platform_user(actor, body.email, body.name, body.platform_role)


# ====================================================================== auditoría


@router.get("/audit")
async def platform_audit(_: Superadmin, limit: Limit = 50, offset: Offset = 0) -> PlatformAuditPage:
    return await admin.list_platform_audit(limit, offset)
