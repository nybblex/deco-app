"""App FastAPI: `uvicorn app.main:app`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router as health_router
from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import register_error_handlers
from app.modules.bookings import api as bookings_api
from app.modules.catalog import api as catalog_api
from app.modules.platform import api_admin, api_team
from app.modules.platform.api import auth_router, tenants_router
from app.modules.platform.csrf import OriginCheckMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    await get_engine().dispose()


def create_app() -> FastAPI:
    s = get_settings()
    prod = s.app_env == "prod"
    app = FastAPI(
        title="Deco API",
        version=s.app_version,
        lifespan=lifespan,
        docs_url=None if prod else "/docs",
        redoc_url=None if prod else "/redoc",
        openapi_url=None if prod else "/openapi.json",
    )
    register_error_handlers(app)
    app.add_middleware(OriginCheckMiddleware)
    app.include_router(health_router)
    for router in (auth_router, tenants_router, api_team.router, api_admin.router, catalog_api.router,
                   bookings_api.router):
        app.include_router(router)
    return app


app = create_app()
