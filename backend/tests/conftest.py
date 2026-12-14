"""Postgres real para tests de base.

Por defecto levanta pgvector/pgvector:0.8.7-pg16-bookworm con testcontainers (necesita Docker).
Alternativa sin Docker: TEST_PG_ADMIN_URL=postgresql://postgres@host:port/postgres
apuntando a un servidor DESCARTABLE (se borra y recrea la base `app`).
"""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
DB_DIR = ROOT / "infra" / "db"
BACKEND = ROOT / "backend"

PASSWORDS = {
    "APP_OWNER_PASSWORD": "owner-test",
    "APP_RW_PASSWORD": "rw-test",
    "APP_RO_PASSWORD": "ro-test",
}


@dataclass
class PG:
    host: str
    port: int
    admin_user: str
    admin_password: str
    run_sql_file: "callable"  # (relative path under infra/db) -> (returncode, output)

    def url(self, user: str, password: str, db: str = "app", driver: str = "postgresql+psycopg") -> str:
        return f"{driver}://{user}:{password}@{self.host}:{self.port}/{db}"

    def admin_conn(self, db: str = "postgres") -> psycopg.Connection:
        return psycopg.connect(
            host=self.host, port=self.port, user=self.admin_user,
            password=self.admin_password, dbname=db, autocommit=True,
        )

    def recreate_app_db(self) -> None:
        with self.admin_conn() as c:
            c.execute("DROP DATABASE IF EXISTS app WITH (FORCE)")
            c.execute("CREATE DATABASE app")


def _local(admin_url: str) -> PG:
    u = urlsplit(admin_url)

    def run(rel: str):
        env = {**os.environ, **PASSWORDS, "PGPASSWORD": u.password or ""}
        p = subprocess.run(
            ["psql", "-X", "-h", u.hostname, "-p", str(u.port or 5432), "-U", u.username,
             "-d", "app", "-f", str(DB_DIR / rel)],
            capture_output=True, text=True, env=env, check=False,
        )
        return p.returncode, p.stdout + p.stderr

    return PG(u.hostname, u.port or 5432, u.username, u.password or "", run)


@pytest.fixture(scope="session")
def pg():
    admin_url = os.environ.get("TEST_PG_ADMIN_URL")
    if admin_url:
        yield _local(admin_url)
        return

    try:
        from testcontainers.community.postgres import PostgresContainer
    except ImportError:  # versiones anteriores de testcontainers
        from testcontainers.postgres import PostgresContainer

    container = (
        PostgresContainer("pgvector/pgvector:0.8.7-pg16-bookworm", username="postgres", password="postgres", dbname="app")
        .with_volume_mapping(str(DB_DIR), "/opt/db", "ro")
    )
    with container:
        raw = container.get_wrapped_container()

        def run(rel: str):
            code, out = raw.exec_run(
                ["psql", "-X", "-U", "postgres", "-d", "app", "-f", f"/opt/db/{rel}"],
                environment=PASSWORDS,
            )
            return code, out.decode()

        yield PG(container.get_container_host_ip(), int(container.get_exposed_port(5432)),
                 "postgres", "postgres", run)


@pytest.fixture()
def fresh_db(pg: PG) -> PG:
    """Base `app` vacía con init.sql aplicado."""
    pg.recreate_app_db()
    code, out = pg.run_sql_file("init.sql")
    assert code == 0, out
    return pg


@pytest.fixture()
def alembic_cfg(fresh_db: PG, monkeypatch):
    from alembic.config import Config

    monkeypatch.setenv("ALEMBIC_DATABASE_URL", fresh_db.url("app_owner", PASSWORDS["APP_OWNER_PASSWORD"]))
    monkeypatch.chdir(BACKEND)
    return Config(str(BACKEND / "alembic.ini"))


# ------------------------------------------------------------ base migrada para tests de módulos

PLATFORM_TABLES = (
    "platform_audit_log", "user_tokens", "audit_log", "invitations", "memberships", "sessions", "users", "tenants",
)


def clear_app_caches() -> None:
    from app.core import storage
    from app.core.config import get_settings
    from app.core.db import expected_migration_head, get_engine, get_sessionmaker

    for f in (get_settings, get_engine, get_sessionmaker, expected_migration_head, storage._configured):
        f.cache_clear()
    storage.set_media_storage(None)


@pytest.fixture(scope="module")
def migrated_db(pg: PG):
    """Base `app` recreada y migrada a head UNA vez por módulo (las tablas se vacían por test)."""
    from alembic import command
    from alembic.config import Config

    pg.recreate_app_db()
    code, out = pg.run_sql_file("init.sql")
    assert code == 0, out
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ALEMBIC_DATABASE_URL", pg.url("app_owner", PASSWORDS["APP_OWNER_PASSWORD"]))
        mp.chdir(BACKEND)
        command.upgrade(Config(str(BACKEND / "alembic.ini")), "head")
    return pg


@pytest.fixture()
async def app_db(migrated_db: PG, monkeypatch):
    """App configurada contra `migrated_db` (rol app_rw), con las tablas de platform vacías."""
    with migrated_db.admin_conn("app") as c:
        c.execute("TRUNCATE " + ", ".join(f"platform.{t}" for t in PLATFORM_TABLES) + " CASCADE")
    monkeypatch.setenv("DATABASE_URL", migrated_db.url("app_rw", PASSWORDS["APP_RW_PASSWORD"]))
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://deco.example.test")
    monkeypatch.delenv("HATCHET_CLIENT_TOKEN", raising=False)
    for var in ("MEDIA_S3_ENDPOINT", "MEDIA_S3_BUCKET", "MEDIA_S3_ACCESS_KEY_ID", "MEDIA_S3_SECRET_ACCESS_KEY",
                "MEDIA_S3_PUBLIC_ENDPOINT"):
        monkeypatch.delenv(var, raising=False)
    clear_app_caches()
    yield migrated_db
    from app.core.db import get_engine

    await get_engine().dispose()
    clear_app_caches()


PUBLIC_URL = "https://deco.example.test"


@pytest.fixture()
async def make_client(app_db, monkeypatch):
    """Fábrica de clientes HTTP contra la app (create_app) y `app_db`.

    make_client(base_url=PUBLIC_URL, ip="203.0.113.7", origin=<base_url>, app=None)
    `origin=None` no manda el header Origin. Cada cliente tiene su propio cookie jar.
    """
    import httpx
    from app.modules.bookings.quote import accept_limiter
    from app.modules.platform.auth import login_limiter

    login_limiter.reset()
    accept_limiter.reset()
    clients = []

    async def make(base_url=PUBLIC_URL, ip="203.0.113.7", origin="default", app=None):
        monkeypatch.setenv("PUBLIC_BASE_URL", base_url)
        from app.core.config import get_settings

        get_settings.cache_clear()
        if app is None:
            from app.main import create_app

            app = create_app()
        headers = {} if origin is None else {"Origin": base_url if origin == "default" else origin}
        c = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=(ip, 50000)), base_url=base_url, headers=headers,
        )
        clients.append(c)
        return c

    yield make
    for c in clients:
        await c.aclose()
    login_limiter.reset()
    accept_limiter.reset()
