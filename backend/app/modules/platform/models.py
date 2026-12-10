"""Modelos SQLAlchemy del módulo platform (schema `platform`, migraciones 0002 y 0003).

La migración es la fuente de verdad (CHECKs, policies, triggers); acá solo el mapeo.
`updated_at` lo pone un trigger: `server_onupdate=FetchedValue()` hace que el ORM lo relea.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    FetchedValue,
    ForeignKey,
    LargeBinary,
    MetaData,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, INET, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "platform"


class Base(DeclarativeBase):
    # Todas las tablas del módulo viven en el schema platform.
    metadata = MetaData(schema=SCHEMA)


def _pk() -> Mapped[UUID]:
    return mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"))


def _updated() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"), server_onupdate=FetchedValue())


def _tenant_fk() -> Mapped[UUID]:
    # El default de la base es platform.current_tenant_id(); el servicio lo pasa explícito igual.
    return mapped_column(ForeignKey(f"{SCHEMA}.tenants.id"), server_default=text("platform.current_tenant_id()"))


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = _pk()
    slug: Mapped[str] = mapped_column(CITEXT, unique=True)
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    timezone: Mapped[str] = mapped_column(Text, server_default="America/El_Salvador")
    default_locale: Mapped[str] = mapped_column(Text, server_default="es")
    currency: Mapped[str] = mapped_column(Text, server_default="USD")
    country: Mapped[str] = mapped_column(Text, server_default="SV")  # ISO 3166-1 alpha-2 (0004)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = _pk()
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    name: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str | None] = mapped_column(Text)
    platform_role: Mapped[str | None] = mapped_column(Text)
    locale: Mapped[str] = mapped_column(Text, server_default="es")
    status: Mapped[str] = mapped_column(Text, server_default="active")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[UUID] = _pk()
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = _created()
    last_seen_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(Text)


class Membership(Base):
    __tablename__ = "memberships"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant_fk()
    user_id: Mapped[UUID] = mapped_column(ForeignKey(f"{SCHEMA}.users.id"))
    role: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    invited_by: Mapped[UUID | None] = mapped_column(ForeignKey(f"{SCHEMA}.users.id"))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Invitation(Base):
    __tablename__ = "invitations"

    id: Mapped[UUID] = _pk()
    tenant_id: Mapped[UUID] = _tenant_fk()
    email: Mapped[str] = mapped_column(CITEXT)
    role: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    invited_by: Mapped[UUID | None] = mapped_column(ForeignKey(f"{SCHEMA}.users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[UUID] = _tenant_fk()
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey(f"{SCHEMA}.users.id"))
    actor_platform_role: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    entity: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = _created()


class UserToken(Base):
    """Link de un solo uso para activar la cuenta o resetear la contraseña (migración 0003)."""

    __tablename__ = "user_tokens"

    id: Mapped[UUID] = _pk()
    user_id: Mapped[UUID] = mapped_column(ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey(f"{SCHEMA}.users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()


class PlatformAuditLog(Base):
    """Auditoría de acciones que no son de un tenant (migración 0003). Solo la lee superadmin."""

    __tablename__ = "platform_audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey(f"{SCHEMA}.users.id"))
    action: Mapped[str] = mapped_column(Text)
    entity: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = _created()
