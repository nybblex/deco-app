"""base: schemas por módulo, permisos y helper de tenant

Revision ID: 0001
Revises:
Create Date: 2026-12-07

Requiere que infra/db/init.sql ya haya corrido en el ambiente (roles y extensiones).
"""

from typing import Sequence, Union

from alembic import op

from app.db.migration_helpers import MODULE_SCHEMAS, grant_module_schema

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REQUIRED_EXTENSIONS = ("vector", "pgcrypto", "citext")
REQUIRED_ROLES = ("app_rw", "app_ro")


def upgrade() -> None:
    # Prerrequisitos del bootstrap (init.sql): si faltan, cortar con un mensaje claro.
    op.execute(
        f"""
        DO $$
        DECLARE missing text;
        BEGIN
          SELECT string_agg(e, ', ') INTO missing
          FROM unnest(ARRAY{list(REQUIRED_EXTENSIONS)}::text[]) AS e
          WHERE NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = e);
          IF missing IS NOT NULL THEN
            RAISE EXCEPTION 'Faltan extensiones (correr infra/db/init.sql): %', missing;
          END IF;

          SELECT string_agg(r, ', ') INTO missing
          FROM unnest(ARRAY{list(REQUIRED_ROLES)}::text[]) AS r
          WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r);
          IF missing IS NOT NULL THEN
            RAISE EXCEPTION 'Faltan roles (correr infra/db/init.sql): %', missing;
          END IF;
        END $$;
        """
    )

    for schema in MODULE_SCHEMAS:
        op.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        grant_module_schema(schema)

    # La app hace, por transacción: SELECT set_config('app.tenant_id', '<uuid>', true).
    # Sin tenant devuelve NULL y las policies no matchean ninguna fila.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION platform.current_tenant_id() RETURNS uuid
        LANGUAGE sql STABLE PARALLEL SAFE
        AS $$ SELECT nullif(current_setting('app.tenant_id', true), '')::uuid $$
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION platform.current_tenant_id() TO app_rw, app_ro")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS platform.current_tenant_id()")
    # RESTRICT: si un schema tiene objetos, falla en vez de borrar datos.
    # platform queda (tiene alembic_version).
    for schema in reversed(MODULE_SCHEMAS):
        if schema != "platform":
            op.execute(f'DROP SCHEMA IF EXISTS "{schema}" RESTRICT')
