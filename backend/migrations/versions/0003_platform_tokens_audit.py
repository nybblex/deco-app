"""platform: user tokens y auditoría de plataforma

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-10

Diseño en docs/modules/platform.md.

- user_tokens (global, sin RLS): links de un solo uso para activar una cuenta creada por un
  admin (`activate`, 7 días) o resetear la contraseña sin mails (`reset`, 24 h). En la base,
  solo el sha256 del token.
- platform_audit_log (global, sin RLS): acciones que no son de un tenant (usuarios de
  plataforma, roles, deshabilitar, reset links, alta/suspensión/baja de tenants). Solo la lee
  superadmin (lo controla la API).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "platform"
TOKEN_PURPOSES = ("activate", "reset")


def upgrade() -> None:
    op.create_table(
        "user_tokens",
        sa.Column("id", sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", sa.Uuid, sa.ForeignKey(f"{S}.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("purpose", sa.Text, nullable=False),
        sa.Column("token_hash", sa.LargeBinary, nullable=False, unique=True),
        # NULL: lo generó el sistema (CLI reset-link).
        sa.Column("created_by", sa.Uuid, sa.ForeignKey(f"{S}.users.id"), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            f"purpose IN ({', '.join(repr(p) for p in TOKEN_PURPOSES)})", name="user_tokens_purpose"
        ),
        schema=S,
    )
    op.create_index("user_tokens_user_purpose_idx", "user_tokens", ["user_id", "purpose"], schema=S)

    op.create_table(
        "platform_audit_log",
        sa.Column("id", sa.BigInteger, primary_key=True),  # bigserial
        sa.Column("actor_user_id", sa.Uuid, sa.ForeignKey(f"{S}.users.id"), nullable=True),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column("entity", sa.Text, nullable=False),
        sa.Column("entity_id", sa.Text, nullable=True),
        sa.Column("data", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        schema=S,
    )
    op.create_index("platform_audit_log_created_idx", "platform_audit_log", ["created_at"], schema=S)


def downgrade() -> None:
    op.drop_table("platform_audit_log", schema=S)
    op.drop_table("user_tokens", schema=S)
