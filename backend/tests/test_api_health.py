"""API: /health, /health/deep y tenant_session contra un Postgres real."""

import uuid

import httpx
import psycopg
import pytest
from alembic import command
from sqlalchemy import text

from conftest import PASSWORDS

APP_VERSION = "test-1.2.3"


def _clear_caches() -> None:
    from app.core.config import get_settings
    from app.core.db import expected_migration_head, get_engine, get_sessionmaker
    from app.workers.hatchet import get_hatchet, get_ping_task

    for f in (get_settings, get_engine, get_sessionmaker, expected_migration_head, get_hatchet, get_ping_task):
        f.cache_clear()


@pytest.fixture()
async def api(fresh_db, alembic_cfg, monkeypatch):
    command.upgrade(alembic_cfg, "head")
    monkeypatch.setenv("DATABASE_URL", fresh_db.url("app_rw", PASSWORDS["APP_RW_PASSWORD"]))
    monkeypatch.setenv("APP_VERSION", APP_VERSION)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("HATCHET_CLIENT_TOKEN", raising=False)
    _clear_caches()

    from app.core.db import get_engine
    from app.main import create_app

    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await get_engine().dispose()
    _clear_caches()


async def test_health_ok(api, alembic_cfg):
    from alembic.script import ScriptDirectory

    head = ScriptDirectory.from_config(alembic_cfg).get_current_head()
    r = await api.get("/health")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["version"] == APP_VERSION
    assert body["db"]["ok"] is True
    assert body["db"]["user"] == "app_rw"
    assert body["db"]["migration"] == head
    assert body["db"]["expected_migration"] == head


async def test_health_503_si_la_base_no_esta_migrada(api, alembic_cfg):
    command.downgrade(alembic_cfg, "base")
    r = await api.get("/health")
    assert r.status_code == 503, r.text
    body = r.json()
    assert body["status"] == "error"
    assert body["db"]["ok"] is False
    assert body["db"]["migration"] is None


async def test_health_503_si_no_hay_base(api, monkeypatch):
    from app.core.db import get_engine

    await get_engine().dispose()
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://app_rw:x@127.0.0.1:1/app")
    _clear_caches()

    r = await api.get("/health", timeout=20)
    assert r.status_code == 503, r.text
    db = r.json()["db"]
    assert db["ok"] is False
    assert db["error"] == "OperationalError"  # solo el tipo, nunca el mensaje
    assert "127.0.0.1" not in r.text


async def test_deep_sin_hatchet_es_503(api):
    r = await api.get("/health/deep")
    assert r.status_code == 503, r.text
    body = r.json()
    assert body["db"]["ok"] is True
    assert body["hatchet"] == {"ok": False, "error": "no configurado"}


async def test_deep_ok_con_hatchet_fake(api, monkeypatch):
    import app.api.health as health
    from app.workers.hatchet import PingOutput

    class FakePing:
        async def aio_run(self, input):  # noqa: A002, ARG002
            return PingOutput()

    monkeypatch.setenv("HATCHET_CLIENT_TOKEN", "token-falso")
    from app.core.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(health, "get_ping_task", lambda: FakePing())

    r = await api.get("/health/deep")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["hatchet"]["ok"] is True


async def test_tenant_session_aisla_por_tenant(api, fresh_db):
    from app.core.db import get_engine, tenant_session

    with psycopg.connect(
        host=fresh_db.host, port=fresh_db.port, dbname="app",
        user="app_owner", password=PASSWORDS["APP_OWNER_PASSWORD"], autocommit=True,
    ) as c:
        c.execute(
            """
            CREATE TABLE catalog._t (
              id bigserial PRIMARY KEY,
              tenant_id uuid NOT NULL DEFAULT platform.current_tenant_id(),
              name text NOT NULL
            )
            """
        )
        # Igual que enable_tenant_rls()
        c.execute("ALTER TABLE catalog._t ENABLE ROW LEVEL SECURITY")
        c.execute("ALTER TABLE catalog._t FORCE ROW LEVEL SECURITY")
        c.execute(
            """
            CREATE POLICY tenant_isolation ON catalog._t
              USING (tenant_id = platform.current_tenant_id())
              WITH CHECK (tenant_id = platform.current_tenant_id())
            """
        )

    a, b = uuid.uuid4(), uuid.uuid4()
    async with tenant_session(a) as s:
        await s.execute(text("INSERT INTO catalog._t (name) VALUES ('a1'), ('a2')"))
    async with tenant_session(b) as s:
        await s.execute(text("INSERT INTO catalog._t (name) VALUES ('b1')"))

    async with tenant_session(a) as s:
        rows = (await s.execute(text("SELECT tenant_id, name FROM catalog._t ORDER BY name"))).all()
    assert rows == [(a, "a1"), (a, "a2")]

    async with tenant_session(b) as s:
        rows = (await s.execute(text("SELECT tenant_id, name FROM catalog._t"))).all()
    assert rows == [(b, "b1")]

    # Fuera de tenant_session (y en la misma conexión del pool): nada.
    async with get_engine().connect() as conn:
        n = (await conn.execute(text("SELECT count(*) FROM catalog._t"))).scalar_one()
    assert n == 0
