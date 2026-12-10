"""Administración de plataforma (/api/admin/*): negocios, usuarios, brokers, roles y auditoría.

Lecturas entre tenants: memberships y audit_log tienen RLS forzado, y ningún rol de la base lo
saltea. Para los resúmenes (miembros por tenant, accesos por usuario) se recorre la página fijando
el contexto de cada tenant o usuario en la misma transacción (`set_context`): una consulta por
fila, con `limit` ≤ 200. Las escrituras en un tenant también van con su contexto (app.tenant_id)
y registran `actor_platform_role`.

Reglas:
- Suspender, reactivar y borrar negocios; cambiar platform_role; crear usuarios de plataforma y
  leer la auditoría de plataforma: solo superadmin (lo exige la guarda del endpoint).
- Sobre usuarios con platform_role (reset-link, deshabilitar) solo actúa un superadmin, y nunca
  sobre sí mismo.
- Siempre queda al menos un superadmin activo (bloqueo FOR UPDATE).
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update

from app.core.db import platform_session, set_context
from app.core.errors import DomainError
from app.modules.platform import service
from app.modules.platform.accounts import IssuedToken, issue_account_token
from app.modules.platform.auth import AuthUser
from app.modules.platform.models import (
    AuditLog,
    Membership,
    PlatformAuditLog,
    Session,
    Tenant,
    User,
)

TENANT_STATUSES = ("active", "suspended")
USER_STATUSES = ("active", "disabled")
PLATFORM_ROLE_FILTERS = ("admin", "superadmin", "none")


def page(items: list, total: int, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items, "total": int(total or 0), "limit": limit, "offset": offset}


def tenant_payload(t: service.TenantInfo | Tenant) -> dict[str, Any]:
    return {
        "id": str(t.id), "slug": t.slug, "name": t.name, "status": t.status, "timezone": t.timezone,
        "default_locale": t.default_locale, "currency": t.currency, "country": t.country,
        "created_at": t.created_at.isoformat(),
    }


def user_payload(u: User) -> dict[str, Any]:
    return {
        "id": str(u.id), "email": u.email, "name": u.name, "platform_role": u.platform_role,
        "status": u.status, "locale": u.locale, "has_password": u.password_hash is not None,
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
        "created_at": u.created_at.isoformat(),
    }


def _not_found_tenant(tenant_id: UUID) -> DomainError:
    return DomainError("platform.tenant_not_found", {"slug": str(tenant_id)}, status_code=404)


async def _tenant(s, tenant_id: UUID) -> Tenant:
    t = await s.get(Tenant, tenant_id)
    if t is None or t.deleted_at is not None:
        raise _not_found_tenant(tenant_id)
    return t


async def _user(s, user_id: UUID, *, lock: bool = False) -> User:
    u = await s.get(User, user_id, with_for_update=lock)
    if u is None:
        raise DomainError("platform.user_not_found", status_code=404)
    return u


def _check_target(actor: AuthUser, target: User) -> None:
    """Acciones sobre un usuario: nunca sobre uno mismo; sobre usuarios de plataforma, solo superadmin."""
    if target.id == actor.id:
        raise DomainError("platform.cannot_target_self", status_code=400)
    if target.platform_role and actor.platform_role != "superadmin":
        raise DomainError("auth.forbidden", status_code=403)


# ======================================================================= negocios


async def list_tenants(q: str | None, status: str | None, limit: int, offset: int) -> dict[str, Any]:
    """Tenants no borrados, por nombre, con miembros activos y última actividad (audit_log)."""
    if status is not None and status not in TENANT_STATUSES:
        raise DomainError("platform.status_invalid", {"status": status})
    where = [Tenant.deleted_at.is_(None)]
    if q and q.strip():
        pattern = service.like_pattern(q)
        where.append(Tenant.name.ilike(pattern, escape="\\") | Tenant.slug.ilike(pattern, escape="\\"))
    if status:
        where.append(Tenant.status == status)
    async with platform_session() as s:
        total = await s.scalar(select(func.count()).select_from(Tenant).where(*where))
        tenants = (await s.scalars(
            select(Tenant).where(*where).order_by(Tenant.name, Tenant.slug).limit(limit).offset(offset)
        )).all()
        items = []
        for t in tenants:
            await set_context(s, tenant_id=t.id)
            members, last = (await s.execute(select(
                select(func.count()).select_from(Membership)
                .where(Membership.tenant_id == t.id, Membership.status == "active").scalar_subquery(),
                select(func.max(AuditLog.created_at)).where(AuditLog.tenant_id == t.id).scalar_subquery(),
            ))).one()
            items.append({
                **tenant_payload(t), "active_members": int(members),
                "last_activity_at": last.isoformat() if last else None,
            })
    return page(items, total, limit, offset)


async def create_tenant(actor: AuthUser, **kwargs) -> tuple[service.CreatedTenant, str]:  # (creado, link)
    created = await service.create_tenant(created_by=actor.id, **kwargs)
    return created, service.invite_link(created.invite_token)


async def get_tenant_detail(tenant_id: UUID) -> dict[str, Any]:
    async with platform_session() as s:
        t = await _tenant(s, tenant_id)
        await set_context(s, tenant_id=tenant_id)
        rows = (await s.execute(
            select(Membership, User).join(User, User.id == Membership.user_id)
            .where(Membership.tenant_id == tenant_id).order_by(User.name, User.email)
        )).all()
        last = await s.scalar(select(func.max(AuditLog.created_at)).where(AuditLog.tenant_id == tenant_id))

    def person(m: Membership, u: User) -> dict[str, Any]:
        return {"membership_id": str(m.id), "user_id": str(u.id), "name": u.name, "email": u.email, "status": m.status}

    counts: dict[str, int] = {}
    for m, _ in rows:
        if m.status == "active":
            counts[m.role] = counts.get(m.role, 0) + 1
    return {
        **tenant_payload(t),
        "owners": [person(m, u) for m, u in rows if m.role == "owner" and m.status in ("active", "invited")],
        "brokers": [person(m, u) for m, u in rows if m.role == "broker" and m.status == "active"],
        "members_by_role": counts,
        "active_members": sum(counts.values()),
        "last_activity_at": last.isoformat() if last else None,
    }


async def update_tenant(actor: AuthUser, tenant_id: UUID, **changes) -> dict[str, Any]:
    async with platform_session(user_id=actor.id) as s:
        await _tenant(s, tenant_id)
        await set_context(s, tenant_id=tenant_id, user_id=actor.id)
        t = await service.update_tenant(
            s, tenant_id, actor_user_id=actor.id, actor_platform_role=actor.platform_role, **changes,
        )
        return tenant_payload(t)


async def set_tenant_status(actor: AuthUser, tenant_id: UUID, status: str) -> dict[str, Any]:
    """Suspender (`suspended`) o reactivar (`active`). Solo superadmin (guarda del endpoint)."""
    async with platform_session(user_id=actor.id) as s:
        t = await _tenant(s, tenant_id)
        if t.status != status:
            t.status = status
            s.add(service.platform_audit_entry(
                action="tenant.suspended" if status == "suspended" else "tenant.reactivated",
                entity="tenant", entity_id=str(t.id), actor_user_id=actor.id, data={"slug": t.slug},
            ))
        await s.flush()
        await s.refresh(t)
        return tenant_payload(t)


async def delete_tenant(actor: AuthUser, tenant_id: UUID, confirm_slug: str) -> None:
    """Borrado lógico (deleted_at). Exige confirm_slug == slug. El slug queda tomado."""
    async with platform_session(user_id=actor.id) as s:
        t = await _tenant(s, tenant_id)
        if (confirm_slug or "").strip().lower() != t.slug:
            raise DomainError("platform.confirm_mismatch", status_code=400)
        t.deleted_at = datetime.now(UTC)
        s.add(service.platform_audit_entry(
            action="tenant.deleted", entity="tenant", entity_id=str(t.id), actor_user_id=actor.id,
            data={"slug": t.slug, "name": t.name},
        ))


# ======================================================================= usuarios


async def list_users(
    q: str | None, platform_role: str | None, status: str | None, limit: int, offset: int
) -> dict[str, Any]:
    if platform_role is not None and platform_role not in PLATFORM_ROLE_FILTERS:
        raise DomainError("platform.role_invalid", {"role": platform_role})
    if status is not None and status not in USER_STATUSES:
        raise DomainError("platform.status_invalid", {"status": status})
    where = []
    if q and q.strip():
        pattern = service.like_pattern(q)
        where.append(User.name.ilike(pattern, escape="\\") | User.email.ilike(pattern, escape="\\"))
    if platform_role == "none":
        where.append(User.platform_role.is_(None))
    elif platform_role:
        where.append(User.platform_role == platform_role)
    if status:
        where.append(User.status == status)
    async with platform_session() as s:
        total = await s.scalar(select(func.count()).select_from(User).where(*where))
        users = (await s.scalars(
            select(User).where(*where).order_by(User.name, User.email).limit(limit).offset(offset)
        )).all()
        items = []
        for u in users:
            # Sin tenant en el contexto, RLS deja ver solo las membresías del app.user_id.
            await set_context(s, user_id=u.id)
            roles = (await s.execute(
                select(Membership.role, func.count())
                .join(Tenant, Tenant.id == Membership.tenant_id)
                .where(Membership.user_id == u.id, Membership.status == "active", Tenant.deleted_at.is_(None))
                .group_by(Membership.role)
            )).all()
            items.append({
                **user_payload(u),
                "access": {"tenants": sum(n for _, n in roles), "roles": {r: n for r, n in roles}},
            })
    return page(items, total, limit, offset)


# ------------------------------------------------------------------------ brokers


async def _active_tenants(s, tenant_ids: list[UUID]) -> list[Tenant]:
    tenants = []
    for tid in dict.fromkeys(tenant_ids):  # sin repetidos, en orden
        tenants.append(await _tenant(s, tid))
    return tenants


async def _assign_broker(s, actor: AuthUser, user: User, tenant: Tenant) -> bool:
    """Membresía broker activa en el tenant. True si cambió algo (y lo audita)."""
    await set_context(s, tenant_id=tenant.id, user_id=actor.id)
    m = await s.scalar(
        select(Membership).where(Membership.tenant_id == tenant.id, Membership.user_id == user.id).with_for_update()
    )
    if m is not None and m.role == "broker" and m.status == "active":
        return False
    if m is not None and m.role != "broker" and m.status != "disabled":
        # Ya está en ese negocio con otro rol: no se lo pisa (podría ser el último owner).
        raise DomainError("platform.already_member", {"email": user.email}, status_code=409)
    if m is None:
        m = Membership(tenant_id=tenant.id, user_id=user.id, role="broker", status="active", invited_by=actor.id)
        s.add(m)
    else:
        m.role, m.status = "broker", "active"
    await s.flush()
    s.add(service.audit_entry(
        tenant_id=tenant.id, action="broker.assigned", entity="membership", entity_id=str(m.id),
        actor_user_id=actor.id, actor_platform_role=actor.platform_role,
        data={"user_id": str(user.id), "email": user.email},
    ))
    return True


async def _unassign_broker(s, actor: AuthUser, user: User, tenant_id: UUID) -> None:
    await set_context(s, tenant_id=tenant_id, user_id=actor.id)
    m = await s.scalar(
        select(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == user.id).with_for_update()
    )
    m.status = "disabled"
    s.add(service.audit_entry(
        tenant_id=tenant_id, action="broker.unassigned", entity="membership", entity_id=str(m.id),
        actor_user_id=actor.id, actor_platform_role=actor.platform_role,
        data={"user_id": str(user.id), "email": user.email},
    ))


async def _broker_tenant_ids(s, user_id: UUID) -> list[UUID]:
    await set_context(s, user_id=user_id)
    return list((await s.scalars(
        select(Membership.tenant_id).where(
            Membership.user_id == user_id, Membership.role == "broker", Membership.status == "active",
        )
    )).all())


def _broker_result(user: User, tenants: list[Tenant], issued: IssuedToken | None) -> dict[str, Any]:
    tenants = sorted(tenants, key=lambda t: (t.name, t.slug))
    return {
        "user": user_payload(user),
        "tenants": [{"id": str(t.id), "slug": t.slug, "name": t.name} for t in tenants],
        "activation_link": service.account_link(issued.token) if issued else None,
        "activation_expires_at": issued.expires_at.isoformat() if issued else None,
    }


async def create_broker(actor: AuthUser, email: str, name: str, tenant_ids: list[UUID]) -> dict[str, Any]:
    """Crea el usuario si no existe (sin contraseña) y le asigna los tenants como broker, activo
    (no requiere aceptación). Si no tiene contraseña, devuelve un link `activate` (UNA vez)."""
    email = service.validate_email(email)
    name = service.validate_name(name)
    async with platform_session(user_id=actor.id) as s:
        tenants = await _active_tenants(s, tenant_ids)
        user = await s.scalar(select(User).where(User.email == email).with_for_update())
        if user is not None and user.platform_role:
            raise DomainError("platform.user_is_platform", {"email": email}, status_code=409)
        if user is None:
            user = User(email=email, name=name)
            s.add(user)
            await s.flush()
            await s.refresh(user)
        for t in tenants:
            await _assign_broker(s, actor, user, t)
        issued = None
        if user.password_hash is None and user.status == "active":
            issued = await issue_account_token(s, user.id, "activate", actor.id)
        await set_context(s, user_id=user.id)
        all_ids = await _broker_tenant_ids(s, user.id)
        all_tenants = [await s.get(Tenant, tid) for tid in all_ids]
        return _broker_result(user, all_tenants, issued)


async def set_broker_tenants(actor: AuthUser, user_id: UUID, tenant_ids: list[UUID]) -> dict[str, Any]:
    """Reemplaza la cartera: agrega o reactiva las que faltan y deshabilita las que sobran."""
    async with platform_session(user_id=actor.id) as s:
        user = await _user(s, user_id, lock=True)
        if user.platform_role:
            raise DomainError("platform.user_is_platform", {"email": user.email}, status_code=409)
        wanted = await _active_tenants(s, tenant_ids)
        current = set(await _broker_tenant_ids(s, user.id))
        for t in wanted:
            if t.id not in current:
                await _assign_broker(s, actor, user, t)
        for tid in current - {t.id for t in wanted}:
            await _unassign_broker(s, actor, user, tid)
        await s.flush()
        return _broker_result(user, wanted, None)


# --------------------------------------------------------- cuentas, estado y roles


async def reset_link(actor: AuthUser, user_id: UUID) -> dict[str, Any]:
    async with platform_session(user_id=actor.id) as s:
        user = await _user(s, user_id)
        _check_target(actor, user)
        if user.status != "active":
            raise DomainError("platform.user_disabled", status_code=409)
        issued = await issue_account_token(s, user.id, "reset", actor.id)
        s.add(service.platform_audit_entry(
            action="user.reset_link_created", entity="user", entity_id=str(user.id), actor_user_id=actor.id,
            data={"email": user.email},
        ))
    return {"link": service.account_link(issued.token), "expires_at": issued.expires_at.isoformat()}


async def _lock_active_superadmins(s) -> list[UUID]:
    """Bloquea los superadmins activos (FOR UPDATE): dos cambios simultáneos se serializan."""
    ids = (await s.scalars(
        select(User.id).where(User.platform_role == "superadmin", User.status == "active")
        .order_by(User.id).with_for_update()
    )).all()
    await service.after_lock("last_superadmin")
    return list(ids)


async def _ensure_not_last_superadmin(s, user: User) -> None:
    ids = await _lock_active_superadmins(s)
    if user.id not in ids or len(ids) <= 1:
        raise DomainError("platform.last_superadmin", status_code=409)


async def set_user_status(actor: AuthUser, user_id: UUID, status: str) -> dict[str, Any]:
    """Deshabilitar (revoca sus sesiones) o habilitar un usuario."""
    if status not in USER_STATUSES:
        raise DomainError("platform.status_invalid", {"status": status})
    async with platform_session(user_id=actor.id) as s:
        user = await _user(s, user_id)
        _check_target(actor, user)
        if user.status != status:
            if status == "disabled" and user.platform_role == "superadmin":
                await _ensure_not_last_superadmin(s, user)
            await s.refresh(user, with_for_update=True)
            user.status = status
            if status == "disabled":
                await s.execute(
                    update(Session).where(Session.user_id == user.id, Session.revoked_at.is_(None))
                    .values(revoked_at=datetime.now(UTC))
                )
            s.add(service.platform_audit_entry(
                action="user.disabled" if status == "disabled" else "user.enabled",
                entity="user", entity_id=str(user.id), actor_user_id=actor.id, data={"email": user.email},
            ))
        await s.flush()
        await s.refresh(user)
        return user_payload(user)


async def set_platform_role(actor: AuthUser, user_id: UUID, platform_role: str | None) -> dict[str, Any]:
    """Solo superadmin (guarda del endpoint); nunca sobre sí mismo; siempre queda un superadmin."""
    if platform_role is not None and platform_role not in service.PLATFORM_ROLES:
        raise DomainError("platform.role_invalid", {"role": platform_role})
    async with platform_session(user_id=actor.id) as s:
        user = await _user(s, user_id)
        if user.id == actor.id:
            raise DomainError("platform.cannot_target_self", status_code=400)
        before = user.platform_role
        if before != platform_role:
            if before == "superadmin" and user.status == "active":
                await _ensure_not_last_superadmin(s, user)
            await s.refresh(user, with_for_update=True)
            user.platform_role = platform_role
            s.add(service.platform_audit_entry(
                action="platform_role.changed", entity="user", entity_id=str(user.id), actor_user_id=actor.id,
                data={"email": user.email, "from": before, "to": platform_role},
            ))
        await s.flush()
        await s.refresh(user)
        return user_payload(user)


async def create_platform_user(actor: AuthUser, email: str, name: str, platform_role: str) -> dict[str, Any]:
    """Usuario de plataforma nuevo, sin contraseña, con link `activate` (UNA vez). Solo superadmin."""
    if platform_role not in service.PLATFORM_ROLES:
        raise DomainError("platform.role_invalid", {"role": platform_role})
    email = service.validate_email(email)
    name = service.validate_name(name)
    async with platform_session(user_id=actor.id) as s:
        if await s.scalar(select(User.id).where(User.email == email)):
            raise DomainError("platform.email_taken", {"email": email}, status_code=409)
        user = User(email=email, name=name, platform_role=platform_role)
        s.add(user)
        await s.flush()
        await s.refresh(user)
        issued = await issue_account_token(s, user.id, "activate", actor.id)
        s.add(service.platform_audit_entry(
            action="platform_user.created", entity="user", entity_id=str(user.id), actor_user_id=actor.id,
            data={"email": email, "platform_role": platform_role},
        ))
        return {
            "user": user_payload(user),
            "activation_link": service.account_link(issued.token),
            "activation_expires_at": issued.expires_at.isoformat(),
        }


# =================================================================== auditoría


async def list_platform_audit(limit: int, offset: int) -> dict[str, Any]:
    async with platform_session() as s:
        total = await s.scalar(select(func.count()).select_from(PlatformAuditLog))
        rows = (await s.execute(
            select(PlatformAuditLog, User).outerjoin(User, User.id == PlatformAuditLog.actor_user_id)
            .order_by(PlatformAuditLog.created_at.desc(), PlatformAuditLog.id.desc()).limit(limit).offset(offset)
        )).all()
    items = [{
        "id": a.id, "action": a.action, "entity": a.entity, "entity_id": a.entity_id, "data": a.data,
        "created_at": a.created_at.isoformat(),
        "actor": {"id": str(u.id), "name": u.name, "email": u.email} if u else None,
    } for a, u in rows]
    return page(items, total, limit, offset)


async def get_user(user_id: UUID) -> dict[str, Any]:
    async with platform_session() as s:
        return user_payload(await _user(s, user_id))


async def get_user_detail(user_id: UUID) -> dict[str, Any]:
    """Ficha de usuario: datos y accesos (membresías en negocios no borrados, activas o no)."""
    async with platform_session() as s:
        user = await _user(s, user_id)
        # Sin tenant en el contexto, RLS deja ver las membresías del app.user_id.
        await set_context(s, user_id=user.id)
        rows = (await s.execute(
            select(Membership, Tenant).join(Tenant, Tenant.id == Membership.tenant_id)
            .where(Membership.user_id == user.id, Tenant.deleted_at.is_(None))
            .order_by(Tenant.name, Tenant.slug)
        )).all()
    return {
        "user": user_payload(user),
        "memberships": [
            {
                "membership_id": str(m.id), "tenant_id": str(t.id), "slug": t.slug, "name": t.name,
                "tenant_status": t.status, "role": m.role, "status": m.status,
            }
            for m, t in rows
        ],
    }
