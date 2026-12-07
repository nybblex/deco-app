"""Entorno de Alembic.

- Corre siempre como `app_owner` (dueño de schemas y tablas). La URL sale de
  ALEMBIC_DATABASE_URL, nunca del repo.
- La tabla de versiones vive en `platform.alembic_version`.
- Lo que necesita superusuario (roles, contraseñas, extensiones) NO va acá:
  está en infra/db/init.sql, que se corre una vez por ambiente.
"""

import os

from alembic import context
from sqlalchemy import create_engine, pool, text

VERSION_SCHEMA = "platform"

config = context.config


def database_url() -> str:
    url = os.environ.get("ALEMBIC_DATABASE_URL")
    if not url:
        raise RuntimeError(
            "Falta ALEMBIC_DATABASE_URL (ej. postgresql+psycopg://app_owner:...@host:5432/app)"
        )
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        literal_binds=True,
        version_table_schema=VERSION_SCHEMA,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as conn:
        # La tabla de versiones necesita su schema antes de la primera migración.
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {VERSION_SCHEMA}"))
        conn.commit()

        context.configure(
            connection=conn,
            version_table_schema=VERSION_SCHEMA,
            transaction_per_migration=True,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
