"""Configuración de la app: solo variables de entorno."""

from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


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
    # URL pública de la app, sin barra final (links de invitación). Ej.: https://deco.autoflex.app
    public_base_url: str = "http://localhost:8000"
    # SOLO DESARROLLO: orígenes extra que pasan el chequeo de Origin (CSRF) además del de
    # PUBLIC_BASE_URL, separados por coma. Ej.: http://localhost:5173 (Vite). En los droplets no
    # se define: queda vacía.
    extra_allowed_origins: Annotated[list[str], NoDecode] = []

    @field_validator("extra_allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            return [o.strip().rstrip("/").lower() for o in v.split(",") if o.strip()]
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
