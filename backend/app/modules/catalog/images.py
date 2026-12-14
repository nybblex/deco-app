"""Fotos de items y packs: subida firmada directa al bucket, confirmación, orden, portada y borrado.

Flujo:
1. `create_upload`: valida tipo, tamaño y tope; crea la fila `pending` y devuelve un PUT firmado
   (15 min, `Content-Type` fijo). El navegador sube directo al bucket, sin pasar por la API.
2. `complete_upload`: HEAD del objeto; si no está o no coincide (tamaño o tipo), 409 (y se borra).
   Si está bien, `processing` y se encola `catalog-image-process`. Idempotente.
3. El worker genera las variantes y la pasa a `ready` (o `failed`, ver image_jobs.py).

Lectura: las imágenes `ready`, con una URL firmada por variante. Las firmas se hacen con la hora
redondeada (`signed_at`): todas las de la misma hora dan la misma URL (el navegador cachea) y
vencen entre 1 y 2 horas después. La portada es la `ready` de menor `position`.

Todo con el contexto del negocio (RLS), igual que el resto del catálogo.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import DomainError
from app.core.storage import MediaStorage, media_storage
from app.modules.catalog.image_processing import FORMATS, VARIANTS
from app.modules.catalog.models import Image, Item, Pack
from app.modules.platform.deps import TenantContext

log = logging.getLogger(__name__)

IMAGE_STATUSES = ("pending", "processing", "ready", "failed")  # = migración 0006
CONTENT_TYPES = tuple(FORMATS)  # = migración 0006
MAX_BYTES = 15 * 1024 * 1024
MAX_PER_OWNER = 20
UPLOAD_TTL = timedelta(minutes=15)
URL_TTL = timedelta(hours=2)  # firmada a la hora en punto: vence entre 1 y 2 horas después


@dataclass(frozen=True)
class _Kind:
    model: type
    segment: str  # en el storage_key
    not_found: str


KINDS = {
    "item": _Kind(Item, "items", "catalog.item_not_found"),
    "pack": _Kind(Pack, "packs", "catalog.pack_not_found"),
}


async def after_lock(rule: str) -> None:
    """Gancho para tests de concurrencia ("images"). En producción no hace nada."""
    return


def storage_prefix(tenant_id: UUID, kind: str, owner_id: UUID, image_id: UUID) -> str:
    return f"t/{tenant_id}/{KINDS[kind].segment}/{owner_id}/{image_id}/"


def original_key(prefix: str) -> str:
    return f"{prefix}original"


def variant_key(prefix: str, name: str) -> str:
    return f"{prefix}{name}.webp"


def _owner_col(kind: str):
    return Image.item_id if kind == "item" else Image.pack_id


def _require_storage() -> MediaStorage:
    storage = media_storage()
    if storage is None:
        raise DomainError("catalog.images_unavailable", status_code=503)
    return storage


async def enqueue_process(tenant_id: UUID, image_id: UUID) -> None:
    """Encola `catalog-image-process`. Los tests lo reemplazan."""
    if not get_settings().hatchet_client_token:
        raise DomainError("catalog.images_unavailable", status_code=503)
    from app.workers.catalog_images import ProcessInput, get_process_task

    try:
        await get_process_task().aio_run(ProcessInput(tenant_id=tenant_id, image_id=image_id), wait_for_result=False)
    except Exception as exc:
        log.exception("no se pudo encolar catalog-image-process")
        raise DomainError("catalog.images_unavailable", status_code=503) from exc


async def enqueue_delete(tenant_id: UUID, prefix: str) -> None:
    """Encola `catalog-image-delete`. Los tests lo reemplazan."""
    from app.workers.catalog_images import DeleteInput, get_delete_task

    await get_delete_task().aio_run(DeleteInput(tenant_id=tenant_id, prefix=prefix), wait_for_result=False)


# ------------------------------------------------------------------------ lectura


def signing_hour(now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)).astimezone(UTC).replace(minute=0, second=0, microsecond=0)


class Signer:
    """Firma las URLs de una respuesta con la misma hora."""

    def __init__(self, now: datetime | None = None) -> None:
        self.storage = media_storage()
        self.signed_at = signing_hour(now)
        self.expires_at = self.signed_at + URL_TTL

    def url(self, key: str) -> str | None:
        return self.storage.presign_get(key, self.signed_at, URL_TTL) if self.storage else None


def image_payload(img: Image, signer: Signer, cover_id: UUID | None) -> dict[str, Any]:
    variants = None
    if img.status == "ready" and signer.storage is not None:
        variants = {
            name: {"url": signer.url(v["key"]), "width": v["width"], "height": v["height"], "bytes": v["bytes"]}
            for name, v in sorted(img.variants.items(), key=lambda kv: VARIANTS.get(kv[0], 0))
        }
    return {
        "id": str(img.id), "status": img.status, "error_code": img.error_code, "position": img.position,
        "is_cover": img.id == cover_id, "alt_text": img.alt_text, "original_filename": img.original_filename,
        "content_type": img.content_type, "size_bytes": img.size_bytes, "width": img.width, "height": img.height,
        "variants": variants, "urls_expire_at": signer.expires_at.isoformat() if variants else None,
        "created_at": img.created_at.isoformat(), "updated_at": img.updated_at.isoformat(),
    }


def _ordered(kind: str, tenant_id: UUID, owner_ids: list[UUID]):
    """En orden. `populate_existing`: después de un flush, `updated_at` (lo pone un trigger) se
    relee acá y no con una carga perezosa."""
    col = _owner_col(kind)
    return (
        select(Image).where(Image.tenant_id == tenant_id, col.in_(owner_ids))
        .order_by(col, Image.position, Image.created_at).execution_options(populate_existing=True)
    )


async def covers(s: AsyncSession, tenant_id: UUID, kind: str, owner_ids: list[UUID], signer: Signer) -> dict[UUID, Any]:
    """Portada (variante `thumb`) de cada dueño: {owner_id: {...} | None}."""
    out: dict[UUID, Any] = dict.fromkeys(owner_ids)
    if not owner_ids or signer.storage is None:
        return out
    col = _owner_col(kind)
    rows = (await s.scalars(
        select(Image).ext(distinct_on(col))
        .where(Image.tenant_id == tenant_id, col.in_(owner_ids), Image.status == "ready")
        .order_by(col, Image.position, Image.created_at)
    )).all()
    for img in rows:
        thumb = img.variants.get("thumb")
        if thumb:
            out[getattr(img, f"{kind}_id")] = {
                "image_id": str(img.id), "alt_text": img.alt_text, "url": signer.url(thumb["key"]),
                "width": thumb["width"], "height": thumb["height"], "urls_expire_at": signer.expires_at.isoformat(),
            }
    return out


async def cover_keys(s: AsyncSession, tenant_id: UUID, kind: str, owner_ids: list[UUID]) -> dict[UUID, str]:
    """Clave en el bucket de la variante `thumb` de la portada de cada dueño que tiene una (para
    quien necesita los bytes y no una URL firmada: la cotización pública y su PDF)."""
    if not owner_ids:
        return {}
    col = _owner_col(kind)
    rows = (await s.scalars(
        select(Image).ext(distinct_on(col))
        .where(Image.tenant_id == tenant_id, col.in_(owner_ids), Image.status == "ready")
        .order_by(col, Image.position, Image.created_at)
    )).all()
    return {getattr(img, f"{kind}_id"): img.variants["thumb"]["key"] for img in rows if img.variants.get("thumb")}


async def ready_images(s: AsyncSession, tenant_id: UUID, kind: str, owner_id: UUID, signer: Signer) -> list[dict]:
    """Las `ready` en orden; la primera es la portada."""
    rows = [img for img in (await s.scalars(_ordered(kind, tenant_id, [owner_id]))).all() if img.status == "ready"]
    cover = rows[0].id if rows else None
    return [image_payload(img, signer, cover) for img in rows]


async def _all(s: AsyncSession, tenant_id: UUID, kind: str, owner_id: UUID) -> list[Image]:
    return list((await s.scalars(_ordered(kind, tenant_id, [owner_id]))).all())


def _cover_id(images: list[Image]) -> UUID | None:
    return next((img.id for img in images if img.status == "ready"), None)


async def list_images(ctx: TenantContext, kind: str, owner_id: UUID) -> list[dict[str, Any]]:
    """Todas, en cualquier estado (para seguir una subida)."""
    async with ctx.session() as s:
        await _owner(s, ctx.tenant.id, kind, owner_id)
        images = await _all(s, ctx.tenant.id, kind, owner_id)
        signer, cover = Signer(), _cover_id(images)
        return [image_payload(img, signer, cover) for img in images]


# ---------------------------------------------------------------------- escritura


async def _owner(s: AsyncSession, tenant_id: UUID, kind: str, owner_id: UUID, *, lock: bool = False) -> Any:
    """El item o pack (404 si no es del negocio). `lock`: serializa los cambios de sus fotos."""
    k = KINDS[kind]
    q = select(k.model).where(k.model.id == owner_id, k.model.tenant_id == tenant_id)
    owner = await s.scalar(q.with_for_update(key_share=True) if lock else q)
    if owner is None:
        raise DomainError(k.not_found, status_code=404)
    if lock:
        await after_lock("images")
    return owner


async def _image(s: AsyncSession, tenant_id: UUID, kind: str, owner_id: UUID, image_id: UUID, *, lock: bool = False) -> Image:
    q = select(Image).where(Image.id == image_id, Image.tenant_id == tenant_id, _owner_col(kind) == owner_id)
    img = await s.scalar(q.with_for_update() if lock else q)
    if img is None:
        raise DomainError("catalog.image_not_found", status_code=404)
    return img


def _normalize_type(content_type: str) -> str:
    return content_type.split(";")[0].strip().lower()


async def create_upload(
    ctx: TenantContext, kind: str, owner_id: UUID, filename: str | None, content_type: str, size_bytes: int,
) -> dict[str, Any]:
    ct = _normalize_type(content_type)
    if ct not in CONTENT_TYPES:
        raise DomainError("catalog.image_type_not_allowed", {"content_type": content_type})
    if size_bytes > MAX_BYTES:
        raise DomainError("catalog.image_too_big", {"max_mb": MAX_BYTES // (1024 * 1024)}, status_code=413)
    storage = _require_storage()
    tid = ctx.tenant.id
    async with ctx.session() as s:
        await _owner(s, tid, kind, owner_id, lock=True)
        col = _owner_col(kind)
        count, last = (await s.execute(
            select(func.count(), func.max(Image.position))
            .where(Image.tenant_id == tid, col == owner_id, Image.status != "failed")
        )).one()
        if count >= MAX_PER_OWNER:
            raise DomainError("catalog.images_limit", {"max": MAX_PER_OWNER}, status_code=409)
        image_id = uuid4()
        prefix = storage_prefix(tid, kind, owner_id, image_id)
        img = Image(
            id=image_id, tenant_id=tid, storage_key=prefix, status="pending", content_type=ct,
            size_bytes=size_bytes, original_filename=(filename or "").strip()[:255] or None,
            position=(last + 1) if last is not None else 0, created_by=ctx.user.id,
            **{f"{kind}_id": owner_id},
        )
        s.add(img)
        await s.flush()
    url, headers, expires_at = storage.presign_put(original_key(prefix), ct, UPLOAD_TTL)
    return {"image_id": str(image_id), "upload_url": url, "headers": headers, "expires_at": expires_at.isoformat()}


async def complete_upload(ctx: TenantContext, kind: str, owner_id: UUID, image_id: UUID) -> dict[str, Any]:
    storage = _require_storage()
    tid = ctx.tenant.id
    async with ctx.session() as s:
        img = await _image(s, tid, kind, owner_id, image_id, lock=True)
        if img.status == "pending":
            key = original_key(img.storage_key)
            info = await storage.head(key)
            if info is None:
                raise DomainError("catalog.image_upload_missing", status_code=409)
            if info.size != img.size_bytes or _normalize_type(info.content_type or "") != img.content_type:
                await storage.delete([key])
                raise DomainError("catalog.image_upload_mismatch", status_code=409)
            img.status = "processing"
            s.add(ctx.audit("catalog.image_added", "image", str(img.id), {
                f"{kind}_id": str(owner_id), "filename": img.original_filename,
            }))
            await s.flush()
            # Dentro de la transacción: si no se puede encolar, queda `pending` y el cliente reintenta.
            await enqueue_process(tid, img.id)
        await s.refresh(img)
        images = await _all(s, tid, kind, owner_id)
        return image_payload(img, Signer(), _cover_id(images))


def _renumber(images: list[Image]) -> bool:
    changed = False
    for i, img in enumerate(images):
        if img.position != i:
            img.position = i
            changed = True
    return changed


async def update_image(
    ctx: TenantContext, kind: str, owner_id: UUID, image_id: UUID, changes: dict[str, Any],
) -> dict[str, Any]:
    """`alt_text` y/o `position` (lugar en la lista, desde 0; se corre el resto)."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        await _owner(s, tid, kind, owner_id, lock=True)
        img = await _image(s, tid, kind, owner_id, image_id)
        if "alt_text" in changes:
            alt = (changes["alt_text"] or "").strip() or None
            if alt != img.alt_text:
                img.alt_text = alt
                s.add(ctx.audit("catalog.image_updated", "image", str(img.id), {f"{kind}_id": str(owner_id)}))
        if changes.get("position") is not None:
            images = [i for i in await _all(s, tid, kind, owner_id) if i.id != img.id]
            images.insert(min(changes["position"], len(images)), img)
            if _renumber(images):
                s.add(ctx.audit("catalog.images_reordered", kind, str(owner_id), {
                    "image_ids": [str(i.id) for i in images],
                }))
        await s.flush()
        await s.refresh(img)
        images = await _all(s, tid, kind, owner_id)
        return image_payload(img, Signer(), _cover_id(images))


