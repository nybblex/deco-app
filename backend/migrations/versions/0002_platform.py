"""platform: tenants, users, memberships, sessions, invitations, audit

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09

Diseño en docs/modules/platform.md.

- Globales, sin RLS: tenants, users, sessions.
- Por tenant, con RLS forzado: memberships, invitations, audit_log.
- Contexto por transacción (set_config(..., true)): app.tenant_id (0001), app.user_id y
  app.invite_token_hash (hex del sha256 del token). Sin setear, las funciones dan NULL.
- updated_at: trigger platform.set_updated_at() (vale también para SQL a mano, no solo el ORM).

Las listas de esta migración (slugs reservados, roles, estados) quedan congeladas acá: si
cambian, va una migración nueva. El servicio tiene las mismas y un test verifica que coincidan.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.migration_helpers import (
    add_updated_at_trigger,
    enable_rls_with_policies,
    enable_tenant_rls,
    tenant_id_column,
)
from sqlalchemy.dialects.postgresql import CITEXT, INET, JSONB

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "platform"

SLUG_RE = "^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$"
RESERVED_SLUGS = (
    "test", "www", "api", "admin", "app", "console", "panel", "login", "auth",
    "status", "hatchet", "mail", "static", "assets", "docs",
)
LOCALES = ("es", "en")
PLATFORM_ROLES = ("admin", "superadmin")
MEMBERSHIP_ROLES = ("broker", "owner", "manager", "seller", "logistics")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _uuid_pk() -> sa.Column:
    return sa.Column("id", sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _ts(name: str, nullable: bool = False) -> sa.Column:
    default = None if nullable else sa.text("now()")
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, server_default=default)


def _fk_user(name: str, nullable: bool = True, ondelete: str | None = None) -> sa.Column:
    return sa.Column(name, sa.Uuid, sa.ForeignKey(f"{S}.users.id", ondelete=ondelete), nullable=nullable)


def _fk_tenant() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["tenant_id"], [f"{S}.tenants.id"])


def upgrade() -> None:
    # ----------------------------------------------------------- funciones
    # Igual que current_tenant_id(): NULL si no está seteado (o quedó '' al cerrar la transacción).
    op.execute(
        """
        CREATE OR REPLACE FUNCTION platform.current_app_user_id() RETURNS uuid
        LANGUAGE sql STABLE PARALLEL SAFE
        AS $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION platform.current_invite_token_hash() RETURNS bytea
        LANGUAGE sql STABLE PARALLEL SAFE
        AS $$ SELECT decode(nullif(current_setting('app.invite_token_hash', true), ''), 'hex') $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION platform.set_updated_at() RETURNS trigger
        LANGUAGE plpgsql
        AS $$ BEGIN NEW.updated_at := now(); RETURN NEW; END $$
        """
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION platform.current_app_user_id(), "
        "platform.current_invite_token_hash() TO app_rw, app_ro"
    )

    # ------------------------------------------------------------- tenants
    op.create_table(
        "tenants",
        _uuid_pk(),
        sa.Column("slug", CITEXT, nullable=False, unique=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        sa.Column("timezone", sa.Text, nullable=False, server_default="America/El_Salvador"),
        sa.Column("default_locale", sa.Text, nullable=False, server_default="es"),
        sa.Column("currency", sa.CHAR(3), nullable=False, server_default="USD"),
        _ts("created_at"),
        _ts("updated_at"),
        _ts("deleted_at", nullable=True),
        # ::text: con citext, `~` no distingue mayúsculas.
        sa.CheckConstraint(f"slug::text ~ '{SLUG_RE}'", name="tenants_slug_format"),
        sa.CheckConstraint(f"NOT ({_in('lower(slug::text)', RESERVED_SLUGS)})", name="tenants_slug_not_reserved"),
        sa.CheckConstraint(_in("status", ("active", "suspended")), name="tenants_status"),
        sa.CheckConstraint(_in("default_locale", LOCALES), name="tenants_default_locale"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="tenants_currency"),
        schema=S,
    )
    add_updated_at_trigger(S, "tenants")

    # --------------------------------------------------------------- users
    op.create_table(
        "users",
        _uuid_pk(),
        sa.Column("email", CITEXT, nullable=False, unique=True),
        sa.Column("name", sa.Text, nullable=False),
        # NULL hasta aceptar la invitación, o si el usuario solo entra con Google.
        sa.Column("password_hash", sa.Text, nullable=True),
        sa.Column("platform_role", sa.Text, nullable=True),
        sa.Column("locale", sa.Text, nullable=False, server_default="es"),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        _ts("last_login_at", nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint(_in("platform_role", PLATFORM_ROLES), name="users_platform_role"),
        sa.CheckConstraint(_in("locale", LOCALES), name="users_locale"),
        sa.CheckConstraint(_in("status", ("active", "disabled")), name="users_status"),
        schema=S,
    )
    add_updated_at_trigger(S, "users")

    # ------------------------------------------------------------ sessions
    op.create_table(
        "sessions",
        _uuid_pk(),
        sa.Column("token_hash", sa.LargeBinary, nullable=False, unique=True),
        _fk_user("user_id", nullable=False, ondelete="CASCADE"),
        _ts("created_at"),
        _ts("last_seen_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        _ts("revoked_at", nullable=True),
        sa.Column("ip", INET, nullable=True),
        sa.Column("user_agent", sa.Text, nullable=True),
        schema=S,
    )
    op.create_index("sessions_user_id_idx", "sessions", ["user_id"], schema=S)

    # --------------------------------------------------------- memberships
    op.create_table(
        "memberships",
        _uuid_pk(),
        tenant_id_column(),
        _fk_user("user_id", nullable=False),
        sa.Column("role", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        _fk_user("invited_by"),
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        sa.UniqueConstraint("tenant_id", "user_id", name="memberships_tenant_user_key"),
        sa.CheckConstraint(_in("role", MEMBERSHIP_ROLES), name="memberships_role"),
        sa.CheckConstraint(_in("status", ("active", "invited", "disabled")), name="memberships_status"),
        schema=S,
    )
    op.create_index("memberships_user_id_idx", "memberships", ["user_id"], schema=S)
    add_updated_at_trigger(S, "memberships")
    # Leer: las del tenant del contexto, o las propias (app.user_id) en todos los tenants.
    # Escribir: solo en el tenant del contexto. Va en dos policies (y no una con OR en USING)
    # para que UPDATE/DELETE con solo app.user_id no alcancen membresías de otros tenants.
    enable_rls_with_policies(S, "memberships", {
        "tenant_isolation": (
            "USING (tenant_id = platform.current_tenant_id()) "
            "WITH CHECK (tenant_id = platform.current_tenant_id())"
        ),
        "own_memberships": "FOR SELECT USING (user_id = platform.current_app_user_id())",
    })

    # --------------------------------------------------------- invitations
    op.create_table(
        "invitations",
        _uuid_pk(),
        tenant_id_column(),
        sa.Column("email", CITEXT, nullable=False),
        sa.Column("role", sa.Text, nullable=False),
        sa.Column("token_hash", sa.LargeBinary, nullable=False, unique=True),
        # NULL: la creó el sistema (CLI), no un usuario.
        _fk_user("invited_by"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        _ts("accepted_at", nullable=True),
        _ts("revoked_at", nullable=True),
        _ts("created_at"),
        _fk_tenant(),
        sa.CheckConstraint(_in("role", MEMBERSHIP_ROLES), name="invitations_role"),
        schema=S,
    )
    op.create_index("invitations_tenant_email_idx", "invitations", ["tenant_id", "email"], schema=S)
    # Leer: las del tenant, o la del token del contexto (pantalla de aceptar, sin tenant todavía).
    enable_rls_with_policies(S, "invitations", {
        "tenant_isolation": (
            "USING (tenant_id = platform.current_tenant_id()) "
            "WITH CHECK (tenant_id = platform.current_tenant_id())"
        ),
        "invite_by_token": "FOR SELECT USING (token_hash = platform.current_invite_token_hash())",
    })

    # ----------------------------------------------------------- audit_log
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger, primary_key=True),  # bigserial
        tenant_id_column(),
        _fk_user("actor_user_id"),
        # Rol de plataforma con el que se hizo la acción ("via platform role"); NULL si no.
        sa.Column("actor_platform_role", sa.Text, nullable=True),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column("entity", sa.Text, nullable=False),
        sa.Column("entity_id", sa.Text, nullable=True),
        sa.Column("data", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        _ts("created_at"),
        _fk_tenant(),
        sa.CheckConstraint(_in("actor_platform_role", PLATFORM_ROLES), name="audit_log_actor_platform_role"),
        schema=S,
    )
    op.create_index("audit_log_tenant_created_idx", "audit_log", ["tenant_id", "created_at"], schema=S)
    enable_tenant_rls(S, "audit_log")


def downgrade() -> None:
    # Las policies y los triggers se van con las tablas.
    for table in ("audit_log", "invitations", "memberships", "sessions", "users", "tenants"):
        op.drop_table(table, schema=S)
    op.execute("DROP FUNCTION IF EXISTS platform.set_updated_at()")
    op.execute("DROP FUNCTION IF EXISTS platform.current_invite_token_hash()")
    op.execute("DROP FUNCTION IF EXISTS platform.current_app_user_id()")
