"""Catálogo de un negocio: /api/tenants/{slug}/catalog/... (lógica en service.py).

Leer: cualquier miembro (ANY_MEMBER). Crear, editar, archivar, subir fotos: MANAGE.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.i18n import get_locale, t
from app.modules.catalog import images, service
from app.modules.catalog.schemas import (
    BulkIn,
    BulkOut,
    CategoryIn,
    CategoryNode,
    CategoryOut,
    CategoryPatchIn,
    ImageOrderIn,
    ImageOut,
    ImagePatchIn,
    ImageUploadIn,
    ImageUploadOut,
    ItemDetail,
    ItemIn,
    ItemPatchIn,
    ItemSort,
    ItemsPage,
    PackDetail,
    PackIn,
    PackPatchIn,
    PacksPage,
    RelationCreatedOut,
    RelationIn,
    RelationKind,
    StatusFilter,
    TagKind,
    TagMergeIn,
    TagOut,
    TagRenameIn,
    TagsMode,
    UnitIn,
    UnitOut,
    UnitPatchIn,
)
from app.modules.platform.deps import (
    ANY_MEMBER,
    MANAGE,
    TenantContext,
    require_tenant_roles,
)

router = APIRouter(prefix="/api/tenants/{slug}/catalog", tags=["catalog"])

Member = Annotated[TenantContext, Depends(require_tenant_roles(ANY_MEMBER))]
Manage = Annotated[TenantContext, Depends(require_tenant_roles(MANAGE))]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]
TagIds = Annotated[list[UUID] | None, Query(alias="tags", max_length=50)]


async def _with_messages(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    """Agrega el texto de cada aviso en el idioma del request."""
    if payload.get("warnings"):
        locale = await get_locale(request)
        payload["warnings"] = [{**w, "message": t(w["code"], locale, **w["params"])} for w in payload["warnings"]]
    return payload


# ====================================================================== categorías


@router.get("/categories")
async def list_categories(ctx: Member) -> list[CategoryNode]:
    """Árbol completo (archivadas incluidas) con el conteo de items activos."""
    return await service.list_categories(ctx)


@router.post("/categories", status_code=201)
async def create_category(body: CategoryIn, ctx: Manage) -> CategoryOut:
    return await service.create_category(ctx, body.name, body.parent_id, body.position)


@router.patch("/categories/{category_id}")
async def update_category(category_id: UUID, body: CategoryPatchIn, ctx: Manage) -> CategoryOut:
    """Renombrar, mover (`parent_id`; null = raíz; sin ciclos), reordenar o archivar."""
    return await service.update_category(ctx, category_id, body.changes())


@router.delete("/categories/{category_id}", status_code=204)
async def delete_category(category_id: UUID, ctx: Manage) -> Response:
    """409 si tiene subcategorías o items."""
    await service.delete_category(ctx, category_id)
    return Response(status_code=204)


# ======================================================================= etiquetas


@router.get("/tags")
async def list_tags(
    ctx: Member,
    kind: TagKind | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[TagOut]:
    """Autocompletado: las más usadas primero."""
    return await service.list_tags(ctx, kind, q, limit)


@router.patch("/tags/{tag_id}")
async def rename_tag(tag_id: UUID, body: TagRenameIn, ctx: Manage) -> TagOut:
    return await service.rename_tag(ctx, tag_id, body.name)


@router.post("/tags/{tag_id}/merge")
async def merge_tag(tag_id: UUID, body: TagMergeIn, ctx: Manage) -> TagOut:
    """Une `tag_id` en `into_tag_id` (mismo tipo) y borra `tag_id`. Devuelve la de destino."""
    return await service.merge_tag(ctx, tag_id, body.into_tag_id)


@router.delete("/tags/{tag_id}", status_code=204)
async def delete_tag(tag_id: UUID, ctx: Manage, force: bool = False) -> Response:
    """En uso: 409 salvo `force=true` (la quita de items y packs)."""
    await service.delete_tag(ctx, tag_id, force)
    return Response(status_code=204)


# =========================================================================== items


@router.get("/items")
async def list_items(
    ctx: Member,
    q: Annotated[str | None, Query(max_length=200)] = None,
    category_id: UUID | None = None,
    tag_ids: TagIds = None,
    tags_mode: TagsMode = "any",
    status: StatusFilter = "active",
    track_units: bool | None = None,
    sort: ItemSort = "name",
    limit: Limit = 50,
    offset: Offset = 0,
) -> ItemsPage:
    """`category_id` incluye las subcategorías; `tags` (ids, repetible) con `tags_mode` any|all."""
    filters = service.ItemFilters(
        q=q, category_id=category_id, tag_ids=tuple(tag_ids or ()), tags_mode=tags_mode, status=status,
        track_units=track_units, sort=sort,
    )
    return await service.list_items(ctx, filters, limit, offset)


@router.post("/items", status_code=201)
async def create_item(body: ItemIn, ctx: Manage, request: Request) -> ItemDetail:
    return await _with_messages(request, await service.create_item(ctx, body.model_dump()))


# Antes que /items/{item_id}: si no, "bulk" se tomaría como id.
@router.patch("/items/bulk")
async def bulk_update_items(body: BulkIn, ctx: Manage, request: Request) -> BulkOut:
    """Atómica (si un id no existe, no cambia nada), hasta 500 ids."""
    return await _with_messages(request, await service.bulk_update_items(ctx, body.item_ids, body.set.changes()))


@router.get("/items/{item_id}")
async def get_item(item_id: UUID, ctx: Member) -> ItemDetail:
    return await service.get_item(ctx, item_id)


@router.patch("/items/{item_id}")
async def update_item(item_id: UUID, body: ItemPatchIn, ctx: Manage, request: Request) -> ItemDetail:
    return await _with_messages(request, await service.update_item(ctx, item_id, body.changes()))


@router.post("/items/{item_id}/archive")
async def archive_item(item_id: UUID, ctx: Manage, request: Request) -> ItemDetail:
    """Si está en packs activos, se archiva igual y `warnings` nombra los packs."""
    return await _with_messages(request, await service.set_item_status(ctx, item_id, "archived"))


@router.post("/items/{item_id}/unarchive")
async def unarchive_item(item_id: UUID, ctx: Manage, request: Request) -> ItemDetail:
    return await _with_messages(request, await service.set_item_status(ctx, item_id, "active"))


# ------------------------------------------------------------------------ unidades


@router.get("/items/{item_id}/units")
async def list_units(item_id: UUID, ctx: Member) -> list[UnitOut]:
    return await service.list_units(ctx, item_id)


@router.post("/items/{item_id}/units", status_code=201)
async def create_unit(item_id: UUID, body: UnitIn, ctx: Manage) -> UnitOut:
    return await service.create_unit(ctx, item_id, body.code, body.status, body.notes)


@router.patch("/items/{item_id}/units/{unit_id}")
async def update_unit(item_id: UUID, unit_id: UUID, body: UnitPatchIn, ctx: Manage) -> UnitOut:
    return await service.update_unit(ctx, item_id, unit_id, body.changes())


@router.delete("/items/{item_id}/units/{unit_id}", status_code=204)
async def delete_unit(item_id: UUID, unit_id: UUID, ctx: Manage) -> Response:
    await service.delete_unit(ctx, item_id, unit_id)
    return Response(status_code=204)


# ---------------------------------------------------------------------- relaciones


@router.post("/items/{item_id}/relations", status_code=201)
async def add_relation(item_id: UUID, body: RelationIn, ctx: Manage) -> RelationCreatedOut:
    return await service.add_relation(ctx, item_id, body.related_item_id, body.kind, body.note)


@router.delete("/items/{item_id}/relations/{related_item_id}/{kind}", status_code=204)
async def remove_relation(item_id: UUID, related_item_id: UUID, kind: RelationKind, ctx: Manage) -> Response:
    await service.remove_relation(ctx, item_id, related_item_id, kind)
    return Response(status_code=204)


# =========================================================================== packs


@router.get("/packs")
async def list_packs(
    ctx: Member,
    q: Annotated[str | None, Query(max_length=200)] = None,
    tag_ids: TagIds = None,
    tags_mode: TagsMode = "any",
    status: StatusFilter = "active",
    limit: Limit = 50,
    offset: Offset = 0,
) -> PacksPage:
    return await service.list_packs(ctx, q, status, tuple(tag_ids or ()), tags_mode, limit, offset)


@router.post("/packs", status_code=201)
async def create_pack(body: PackIn, ctx: Manage) -> PackDetail:
    return await service.create_pack(ctx, body.model_dump())


@router.get("/packs/{pack_id}")
async def get_pack(pack_id: UUID, ctx: Member) -> PackDetail:
    return await service.get_pack(ctx, pack_id)


@router.patch("/packs/{pack_id}")
async def update_pack(pack_id: UUID, body: PackPatchIn, ctx: Manage) -> PackDetail:
    """`items`, si viene, reemplaza la lista completa."""
    return await service.update_pack(ctx, pack_id, body.changes())


@router.post("/packs/{pack_id}/archive")
async def archive_pack(pack_id: UUID, ctx: Manage) -> PackDetail:
    return await service.set_pack_status(ctx, pack_id, "archived")


@router.post("/packs/{pack_id}/unarchive")
async def unarchive_pack(pack_id: UUID, ctx: Manage) -> PackDetail:
    """409 si alguno de sus items está archivado."""
    return await service.set_pack_status(ctx, pack_id, "active")


# ========================================================================== fotos
# Mismos endpoints para items y packs: /items/{owner_id}/images/... y /packs/{owner_id}/images/...


def _image_routes(kind: str, segment: str) -> None:
    tag = f"{kind} images"

    @router.get(f"/{segment}/{{owner_id}}/images", name=f"list_{kind}_images", tags=[tag])
    async def list_images(owner_id: UUID, ctx: Member) -> list[ImageOut]:
        """Todas, en cualquier estado (`pending`, `processing`, `ready`, `failed`), en orden."""
        return await images.list_images(ctx, kind, owner_id)

    @router.post(f"/{segment}/{{owner_id}}/images", status_code=201, name=f"create_{kind}_image_upload", tags=[tag])
    async def create_upload(owner_id: UUID, body: ImageUploadIn, ctx: Manage) -> ImageUploadOut:
        """Pide una URL firmada (PUT, 15 min). jpeg, png, webp o heic/heif; hasta 15 MB y 20 fotos."""
        return await images.create_upload(ctx, kind, owner_id, body.filename, body.content_type, body.size_bytes)

    # Antes que /images/{image_id}: si no, "order" se tomaría como id.
    @router.put(f"/{segment}/{{owner_id}}/images/order", name=f"reorder_{kind}_images", tags=[tag])
    async def reorder(owner_id: UUID, body: ImageOrderIn, ctx: Manage) -> list[ImageOut]:
        """`image_ids`: todas las fotos, en el orden nuevo (409 si falta o sobra alguna)."""
        return await images.reorder_images(ctx, kind, owner_id, body.image_ids)

    @router.post(
        f"/{segment}/{{owner_id}}/images/{{image_id}}/complete", name=f"complete_{kind}_image_upload", tags=[tag],
    )
    async def complete(owner_id: UUID, image_id: UUID, ctx: Manage) -> ImageOut:
        """Confirma la subida y encola el procesamiento. Idempotente."""
        return await images.complete_upload(ctx, kind, owner_id, image_id)

    @router.patch(f"/{segment}/{{owner_id}}/images/{{image_id}}", name=f"update_{kind}_image", tags=[tag])
    async def update(owner_id: UUID, image_id: UUID, body: ImagePatchIn, ctx: Manage) -> ImageOut:
        """`alt_text` y/o `position` (desde 0; las demás se corren)."""
        return await images.update_image(ctx, kind, owner_id, image_id, body.changes())

    @router.delete(
        f"/{segment}/{{owner_id}}/images/{{image_id}}", status_code=204, name=f"delete_{kind}_image", tags=[tag],
    )
    async def delete(owner_id: UUID, image_id: UUID, ctx: Manage) -> Response:
        await images.delete_image(ctx, kind, owner_id, image_id)
        return Response(status_code=204)


_image_routes("item", "items")
_image_routes("pack", "packs")