async def reorder_images(ctx: TenantContext, kind: str, owner_id: UUID, image_ids: list[UUID]) -> list[dict[str, Any]]:
    """`image_ids`: TODAS las fotos del item o pack (en cualquier estado), en el orden nuevo."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        await _owner(s, tid, kind, owner_id, lock=True)
        images = await _all(s, tid, kind, owner_id)
        by_id = {img.id: img for img in images}
        if len(image_ids) != len(set(image_ids)) or set(image_ids) != set(by_id):
            raise DomainError("catalog.images_order_mismatch", {"count": len(by_id)}, status_code=409)
        if _renumber([by_id[i] for i in image_ids]):
            s.add(ctx.audit("catalog.images_reordered", kind, str(owner_id), {"image_ids": [str(i) for i in image_ids]}))
        await s.flush()
        ordered = await _all(s, tid, kind, owner_id)
        signer, cover = Signer(), _cover_id(ordered)
        return [image_payload(img, signer, cover) for img in ordered]


async def delete_image(ctx: TenantContext, kind: str, owner_id: UUID, image_id: UUID) -> None:
    """Borra la fila (y corre las posiciones); los objetos los borra `catalog-image-delete`. Si no
    se puede encolar, quedan huérfanos y los borra el cleanup diario."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        await _owner(s, tid, kind, owner_id, lock=True)
        img = await _image(s, tid, kind, owner_id, image_id)
        prefix = img.storage_key
        await s.execute(delete(Image).where(Image.id == img.id, Image.tenant_id == tid))
        _renumber(await _all(s, tid, kind, owner_id))
        s.add(ctx.audit("catalog.image_deleted", "image", str(image_id), {
            f"{kind}_id": str(owner_id), "filename": img.original_filename,
        }))
    try:
        await enqueue_delete(tid, prefix)
    except Exception:
        log.exception("no se pudo encolar catalog-image-delete (lo borra el cleanup)")


__all__ = [
    "CONTENT_TYPES", "IMAGE_STATUSES", "KINDS", "MAX_BYTES", "MAX_PER_OWNER", "Signer", "complete_upload", "covers",
    "create_upload", "delete_image", "list_images", "ready_images", "reorder_images", "update_image",
]
