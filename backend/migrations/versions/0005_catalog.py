"""catalog: categorías, etiquetas, items, unidades, relaciones, packs

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-10

Diseño en docs/modules/catalog.md.

- Todas las tablas son por tenant, con RLS forzado (`tenant_isolation`).
- Entre tablas del catálogo, las FKs son compuestas `(tenant_id, x_id) → (tenant_id, id)`: una
  fila nunca puede apuntar a algo de otro negocio (lo rechaza la base, no solo el servicio). Por
  eso las tablas referenciadas tienen `UNIQUE (tenant_id, id)`.
- Montos en numeric(12,2) ≥ 0. Sin extensiones nuevas: la búsqueda es por ILIKE.
- `items.stock_quantity` con `track_units` lo mantiene el servicio (unidades no `retired`).

Las listas de esta migración (tipos de etiqueta, estados, tipos de relación) quedan congeladas
acá: si cambian, va una migración nueva. El servicio tiene las mismas y un test verifica que
coincidan.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.migration_helpers import (
    add_updated_at_trigger,
    enable_tenant_rls,
    tenant_id_column,
)
from sqlalchemy.dialects.postgresql import CITEXT

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "catalog"

TAG_KINDS = ("color", "style", "theme", "tag")
ITEM_STATUSES = ("active", "archived")
UNIT_STATUSES = ("available", "maintenance", "retired")
RELATION_KINDS = ("goes_with", "requires", "substitutes")

TABLES = (  # en orden de creación
    "categories", "tags", "items", "item_tags", "item_units", "item_relations", "packs", "pack_items", "pack_tags",
)


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _uuid_pk() -> sa.Column:
    return sa.Column("id", sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _ts(name: str, nullable: bool = False) -> sa.Column:
    default = None if nullable else sa.text("now()")
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, server_default=default)


def _fk_tenant() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["tenant_id"], ["platform.tenants.id"])


def _fk(column: str, table: str, ondelete: str | None = None, name: str | None = None) -> sa.ForeignKeyConstraint:
    """FK compuesta (tenant_id, column) → table (tenant_id, id)."""
    return sa.ForeignKeyConstraint(
        ["tenant_id", column], [f"{S}.{table}.tenant_id", f"{S}.{table}.id"], ondelete=ondelete, name=name,
    )


def _tenant_id_key(table: str) -> sa.UniqueConstraint:
    return sa.UniqueConstraint("tenant_id", "id", name=f"{table}_tenant_id_id_key")


def _created_by() -> sa.Column:
    return sa.Column("created_by", sa.Uuid, sa.ForeignKey("platform.users.id"), nullable=True)


def _not_blank(table: str, column: str = "name") -> sa.CheckConstraint:
    return sa.CheckConstraint(f"btrim({column}) <> ''", name=f"{table}_{column}_not_blank")


def _non_negative(table: str, *columns: str) -> list[sa.CheckConstraint]:
    return [sa.CheckConstraint(f"{c} >= 0", name=f"{table}_{c}_non_negative") for c in columns]


def upgrade() -> None:
    # ---------------------------------------------------------- categories
    op.create_table(
        "categories",
        _uuid_pk(),
        tenant_id_column(),
        sa.Column("parent_id", sa.Uuid, nullable=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        _ts("archived_at", nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        _tenant_id_key("categories"),
        # parent_id NULL (raíz): con MATCH SIMPLE la FK no se chequea.
        _fk("parent_id", "categories", name="categories_parent_fk"),
        sa.CheckConstraint("parent_id <> id", name="categories_not_own_parent"),
        _not_blank("categories"),
        schema=S,
    )
    # Nombre único entre hermanas, sin distinguir mayúsculas (las raíces comparten el uuid cero).
    op.execute(
        "CREATE UNIQUE INDEX categories_sibling_name_key ON catalog.categories "
        "(tenant_id, coalesce(parent_id, '00000000-0000-0000-0000-000000000000'::uuid), lower(name))"
    )
    add_updated_at_trigger(S, "categories")

    # ---------------------------------------------------------------- tags
    op.create_table(
        "tags",
        _uuid_pk(),
        tenant_id_column(),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),  # como lo escribió el usuario
        sa.Column("normalized_name", sa.Text, nullable=False),  # lo calcula el servicio
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        _tenant_id_key("tags"),
        sa.UniqueConstraint("tenant_id", "kind", "normalized_name", name="tags_kind_normalized_name_key"),
        sa.CheckConstraint(_in("kind", TAG_KINDS), name="tags_kind"),
        _not_blank("tags"),
        _not_blank("tags", "normalized_name"),
        schema=S,
    )
    add_updated_at_trigger(S, "tags")

    # --------------------------------------------------------------- items
    op.create_table(
        "items",
        _uuid_pk(),
        tenant_id_column(),
        sa.Column("code", CITEXT, nullable=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("category_id", sa.Uuid, nullable=True),
        sa.Column("size_label", sa.Text, nullable=True),
        sa.Column("material", sa.Text, nullable=True),
        sa.Column("weight_kg", sa.Numeric(8, 2), nullable=True),
        sa.Column("length_cm", sa.Numeric(8, 1), nullable=True),
        sa.Column("width_cm", sa.Numeric(8, 1), nullable=True),
        sa.Column("height_cm", sa.Numeric(8, 1), nullable=True),
        sa.Column("stock_quantity", sa.Integer, nullable=False, server_default="0"),
        sa.Column("track_units", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("rental_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("replacement_cost", sa.Numeric(12, 2), nullable=True),
        sa.Column("setup_minutes", sa.Integer, nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        _created_by(),
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        _tenant_id_key("items"),
        # RESTRICT: no se borra una categoría con items (el servicio responde 409 antes).
        _fk("category_id", "categories", name="items_category_fk"),
        sa.CheckConstraint(_in("status", ITEM_STATUSES), name="items_status"),
        _not_blank("items"),
        *_non_negative(
            "items", "stock_quantity", "rental_price", "replacement_cost", "setup_minutes",
            "weight_kg", "length_cm", "width_cm", "height_cm",
        ),
        schema=S,
    )
    op.execute("CREATE UNIQUE INDEX items_code_key ON catalog.items (tenant_id, code) WHERE code IS NOT NULL")
    op.create_index("items_tenant_category_idx", "items", ["tenant_id", "category_id"], schema=S)
    op.create_index("items_tenant_status_name_idx", "items", ["tenant_id", "status", "name"], schema=S)
    add_updated_at_trigger(S, "items")

    # ----------------------------------------------------------- item_tags
    op.create_table(
        "item_tags",
        tenant_id_column(),
        sa.Column("item_id", sa.Uuid, nullable=False),
        sa.Column("tag_id", sa.Uuid, nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "item_id", "tag_id"),
        _fk_tenant(),
        _fk("item_id", "items", ondelete="CASCADE", name="item_tags_item_fk"),
        _fk("tag_id", "tags", ondelete="CASCADE", name="item_tags_tag_fk"),
        schema=S,
    )
    op.create_index("item_tags_tag_idx", "item_tags", ["tenant_id", "tag_id"], schema=S)

    # ---------------------------------------------------------- item_units
    op.create_table(
        "item_units",
        _uuid_pk(),
        tenant_id_column(),
        sa.Column("item_id", sa.Uuid, nullable=False),
        sa.Column("code", CITEXT, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="available"),
        sa.Column("notes", sa.Text, nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        _tenant_id_key("item_units"),
        _fk("item_id", "items", ondelete="CASCADE", name="item_units_item_fk"),
        sa.UniqueConstraint("tenant_id", "item_id", "code", name="item_units_code_key"),
        sa.CheckConstraint(_in("status", UNIT_STATUSES), name="item_units_status"),
        _not_blank("item_units", "code"),
        schema=S,
    )
    add_updated_at_trigger(S, "item_units")

    # ------------------------------------------------------ item_relations
    op.create_table(
        "item_relations",
        tenant_id_column(),
        sa.Column("item_id", sa.Uuid, nullable=False),
        sa.Column("related_item_id", sa.Uuid, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("note", sa.Text, nullable=True),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("tenant_id", "item_id", "related_item_id", "kind"),
        _fk_tenant(),
        _fk("item_id", "items", ondelete="CASCADE", name="item_relations_item_fk"),
        _fk("related_item_id", "items", ondelete="CASCADE", name="item_relations_related_fk"),
        sa.CheckConstraint("item_id <> related_item_id", name="item_relations_not_self"),
        sa.CheckConstraint(_in("kind", RELATION_KINDS), name="item_relations_kind"),
        schema=S,
    )
    op.create_index("item_relations_related_idx", "item_relations", ["tenant_id", "related_item_id"], schema=S)

    # --------------------------------------------------------------- packs
    op.create_table(
        "packs",
        _uuid_pk(),
        tenant_id_column(),
        sa.Column("code", CITEXT, nullable=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("price", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        _created_by(),
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        _tenant_id_key("packs"),
        sa.CheckConstraint(_in("status", ITEM_STATUSES), name="packs_status"),
        _not_blank("packs"),
        *_non_negative("packs", "price"),
        schema=S,
    )
    op.execute("CREATE UNIQUE INDEX packs_code_key ON catalog.packs (tenant_id, code) WHERE code IS NOT NULL")
    add_updated_at_trigger(S, "packs")

    # ---------------------------------------------------------- pack_items
    op.create_table(
        "pack_items",
        tenant_id_column(),
        sa.Column("pack_id", sa.Uuid, nullable=False),
        sa.Column("item_id", sa.Uuid, nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "pack_id", "item_id"),
        _fk_tenant(),
        _fk("pack_id", "packs", ondelete="CASCADE", name="pack_items_pack_fk"),
        # RESTRICT: no se puede borrar un item que está en un pack.
        _fk("item_id", "items", ondelete="RESTRICT", name="pack_items_item_fk"),
        sa.CheckConstraint("quantity > 0", name="pack_items_quantity_positive"),
        schema=S,
    )
    op.create_index("pack_items_item_idx", "pack_items", ["tenant_id", "item_id"], schema=S)

    # ----------------------------------------------------------- pack_tags
    op.create_table(
        "pack_tags",
        tenant_id_column(),
        sa.Column("pack_id", sa.Uuid, nullable=False),
        sa.Column("tag_id", sa.Uuid, nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "pack_id", "tag_id"),
        _fk_tenant(),
        _fk("pack_id", "packs", ondelete="CASCADE", name="pack_tags_pack_fk"),
        _fk("tag_id", "tags", ondelete="CASCADE", name="pack_tags_tag_fk"),
        schema=S,
    )
    op.create_index("pack_tags_tag_idx", "pack_tags", ["tenant_id", "tag_id"], schema=S)

    for table in TABLES:
        enable_tenant_rls(S, table)


def downgrade() -> None:
    # Las policies, índices y triggers se van con las tablas.
    for table in reversed(TABLES):
        op.drop_table(table, schema=S)
