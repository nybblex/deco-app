"""Health checks.

- GET /health       base: conexión como app_rw y migración == head del código.
- GET /health/deep  lo mismo + ida y vuelta por Hatchet (tarea deco-ping).

Los errores exponen solo el tipo de la excepción, nunca el mensaje (puede traer
hosts, usuarios o fragmentos de la URL).
"""

import asyncio
import time
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import expected_migration_head, get_engine
from app.workers.hatchet import PingInput, get_ping_task

router = APIRouter(tags=["health"])

HATCHET_TIMEOUT_S = 15

_DB_QUERY = text(
    "SELECT current_user, (SELECT version_num FROM platform.alembic_version LIMIT 1)"
)


async def check_db() -> dict[str, Any]:
    expected = expected_migration_head()
    t0 = time.perf_counter()
    try:
        async with get_engine().connect() as conn:
            user, migration = (await conn.execute(_DB_QUERY)).one()
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": type(exc).__name__,
            "expected_migration": expected,
            "ms": _ms(t0),
        }
    return {
        "ok": migration is not None and migration == expected,
        "user": user,
        "migration": migration,
        "expected_migration": expected,
        "ms": _ms(t0),
    }


async def check_hatchet() -> dict[str, Any]:
    if not get_settings().hatchet_client_token:
        return {"ok": False, "error": "no configurado"}
    t0 = time.perf_counter()
    try:
        result = await asyncio.wait_for(
            get_ping_task().aio_run(PingInput()), timeout=HATCHET_TIMEOUT_S
        )
    except Exception as exc:  # noqa: BLE001  (incluye TimeoutError)
        return {"ok": False, "error": type(exc).__name__, "ms": _ms(t0)}
    pong = getattr(result, "pong", None)
    if pong is None and isinstance(result, dict):
        pong = result.get("pong")
    return {"ok": pong is True, "ms": _ms(t0)}


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


def _response(checks: dict[str, dict[str, Any]]) -> JSONResponse:
    s = get_settings()
    ok = all(c["ok"] for c in checks.values())
    body = {"status": "ok" if ok else "error", "version": s.app_version, "env": s.app_env, **checks}
    return JSONResponse(body, status_code=200 if ok else 503)


@router.get("/health")
async def health() -> JSONResponse:
    return _response({"db": await check_db()})


@router.get("/health/deep")
async def health_deep() -> JSONResponse:
    db, hatchet = await asyncio.gather(check_db(), check_hatchet())
    return _response({"db": db, "hatchet": hatchet})
