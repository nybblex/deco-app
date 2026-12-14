"""Acceso a la base desde la app (rol app_rw).

Las consultas de negocio van SIEMPRE dentro de `tenant_session(tenant_id)`:
sin `app.tenant_id` las policies de RLS no matchean ninguna fila.
Lo que no es de un tenant (tenants, users, sessions, selector de negocios, aceptar una
invitación) va en `platform_session(...)`.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


@lru_cache
def get_engine() -> AsyncEngine:
    s = get_settings()
    return create_async_engine(
        s.database_url,
        pool_pre_ping=True,
        pool_size=s.db_pool_size,
        max_overflow=s.db_max_overflow,
    )


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


_SET_CONTEXT = text(
    "SELECT set_config('app.tenant_id', :tenant_id, true),"
    " set_config('app.user_id', :user_id, true),"
    " set_config('app.invite_token_hash', :invite_token_hash, true),"
    " set_config('app.quote_token_hash', :quote_token_hash, true)"
)


async def set_context(
    session: AsyncSession,
    *,
    tenant_id: UUID | None = None,
    user_id: UUID | None = None,
    invite_token_hash: bytes | None = None,
    quote_token_hash: bytes | None = None,
) -> None:
    """Fija el contexto de RLS de la transacción en curso. None = sin setear (la función da NULL).

    Reemplaza todos los valores: lo que no se pasa queda vacío. Antes hace flush: lo pendiente
    del ORM se escribe con el contexto anterior (con el nuevo, RLS lo rechazaría).
    """
    await session.flush()
    await session.execute(
        _SET_CONTEXT,
        {
            "tenant_id": str(UUID(str(tenant_id))) if tenant_id is not None else "",
            "user_id": str(UUID(str(user_id))) if user_id is not None else "",
            "invite_token_hash": invite_token_hash.hex() if invite_token_hash is not None else "",
            "quote_token_hash": quote_token_hash.hex() if quote_token_hash is not None else "",
        },
    )


@asynccontextmanager
async def tenant_session(tenant_id: UUID, user_id: UUID | None = None) -> AsyncIterator[AsyncSession]:
    """Sesión + transacción con `app.tenant_id` (y opcionalmente `app.user_id`) fijados,
    locales a la transacción.

    Commit al salir sin error; rollback si hay excepción.
    """
    async with get_sessionmaker()() as session, session.begin():
        await set_context(session, tenant_id=tenant_id, user_id=user_id)
        yield session


@asynccontextmanager
async def platform_session(
    user_id: UUID | None = None, invite_token_hash: bytes | None = None, quote_token_hash: bytes | None = None,
) -> AsyncIterator[AsyncSession]:
    """Sesión + transacción SIN tenant: tablas globales (tenants, users, sessions) y, por RLS,
    las membresías de `user_id` en todos sus tenants, la invitación de `invite_token_hash` o el
    link público de cotización de `quote_token_hash` (solo lectura).

    Commit al salir sin error; rollback si hay excepción.
    """
    async with get_sessionmaker()() as session, session.begin():
        await set_context(
            session, user_id=user_id, invite_token_hash=invite_token_hash, quote_token_hash=quote_token_hash,
        )
        yield session


@lru_cache
def expected_migration_head() -> str | None:
    """Head de Alembic según el código (la migración que la base debería tener)."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
