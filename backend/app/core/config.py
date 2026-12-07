"""Configuración de la app: solo variables de entorno."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    # Siempre el rol app_rw (nunca app_owner): RLS aplica. Ej.:
    # postgresql+psycopg://app_rw:...@host:5432/app
    database_url: str
    hatchet_client_token: str | None = None
    app_env: str = "dev"
    app_version: str = "dev"
    db_pool_size: int = 5
    db_max_overflow: int = 5


@lru_cache
def get_settings() -> Settings:
    return Settings()
