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

    # Imágenes del catálogo (Spaces / S3). Sin bucket, la API responde 503
    # `catalog.images_unavailable` al subir; el resto del catálogo funciona igual.
    # Ej.: endpoint https://nyc3.digitaloceanspaces.com, región nyc3, bucket autoflex-deco-media.
    media_s3_endpoint: str | None = None
    media_s3_region: str = "nyc3"
    media_s3_bucket: str | None = None
    media_s3_access_key_id: str | None = None
    media_s3_secret_access_key: str | None = None
    # SOLO DESARROLLO: host de las URLs firmadas que usa el navegador, si no es el mismo con el
    # que la api y el worker llegan al bucket (en compose.dev, http://localhost:9000 vs http://s3:5000).
    media_s3_public_endpoint: str | None = None

    @property
    def media_configured(self) -> bool:
        return bool(
            self.media_s3_endpoint and self.media_s3_bucket
            and self.media_s3_access_key_id and self.media_s3_secret_access_key
        )

    @field_validator("extra_allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            return [o.strip().rstrip("/").lower() for o in v.split(",") if o.strip()]
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
