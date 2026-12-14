"""Helpers de los tests de platform: datos sembrados como superusuario (sin RLS)."""

import uuid

import psycopg
from conftest import PASSWORDS, PG


def admin(pg: PG) -> psycopg.Connection:
    return pg.admin_conn("app")


def app_rw(pg: PG) -> psycopg.Connection:
    """Conexión como la app (RLS aplica). Sin autocommit: set_config(..., true) vale por transacción."""
    return psycopg.connect(
        host=pg.host, port=pg.port, dbname="app", user="app_rw", password=PASSWORDS["APP_RW_PASSWORD"],
    )


def tenant(c: psycopg.Connection, slug: str, name: str | None = None, status: str = "active") -> uuid.UUID:
    return c.execute(
        "INSERT INTO platform.tenants (slug, name, status) VALUES (%s, %s, %s) RETURNING id",
        (slug, name or slug.title(), status),
    ).fetchone()[0]


PASSWORD = "una-clave-de-prueba"  # >= 12


def user(
    c: psycopg.Connection,
    email: str,
    platform_role: str | None = None,
    status: str = "active",
    password: str | None = None,
    locale: str = "es",
) -> uuid.UUID:
    from app.core.security import hash_password

    return c.execute(
        "INSERT INTO platform.users (email, name, platform_role, status, password_hash, locale)"
        " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (email, email.split("@")[0], platform_role, status, hash_password(password) if password else None, locale),
    ).fetchone()[0]


def membership(c: psycopg.Connection, tenant_id, user_id, role: str, status: str = "active") -> uuid.UUID:
    return c.execute(
        "INSERT INTO platform.memberships (tenant_id, user_id, role, status) VALUES (%s, %s, %s, %s) RETURNING id",
        (tenant_id, user_id, role, status),
    ).fetchone()[0]


def set_ctx(
    c: psycopg.Connection, tenant_id=None, user_id=None, invite_token_hash: bytes | None = None,
    quote_token_hash: bytes | None = None,
) -> None:
    """Mismo contexto que app.core.db.set_context (local a la transacción)."""
    c.execute(
        "SELECT set_config('app.tenant_id', %s, true), set_config('app.user_id', %s, true),"
        " set_config('app.invite_token_hash', %s, true), set_config('app.quote_token_hash', %s, true)",
        (
            str(tenant_id) if tenant_id else "",
            str(user_id) if user_id else "",
            invite_token_hash.hex() if invite_token_hash else "",
            quote_token_hash.hex() if quote_token_hash else "",
        ),
    )


async def login(client, email: str, password: str = PASSWORD):
    r = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r


def token_of(link: str) -> str:
    return link.rsplit("/", 1)[1]


def slow_after_lock(monkeypatch, seconds: float = 0.3) -> None:
    """Hace que, con el bloqueo de una regla tomado, el request espere: así dos requests
    simultáneos se pisan si el bloqueo no existiera."""
    import asyncio

    from app.modules.platform import service

    async def slow(rule):
        await asyncio.sleep(seconds)

    monkeypatch.setattr(service, "after_lock", slow)


def actions(pg, table: str = "audit_log") -> list[str]:
    with admin(pg) as c:
        return [r[0] for r in c.execute(f"SELECT action FROM platform.{table} ORDER BY id").fetchall()]
