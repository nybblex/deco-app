"""Equipo y datos de un negocio: /api/tenants/{slug}/... (lógica en team.py)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.modules.platform import team
from app.modules.platform.deps import (
    MANAGE,
    OWNER_LEVEL,
    TenantContext,
    require_tenant_roles,
)
from app.modules.platform.schemas import (
    AuditPage,
    InvitationLinkOut,
    MemberOut,
    MembersPage,
    TenantOut,
)

router = APIRouter(prefix="/api/tenants/{slug}", tags=["team"])

Manage = Annotated[TenantContext, Depends(require_tenant_roles(MANAGE))]
OwnerLevel = Annotated[TenantContext, Depends(require_tenant_roles(OWNER_LEVEL))]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


class InviteIn(BaseModel):
    email: str = Field(max_length=320)
    role: str = Field(max_length=20)


class MemberPatchIn(BaseModel):
    role: str | None = Field(default=None, max_length=20)
    status: str | None = Field(default=None, max_length=20)


class TenantPatchIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    timezone: str | None = Field(default=None, max_length=64)
    default_locale: str | None = Field(default=None, max_length=10)
    country: str | None = Field(default=None, max_length=2)


@router.get("/members")
async def list_members(ctx: Manage, limit: Limit = 50, offset: Offset = 0) -> MembersPage:
    return await team.list_members(ctx, limit, offset)


@router.post("/invitations", status_code=201)
async def invite(body: InviteIn, ctx: Manage) -> InvitationLinkOut:
    created = await team.invite(ctx, body.email, body.role)
    return {"invitation": created.invitation, "link": created.link}


@router.post("/invitations/{invitation_id}/resend", status_code=201)
async def resend_invitation(invitation_id: UUID, ctx: Manage) -> InvitationLinkOut:
    created = await team.resend_invitation(ctx, invitation_id)
    return {"invitation": created.invitation, "link": created.link}


@router.delete("/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(invitation_id: UUID, ctx: Manage) -> Response:
    await team.revoke_invitation(ctx, invitation_id)
    return Response(status_code=204)


@router.patch("/members/{membership_id}")
async def update_member(membership_id: UUID, body: MemberPatchIn, ctx: Manage) -> MemberOut:
    return await team.update_member(ctx, membership_id, body.role, body.status)


@router.patch("")
async def update_tenant(body: TenantPatchIn, ctx: OwnerLevel) -> TenantOut:
    t = await team.update_tenant(ctx, body.name, body.timezone, body.default_locale, body.country)
    return {
        "id": str(t.id), "slug": t.slug, "name": t.name, "timezone": t.timezone,
        "default_locale": t.default_locale, "currency": t.currency, "country": t.country,
        "role": ctx.role, "via_platform_role": ctx.via_platform_role,
    }


@router.get("/audit")
async def list_audit(ctx: OwnerLevel, limit: Limit = 50, offset: Offset = 0) -> AuditPage:
    return await team.list_audit(ctx, limit, offset)
