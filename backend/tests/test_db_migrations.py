"""Bootstrap + migraciones + RLS contra un Postgres real.

Corren en CI en cada push: si una migración rompe RLS, permisos o no es reversible,
el deploy no llega a producción.
"""

import psycopg
from alembic import command
from alembic.script import ScriptDirectory
from conftest import PASSWORDS


def test_init_sql_es_idempotente(fresh_db):
    code, out = fresh_db.run_sql_file("init.sql")
    assert code == 0, out


def test_upgrade_head_y_rls(fresh_db, alembic_cfg):
    command.upgrade(alembic_cfg, "head")
    # Se puede repetir sin cambios
    command.upgrade(alembic_cfg, "head")

    code, out = fresh_db.run_sql_file("tests/rls_smoke.sql")
    assert code == 0, out
    assert "Todo OK" in out


def test_version_en_platform(fresh_db, alembic_cfg):
    command.upgrade(alembic_cfg, "head")
    head = ScriptDirectory.from_config(alembic_cfg).get_current_head()
    with fresh_db.admin_conn("app") as c:
        (v,) = c.execute("SELECT version_num FROM platform.alembic_version").fetchone()
    assert v == head


def test_ultima_migracion_es_reversible(fresh_db, alembic_cfg):
    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "-1")
    command.upgrade(alembic_cfg, "head")
    code, out = fresh_db.run_sql_file("tests/rls_smoke.sql")
    assert code == 0, out


def test_app_rw_entra_y_no_es_duenio(fresh_db, alembic_cfg):
    command.upgrade(alembic_cfg, "head")
    with psycopg.connect(
        host=fresh_db.host, port=fresh_db.port, dbname="app",
        user="app_rw", password=PASSWORDS["APP_RW_PASSWORD"],
    ) as c:
        owned = c.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner "
            "WHERE r.rolname = current_user"
        ).fetchone()[0]
    assert owned == 0


# Misma consulta que infra/backup/pg-restore-test.sh y que infra/db/tests/rls_smoke.sql.
TABLES_WITH_TENANT_ID_WITHOUT_FORCED_RLS = """
    SELECT n.nspname || '.' || c.relname
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relkind = 'r'
      AND EXISTS (SELECT 1 FROM pg_attribute a
                  WHERE a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped)
      AND NOT (c.relrowsecurity AND c.relforcerowsecurity)
"""


def test_toda_tabla_con_tenant_id_tiene_rls_forzado(fresh_db, alembic_cfg):
    command.upgrade(alembic_cfg, "head")
    with fresh_db.admin_conn("app") as c:
        assert c.execute(TABLES_WITH_TENANT_ID_WITHOUT_FORCED_RLS).fetchall() == []
        n = c.execute(
            "SELECT count(*) FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid"
            " WHERE a.attname = 'tenant_id' AND c.relkind = 'r'"
        ).fetchone()[0]
    assert n >= 3  # memberships, invitations, audit_log


def test_downgrade_a_base_y_upgrade_de_nuevo(fresh_db, alembic_cfg):
    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "base")
    with fresh_db.admin_conn("app") as c:
        left = c.execute(
            "SELECT string_agg(c.relname, ', ') FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'platform' AND c.relkind IN ('r', 'S') AND c.relname <> 'alembic_version'"
        ).fetchone()[0]
        funcs = c.execute(
            "SELECT string_agg(p.proname, ', ') FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
            " WHERE n.nspname = 'platform'"
        ).fetchone()[0]
    assert left is None
    assert funcs is None
    command.upgrade(alembic_cfg, "head")
