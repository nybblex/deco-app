"""Tareas de Hatchet de las fotos del catálogo (la lógica está en app/modules/catalog/image_jobs.py).

- `catalog-image-process`: original → variantes → `ready`. Imagen inválida: `failed` sin
  reintento; errores transitorios: 3 reintentos con backoff. Como mucho 2 a la vez en todo el
  sistema (el droplet tiene 1 vCPU): `concurrency=2`.
- `catalog-image-delete`: borra los objetos de una foto.
- `catalog-images-cleanup`: cron diario (07:00 UTC).

Perezoso como `deco-ping`: construir las tareas necesita HATCHET_CLIENT_TOKEN.
"""

from datetime import timedelta
from functools import lru_cache
from uuid import UUID

from hatchet_sdk import Context, Standalone
from pydantic import BaseModel

from app.core.storage import MediaStorage, media_storage
from app.modules.catalog import image_jobs
from app.workers.hatchet import get_hatchet

PROCESS_TASK = "catalog-image-process"
DELETE_TASK = "catalog-image-delete"
CLEANUP_TASK = "catalog-images-cleanup"
PROCESS_RETRIES = 3


class ProcessInput(BaseModel):
    tenant_id: UUID
    image_id: UUID


class DeleteInput(BaseModel):
    tenant_id: UUID
    prefix: str


class CleanupInput(BaseModel):
    pass


class StatusOutput(BaseModel):
    status: str


class CountOutput(BaseModel):
    deleted: int


class CleanupOutput(BaseModel):
    pending_deleted: int
    stuck_failed: int
    orphan_objects_deleted: int
    errors: list[str]


def _storage() -> MediaStorage:
    storage = media_storage()
    if storage is None:
        raise RuntimeError("MEDIA_S3_* no configurado en el worker")
    return storage


@lru_cache
def get_process_task() -> Standalone[ProcessInput, StatusOutput]:
    @get_hatchet().task(
        name=PROCESS_TASK,
        input_validator=ProcessInput,
        execution_timeout=timedelta(minutes=2),
        retries=PROCESS_RETRIES,
        backoff_factor=4.0,
        backoff_max=timedelta(minutes=2),
        concurrency=2,
    )
    async def catalog_image_process(input: ProcessInput, ctx: Context) -> StatusOutput:
        try:
            status = await image_jobs.process_image(input.tenant_id, input.image_id, _storage())
        except Exception:
            if ctx.retry_count >= PROCESS_RETRIES:  # último intento: que no quede en processing
                await image_jobs.mark_failed(input.tenant_id, input.image_id, image_jobs.PROCESSING_FAILED)
            raise
        return StatusOutput(status=status)

    return catalog_image_process


@lru_cache
def get_delete_task() -> Standalone[DeleteInput, CountOutput]:
    @get_hatchet().task(
        name=DELETE_TASK,
        input_validator=DeleteInput,
        execution_timeout=timedelta(minutes=1),
        retries=3,
        backoff_factor=4.0,
        backoff_max=timedelta(minutes=2),
    )
    async def catalog_image_delete(input: DeleteInput, ctx: Context) -> CountOutput:
        return CountOutput(deleted=await image_jobs.delete_objects(input.tenant_id, input.prefix, _storage()))

    return catalog_image_delete


@lru_cache
def get_cleanup_task() -> Standalone[CleanupInput, CleanupOutput]:
    @get_hatchet().task(
        name=CLEANUP_TASK,
        input_validator=CleanupInput,
        on_crons=["0 7 * * *"],
        execution_timeout=timedelta(minutes=15),
        retries=1,
    )
    async def catalog_images_cleanup(input: CleanupInput, ctx: Context) -> CleanupOutput:
        r = await image_jobs.cleanup(_storage())
        return CleanupOutput(**r.__dict__)

    return catalog_images_cleanup


def tasks() -> list[Standalone]:
    return [get_process_task(), get_delete_task(), get_cleanup_task()]
