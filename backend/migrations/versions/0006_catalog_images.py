"""catalog: imágenes de items y packs

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-10

Diseño en docs/modules/catalog.md ("Imágenes").

- Una fila por foto, de un item O de un pack (exactamente uno), con FKs compuestas
  `(tenant_id, item_id|pack_id)` y ON DELETE CASCADE. Los objetos del bucket que quedan sin fila
  los borra el cron `catalog-images-cleanup`.
- `storage_key` es el prefijo de los objetos de la foto: `t/{tenant_id}/{items|packs}/{owner_id}/{id}/`
  (un CHECK lo exige, así una fila nunca apunta a objetos de otro negocio u otro dueño).
- La portada es la `ready` de menor `position`: no hay columna aparte.
- RLS forzado, como el resto del catálogo.

Las listas (estados, tipos de contenido) quedan congeladas acá; el servicio tiene las mismas y
un test verifica que coincidan.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.migration_helpers import (
    add_updated_at_trigger,
    enable_tenant_rls,
    tenant_id_column,
)
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "catalog"
IMAGE_STATUSES = ("pending", "processing", "ready", "failed")
IMAGE_CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp", "image/heic", "image/heif")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _fk(column: str, table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", column], [f"{S}.{table}.tenant_id", f"{S}.{table}.id"], ondelete="CASCADE",
        name=f"images_{column.removesuffix('_id')}_fk",
    )


def upgrade() -> None:
    op.create_table(
        "images",
        sa.Column("id", sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        tenant_id_column(),
        sa.Column("item_id", sa.Uuid, nullable=True),
        sa.Column("pack_id", sa.Uuid, nullable=True),
        sa.Column("storage_key", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="pending"),
        sa.Column("error_code", sa.Text, nullable=True),
        sa.Column("original_filename", sa.Text, nullable=True),
        sa.Column("content_type", sa.Text, nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("width", sa.Integer, nullable=True),
        sa.Column("height", sa.Integer, nullable=True),
        # {"thumb": {"key", "width", "height", "bytes"}, "medium": {...}, "large": {...}}
        sa.Column("variants", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        sa.Column("alt_text", sa.Text, nullable=True),
        sa.Column("created_by", sa.Uuid, sa.ForeignKey("platform.users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["tenant_id"], ["platform.tenants.id"]),
        _fk("item_id", "items"),
        _fk("pack_id", "packs"),
        sa.UniqueConstraint("storage_key", name="images_storage_key_key"),
        sa.CheckConstraint("num_nonnulls(item_id, pack_id) = 1", name="images_one_owner"),
        sa.CheckConstraint(
            "storage_key = 't/' || tenant_id || '/'"
            " || CASE WHEN item_id IS NOT NULL THEN 'items/' || item_id ELSE 'packs/' || pack_id END"
            " || '/' || id || '/'",
            name="images_storage_key_format",
        ),
        sa.CheckConstraint(_in("status", IMAGE_STATUSES), name="images_status"),
        sa.CheckConstraint(_in("content_type", IMAGE_CONTENT_TYPES), name="images_content_type"),
        sa.CheckConstraint("size_bytes > 0", name="images_size_positive"),
        sa.CheckConstraint("position >= 0", name="images_position_non_negative"),
        sa.CheckConstraint("width > 0 AND height > 0", name="images_dimensions_positive"),
        sa.CheckConstraint(
            "status <> 'ready' OR (width IS NOT NULL AND height IS NOT NULL)", name="images_ready_has_dimensions",
        ),
        sa.CheckConstraint("status <> 'failed' OR error_code IS NOT NULL", name="images_failed_has_error"),
        sa.CheckConstraint("char_length(alt_text) <= 500", name="images_alt_text_length"),
        schema=S,
    )
    op.execute(
        "CREATE INDEX images_item_idx ON catalog.images (tenant_id, item_id, position) WHERE item_id IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX images_pack_idx ON catalog.images (tenant_id, pack_id, position) WHERE pack_id IS NOT NULL"
    )
    # Para el cleanup (pending vencidas, processing colgadas).
    op.execute(
        "CREATE INDEX images_unfinished_idx ON catalog.images (tenant_id, status, updated_at)"
        " WHERE status IN ('pending', 'processing')"
    )
    add_updated_at_trigger(S, "images")
    enable_tenant_rls(S, "images")


def downgrade() -> None:
    # Policy, índices y trigger se van con la tabla. Los objetos del bucket quedan: el cron de
    # cleanup ya no corre con esta versión; se borran a mano con el prefijo `t/`.
    op.drop_table("images", schema=S)
