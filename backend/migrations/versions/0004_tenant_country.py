"""platform: país del negocio (tenants.country)

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-11

ISO 3166-1 alpha-2 (default SV). La console arma el locale de formato con
`{idioma del usuario}-{país del negocio}` (es-SV, en-SV): moneda, números y fechas como en la
región del negocio. La base solo exige 2 letras mayúsculas; que el código exista lo valida el
servicio (`platform.country_invalid`).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column("country", sa.CHAR(2), nullable=False, server_default="SV"),
        schema="platform",
    )
    op.create_check_constraint("tenants_country", "tenants", "country ~ '^[A-Z]{2}$'", schema="platform")


def downgrade() -> None:
    op.drop_constraint("tenants_country", "tenants", schema="platform", type_="check")
    op.drop_column("tenants", "country", schema="platform")
