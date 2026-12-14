"""bookings: link público de la cotización, versión, aceptación del cliente y condiciones por negocio

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-14

Diseño en docs/modules/bookings.md ("Cotización enviable (R3b)"). Compatible hacia atrás
(expand): tablas nuevas y columnas nullable o con default. Las reservas existentes quedan con
`quote_version = 0`, sin link y sin aceptación (una cotizada de antes se puede aceptar en su
versión 0; el próximo cambio la pasa a 1).

- `booking_quote_links`: el link público (`/q/{token}`) de una reserva. Uno activo por reserva
  (único parcial); revocar o regenerar le pone `revoked_at`. Se guarda el token (para volver a
  mostrar el link en la console) y su sha256, que es por donde se busca.
- Resolver token → negocio sin saltear RLS: la ruta pública no sabe el negocio, así que fija
  `app.quote_token_hash` y la policy `link_by_token` deja LEER (solo leer) el link activo con ese
  hash, como `invite_by_token` en las invitaciones. Con el `tenant_id` del link, el resto del
  request va con `app.tenant_id` como cualquier otro. No hay SECURITY DEFINER ni tabla global.
- `booking_acceptances`: cada aceptación (histórica; una por versión), con el texto de las
  condiciones ya reemplazado, el total y la seña de ese momento, el nombre que escribió el
  cliente, IP y user agent.
- `bookings`: `quote_version` (sube cada vez que cambia algo que ve el cliente mientras está
  cotizada), `quote_issued_at` (cuándo salió esa versión) y `accepted_at` (la aceptación vigente).
- `settings`: `quote_terms` (vacío = el texto por defecto en el idioma del negocio) y
  `contact_phone` (el WhatsApp del negocio en la página pública).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.db.migration_helpers import (
    enable_rls_with_policies,
    enable_tenant_rls,
    tenant_id_column,
)
from sqlalchemy.dialects.postgresql import BYTEA, INET

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "bookings"
TABLES = ("booking_quote_links", "booking_acceptances")  # en orden de creación
TERMS_MAX = 10_000

_TENANT = "tenant_id = platform.current_tenant_id()"


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def _booking_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", "booking_id"], ["bookings.bookings.tenant_id", "bookings.bookings.id"],
        name=f"{table}_booking_fk", ondelete="CASCADE",
    )


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION bookings.current_quote_token_hash() RETURNS bytea
        LANGUAGE sql STABLE PARALLEL SAFE
        AS $$ SELECT decode(nullif(current_setting('app.quote_token_hash', true), ''), 'hex') $$
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION bookings.current_quote_token_hash() TO app_rw, app_ro")

    # ----------------------------------------------------- booking_quote_links
    op.create_table(
        "booking_quote_links",
        sa.Column("id", sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        tenant_id_column(),
        sa.Column("booking_id", sa.Uuid, nullable=False),
        sa.Column("token", sa.Text, nullable=False),
        sa.Column("token_hash", BYTEA, nullable=False, unique=True),
        sa.Column("created_by", sa.Uuid, nullable=True),
        _ts("created_at"),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["platform.tenants.id"]),
        _booking_fk("booking_quote_links"),
        sa.CheckConstraint("length(token) >= 43", name="booking_quote_links_token_length"),  # 32 bytes en base64url
        schema=S,
    )
    op.execute(
        "CREATE UNIQUE INDEX booking_quote_links_active_key ON bookings.booking_quote_links (tenant_id, booking_id)"
        " WHERE revoked_at IS NULL"
    )
    enable_rls_with_policies(S, "booking_quote_links", {
        "tenant_isolation": f"USING ({_TENANT}) WITH CHECK ({_TENANT})",
        # La página pública: solo leer el link activo cuyo hash fijó el request.
        "link_by_token": (
            "FOR SELECT USING (token_hash = bookings.current_quote_token_hash() AND revoked_at IS NULL)"
        ),
    })

    # ----------------------------------------------------- booking_acceptances
    op.create_table(
        "booking_acceptances",
        sa.Column("id", sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        tenant_id_column(),
        sa.Column("booking_id", sa.Uuid, nullable=False),
        sa.Column("quote_version", sa.Integer, nullable=False),
        _ts("accepted_at"),
        sa.Column("total", sa.Numeric(12, 2), nullable=False),
        sa.Column("deposit_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("terms_text", sa.Text, nullable=False),
        sa.Column("customer_name", sa.Text, nullable=False),
        sa.Column("ip", INET, nullable=True),
        sa.Column("user_agent", sa.Text, nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["platform.tenants.id"]),
        _booking_fk("booking_acceptances"),
        sa.UniqueConstraint("tenant_id", "booking_id", "quote_version", name="booking_acceptances_version_key"),
        sa.CheckConstraint("btrim(customer_name) <> ''", name="booking_acceptances_name_not_blank"),
        sa.CheckConstraint("quote_version >= 0", name="booking_acceptances_version_non_negative"),
        schema=S,
    )
    enable_tenant_rls(S, "booking_acceptances")

    # -------------------------------------------------------------- bookings
    op.add_column("bookings", sa.Column("quote_version", sa.Integer, nullable=False, server_default="0"), schema=S)
    op.add_column("bookings", sa.Column("quote_issued_at", sa.DateTime(timezone=True), nullable=True), schema=S)
    op.add_column("bookings", sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True), schema=S)
    op.create_check_constraint("bookings_quote_version_non_negative", "bookings", "quote_version >= 0", schema=S)

    # -------------------------------------------------------------- settings
    op.add_column("settings", sa.Column("quote_terms", sa.Text, nullable=True), schema=S)
    op.add_column("settings", sa.Column("contact_phone", sa.Text, nullable=True), schema=S)
    op.create_check_constraint(
        "settings_quote_terms_length", "settings", f"length(quote_terms) <= {TERMS_MAX}", schema=S,
    )


def downgrade() -> None:
    op.drop_constraint("settings_quote_terms_length", "settings", schema=S)
    op.drop_column("settings", "contact_phone", schema=S)
    op.drop_column("settings", "quote_terms", schema=S)

    op.drop_constraint("bookings_quote_version_non_negative", "bookings", schema=S)
    for col in ("accepted_at", "quote_issued_at", "quote_version"):
        op.drop_column("bookings", col, schema=S)

    for table in reversed(TABLES):
        op.drop_table(table, schema=S)
    op.execute("DROP FUNCTION bookings.current_quote_token_hash()")
