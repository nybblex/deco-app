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
