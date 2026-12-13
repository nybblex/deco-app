"""bookings: clientes, reservas, líneas, componentes de packs, pagos y configuración

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-12

Diseño en docs/modules/bookings.md.

- Schema nuevo `bookings` (no estaba en la lista de 0001), con los mismos permisos que los demás.
- Todas las tablas son por tenant, con RLS forzado, y las FKs entre tablas (también hacia el
  catálogo) son compuestas `(tenant_id, x_id)`: una reserva nunca apunta a un cliente, elemento
  o pack de otro negocio.
- Instantes en `timestamptz` (UTC). Montos en numeric(12,2).
- Los totales de la reserva los mantiene el servicio; la base exige que sean coherentes entre sí.
- Una línea `item`/`pack` apunta al catálogo con RESTRICT: un elemento usado en una reserva no
  se borra (se archiva).
- Solapamientos: índice btree `(tenant_id, setup_start, pickup_end)`. Un GiST sobre `tstzrange`
  con `tenant_id` necesitaría `btree_gist` (una extensión más); a esta escala no hace falta.

Las listas (estados, tipos de línea, de pago y medios) quedan congeladas acá: si cambian, va una
migración nueva. El servicio tiene las mismas y un test verifica que coincidan.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.migration_helpers import (
    add_updated_at_trigger,
    enable_tenant_rls,
    grant_module_schema,
    tenant_id_column,
)
from sqlalchemy.dialects.postgresql import CITEXT

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "bookings"

BOOKING_STATUSES = ("draft", "quoted", "confirmed", "completed", "cancelled")
LINE_KINDS = ("item", "pack", "custom")
PAYMENT_KINDS = ("deposit", "balance", "other", "refund")
PAYMENT_METHODS = ("transfer", "cash", "card", "other")

TABLES = (  # en orden de creación
    "settings", "customers", "bookings", "booking_lines", "booking_line_components", "payments",
)


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _uuid_pk() -> sa.Column:
    return sa.Column("id", sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _ts(name: str, nullable: bool = False) -> sa.Column:
    default = None if nullable else sa.text("now()")
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, server_default=default)


def _money(name: str, nullable: bool = False, default: str | None = "0") -> sa.Column:
    return sa.Column(name, sa.Numeric(12, 2), nullable=nullable, server_default=default)


def _fk_tenant() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["tenant_id"], ["platform.tenants.id"])


def _fk(column: str, target: str, name: str, ondelete: str | None = None) -> sa.ForeignKeyConstraint:
    """FK compuesta (tenant_id, column) → target (tenant_id, id). `target`: "schema.tabla"."""
    return sa.ForeignKeyConstraint(
        ["tenant_id", column], [f"{target}.tenant_id", f"{target}.id"], ondelete=ondelete, name=name,
    )


def _tenant_id_key(table: str) -> sa.UniqueConstraint:
    return sa.UniqueConstraint("tenant_id", "id", name=f"{table}_tenant_id_id_key")


def _created_by() -> sa.Column:
    return sa.Column("created_by", sa.Uuid, sa.ForeignKey("platform.users.id"), nullable=True)


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{S}"')
    grant_module_schema(S)

    # ------------------------------------------------------------ settings
    op.create_table(
        "settings",
        sa.Column("tenant_id", sa.Uuid, primary_key=True, server_default=sa.text("platform.current_tenant_id()")),
        sa.Column("deposit_percent", sa.Numeric(5, 2), nullable=False, server_default="50"),
        sa.Column("retain_deposit_on_cancel", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("next_number", sa.Integer, nullable=False, server_default="1"),
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        sa.CheckConstraint("deposit_percent BETWEEN 0 AND 100", name="settings_deposit_percent_range"),
        sa.CheckConstraint("next_number >= 1", name="settings_next_number_positive"),
        schema=S,
    )
    add_updated_at_trigger(S, "settings")

    # ----------------------------------------------------------- customers
    op.create_table(
        "customers",
        _uuid_pk(),
        tenant_id_column(),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("phone", sa.Text, nullable=True),  # normalizado por el servicio (E.164 si se puede)
        sa.Column("email", CITEXT, nullable=True),
        sa.Column("notes", sa.Text, nullable=True),
        _created_by(),
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        _tenant_id_key("customers"),
        sa.CheckConstraint("btrim(name) <> ''", name="customers_name_not_blank"),
        sa.CheckConstraint("phone IS NULL OR btrim(phone) <> ''", name="customers_phone_not_blank"),
        schema=S,
    )
    op.execute(
        "CREATE UNIQUE INDEX customers_phone_key ON bookings.customers (tenant_id, phone) WHERE phone IS NOT NULL"
    )
    op.create_index("customers_tenant_name_idx", "customers", ["tenant_id", sa.text("lower(name)")], schema=S)
    op.create_index("customers_tenant_email_idx", "customers", ["tenant_id", "email"], schema=S)
    add_updated_at_trigger(S, "customers")

    # ------------------------------------------------------------ bookings
    op.create_table(
        "bookings",
        _uuid_pk(),
        tenant_id_column(),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("customer_id", sa.Uuid, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="draft"),
        sa.Column("setup_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("pickup_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("venue_address", sa.Text, nullable=True),
        sa.Column("venue_notes", sa.Text, nullable=True),
        _money("subtotal"),
        _money("discount_total"),  # positivo: Σ |líneas custom negativas|
        _money("total"),
        sa.Column("deposit_percent", sa.Numeric(5, 2), nullable=False),
        _money("deposit_amount"),
        sa.Column("deposit_manual", sa.Boolean, nullable=False, server_default=sa.false()),
        _ts("confirmed_at", nullable=True),
        _ts("completed_at", nullable=True),
        _ts("cancelled_at", nullable=True),
        sa.Column("cancel_reason", sa.Text, nullable=True),
        sa.Column("deposit_retained", sa.Boolean, nullable=True),
        sa.Column("overbooking_forced", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("notes", sa.Text, nullable=True),
        _created_by(),
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        _tenant_id_key("bookings"),
        sa.UniqueConstraint("tenant_id", "number", name="bookings_number_key"),
        # RESTRICT: no se borra un cliente con reservas (el servicio responde 409 antes).
        _fk("customer_id", f"{S}.customers", "bookings_customer_fk"),
        sa.CheckConstraint(_in("status", BOOKING_STATUSES), name="bookings_status"),
        sa.CheckConstraint("btrim(title) <> ''", name="bookings_title_not_blank"),
        sa.CheckConstraint("number >= 1", name="bookings_number_positive"),
        sa.CheckConstraint(
            "setup_start <= event_start AND event_start < event_end AND event_end <= pickup_end",
            name="bookings_dates_order",
        ),
        sa.CheckConstraint(
            "subtotal >= 0 AND discount_total >= 0 AND total >= 0 AND total = subtotal - discount_total",
            name="bookings_totals",
        ),
        sa.CheckConstraint("deposit_percent BETWEEN 0 AND 100", name="bookings_deposit_percent_range"),
        sa.CheckConstraint("deposit_amount >= 0", name="bookings_deposit_amount_non_negative"),
        sa.CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="bookings_cancelled_at",
        ),
        sa.CheckConstraint(
            "status NOT IN ('confirmed', 'completed') OR confirmed_at IS NOT NULL", name="bookings_confirmed_at",
        ),
        schema=S,
    )
    op.create_index("bookings_window_idx", "bookings", ["tenant_id", "setup_start", "pickup_end"], schema=S)
    op.create_index("bookings_status_idx", "bookings", ["tenant_id", "status", "setup_start"], schema=S)
    op.create_index("bookings_customer_idx", "bookings", ["tenant_id", "customer_id"], schema=S)
    add_updated_at_trigger(S, "bookings")

    # ------------------------------------------------------- booking_lines
    op.create_table(
        "booking_lines",
        _uuid_pk(),
        tenant_id_column(),
        sa.Column("booking_id", sa.Uuid, nullable=False),
        sa.Column("position", sa.Integer, nullable=False, server_default="0"),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("item_id", sa.Uuid, nullable=True),
        sa.Column("pack_id", sa.Uuid, nullable=True),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False),
        _money("unit_price", default=None),
        _money("line_total", default=None),
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        _tenant_id_key("booking_lines"),
        _fk("booking_id", f"{S}.bookings", "booking_lines_booking_fk", ondelete="CASCADE"),
        _fk("item_id", "catalog.items", "booking_lines_item_fk", ondelete="RESTRICT"),
        _fk("pack_id", "catalog.packs", "booking_lines_pack_fk", ondelete="RESTRICT"),
        sa.CheckConstraint(_in("kind", LINE_KINDS), name="booking_lines_kind"),
        sa.CheckConstraint(
            "(kind = 'item' AND item_id IS NOT NULL AND pack_id IS NULL)"
            " OR (kind = 'pack' AND pack_id IS NOT NULL AND item_id IS NULL)"
            " OR (kind = 'custom' AND item_id IS NULL AND pack_id IS NULL)",
            name="booking_lines_kind_ids",
        ),
        sa.CheckConstraint("quantity > 0", name="booking_lines_quantity_positive"),
        # Precio negativo (descuento) solo en líneas libres.
        sa.CheckConstraint("unit_price >= 0 OR kind = 'custom'", name="booking_lines_negative_only_custom"),
        sa.CheckConstraint("line_total = unit_price * quantity", name="booking_lines_total"),
        sa.CheckConstraint("btrim(description) <> ''", name="booking_lines_description_not_blank"),
        schema=S,
    )
    op.create_index("booking_lines_booking_idx", "booking_lines", ["tenant_id", "booking_id", "position"], schema=S)
    op.create_index("booking_lines_item_idx", "booking_lines", ["tenant_id", "item_id"], schema=S)
    op.create_index("booking_lines_pack_idx", "booking_lines", ["tenant_id", "pack_id"], schema=S)
    add_updated_at_trigger(S, "booking_lines")

    # --------------------------------------------- booking_line_components
    op.create_table(
        "booking_line_components",
        tenant_id_column(),
        sa.Column("line_id", sa.Uuid, nullable=False),
        sa.Column("item_id", sa.Uuid, nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False),  # por cada pack de la línea
        sa.PrimaryKeyConstraint("tenant_id", "line_id", "item_id"),
        _fk_tenant(),
        _fk("line_id", f"{S}.booking_lines", "booking_line_components_line_fk", ondelete="CASCADE"),
        _fk("item_id", "catalog.items", "booking_line_components_item_fk", ondelete="RESTRICT"),
        sa.CheckConstraint("quantity > 0", name="booking_line_components_quantity_positive"),
        schema=S,
    )
    op.create_index(
        "booking_line_components_item_idx", "booking_line_components", ["tenant_id", "item_id"], schema=S,
    )

    # ------------------------------------------------------------ payments
    op.create_table(
        "payments",
        _uuid_pk(),
        tenant_id_column(),
        sa.Column("booking_id", sa.Uuid, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        _money("amount", default=None),
        sa.Column("paid_on", sa.Date, nullable=False),
        sa.Column("method", sa.Text, nullable=False),
        sa.Column("note", sa.Text, nullable=True),
        _created_by(),
        _ts("created_at"),
        _ts("updated_at"),
        _fk_tenant(),
        _tenant_id_key("payments"),
        # RESTRICT: las reservas no se borran (se cancelan); un pago nunca queda huérfano.
        _fk("booking_id", f"{S}.bookings", "payments_booking_fk"),
        sa.CheckConstraint(_in("kind", PAYMENT_KINDS), name="payments_kind"),
        sa.CheckConstraint(_in("method", PAYMENT_METHODS), name="payments_method"),
        sa.CheckConstraint("amount > 0", name="payments_amount_positive"),
        schema=S,
    )
    op.create_index("payments_booking_idx", "payments", ["tenant_id", "booking_id", "paid_on"], schema=S)
    add_updated_at_trigger(S, "payments")

    for table in TABLES:
        enable_tenant_rls(S, table)


def downgrade() -> None:
    # Las policies, índices y triggers se van con las tablas.
    for table in reversed(TABLES):
        op.drop_table(table, schema=S)
    op.execute(f'DROP SCHEMA IF EXISTS "{S}" RESTRICT')
