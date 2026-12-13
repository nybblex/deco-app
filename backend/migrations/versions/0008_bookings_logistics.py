"""bookings: zonas, recargos por horario, vencimiento de cotizaciones, tiempos y líneas de logística

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-13

Diseño en docs/modules/bookings.md ("Logística (R3a)"). Compatible hacia atrás (expand): todo lo
nuevo es una tabla nueva, una columna nullable o con default, o un CHECK más amplio. Las reservas
existentes no cambian (sin zona, sin vencimiento) y sus líneas libres siguen siendo `custom`
(= "manual").

- `booking_zones`: precio de los cuatro conceptos de logística por zona. Nombre único por
  negocio sin distinguir mayúsculas. Sin geometría todavía: una columna o tabla de geometría se
  agrega después sin tocar esto.
- `booking_time_surcharges`: franjas horarias (hora local, `[start, end)`, cruzan la medianoche
  si `start > end`) con un extra fijo por concepto. Que no se superpongan lo valida el servicio.
- `settings`: `quote_validity_days`, `setup_duration_minutes`, `teardown_duration_minutes`.
- `bookings`: `zone_id` (FK compuesta, RESTRICT: una zona usada no se borra, se desactiva) y
  `quote_expires_at`.
- `booking_lines`: dos tipos nuevos (`logistics`, `logistics_surcharge`) con `logistics_concept`,
  y `edited` (alguien con MANAGE cambió a mano una línea generada).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.migration_helpers import (
    add_updated_at_trigger,
    enable_tenant_rls,
    tenant_id_column,
)

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "bookings"

LINE_KINDS = ("item", "pack", "custom", "logistics", "logistics_surcharge")
OLD_LINE_KINDS = ("item", "pack", "custom")
LOGISTICS_CONCEPTS = ("transport_out", "transport_back", "setup", "teardown")
TABLES = ("booking_zones", "booking_time_surcharges")  # en orden de creación

_PRICES = ("transport_out_price", "transport_back_price", "setup_price", "teardown_price")
_EXTRAS = ("transport_out_extra", "transport_back_extra", "setup_extra", "teardown_extra")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def _money(name: str) -> sa.Column:
    return sa.Column(name, sa.Numeric(12, 2), nullable=False, server_default="0")


def _non_negative(table: str, cols: Sequence[str]) -> sa.CheckConstraint:
    return sa.CheckConstraint(" AND ".join(f"{c} >= 0" for c in cols), name=f"{table}_amounts_non_negative")


def _kind_ids(kinds_without_refs: Sequence[str]) -> str:
    return (
        "(kind = 'item' AND item_id IS NOT NULL AND pack_id IS NULL)"
        " OR (kind = 'pack' AND pack_id IS NOT NULL AND item_id IS NULL)"
        f" OR ({_in('kind', kinds_without_refs)} AND item_id IS NULL AND pack_id IS NULL)"
    )


def upgrade() -> None:
    # --------------------------------------------------------- booking_zones
    op.create_table(
        "booking_zones",
        sa.Column("id", sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        tenant_id_column(),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        *(_money(c) for c in _PRICES),
        _ts("created_at"),
        _ts("updated_at"),
        sa.ForeignKeyConstraint(["tenant_id"], ["platform.tenants.id"]),
        sa.UniqueConstraint("tenant_id", "id", name="booking_zones_tenant_id_id_key"),
        sa.CheckConstraint("btrim(name) <> ''", name="booking_zones_name_not_blank"),
        _non_negative("booking_zones", _PRICES),
        schema=S,
    )
    op.execute("CREATE UNIQUE INDEX booking_zones_name_key ON bookings.booking_zones (tenant_id, lower(name))")
    op.create_index("booking_zones_order_idx", "booking_zones", ["tenant_id", "sort_order"], schema=S)
    add_updated_at_trigger(S, "booking_zones")

    # ----------------------------------------------- booking_time_surcharges
    op.create_table(
        "booking_time_surcharges",
        sa.Column("id", sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        tenant_id_column(),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("start_time", sa.Time, nullable=False),  # hora local del negocio
        sa.Column("end_time", sa.Time, nullable=False),  # excluida; < start_time = cruza la medianoche
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        *(_money(c) for c in _EXTRAS),
        _ts("created_at"),
        _ts("updated_at"),
        sa.ForeignKeyConstraint(["tenant_id"], ["platform.tenants.id"]),
        sa.UniqueConstraint("tenant_id", "id", name="booking_time_surcharges_tenant_id_id_key"),
        sa.CheckConstraint("btrim(name) <> ''", name="booking_time_surcharges_name_not_blank"),
        sa.CheckConstraint("start_time <> end_time", name="booking_time_surcharges_not_empty"),
        _non_negative("booking_time_surcharges", _EXTRAS),
        schema=S,
    )
    op.create_index(
        "booking_time_surcharges_idx", "booking_time_surcharges", ["tenant_id", "start_time"], schema=S,
    )
    add_updated_at_trigger(S, "booking_time_surcharges")

    for table in TABLES:
        enable_tenant_rls(S, table)

    # -------------------------------------------------------------- settings
    op.add_column("settings", sa.Column("quote_validity_days", sa.Integer, nullable=False, server_default="3"), schema=S)
    op.add_column(
        "settings", sa.Column("setup_duration_minutes", sa.Integer, nullable=False, server_default="120"), schema=S,
    )
    op.add_column(
        "settings", sa.Column("teardown_duration_minutes", sa.Integer, nullable=False, server_default="30"), schema=S,
    )
    op.create_check_constraint(
        "settings_quote_validity_days_range", "settings", "quote_validity_days BETWEEN 1 AND 60", schema=S,
    )
    op.create_check_constraint(
        "settings_durations_range", "settings",
        "setup_duration_minutes BETWEEN 0 AND 1440 AND teardown_duration_minutes BETWEEN 0 AND 1440", schema=S,
    )

    # -------------------------------------------------------------- bookings
    op.add_column("bookings", sa.Column("zone_id", sa.Uuid, nullable=True), schema=S)
    op.add_column("bookings", sa.Column("quote_expires_at", sa.DateTime(timezone=True), nullable=True), schema=S)
    # RESTRICT: una zona usada no se borra (el servicio responde 409 antes); con zone_id NULL la
    # FK no se evalúa (MATCH SIMPLE).
    op.create_foreign_key(
        "bookings_zone_fk", "bookings", "booking_zones", ["tenant_id", "zone_id"], ["tenant_id", "id"],
        source_schema=S, referent_schema=S, ondelete="RESTRICT",
    )
    op.create_index("bookings_zone_idx", "bookings", ["tenant_id", "zone_id"], schema=S)

    # --------------------------------------------------------- booking_lines
    op.add_column("booking_lines", sa.Column("logistics_concept", sa.Text, nullable=True), schema=S)
    op.add_column(
        "booking_lines", sa.Column("edited", sa.Boolean, nullable=False, server_default=sa.false()), schema=S,
    )
    op.drop_constraint("booking_lines_kind", "booking_lines", schema=S)
    op.create_check_constraint("booking_lines_kind", "booking_lines", _in("kind", LINE_KINDS), schema=S)
    op.drop_constraint("booking_lines_kind_ids", "booking_lines", schema=S)
    op.create_check_constraint(
        "booking_lines_kind_ids", "booking_lines", _kind_ids(("custom", "logistics", "logistics_surcharge")), schema=S,
    )
    op.create_check_constraint(
        "booking_lines_logistics_concept", "booking_lines",
        f"(kind IN ('logistics', 'logistics_surcharge')) = (logistics_concept IS NOT NULL)"
        f" AND (logistics_concept IS NULL OR {_in('logistics_concept', LOGISTICS_CONCEPTS)})",
        schema=S,
    )


def downgrade() -> None:
    op.execute("DELETE FROM bookings.booking_lines WHERE kind IN ('logistics', 'logistics_surcharge')")
    op.drop_constraint("booking_lines_logistics_concept", "booking_lines", schema=S)
    op.drop_constraint("booking_lines_kind_ids", "booking_lines", schema=S)
    op.create_check_constraint("booking_lines_kind_ids", "booking_lines", _kind_ids(("custom",)), schema=S)
    op.drop_constraint("booking_lines_kind", "booking_lines", schema=S)
    op.create_check_constraint("booking_lines_kind", "booking_lines", _in("kind", OLD_LINE_KINDS), schema=S)
    op.drop_column("booking_lines", "edited", schema=S)
    op.drop_column("booking_lines", "logistics_concept", schema=S)

    op.drop_index("bookings_zone_idx", "bookings", schema=S)
    op.drop_constraint("bookings_zone_fk", "bookings", schema=S)
    op.drop_column("bookings", "quote_expires_at", schema=S)
    op.drop_column("bookings", "zone_id", schema=S)

    op.drop_constraint("settings_durations_range", "settings", schema=S)
    op.drop_constraint("settings_quote_validity_days_range", "settings", schema=S)
    for col in ("teardown_duration_minutes", "setup_duration_minutes", "quote_validity_days"):
        op.drop_column("settings", col, schema=S)

    for table in reversed(TABLES):
        op.drop_table(table, schema=S)
