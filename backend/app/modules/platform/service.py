"""API pública del módulo platform: tenants, usuarios, membresías e invitaciones.

Los errores de validación y de negocio salen como `DomainError` (código = clave de i18n).
Ver docs/modules/platform.md.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.countries import COUNTRY_CODES
from app.core.db import platform_session, set_context
from app.core.errors import DomainError
from app.core.i18n import SUPPORTED_LOCALES
from app.core.security import hash_password, new_token, token_hash
from app.modules.platform.models import (
    AuditLog,
    Invitation,
    Membership,
    PlatformAuditLog,
    Tenant,
    User,
)

# Las mismas listas que los CHECK de la migración 0002 (un test verifica que coincidan).
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
RESERVED_SLUGS = frozenset({
    "test", "www", "api", "admin", "app", "console", "panel", "login", "auth",
    "status", "hatchet", "mail", "static", "assets", "docs",
})
PLATFORM_ROLES = ("superadmin", "admin")
MEMBERSHIP_ROLES = ("broker", "owner", "manager", "seller", "logistics")

DEFAULT_TIMEZONE = "America/El_Salvador"
DEFAULT_LOCALE = "es"
DEFAULT_COUNTRY = "SV"
PASSWORD_MIN_LENGTH = 12
INVITE_TTL = timedelta(days=7)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class HasId(Protocol):
    """Un usuario (User, AuthUser...): de él solo se usa el id; el resto se relee de la base."""

    id: UUID


@dataclass(frozen=True)
class TenantAccess:
    """Un negocio al que el usuario puede entrar y con qué rol (`access`)."""

    tenant_id: UUID
    slug: str
    name: str
    access: str  # platform_role (superadmin|admin) o rol de la membresía


@dataclass(frozen=True)
class CreatedTenant:
    tenant_id: UUID
    owner_user_id: UUID
    invitation_id: UUID
    invite_token: str  # en texto plano: se devuelve UNA vez y en la base queda solo el hash
    invite_expires_at: datetime


# ------------------------------------------------------------------ validaciones


def validate_slug(slug: str) -> str:
    """Slug normalizado (minúsculas, sin espacios) o DomainError."""
    value = (slug or "").strip().lower()
    if not SLUG_RE.match(value):
        raise DomainError("platform.slug_invalid", {"slug": value})
    if value in RESERVED_SLUGS:
        raise DomainError("platform.slug_reserved", {"slug": value})
    return value


def validate_timezone(timezone: str) -> str:
    value = (timezone or "").strip()
    # available_timezones() evita aceptar rutas o nombres que ZoneInfo resolvería igual.
    if value not in available_timezones():
        raise DomainError("platform.timezone_invalid", {"timezone": value})
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise DomainError("platform.timezone_invalid", {"timezone": value}) from exc
    return value


def validate_locale(locale: str) -> str:
    value = (locale or "").strip().lower()
    if value not in SUPPORTED_LOCALES:
        raise DomainError("platform.locale_invalid", {"locale": value, "supported": ", ".join(SUPPORTED_LOCALES)})
    return value


def validate_country(country: str) -> str:
    """ISO 3166-1 alpha-2, normalizado a mayúsculas (sv → SV)."""
    value = (country or "").strip().upper()
    if value not in COUNTRY_CODES:
        raise DomainError("platform.country_invalid", {"country": value})
    return value


def validate_email(email: str) -> str:
    value = (email or "").strip().lower()
    if not _EMAIL_RE.match(value):
        raise DomainError("platform.email_invalid", {"email": value})
    return value


def validate_name(name: str) -> str:
    value = (name or "").strip()
    if not value:
        raise DomainError("platform.name_required")
    return value


def validate_password(password: str) -> str:
    if len(password or "") < PASSWORD_MIN_LENGTH:
        raise DomainError("platform.password_too_short", {"min": PASSWORD_MIN_LENGTH})
    return password


# ---------------------------------------------------------------------- usuarios


async def create_platform_user(email: str, name: str, role: str, password: str) -> User:
    """Crea un usuario `admin` o `superadmin` de plataforma (sin membresías)."""
    if role not in PLATFORM_ROLES:
        raise DomainError("platform.role_invalid", {"role": role})
    email = validate_email(email)
    name = validate_name(name)
    password_hash = hash_password(validate_password(password))
    try:
        async with platform_session() as s:
            if await s.scalar(select(User.id).where(User.email == email)):
                raise DomainError("platform.email_taken", {"email": email}, status_code=409)
            user = User(email=email, name=name, platform_role=role, password_hash=password_hash)
            s.add(user)
            await s.flush()
            await s.refresh(user)
    except IntegrityError as exc:  # carrera con otro alta del mismo email
        raise DomainError("platform.email_taken", {"email": email}, status_code=409) from exc
    return user


# ----------------------------------------------------------------------- tenants


async def create_tenant(
    slug: str,
    name: str,
    timezone: str,
    owner_email: str,
    owner_name: str,
    created_by: UUID | None,
    locale: str = DEFAULT_LOCALE,
    country: str = DEFAULT_COUNTRY,
) -> CreatedTenant:
    """Crea el tenant, el usuario owner (si no existe), su membresía `owner` en estado
    `invited` y la invitación. Audita `tenant.created`.

    `created_by`: usuario que lo crea (None = sistema, por ejemplo la CLI).
    Devuelve el token de la invitación en texto plano UNA sola vez.
    """
    slug = validate_slug(slug)
    name = validate_name(name)
    timezone = validate_timezone(timezone)
    locale = validate_locale(locale)
    country = validate_country(country)
    owner_email = validate_email(owner_email)
    owner_name = validate_name(owner_name)
    token = new_token()

    try:
        async with platform_session(user_id=created_by) as s:
            if await s.scalar(select(Tenant.id).where(Tenant.slug == slug)):
                raise DomainError("platform.slug_taken", {"slug": slug}, status_code=409)
            actor_role = None
            if created_by is not None:
                actor_role = await s.scalar(select(User.platform_role).where(User.id == created_by))

            tenant = Tenant(slug=slug, name=name, timezone=timezone, default_locale=locale, country=country)
            s.add(tenant)
            owner = await s.scalar(select(User).where(User.email == owner_email))
            if owner is None:
                owner = User(email=owner_email, name=owner_name, locale=locale)
                s.add(owner)
            await s.flush()

            # Desde acá, filas del tenant: RLS pide app.tenant_id en la misma transacción.
            await set_context(s, tenant_id=tenant.id, user_id=created_by)
            s.add(Membership(
                tenant_id=tenant.id, user_id=owner.id, role="owner", status="invited", invited_by=created_by,
            ))
            invitation = Invitation(
                tenant_id=tenant.id,
                email=owner_email,
                role="owner",
                token_hash=token_hash(token),
                invited_by=created_by,
                expires_at=datetime.now(UTC) + INVITE_TTL,
            )
            s.add(invitation)
            await s.flush()
            s.add(AuditLog(
                tenant_id=tenant.id,
                actor_user_id=created_by,
                actor_platform_role=actor_role,
                action="tenant.created",
                entity="tenant",
                entity_id=str(tenant.id),
                data={"slug": slug, "name": name, "owner_email": owner_email, "owner_user_id": str(owner.id)},
            ))
            s.add(platform_audit_entry(
                action="tenant.created", entity="tenant", entity_id=str(tenant.id), actor_user_id=created_by,
                data={"slug": slug, "name": name, "owner_email": owner_email},
            ))
            result = CreatedTenant(tenant.id, owner.id, invitation.id, token, invitation.expires_at)
    except IntegrityError as exc:
        if "tenants_slug_key" in str(exc.orig):  # carrera con otro alta del mismo slug
            raise DomainError("platform.slug_taken", {"slug": slug}, status_code=409) from exc
        raise
    return result


# ------------------------------------------------------------------------ acceso


async def list_user_tenants(user_id: UUID) -> list[TenantAccess]:
    """Negocios a los que puede entrar el usuario, ordenados por nombre.

    - Con platform_role: todos los tenants activos, con `access` = el platform_role.
    - Si no: los tenants activos donde tiene una membresía activa, con su rol.
    - Usuario deshabilitado o inexistente: ninguno.
    """
    async with platform_session(user_id=user_id) as s:
        user = await s.get(User, user_id)
        if user is None or user.status != "active":
            return []
        active = (Tenant.status == "active") & Tenant.deleted_at.is_(None)
        if user.platform_role:
            rows = (await s.execute(
                select(Tenant.id, Tenant.slug, Tenant.name).where(active).order_by(Tenant.name, Tenant.slug)
            )).all()
            return [TenantAccess(r.id, r.slug, r.name, user.platform_role) for r in rows]
        # Sin app.tenant_id, RLS deja ver solo las membresías propias (app.user_id).
        rows = (await s.execute(
            select(Tenant.id, Tenant.slug, Tenant.name, Membership.role)
            .join(Membership, Membership.tenant_id == Tenant.id)
            .where(active, Membership.user_id == user_id, Membership.status == "active")
            .order_by(Tenant.name, Tenant.slug)
        )).all()
        return [TenantAccess(r.id, r.slug, r.name, r.role) for r in rows]


async def can_access_tenant(user: HasId, tenant_id: UUID) -> str | None:
    """Rol efectivo de `user` en el tenant: su platform_role, el rol de su membresía activa,
    o None si no puede entrar. Lo usan las guardas de la API.

    - Usuario deshabilitado: None.
    - Tenant inexistente o borrado (deleted_at): None, también para roles de plataforma.
    - Tenant suspendido: solo entran los roles de plataforma.

    Estado y platform_role se releen de la base (el objeto puede venir de otra sesión).
    """
    async with platform_session(user_id=user.id) as s:
        user = await s.get(User, user.id)
        if user is None or user.status != "active":
            return None
        tenant = await s.get(Tenant, tenant_id)
        if tenant is None or tenant.deleted_at is not None:
            return None
        if user.platform_role:
            return user.platform_role
        if tenant.status != "active":
            return None
        return await s.scalar(
            select(Membership.role).where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == user.id,
                Membership.status == "active",
            )
        )


# ------------------------------------------------------------------- auditoría


def audit_entry(
    *,
    tenant_id: UUID,
    action: str,
    entity: str,
    entity_id: str | None = None,
    data: dict | None = None,
    actor_user_id: UUID | None = None,
    actor_platform_role: str | None = None,
) -> AuditLog:
    """Fila de audit_log para agregar a una sesión con app.tenant_id = tenant_id.

    `actor_platform_role`: el rol de plataforma con el que se actuó ("via platform role"), si
    quien actúa entró al tenant por su platform_role y no por una membresía.
    """
    return AuditLog(
        tenant_id=tenant_id, actor_user_id=actor_user_id, actor_platform_role=actor_platform_role,
        action=action, entity=entity, entity_id=entity_id, data=data or {},
    )


# ------------------------------------------------------------- consulta de tenants


@dataclass(frozen=True)
class TenantInfo:
    id: UUID
    slug: str
    name: str
    status: str
    timezone: str
    default_locale: str
    currency: str
    country: str
    created_at: datetime

    @classmethod
    def of(cls, t: Tenant) -> "TenantInfo":
        return cls(
            t.id, t.slug, t.name, t.status, t.timezone, t.default_locale, t.currency, t.country, t.created_at,
        )


async def get_tenant_by_slug(slug: str) -> TenantInfo | None:
    """Tenant no borrado con ese slug (sin distinguir mayúsculas), o None."""
    async with platform_session() as s:
        t = await s.scalar(
            select(Tenant).where(Tenant.slug == (slug or "").strip().lower(), Tenant.deleted_at.is_(None))
        )
        return TenantInfo.of(t) if t else None


def like_pattern(q: str) -> str:
    """Patrón ILIKE "contiene" con `%`, `_` y `\\` escapados (usar con escape="\\")."""
    return "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ------------------------------------------------------- auditoría de plataforma y links


def platform_audit_entry(
    *,
    action: str,
    entity: str,
    entity_id: str | None = None,
    data: dict | None = None,
    actor_user_id: UUID | None = None,
) -> PlatformAuditLog:
    """Fila de platform_audit_log (acciones que no son de un tenant)."""
    return PlatformAuditLog(
        actor_user_id=actor_user_id, action=action, entity=entity, entity_id=entity_id, data=data or {},
    )


def _base_url() -> str:
    return get_settings().public_base_url.rstrip("/")


def invite_link(token: str) -> str:
    return f"{_base_url()}/console/invite/{token}"


def account_link(token: str) -> str:
    return f"{_base_url()}/console/account/{token}"


async def after_lock(rule: str) -> None:
    """Punto de enganche para tests de concurrencia: se llama con el bloqueo de una regla
    ("last_owner", "last_superadmin") ya tomado. En producción no hace nada."""
    return


def _pending_invitation_filter(now: datetime):
    return (Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None), Invitation.expires_at > now)


async def update_tenant(
    s,
    tenant_id: UUID,
    *,
    actor_user_id: UUID,
    actor_platform_role: str | None,
    name: str | None = None,
    timezone: str | None = None,
    default_locale: str | None = None,
    country: str | None = None,
) -> Tenant:
    """Edita nombre, zona horaria, idioma y país (con las validaciones de siempre) y audita
    `tenant.updated` en el tenant. `s` tiene que tener app.tenant_id = tenant_id."""
    changes: dict[str, str] = {}
    if name is not None:
        changes["name"] = validate_name(name)
    if timezone is not None:
        changes["timezone"] = validate_timezone(timezone)
    if default_locale is not None:
        changes["default_locale"] = validate_locale(default_locale)
    if country is not None:
        changes["country"] = validate_country(country)
    tenant = await s.get(Tenant, tenant_id)
    if tenant is None or tenant.deleted_at is not None:
        raise DomainError("platform.tenant_not_found", {"slug": str(tenant_id)}, status_code=404)
    before = {k: getattr(tenant, k) for k in changes}
    changed = {k: v for k, v in changes.items() if before[k] != v}
    for k, v in changed.items():
        setattr(tenant, k, v)
    if changed:
        s.add(audit_entry(
            tenant_id=tenant_id, action="tenant.updated", entity="tenant", entity_id=str(tenant_id),
            actor_user_id=actor_user_id, actor_platform_role=actor_platform_role,
            data={"changes": {k: {"from": before[k], "to": v} for k, v in changed.items()}},
        ))
    await s.flush()
    await s.refresh(tenant)
    return tenant
