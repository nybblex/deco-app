"""Equipo de un negocio: miembros, invitaciones, roles, estado, datos y auditoría del tenant.

Todo corre en `ctx.session()` (tenant_session(tenant.id, user.id)): RLS deja ver y tocar solo
las filas de ese tenant, así que un id de otro tenant da 404.

Quién puede qué (además de la guarda del endpoint):
- Invitar `owner` o tocar invitaciones de owner: OWNER_LEVEL. `manager`, `seller` y `logistics`:
  MANAGE. `broker` nunca desde el negocio (lo asigna un admin de plataforma).
- Cambiar rol o estado de un miembro: OWNER_LEVEL puede todo; un manager solo sobre seller y
  logistics, y solo hacia esos roles. Las membresías `broker` no se tocan desde acá.
- Nunca puede quedar el negocio sin un owner activo (con bloqueo de filas).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select

from app.core.errors import DomainError
from app.core.security import new_token, token_hash
from app.modules.platform import service
from app.modules.platform.deps import OWNER_LEVEL, TenantContext
from app.modules.platform.models import AuditLog, Invitation, Membership, User

TEAM_ROLES = ("owner", "manager", "seller", "logistics")  # invitables / asignables desde el negocio
MANAGER_SCOPE = frozenset({"seller", "logistics"})
MEMBER_STATUSES = ("active", "disabled")


def _check_role(role: str) -> str:
    if role == "broker":
        raise DomainError("platform.role_not_assignable", {"role": role})
    if role not in TEAM_ROLES:
        raise DomainError("platform.role_invalid", {"role": role})
    return role


def _can_handle_invitation_role(ctx: TenantContext, role: str) -> bool:
    return ctx.role in OWNER_LEVEL or role != "owner"


# ----------------------------------------------------------------------- miembros


def member_payload(m: Membership, u: User) -> dict[str, Any]:
    return {
        "membership_id": str(m.id), "user_id": str(u.id), "name": u.name, "email": u.email,
        "role": m.role, "status": m.status, "created_at": m.created_at.isoformat(),
    }


def invitation_payload(i: Invitation) -> dict[str, Any]:
    return {
        "id": str(i.id), "email": i.email, "role": i.role,
        "expires_at": i.expires_at.isoformat(), "created_at": i.created_at.isoformat(),
    }


async def list_members(ctx: TenantContext, limit: int, offset: int) -> dict[str, Any]:
    """Miembros (por nombre, paginados) e invitaciones pendientes (todas, por email)."""
    now = datetime.now(UTC)
    async with ctx.session() as s:
        total = await s.scalar(select(func.count()).select_from(Membership).where(Membership.tenant_id == ctx.tenant.id))
        rows = (await s.execute(
            select(Membership, User).join(User, User.id == Membership.user_id)
            .where(Membership.tenant_id == ctx.tenant.id)
            .order_by(User.name, User.email).limit(limit).offset(offset)
        )).all()
        invitations = (await s.scalars(
            select(Invitation)
            .where(Invitation.tenant_id == ctx.tenant.id, *service._pending_invitation_filter(now))
            .order_by(Invitation.email)
        )).all()
    return {
        "items": [member_payload(m, u) for m, u in rows],
        "total": int(total or 0), "limit": limit, "offset": offset,
        "invitations": [invitation_payload(i) for i in invitations],
    }


# ------------------------------------------------------------------ invitaciones


@dataclass(frozen=True)
class CreatedInvitation:
    invitation: dict[str, Any]
    link: str  # se devuelve UNA vez


async def _new_invitation(s, ctx: TenantContext, email: str, role: str, *, resend_of: UUID | None = None):
    token = new_token()
    inv = Invitation(
        tenant_id=ctx.tenant.id, email=email, role=role, token_hash=token_hash(token),
        invited_by=ctx.user.id, expires_at=datetime.now(UTC) + service.INVITE_TTL,
    )
    s.add(inv)
    await s.flush()
    await s.refresh(inv)
    data = {"email": email, "role": role, "invitation_id": str(inv.id)}
    if resend_of:
        data["resend_of"] = str(resend_of)
    s.add(ctx.audit("member.invited", "invitation", str(inv.id), data))
    return CreatedInvitation(invitation_payload(inv), service.invite_link(token))


def _revoke(s, ctx: TenantContext, inv: Invitation, now: datetime, reason: str) -> None:
    inv.revoked_at = now
    s.add(ctx.audit(
        "member.invitation_revoked", "invitation", str(inv.id),
        {"email": inv.email, "role": inv.role, "reason": reason},
    ))


async def invite(ctx: TenantContext, email: str, role: str) -> CreatedInvitation:
    email = service.validate_email(email)
    role = _check_role(role)
    if not _can_handle_invitation_role(ctx, role):
        raise DomainError("auth.forbidden", status_code=403)
    now = datetime.now(UTC)
    async with ctx.session() as s:
        active = await s.scalar(
            select(Membership.id).join(User, User.id == Membership.user_id)
            .where(Membership.tenant_id == ctx.tenant.id, User.email == email, Membership.status == "active")
        )
        if active:
            raise DomainError("platform.already_member", {"email": email}, status_code=409)
        pending = (await s.scalars(
            select(Invitation).where(
                Invitation.tenant_id == ctx.tenant.id, Invitation.email == email,
                *service._pending_invitation_filter(now),
            ).with_for_update()
        )).all()
        for inv in pending:
            if not _can_handle_invitation_role(ctx, inv.role):
                raise DomainError("auth.forbidden", status_code=403)
            _revoke(s, ctx, inv, now, "reinvited")
        return await _new_invitation(s, ctx, email, role)


async def _pending_invitation(s, ctx: TenantContext, invitation_id: UUID) -> Invitation:
    """Invitación no aceptada ni revocada del tenant (vencida sí: se puede reenviar o revocar)."""
    inv = await s.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id, Invitation.tenant_id == ctx.tenant.id,
            Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None),
        ).with_for_update()
    )
    if inv is None:
        raise DomainError("platform.invitation_not_found", status_code=404)
    if not _can_handle_invitation_role(ctx, inv.role):
        raise DomainError("auth.forbidden", status_code=403)
    return inv


async def resend_invitation(ctx: TenantContext, invitation_id: UUID) -> CreatedInvitation:
    """Revoca la invitación y crea otra igual (link nuevo)."""
    async with ctx.session() as s:
        inv = await _pending_invitation(s, ctx, invitation_id)
        _revoke(s, ctx, inv, datetime.now(UTC), "resent")
        return await _new_invitation(s, ctx, inv.email, inv.role, resend_of=inv.id)


async def revoke_invitation(ctx: TenantContext, invitation_id: UUID) -> None:
    async with ctx.session() as s:
        inv = await _pending_invitation(s, ctx, invitation_id)
        _revoke(s, ctx, inv, datetime.now(UTC), "revoked")


# --------------------------------------------------------------- cambiar miembros


async def _lock_active_owners(s, tenant_id: UUID) -> list[UUID]:
    """Bloquea las membresías owner activas del tenant (FOR UPDATE). Dos requests que bajan
    owners distintos se serializan acá: el segundo ve el resultado del primero."""
    ids = (await s.scalars(
        select(Membership.id)
        .where(Membership.tenant_id == tenant_id, Membership.role == "owner", Membership.status == "active")
        .order_by(Membership.id)
        .with_for_update()
    )).all()
    await service.after_lock("last_owner")
    return list(ids)


async def update_member(
    ctx: TenantContext, membership_id: UUID, role: str | None, status: str | None
) -> dict[str, Any]:
    if role is not None:
        _check_role(role)
    if status is not None and status not in MEMBER_STATUSES:
        raise DomainError("platform.status_invalid", {"status": status})
    async with ctx.session() as s:
        m = await s.scalar(
            select(Membership).where(Membership.id == membership_id, Membership.tenant_id == ctx.tenant.id)
        )
        if m is None:
            raise DomainError("platform.member_not_found", status_code=404)
        if m.role == "broker":  # solo desde la API de plataforma
            raise DomainError("auth.forbidden", status_code=403)
        if ctx.role not in OWNER_LEVEL and (
            m.role not in MANAGER_SCOPE or (role is not None and role not in MANAGER_SCOPE)
        ):
            raise DomainError("auth.forbidden", status_code=403)
        if m.status == "invited":
            raise DomainError("platform.member_pending", status_code=409)

        new_role = role if role is not None else m.role
        new_status = status if status is not None else m.status
        loses_owner = m.role == "owner" and m.status == "active" and (new_role != "owner" or new_status != "active")
        if loses_owner:
            owners = await _lock_active_owners(s, ctx.tenant.id)
            if m.id not in owners or len(owners) <= 1:
                # Ya no era owner activo (otro request lo cambió) o es el último.
                raise DomainError("platform.last_owner", status_code=409)
        await s.refresh(m, with_for_update=True)

        user = await s.get(User, m.user_id)
        if new_role != m.role:
            s.add(ctx.audit("member.role_changed", "membership", str(m.id),
                            {"user_id": str(m.user_id), "email": user.email, "from": m.role, "to": new_role}))
            m.role = new_role
        if new_status != m.status:
            action = "member.disabled" if new_status == "disabled" else "member.enabled"
            s.add(ctx.audit(action, "membership", str(m.id),
                            {"user_id": str(m.user_id), "email": user.email, "role": m.role}))
            m.status = new_status
        await s.flush()
        await s.refresh(m)
        return member_payload(m, user)


# ---------------------------------------------------------------- negocio y audit


async def update_tenant(
    ctx: TenantContext, name: str | None, timezone: str | None, default_locale: str | None, country: str | None,
):
    async with ctx.session() as s:
        t = await service.update_tenant(
            s, ctx.tenant.id, actor_user_id=ctx.user.id,
            actor_platform_role=ctx.role if ctx.via_platform_role else None,
            name=name, timezone=timezone, default_locale=default_locale, country=country,
        )
        return service.TenantInfo.of(t)


def audit_payload(a: AuditLog, actor: User | None) -> dict[str, Any]:
    return {
        "id": a.id, "action": a.action, "entity": a.entity, "entity_id": a.entity_id, "data": a.data,
        "created_at": a.created_at.isoformat(),
        "actor": {"id": str(actor.id), "name": actor.name, "email": actor.email} if actor else None,
        "actor_platform_role": a.actor_platform_role,
        "via_platform_role": a.actor_platform_role is not None,
    }


async def list_audit(ctx: TenantContext, limit: int, offset: int) -> dict[str, Any]:
    async with ctx.session() as s:
        total = await s.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.tenant_id == ctx.tenant.id))
        rows = (await s.execute(
            select(AuditLog, User).outerjoin(User, User.id == AuditLog.actor_user_id)
            .where(AuditLog.tenant_id == ctx.tenant.id)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).offset(offset)
        )).all()
    return {"items": [audit_payload(a, u) for a, u in rows], "total": int(total or 0), "limit": limit, "offset": offset}

