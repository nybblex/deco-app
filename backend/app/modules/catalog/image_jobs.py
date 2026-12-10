"""Trabajos de fondo de las fotos del catálogo (los corre el worker de Hatchet, ver
app/workers/catalog_images.py). Sin Hatchet adentro: los tests los llaman directo.

Todo con el contexto de tenant (RLS), igual que la API: el cleanup recorre los negocios uno por uno.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select, update

from app.core.db import platform_session, tenant_session
from app.core.storage import MediaStorage, delete_prefix
from app.modules.catalog import image_processing
from app.modules.catalog.images import original_key, variant_key
from app.modules.catalog.models import Image
from app.modules.platform.models import Tenant

log = logging.getLogger(__name__)

PROCESSING_FAILED = "catalog.image_processing_failed"
PENDING_TTL = timedelta(hours=24)  # pending sin confirmar: se borran
ORPHAN_GRACE = timedelta(hours=24)  # objetos sin fila: se borran si son más viejos
STUCK_AFTER = timedelta(hours=1)  # processing sin terminar (el worker murió en el último intento)


async def mark_failed(tenant_id: UUID, image_id: UUID, code: str) -> None:
    async with tenant_session(tenant_id) as s:
        await s.execute(
            update(Image).where(Image.id == image_id, Image.tenant_id == tenant_id, Image.status != "ready")
            .values(status="failed", error_code=code)
        )


async def process_image(tenant_id: UUID, image_id: UUID, storage: MediaStorage) -> str:
    """Original → variantes WebP → `ready`. Devuelve el estado final ("missing" si la fila ya no
    está). Idempotente: una `ready` no se vuelve a procesar y las claves son siempre las mismas.

    Imagen inválida: `failed` con `error_code`, sin excepción (no se reintenta). Cualquier otro
    error (red, bucket, base) sube: Hatchet reintenta.
    """
    async with tenant_session(tenant_id) as s:
        img = await s.scalar(select(Image).where(Image.id == image_id, Image.tenant_id == tenant_id))
        if img is None:
            return "missing"
        if img.status in ("ready", "failed"):
            return img.status
        prefix, content_type = img.storage_key, img.content_type

    key = original_key(prefix)
    info = await storage.head(key)
    if info is None:
        await mark_failed(tenant_id, image_id, "catalog.image_upload_missing")
        return "failed"
    data = await storage.get(key)
    try:
        result = await asyncio.to_thread(image_processing.process, data, content_type)
    except image_processing.InvalidImage as exc:
        log.info("imagen %s inválida: %s", image_id, exc.code)
        await mark_failed(tenant_id, image_id, exc.code)
        return "failed"
    del data

    variants = {}
    for v in result.variants:
        vkey = variant_key(prefix, v.name)
        await storage.put(vkey, v.data, "image/webp")
        variants[v.name] = {"key": vkey, "width": v.width, "height": v.height, "bytes": len(v.data)}

    async with tenant_session(tenant_id) as s:
        img = await s.scalar(
            select(Image).where(Image.id == image_id, Image.tenant_id == tenant_id).with_for_update()
        )
        if img is not None and img.status in ("pending", "processing"):
            img.status, img.error_code = "ready", None
            img.width, img.height, img.variants = result.width, result.height, variants
            return "ready"
        status = img.status if img is not None else "missing"
    if status == "missing":  # la borraron mientras se procesaba: no dejar objetos sueltos
        await delete_prefix(storage, prefix)
    return status


def _check_prefix(tenant_id: UUID, prefix: str) -> None:
    if not prefix.startswith(f"t/{tenant_id}/") or not prefix.endswith("/") or ".." in prefix:
        raise ValueError(f"prefix outside tenant {tenant_id}: {prefix!r}")


async def delete_objects(tenant_id: UUID, prefix: str, storage: MediaStorage) -> int:
    """Borra los objetos de una foto. Solo prefijos del negocio (`t/{tenant_id}/...`)."""
    _check_prefix(tenant_id, prefix)
    return await delete_prefix(storage, prefix)


@dataclass
class CleanupResult:
    pending_deleted: int = 0
    stuck_failed: int = 0
    orphan_objects_deleted: int = 0
    errors: list[str] = field(default_factory=list)


async def cleanup(storage: MediaStorage, now: datetime | None = None) -> CleanupResult:
    """- `pending` de más de 24 h: fila y objetos.
    - `processing` sin novedades hace más de 1 h: `failed` (`catalog.image_processing_failed`).
    - Objetos bajo `t/` sin fila (o de un negocio que ya no está), más viejos que 24 h.
    Lo reciente no se toca: una subida en curso tiene su fila desde antes de existir el objeto.
    """
    now = now or datetime.now(UTC)
    out = CleanupResult()
    async with platform_session() as s:
        tenant_ids = list((await s.scalars(select(Tenant.id))).all())

    known: dict[str, set[str]] = {}
    stale_prefixes: list[str] = []
    for tid in tenant_ids:
        async with tenant_session(tid) as s:
            stale_prefixes += (await s.scalars(
                delete(Image).where(
                    Image.tenant_id == tid, Image.status == "pending", Image.created_at < now - PENDING_TTL,
                ).returning(Image.storage_key)
            )).all()
            stuck = await s.execute(
                update(Image).where(
                    Image.tenant_id == tid, Image.status == "processing", Image.updated_at < now - STUCK_AFTER,
                ).values(status="failed", error_code=PROCESSING_FAILED)
            )
            out.stuck_failed += stuck.rowcount or 0
            known[str(tid)] = {str(i) for i in (await s.scalars(select(Image.id).where(Image.tenant_id == tid))).all()}

    out.pending_deleted = len(stale_prefixes)
    for prefix in stale_prefixes:
        try:
            await delete_prefix(storage, prefix)
        except Exception as exc:  # noqa: BLE001  (lo agarra el huérfano de mañana)
            out.errors.append(f"{prefix}: {type(exc).__name__}")

    orphans = []
    for obj in await storage.list("t/"):
        if obj.last_modified > now - ORPHAN_GRACE:
            continue
        parts = obj.key.split("/")  # t / tenant / kind / owner / image / archivo
        tenant, image = (parts[1], parts[4]) if len(parts) >= 6 else (None, None)
        if tenant is None or image not in known.get(tenant, set()):
            orphans.append(obj.key)
    out.orphan_objects_deleted = await storage.delete(orphans) if orphans else 0
    return out
