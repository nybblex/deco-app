"""Helpers para migraciones de Alembic.

Uso típico en una migración:

    from app.db.migration_helpers import tenant_id_column, enable_tenant_rls

    def upgrade():
        op.create_table(
            "items",
            sa.Column("id", sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
            tenant_id_column(),
            sa.Column("name", sa.Text, nullable=False),
            schema="catalog",
        )
        enable_tenant_rls("catalog", "items")

    def downgrade():
        op.drop_table("items", schema="catalog")   # la policy se va con la tabla
"""

import sqlalchemy as sa
from alembic import op

MODULE_SCHEMAS = (
    "platform",
    "catalog",
    "availability",
    "quoting",
    "messaging",
    "agent",
    "decisions",
    "ai",
    "ops",
)

APP_RW = "app_rw"
APP_RO = "app_ro"


def tenant_id_column() -> sa.Column:
    """tenant_id con default al tenant de la sesión (app.tenant_id)."""
    return sa.Column(
        "tenant_id",
        sa.Uuid,
        nullable=False,
        server_default=sa.text("platform.current_tenant_id()"),
    )


def enable_tenant_rls(schema: str, table: str) -> None:
    """ENABLE + FORCE RLS y policy de aislamiento por tenant."""
    fq = f'"{schema}"."{table}"'
    op.execute(f"ALTER TABLE {fq} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {fq} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON {fq}
          USING (tenant_id = platform.current_tenant_id())
          WITH CHECK (tenant_id = platform.current_tenant_id())
        """
    )


def enable_rls_with_policies(schema: str, table: str, policies: dict[str, str]) -> None:
    """ENABLE + FORCE RLS con policies propias (para tablas que no son solo "por tenant").

    `policies`: nombre -> cuerpo de CREATE POLICY después de `ON <tabla>`, por ejemplo
    `"FOR SELECT USING (user_id = platform.current_app_user_id())"`. Las policies
    permisivas se combinan con OR. Se borran con la tabla.
    """
    fq = f'"{schema}"."{table}"'
    op.execute(f"ALTER TABLE {fq} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {fq} FORCE ROW LEVEL SECURITY")
    for name, body in policies.items():
        op.execute(f'CREATE POLICY "{name}" ON {fq} {body}')


def add_updated_at_trigger(schema: str, table: str) -> None:
    """Trigger BEFORE UPDATE que pone updated_at = now() (platform.set_updated_at, de 0002)."""
    op.execute(
        f'CREATE TRIGGER set_updated_at BEFORE UPDATE ON "{schema}"."{table}" '
        "FOR EACH ROW EXECUTE FUNCTION platform.set_updated_at()"
    )


def grant_module_schema(schema: str) -> None:
    """Permisos de un schema de módulo para app_rw / app_ro, actuales y futuros."""
    s = f'"{schema}"'
    for stmt in (
        f"GRANT USAGE ON SCHEMA {s} TO {APP_RW}, {APP_RO}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {s} TO {APP_RW}",
        f"GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA {s} TO {APP_RW}",
        f"GRANT SELECT ON ALL TABLES IN SCHEMA {s} TO {APP_RO}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_RW}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO {APP_RW}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT EXECUTE ON FUNCTIONS TO {APP_RW}, {APP_RO}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {s} GRANT SELECT ON TABLES TO {APP_RO}",
    ):
        op.execute(stmt)
