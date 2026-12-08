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
            capture_output=True, text=True, env=env,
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
