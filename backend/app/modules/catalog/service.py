"""API pública del módulo catalog: categorías, etiquetas, items, unidades, relaciones y packs.

Todo corre en `ctx.session()` (tenant_session(tenant.id, user.id)): RLS deja ver y tocar solo
el catálogo de ese negocio, así que un id de otro negocio da 404 (y las FKs compuestas impiden
apuntar a él aunque el servicio se equivoque).

Los permisos (leer: ANY_MEMBER; escribir: MANAGE) los pone la guarda del endpoint. Cada
escritura deja una fila en el audit del negocio (`catalog.*`).

Montos: entran como string decimal ("25.00"), se guardan como numeric(12,2) y salen como string
con dos decimales, junto con la moneda del negocio. Nunca pasan por float.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Uuid, and_, delete, func, literal, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.modules.catalog import images as imagesvc
from app.modules.catalog import tags as tagsvc
from app.modules.catalog.models import (
    Category,
    Item,
    ItemRelation,
    ItemTag,
    ItemUnit,
    Pack,
    PackItem,
    PackTag,
    Tag,
)
from app.modules.platform.deps import TenantContext
from app.modules.platform.service import like_pattern

ITEM_STATUSES = ("active", "archived")  # = migración 0005 (también para packs)
UNIT_STATUSES = ("available", "maintenance", "retired")
RELATION_KINDS = ("goes_with", "requires", "substitutes")
SYMMETRIC_KINDS = frozenset({"goes_with"})  # se guardan en las dos direcciones
BULK_MAX = 500

ITEM_SORTS = {
    "name": (Item.name, False), "-name": (Item.name, True),
    "updated_at": (Item.updated_at, False), "-updated_at": (Item.updated_at, True),
    "rental_price": (Item.rental_price, False), "-rental_price": (Item.rental_price, True),
    "stock_quantity": (Item.stock_quantity, False), "-stock_quantity": (Item.stock_quantity, True),
}

# Campos de texto opcionales: "" o solo espacios → NULL.
_ITEM_TEXT = ("description", "size_label", "material", "notes")
_ITEM_NUMERIC = ("weight_kg", "length_cm", "width_cm", "height_cm", "setup_minutes")


async def after_lock(rule: str) -> None:
    """Punto de enganche para tests de concurrencia: se llama con el bloqueo de una regla ya
    tomado ("item_units", "category_tree"). En producción no hace nada."""
    return


# ------------------------------------------------------------------------- helpers


def money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.2f}"


def parse_money(value: str | None) -> Decimal | None:
    """El formato ya lo validó el schema (`^\\d{1,10}(\\.\\d{1,2})?$`)."""
    return None if value is None else Decimal(value).quantize(Decimal("0.01"))


def _num(value: Decimal | int | None) -> str | int | None:
    return str(value) if isinstance(value, Decimal) else value


def _opt_text(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _name(value: str | None) -> str:
    value = (value or "").strip()
    if not value:
        raise DomainError("catalog.name_required")
    return value


def _code(value: str | None) -> str | None:
    return _opt_text(value)


@dataclass
class Warnings:
    items: list[dict[str, Any]] = field(default_factory=list)

    def add(self, code: str, **params: Any) -> None:
        self.items.append({"code": code, "params": params})


async def _flush(s: AsyncSession, errors: dict[str, DomainError]) -> None:
    """Flush que traduce violaciones de constraints conocidas a errores de dominio (las
    carreras que los chequeos previos no ven terminan acá)."""
    try:
        await s.flush()
    except IntegrityError as exc:
        name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if name in errors:
            raise errors[name] from None
        raise


def _tag_groups(groups: dict[str, list[str] | None] | None) -> dict[str, list[str]]:
    """{"colors": [...], ...} de la API → {"color": [...], ...}; los grupos en None no se tocan."""
    if not groups:
        return {}
    return {tagsvc.GROUPS[g]: names for g, names in groups.items() if names is not None}


async def _lock_tree(s: AsyncSession, tenant_id: UUID) -> None:
    """Serializa los cambios de forma del árbol de categorías de un negocio (evita que dos
    movimientos simultáneos armen un ciclo)."""
    await s.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('catalog.category_tree:' || :tid, 0))"),
        {"tid": str(tenant_id)},
    )
    await after_lock("category_tree")


# ===================================================================== categorías


def _category_payload(c: Category) -> dict[str, Any]:
    return {
        "id": str(c.id), "parent_id": str(c.parent_id) if c.parent_id else None, "name": c.name,
        "position": c.position, "archived": c.archived_at is not None,
        "archived_at": c.archived_at.isoformat() if c.archived_at else None,
        "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat(),
    }


async def _category(s: AsyncSession, tenant_id: UUID, category_id: UUID, *, lock: bool = False) -> Category:
    q = select(Category).where(Category.id == category_id, Category.tenant_id == tenant_id)
    c = await s.scalar(q.with_for_update() if lock else q)
    if c is None:
        raise DomainError("catalog.category_not_found", status_code=404)
    return c


async def descendant_ids(s: AsyncSession, tenant_id: UUID, category_id: UUID) -> list[UUID]:
    """La categoría y todas sus descendientes."""
    tree = (
        select(Category.id).where(Category.id == category_id, Category.tenant_id == tenant_id)
        .cte("tree", recursive=True)
    )
    tree = tree.union_all(
        select(Category.id).where(Category.parent_id == tree.c.id, Category.tenant_id == tenant_id)
    )
    return list((await s.scalars(select(tree.c.id))).all())


async def _ancestor_ids(s: AsyncSession, tenant_id: UUID, category_id: UUID) -> list[UUID]:
    """La categoría y todos sus ancestros."""
    up = (
        select(Category.id, Category.parent_id).where(Category.id == category_id, Category.tenant_id == tenant_id)
        .cte("up", recursive=True)
    )
    up = up.union_all(
        select(Category.id, Category.parent_id).where(Category.id == up.c.parent_id, Category.tenant_id == tenant_id)
    )
    return list((await s.scalars(select(up.c.id))).all())


def _category_errors(name: str) -> dict[str, DomainError]:
    return {
        "categories_sibling_name_key": DomainError("catalog.category_name_taken", {"name": name}, status_code=409),
    }


async def list_categories(ctx: TenantContext) -> list[dict[str, Any]]:
    """Árbol completo (archivadas incluidas), por posición y nombre. `item_count`: items activos
    en la categoría; `total_item_count`: incluyendo las subcategorías."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        cats = (await s.scalars(
            select(Category).where(Category.tenant_id == tid).order_by(Category.position, func.lower(Category.name))
        )).all()
        counts = dict((await s.execute(
            select(Item.category_id, func.count()).where(
                Item.tenant_id == tid, Item.status == "active", Item.category_id.is_not(None)
            ).group_by(Item.category_id)
        )).all())
    nodes = {c.id: {**_category_payload(c), "item_count": counts.get(c.id, 0), "children": []} for c in cats}
    roots = []
    for c in cats:
        (nodes[c.parent_id]["children"] if c.parent_id in nodes else roots).append(nodes[c.id])

    def total(node: dict[str, Any]) -> int:
        node["total_item_count"] = node["item_count"] + sum(total(ch) for ch in node["children"])
        return node["total_item_count"]

    for r in roots:
        total(r)
    return roots


async def _next_position(s: AsyncSession, tenant_id: UUID, parent_id: UUID | None) -> int:
    parent = Category.parent_id.is_(None) if parent_id is None else Category.parent_id == parent_id
    last = await s.scalar(select(func.max(Category.position)).where(Category.tenant_id == tenant_id, parent))
    return 0 if last is None else last + 1


async def create_category(
    ctx: TenantContext, name: str, parent_id: UUID | None = None, position: int | None = None,
) -> dict[str, Any]:
    tid = ctx.tenant.id
    name = _name(name)
    async with ctx.session() as s:
        if parent_id is not None:
            await _category(s, tid, parent_id)
        if position is None:
            position = await _next_position(s, tid, parent_id)
        c = Category(tenant_id=tid, parent_id=parent_id, name=name, position=position)
        s.add(c)
        await _flush(s, _category_errors(name))
        await s.refresh(c)
        s.add(ctx.audit("catalog.category_created", "category", str(c.id), {
            "name": name, "parent_id": str(parent_id) if parent_id else None,
        }))
        return _category_payload(c)


async def update_category(ctx: TenantContext, category_id: UUID, changes: dict[str, Any]) -> dict[str, Any]:
    """`changes`: los campos enviados (name, parent_id, position, archived). parent_id None = raíz."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        if "parent_id" in changes:
            await _lock_tree(s, tid)
        c = await _category(s, tid, category_id, lock=True)
        changed: list[str] = []
        if "name" in changes and _name(changes["name"]) != c.name:
            c.name = _name(changes["name"])
            changed.append("name")
        if "parent_id" in changes and changes["parent_id"] != c.parent_id:
            new_parent = changes["parent_id"]
            if new_parent is not None:
                await _category(s, tid, new_parent)
                if c.id in await _ancestor_ids(s, tid, new_parent):
                    raise DomainError("catalog.category_cycle", status_code=409)
            c.parent_id = new_parent
            changed.append("parent_id")
            if "position" not in changes:
                c.position = await _next_position(s, tid, new_parent)
        if "position" in changes and changes["position"] is not None and changes["position"] != c.position:
            c.position = changes["position"]
            changed.append("position")
        archived_action = None
        if "archived" in changes and changes["archived"] is not None and changes["archived"] != (c.archived_at is not None):
            c.archived_at = datetime.now(UTC) if changes["archived"] else None
            archived_action = "catalog.category_archived" if changes["archived"] else "catalog.category_unarchived"
        await _flush(s, _category_errors(c.name))
        await s.refresh(c)
        if changed:
            s.add(ctx.audit("catalog.category_updated", "category", str(c.id), {"fields": changed, "name": c.name}))
        if archived_action:
            s.add(ctx.audit(archived_action, "category", str(c.id), {"name": c.name}))
        return _category_payload(c)


async def delete_category(ctx: TenantContext, category_id: UUID) -> None:
    """Solo si no tiene subcategorías ni items (de ningún estado): si no, 409."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        await _lock_tree(s, tid)
        c = await _category(s, tid, category_id, lock=True)
        children = await s.scalar(
            select(func.count()).select_from(Category).where(Category.tenant_id == tid, Category.parent_id == c.id)
        )
        items = await s.scalar(
            select(func.count()).select_from(Item).where(Item.tenant_id == tid, Item.category_id == c.id)
        )
        if children or items:
            raise DomainError(
                "catalog.category_not_empty", {"children": int(children or 0), "items": int(items or 0)},
                status_code=409,
            )
        s.add(ctx.audit("catalog.category_deleted", "category", str(c.id), {"name": c.name}))
        await s.delete(c)


# ====================================================================== etiquetas


async def _tag(s: AsyncSession, tenant_id: UUID, tag_id: UUID) -> Tag:
    t = await s.scalar(select(Tag).where(Tag.id == tag_id, Tag.tenant_id == tenant_id).with_for_update())
    if t is None:
        raise DomainError("catalog.tag_not_found", status_code=404)
    return t


def _usage(tenant_id: UUID):
    items = select(func.count()).select_from(ItemTag).where(ItemTag.tenant_id == tenant_id, ItemTag.tag_id == Tag.id)
    packs = select(func.count()).select_from(PackTag).where(PackTag.tenant_id == tenant_id, PackTag.tag_id == Tag.id)
    return items.scalar_subquery(), packs.scalar_subquery()


def _tag_payload(t: Tag, item_count: int, pack_count: int) -> dict[str, Any]:
    return {
        "id": str(t.id), "kind": t.kind, "name": t.name, "item_count": item_count, "pack_count": pack_count,
        "usage_count": item_count + pack_count,
    }


async def list_tags(ctx: TenantContext, kind: str | None, q: str | None, limit: int) -> list[dict[str, Any]]:
    """Autocompletado: las más usadas primero (items + packs), después por nombre. `q` compara
    contra el nombre normalizado (sin acentos ni mayúsculas)."""
    tid = ctx.tenant.id
    items, packs = _usage(tid)
    query = select(Tag, items, packs).where(Tag.tenant_id == tid)
    if kind:
        query = query.where(Tag.kind == kind)
    if q and tagsvc.normalize(q):
        query = query.where(Tag.normalized_name.ilike(like_pattern(tagsvc.normalize(q)), escape="\\"))
    query = query.order_by((items + packs).desc(), Tag.normalized_name).limit(limit)
    async with ctx.session() as s:
        rows = (await s.execute(query)).all()
    return [_tag_payload(t, i, p) for t, i, p in rows]


async def _tag_out(s: AsyncSession, tenant_id: UUID, t: Tag) -> dict[str, Any]:
    items, packs = _usage(tenant_id)
    i, p = (await s.execute(select(items, packs).where(Tag.id == t.id))).one()
    return _tag_payload(t, i, p)


async def rename_tag(ctx: TenantContext, tag_id: UUID, name: str) -> dict[str, Any]:
    tid = ctx.tenant.id
    name = tagsvc.validate_tag_name(name)
    async with ctx.session() as s:
        t = await _tag(s, tid, tag_id)
        old = t.name
        t.name, t.normalized_name = name, tagsvc.normalize(name)
        await _flush(s, {
            "tags_kind_normalized_name_key": DomainError("catalog.tag_name_taken", {"name": name}, status_code=409),
        })
        await s.refresh(t)
        if old != t.name:
            s.add(ctx.audit("catalog.tag_renamed", "tag", str(t.id), {"kind": t.kind, "from": old, "to": t.name}))
        return await _tag_out(s, tid, t)


async def merge_tag(ctx: TenantContext, tag_id: UUID, into_tag_id: UUID) -> dict[str, Any]:
    """Mueve las asociaciones de `tag_id` a `into_tag_id` (sin duplicar) y borra `tag_id`."""
    tid = ctx.tenant.id
    if tag_id == into_tag_id:
        raise DomainError("catalog.tag_merge_self")
    async with ctx.session() as s:
        # Bloqueo en orden fijo: dos merges cruzados no se traban.
        first, second = sorted((tag_id, into_tag_id))
        locked = {first: await _tag(s, tid, first), second: await _tag(s, tid, second)}
        source, target = locked[tag_id], locked[into_tag_id]
        if source.kind != target.kind:
            raise DomainError("catalog.tag_merge_kind_mismatch")
        moved = {}
        for owner, table, col in (("items", ItemTag.__table__, "item_id"), ("packs", PackTag.__table__, "pack_id")):
            r = await s.execute(
                insert(table).from_select(
                    ["tenant_id", col, "tag_id"],
                    select(table.c.tenant_id, table.c[col], literal(target.id, Uuid))
                    .where(table.c.tenant_id == tid, table.c.tag_id == source.id),
                ).on_conflict_do_nothing().returning(table.c.tag_id)
            )
            moved[owner] = len(r.all())
        s.add(ctx.audit("catalog.tag_merged", "tag", str(target.id), {
            "kind": target.kind, "from_id": str(source.id), "from": source.name, "into": target.name,
            "moved_items": moved["items"], "moved_packs": moved["packs"],
        }))
        await s.delete(source)  # ON DELETE CASCADE borra sus asociaciones
        await s.flush()
        return await _tag_out(s, tid, target)


async def delete_tag(ctx: TenantContext, tag_id: UUID, force: bool) -> None:
    """En uso y sin `force` → 409 con la cantidad. Con `force` se quita de items y packs."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        t = await _tag(s, tid, tag_id)
        out = await _tag_out(s, tid, t)
        if out["usage_count"] and not force:
            raise DomainError("catalog.tag_in_use", {"count": out["usage_count"]}, status_code=409)
        s.add(ctx.audit("catalog.tag_deleted", "tag", str(t.id), {
            "kind": t.kind, "name": t.name, "items": out["item_count"], "packs": out["pack_count"],
        }))
        await s.delete(t)


# ========================================================================== items


def _item_errors(code: str | None) -> dict[str, DomainError]:
    return {"items_code_key": DomainError("catalog.item_code_taken", {"code": code}, status_code=409)}


async def _item(s: AsyncSession, tenant_id: UUID, item_id: UUID, *, lock: bool = False) -> Item:
    q = select(Item).where(Item.id == item_id, Item.tenant_id == tenant_id)
    it = await s.scalar(q.with_for_update() if lock else q)
    if it is None:
        raise DomainError("catalog.item_not_found", status_code=404)
    return it


def _item_payload(
    it: Item, currency: str, category: Category | None, tags: dict[str, list], cover: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "id": str(it.id), "code": it.code, "name": it.name, "description": it.description,
        "category": {"id": str(category.id), "name": category.name} if category else None,
        "size_label": it.size_label, "material": it.material,
        "weight_kg": _num(it.weight_kg), "length_cm": _num(it.length_cm),
        "width_cm": _num(it.width_cm), "height_cm": _num(it.height_cm),
        "stock_quantity": it.stock_quantity, "track_units": it.track_units,
        "rental_price": money(it.rental_price), "replacement_cost": money(it.replacement_cost),
        "currency": currency, "setup_minutes": it.setup_minutes, "notes": it.notes, "status": it.status,
        "tags": tags, "cover": cover, "created_at": it.created_at.isoformat(), "updated_at": it.updated_at.isoformat(),
    }


async def _items_payload(
    s: AsyncSession, ctx: TenantContext, items: list[Item], signer: imagesvc.Signer | None = None,
) -> list[dict[str, Any]]:
    tid = ctx.tenant.id
    covers = await imagesvc.covers(s, tid, "item", [it.id for it in items], signer or imagesvc.Signer())
    cat_ids = {it.category_id for it in items if it.category_id}
    cats = {c.id: c for c in (await s.scalars(
        select(Category).where(Category.tenant_id == tid, Category.id.in_(cat_ids))
    )).all()} if cat_ids else {}
    tags = await tagsvc.grouped(s, tid, "item", [it.id for it in items])
    return [
        _item_payload(it, ctx.tenant.currency, cats.get(it.category_id), tags[it.id], covers[it.id]) for it in items
    ]


def _unit_payload(u: ItemUnit) -> dict[str, Any]:
    return {
        "id": str(u.id), "item_id": str(u.item_id), "code": u.code, "status": u.status, "notes": u.notes,
        "created_at": u.created_at.isoformat(), "updated_at": u.updated_at.isoformat(),
    }


def _item_ref(it: Item) -> dict[str, Any]:
    return {"id": str(it.id), "code": it.code, "name": it.name, "status": it.status}


async def _active_packs_with(s: AsyncSession, tenant_id: UUID, item_ids: Iterable[UUID]) -> list[Pack]:
    return list((await s.scalars(
        select(Pack).where(
            Pack.tenant_id == tenant_id, Pack.status == "active",
            Pack.id.in_(select(PackItem.pack_id).where(PackItem.tenant_id == tenant_id, PackItem.item_id.in_(list(item_ids)))),
        ).order_by(Pack.name)
    )).all())


async def _item_detail(s: AsyncSession, ctx: TenantContext, item_id: UUID, warnings: Warnings | None = None) -> dict[str, Any]:
    """Item con etiquetas, unidades (si `track_units`), relaciones, packs donde aparece y fotos."""
    tid = ctx.tenant.id
    it = await _item(s, tid, item_id)
    await s.refresh(it)
    signer = imagesvc.Signer()
    (out,) = await _items_payload(s, ctx, [it], signer)
    units = (await s.scalars(
        select(ItemUnit).where(ItemUnit.tenant_id == tid, ItemUnit.item_id == it.id).order_by(ItemUnit.code)
    )).all() if it.track_units else []
    other = Item.__table__.alias("other")
    rel = ItemRelation.__table__
    outgoing = (await s.execute(
        select(rel.c.kind, rel.c.note, other).join(other, and_(other.c.id == rel.c.related_item_id, other.c.tenant_id == tid))
        .where(rel.c.tenant_id == tid, rel.c.item_id == it.id).order_by(rel.c.kind, other.c.name)
    )).all()
    # "va bien con" se guarda en las dos direcciones: ya aparece entre las salientes.
    incoming = (await s.execute(
        select(rel.c.kind, rel.c.note, other).join(other, and_(other.c.id == rel.c.item_id, other.c.tenant_id == tid))
        .where(rel.c.tenant_id == tid, rel.c.related_item_id == it.id, rel.c.kind.not_in(SYMMETRIC_KINDS))
        .order_by(rel.c.kind, other.c.name)
    )).all()
    packs = (await s.execute(
        select(Pack, PackItem.quantity).join(PackItem, and_(PackItem.pack_id == Pack.id, PackItem.tenant_id == tid))
        .where(Pack.tenant_id == tid, PackItem.item_id == it.id).order_by(Pack.name)
    )).all()

    def ref(row) -> dict[str, Any]:
        return {"id": str(row.id), "code": row.code, "name": row.name, "status": row.status}

    return {
        **out,
        "units": [_unit_payload(u) for u in units],
        "relations": {
            "outgoing": [{"kind": r.kind, "note": r.note, "item": ref(r)} for r in outgoing],
            "incoming": [{"kind": r.kind, "note": r.note, "item": ref(r)} for r in incoming],
        },
        "packs": [
            {"id": str(p.id), "code": p.code, "name": p.name, "status": p.status, "quantity": q} for p, q in packs
        ],
        "images": await imagesvc.ready_images(s, tid, "item", it.id, signer),
        "warnings": warnings.items if warnings else [],
    }


async def get_item(ctx: TenantContext, item_id: UUID) -> dict[str, Any]:
    async with ctx.session() as s:
        return await _item_detail(s, ctx, item_id)


@dataclass(frozen=True)
class ItemFilters:
    q: str | None = None
    category_id: UUID | None = None
    tag_ids: tuple[UUID, ...] = ()
    tags_mode: str = "any"
    status: str = "active"  # active | archived | all
    track_units: bool | None = None
    sort: str = "name"


def _tag_filter(owner_col, assoc_table, tenant_id: UUID, tag_ids: tuple[UUID, ...], mode: str):
    ids = list(dict.fromkeys(tag_ids))
    col = assoc_table.c.item_id if "item_id" in assoc_table.c else assoc_table.c.pack_id
    sub = select(col).where(assoc_table.c.tenant_id == tenant_id, assoc_table.c.tag_id.in_(ids))
    if mode == "all":
        sub = sub.group_by(col).having(func.count(func.distinct(assoc_table.c.tag_id)) == len(ids))
    return owner_col.in_(sub)


async def list_items(ctx: TenantContext, f: ItemFilters, limit: int, offset: int) -> dict[str, Any]:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        conds = [Item.tenant_id == tid]
        if f.status != "all":
            conds.append(Item.status == f.status)
        if f.q and f.q.strip():
            p = like_pattern(f.q)
            conds.append(or_(
                Item.name.ilike(p, escape="\\"), Item.code.ilike(p, escape="\\"), Item.description.ilike(p, escape="\\"),
            ))
        if f.category_id is not None:
            conds.append(Item.category_id.in_(await descendant_ids(s, tid, f.category_id)))
        if f.tag_ids:
            conds.append(_tag_filter(Item.id, ItemTag.__table__, tid, f.tag_ids, f.tags_mode))
        if f.track_units is not None:
            conds.append(Item.track_units.is_(f.track_units))
        total = await s.scalar(select(func.count()).select_from(Item).where(*conds))
        col, desc = ITEM_SORTS[f.sort]
        order = [col.desc() if desc else col.asc()]
        if col is not Item.name:
            order.append(func.lower(Item.name))
        items = (await s.scalars(
            select(Item).where(*conds).order_by(*order, Item.id).limit(limit).offset(offset)
        )).all()
        return {
            "items": await _items_payload(s, ctx, list(items)),
            "total": int(total or 0), "limit": limit, "offset": offset,
        }


async def _check_category(s: AsyncSession, tenant_id: UUID, category_id: UUID | None) -> None:
    if category_id is not None:
        await _category(s, tenant_id, category_id)


def _apply_item_fields(it: Item, data: dict[str, Any]) -> list[str]:
    """Campos simples (sin categoría, código, stock ni etiquetas). Devuelve los que cambiaron."""
    changed = []
    for key, value in data.items():
        if key == "name":
            value = _name(value)
        elif key in _ITEM_TEXT:
            value = _opt_text(value)
        elif key in ("rental_price", "replacement_cost"):
            value = parse_money(value)
        elif key in _ITEM_NUMERIC:
            pass
        else:
            continue
        if getattr(it, key) != value:
            setattr(it, key, value)
            changed.append(key)
    return changed


async def create_item(ctx: TenantContext, data: dict[str, Any]) -> dict[str, Any]:
    """`data`: campos del item; `tags` por grupo. Con `track_units` el stock arranca en 0 (lo
    mantienen las unidades) y no se puede pasar `stock_quantity`."""
    tid = ctx.tenant.id
    track = bool(data.get("track_units", False))
    if track and data.get("stock_quantity") is not None:
        raise DomainError("catalog.stock_managed_by_units")
    code = _code(data.get("code"))
    async with ctx.session() as s:
        await _check_category(s, tid, data.get("category_id"))
        it = Item(
            tenant_id=tid, code=code, category_id=data.get("category_id"), track_units=track,
            stock_quantity=0 if track else int(data.get("stock_quantity") or 0), created_by=ctx.user.id,
        )
        _apply_item_fields(it, {k: v for k, v in data.items() if k not in ("tags",)})
        s.add(it)
        await _flush(s, _item_errors(code))
        groups = _tag_groups(data.get("tags"))
        if groups:
            await tagsvc.replace(s, tid, "item", it.id, await tagsvc.resolve(s, tid, groups))
        s.add(ctx.audit("catalog.item_created", "item", str(it.id), {"name": it.name, "code": code}))
        return await _item_detail(s, ctx, it.id)


async def _count_live_units(s: AsyncSession, tenant_id: UUID, item_id: UUID) -> int:
    n = await s.scalar(
        select(func.count()).select_from(ItemUnit)
        .where(ItemUnit.tenant_id == tenant_id, ItemUnit.item_id == item_id, ItemUnit.status != "retired")
    )
    return int(n or 0)


async def update_item(ctx: TenantContext, item_id: UUID, changes: dict[str, Any]) -> dict[str, Any]:
    """`changes`: solo los campos enviados. El estado se cambia con archive/unarchive."""
    tid = ctx.tenant.id
    warnings = Warnings()
    async with ctx.session() as s:
        it = await _item(s, tid, item_id, lock=True)
        changed = _apply_item_fields(it, changes)
        if "code" in changes and _code(changes["code"]) != it.code:
            it.code = _code(changes["code"])
            changed.append("code")
        if "category_id" in changes and changes["category_id"] != it.category_id:
            await _check_category(s, tid, changes["category_id"])
            it.category_id = changes["category_id"]
            changed.append("category_id")

        new_track = changes.get("track_units", it.track_units)
        if new_track and changes.get("stock_quantity") is not None:
            raise DomainError("catalog.stock_managed_by_units")
        if new_track != it.track_units:
            if new_track:  # false → true: el stock pasa a ser el de las unidades
                await after_lock("item_units")
                it.stock_quantity = await _count_live_units(s, tid, it.id)
                if it.stock_quantity == 0:
                    warnings.add("catalog.warning.stock_reset_no_units")
            # true → false: se conserva el número actual.
            it.track_units = new_track
            changed.append("track_units")
        if not new_track and changes.get("stock_quantity") is not None and changes["stock_quantity"] != it.stock_quantity:
            it.stock_quantity = changes["stock_quantity"]
            changed.append("stock_quantity")

        await _flush(s, _item_errors(it.code))
        groups = _tag_groups(changes.get("tags"))
        if groups:
            before = (await tagsvc.grouped(s, tid, "item", [it.id]))[it.id]
            await tagsvc.replace(s, tid, "item", it.id, await tagsvc.resolve(s, tid, groups))
            if (await tagsvc.grouped(s, tid, "item", [it.id]))[it.id] != before:
                changed.append("tags")
                await s.execute(  # tocar updated_at aunque solo cambien las etiquetas
                    Item.__table__.update().where(Item.id == it.id, Item.tenant_id == tid).values(updated_at=func.now())
                )
        if changed:
            s.add(ctx.audit("catalog.item_updated", "item", str(it.id), {"name": it.name, "fields": sorted(changed)}))
        return await _item_detail(s, ctx, it.id, warnings)


async def _warn_packs(s: AsyncSession, tenant_id: UUID, item_ids: Iterable[UUID], warnings: Warnings) -> None:
    packs = await _active_packs_with(s, tenant_id, item_ids)
    if packs:
        warnings.add(
            "catalog.warning.item_in_active_packs",
            count=len(packs), names=", ".join(p.name for p in packs), pack_ids=[str(p.id) for p in packs],
        )


async def set_item_status(ctx: TenantContext, item_id: UUID, status: str) -> dict[str, Any]:
    """Archivar o desarchivar. Archivar un item que está en packs activos se permite, con un
    aviso que nombra los packs."""
    tid = ctx.tenant.id
    warnings = Warnings()
    async with ctx.session() as s:
        it = await _item(s, tid, item_id, lock=True)
        if status == "archived":
            await _warn_packs(s, tid, [it.id], warnings)
        if it.status != status:
            it.status = status
            action = "catalog.item_archived" if status == "archived" else "catalog.item_unarchived"
            s.add(ctx.audit(action, "item", str(it.id), {
                "name": it.name, **({"packs": warnings.items[0]["params"]["pack_ids"]} if warnings.items else {}),
            }))
        await s.flush()
        return await _item_detail(s, ctx, it.id, warnings)


async def bulk_update_items(ctx: TenantContext, item_ids: list[UUID], changes: dict[str, Any]) -> dict[str, Any]:
    """Atómica: si algún id no existe (o es de otro negocio) no cambia nada (404)."""
    tid = ctx.tenant.id
    ids = list(dict.fromkeys(item_ids))
    if len(ids) > BULK_MAX:
        raise DomainError("catalog.bulk_too_many", {"max": BULK_MAX})
    warnings = Warnings()
    async with ctx.session() as s:
        items = (await s.scalars(
            select(Item).where(Item.tenant_id == tid, Item.id.in_(ids)).order_by(Item.id).with_for_update()
        )).all()
        if len(items) != len(ids):
            raise DomainError("catalog.items_not_found", {"count": len(ids) - len(items)}, status_code=404)
        fields: list[str] = []
        values: dict[str, Any] = {}
        if "category_id" in changes:
            await _check_category(s, tid, changes["category_id"])
            values["category_id"] = changes["category_id"]
        if changes.get("status") is not None:
            values["status"] = changes["status"]
            if changes["status"] == "archived":
                await _warn_packs(s, tid, ids, warnings)
        if changes.get("rental_price") is not None:
            values["rental_price"] = parse_money(changes["rental_price"])
        if values:
            await s.execute(
                Item.__table__.update().where(Item.tenant_id == tid, Item.id.in_(ids)).values(**values)
            )
            fields += sorted(values)
        add_groups = _tag_groups(changes.get("add_tags"))
        if add_groups:
            resolved = await tagsvc.resolve(s, tid, add_groups)
            await tagsvc.add(s, tid, "item", ids, [t for ts in resolved.values() for t in ts])
            fields.append("add_tags")
        remove_groups = _tag_groups(changes.get("remove_tags"))
        if remove_groups:
            await tagsvc.remove(s, tid, "item", ids, await tagsvc.find_existing(s, tid, remove_groups))
            fields.append("remove_tags")
        if fields and "status" not in values and "category_id" not in values and "rental_price" not in values:
            await s.execute(
                Item.__table__.update().where(Item.tenant_id == tid, Item.id.in_(ids)).values(updated_at=func.now())
            )
        s.add(ctx.audit("catalog.bulk_updated", "item", None, {
            "count": len(ids), "item_ids": [str(i) for i in ids], "fields": fields,
        }))
    return {"updated": len(ids), "warnings": warnings.items}


# ======================================================================== unidades


async def _tracked_item(s: AsyncSession, tenant_id: UUID, item_id: UUID, *, lock: bool) -> Item:
    it = await _item(s, tenant_id, item_id, lock=lock)
    if not it.track_units:
        raise DomainError("catalog.units_not_tracked", status_code=409)
    if lock:
        await after_lock("item_units")
    return it


async def _unit(s: AsyncSession, tenant_id: UUID, item_id: UUID, unit_id: UUID) -> ItemUnit:
    u = await s.scalar(
        select(ItemUnit).where(ItemUnit.id == unit_id, ItemUnit.item_id == item_id, ItemUnit.tenant_id == tenant_id)
    )
    if u is None:
        raise DomainError("catalog.unit_not_found", status_code=404)
    return u


async def _sync_stock(s: AsyncSession, it: Item) -> None:
    """Con `track_units`: stock = unidades no `retired`. Se llama con el item bloqueado."""
    await s.flush()
    it.stock_quantity = await _count_live_units(s, it.tenant_id, it.id)


def _unit_errors(code: str) -> dict[str, DomainError]:
    return {"item_units_code_key": DomainError("catalog.unit_code_taken", {"code": code}, status_code=409)}


async def list_units(ctx: TenantContext, item_id: UUID) -> list[dict[str, Any]]:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        it = await _tracked_item(s, tid, item_id, lock=False)
        units = (await s.scalars(
            select(ItemUnit).where(ItemUnit.tenant_id == tid, ItemUnit.item_id == it.id).order_by(ItemUnit.code)
        )).all()
        return [_unit_payload(u) for u in units]


def _unit_code(code: str | None) -> str:
    code = (code or "").strip()
    if not code:
        raise DomainError("catalog.unit_code_required")
    return code


async def create_unit(ctx: TenantContext, item_id: UUID, code: str, status: str, notes: str | None) -> dict[str, Any]:
    tid = ctx.tenant.id
    code = _unit_code(code)
    async with ctx.session() as s:
        it = await _tracked_item(s, tid, item_id, lock=True)
        u = ItemUnit(tenant_id=tid, item_id=it.id, code=code, status=status, notes=_opt_text(notes))
        s.add(u)
        await _flush(s, _unit_errors(code))
        await _sync_stock(s, it)
        await s.refresh(u)
        s.add(ctx.audit("catalog.unit_created", "item", str(it.id), {
            "unit_id": str(u.id), "code": code, "status": status, "stock_quantity": it.stock_quantity,
        }))
        return _unit_payload(u)


async def update_unit(ctx: TenantContext, item_id: UUID, unit_id: UUID, changes: dict[str, Any]) -> dict[str, Any]:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        it = await _tracked_item(s, tid, item_id, lock=True)
        u = await _unit(s, tid, it.id, unit_id)
        changed = []
        if "code" in changes and _unit_code(changes["code"]) != u.code:
            u.code = _unit_code(changes["code"])
            changed.append("code")
        if changes.get("status") is not None and changes["status"] != u.status:
            u.status = changes["status"]
            changed.append("status")
        if "notes" in changes and _opt_text(changes["notes"]) != u.notes:
            u.notes = _opt_text(changes["notes"])
            changed.append("notes")
        await _flush(s, _unit_errors(u.code))
        await _sync_stock(s, it)
        await s.refresh(u)
        if changed:
            s.add(ctx.audit("catalog.unit_updated", "item", str(it.id), {
                "unit_id": str(u.id), "code": u.code, "fields": changed, "stock_quantity": it.stock_quantity,
            }))
        return _unit_payload(u)


async def delete_unit(ctx: TenantContext, item_id: UUID, unit_id: UUID) -> None:
    tid = ctx.tenant.id
    async with ctx.session() as s:
        it = await _tracked_item(s, tid, item_id, lock=True)
        u = await _unit(s, tid, it.id, unit_id)
        await s.delete(u)
        await _sync_stock(s, it)
        s.add(ctx.audit("catalog.unit_deleted", "item", str(it.id), {
            "unit_id": str(u.id), "code": u.code, "stock_quantity": it.stock_quantity,
        }))


# ====================================================================== relaciones


def _relation_rows(tenant_id: UUID, item_id: UUID, related_id: UUID, kind: str, note: str | None) -> list[dict]:
    rows = [{"tenant_id": tenant_id, "item_id": item_id, "related_item_id": related_id, "kind": kind, "note": note}]
    if kind in SYMMETRIC_KINDS:
        rows.append({**rows[0], "item_id": related_id, "related_item_id": item_id})
    return rows


async def add_relation(
    ctx: TenantContext, item_id: UUID, related_item_id: UUID, kind: str, note: str | None,
) -> dict[str, Any]:
    """`goes_with` es simétrica (se guardan las dos filas); `requires` y `substitutes`, dirigidas
    (A requiere B; A se puede sustituir por B)."""
    tid = ctx.tenant.id
    if item_id == related_item_id:
        raise DomainError("catalog.relation_self")
    async with ctx.session() as s:
        it = await _item(s, tid, item_id)
        other = await _item(s, tid, related_item_id)
        rows = _relation_rows(tid, it.id, other.id, kind, _opt_text(note))
        inserted = (await s.execute(
            insert(ItemRelation).values(rows[:1]).on_conflict_do_nothing().returning(ItemRelation.item_id)
        )).all()
        if not inserted:
            raise DomainError("catalog.relation_exists", status_code=409)
        if len(rows) > 1:
            await s.execute(insert(ItemRelation).values(rows[1:]).on_conflict_do_nothing())
        s.add(ctx.audit("catalog.relation_added", "item", str(it.id), {
            "kind": kind, "related_item_id": str(other.id), "name": it.name, "related_name": other.name,
        }))
        return {
            "item_id": str(it.id), "related_item_id": str(other.id), "kind": kind, "note": rows[0]["note"],
            "item": _item_ref(other),
        }


async def remove_relation(ctx: TenantContext, item_id: UUID, related_item_id: UUID, kind: str) -> None:
    tid = ctx.tenant.id
    pairs = [(item_id, related_item_id)]
    if kind in SYMMETRIC_KINDS:
        pairs.append((related_item_id, item_id))
    async with ctx.session() as s:
        r = await s.execute(
            delete(ItemRelation).where(
                ItemRelation.tenant_id == tid, ItemRelation.kind == kind,
                or_(*(and_(ItemRelation.item_id == a, ItemRelation.related_item_id == b) for a, b in pairs)),
            )
        )
        if r.rowcount == 0:
            raise DomainError("catalog.relation_not_found", status_code=404)
        s.add(ctx.audit("catalog.relation_removed", "item", str(item_id), {
            "kind": kind, "related_item_id": str(related_item_id),
        }))


# =========================================================================== packs


def _pack_errors(code: str | None) -> dict[str, DomainError]:
    return {"packs_code_key": DomainError("catalog.pack_code_taken", {"code": code}, status_code=409)}


async def _pack(s: AsyncSession, tenant_id: UUID, pack_id: UUID, *, lock: bool = False) -> Pack:
    q = select(Pack).where(Pack.id == pack_id, Pack.tenant_id == tenant_id)
    p = await s.scalar(q.with_for_update() if lock else q)
    if p is None:
        raise DomainError("catalog.pack_not_found", status_code=404)
    return p


async def _check_pack_items(s: AsyncSession, tenant_id: UUID, lines: list[dict[str, Any]]) -> list[tuple[UUID, int]]:
    """Al menos un item, sin repetidos, todos del negocio y activos. Bloquea los items (FOR
    SHARE): que nadie los archive mientras se arma el pack."""
    if not lines:
        raise DomainError("catalog.pack_empty")
    ids = [line["item_id"] for line in lines]
    if len(set(ids)) != len(ids):
        raise DomainError("catalog.pack_duplicate_item")
    items = (await s.scalars(
        select(Item).where(Item.tenant_id == tenant_id, Item.id.in_(ids)).order_by(Item.id).with_for_update(read=True)
    )).all()
    if len(items) != len(ids):
        raise DomainError("catalog.items_not_found", {"count": len(ids) - len(items)}, status_code=404)
    archived = sorted(it.name for it in items if it.status != "active")
    if archived:
        raise DomainError(
            "catalog.pack_archived_items", {"names": ", ".join(archived), "count": len(archived)}, status_code=409,
        )
    return [(line["item_id"], line["quantity"]) for line in lines]


async def _set_pack_items(s: AsyncSession, tenant_id: UUID, pack_id: UUID, lines: list[tuple[UUID, int]]) -> None:
    await s.execute(delete(PackItem).where(PackItem.tenant_id == tenant_id, PackItem.pack_id == pack_id))
    await s.execute(insert(PackItem).values([
        {"tenant_id": tenant_id, "pack_id": pack_id, "item_id": iid, "quantity": q} for iid, q in lines
    ]))


async def _packs_payload(
    s: AsyncSession, ctx: TenantContext, packs: list[Pack], signer: imagesvc.Signer | None = None,
) -> list[dict[str, Any]]:
    tid = ctx.tenant.id
    ids = [p.id for p in packs]
    covers = await imagesvc.covers(s, tid, "pack", ids, signer or imagesvc.Signer())
    lines: dict[UUID, list] = {pid: [] for pid in ids}
    if ids:
        for pi, it in (await s.execute(
            select(PackItem, Item).join(Item, and_(Item.id == PackItem.item_id, Item.tenant_id == tid))
            .where(PackItem.tenant_id == tid, PackItem.pack_id.in_(ids)).order_by(func.lower(Item.name))
        )).all():
            lines[pi.pack_id].append((pi, it))
    tags = await tagsvc.grouped(s, tid, "pack", ids)
    out = []
    for p in packs:
        reference = sum((it.rental_price * pi.quantity for pi, it in lines[p.id]), Decimal(0))
        out.append({
            "id": str(p.id), "code": p.code, "name": p.name, "description": p.description,
            "price": money(p.price), "currency": ctx.tenant.currency, "status": p.status,
            "items": [
                {
                    "item_id": str(it.id), "code": it.code, "name": it.name, "status": it.status,
                    "quantity": pi.quantity, "rental_price": money(it.rental_price),
                }
                for pi, it in lines[p.id]
            ],
            "item_count": len(lines[p.id]),
            # Referencia: lo que costarían los items sueltos (rental_price × cantidad).
            "items_rental_total": money(reference),
            "tags": tags[p.id], "cover": covers[p.id],
            "created_at": p.created_at.isoformat(), "updated_at": p.updated_at.isoformat(),
        })
    return out


async def _pack_detail(s: AsyncSession, ctx: TenantContext, pack_id: UUID) -> dict[str, Any]:
    p = await _pack(s, ctx.tenant.id, pack_id)
    await s.refresh(p)
    signer = imagesvc.Signer()
    (out,) = await _packs_payload(s, ctx, [p], signer)
    return {**out, "images": await imagesvc.ready_images(s, ctx.tenant.id, "pack", p.id, signer)}


async def get_pack(ctx: TenantContext, pack_id: UUID) -> dict[str, Any]:
    async with ctx.session() as s:
        return await _pack_detail(s, ctx, pack_id)


async def list_packs(
    ctx: TenantContext, q: str | None, status: str, tag_ids: tuple[UUID, ...], tags_mode: str, limit: int, offset: int,
) -> dict[str, Any]:
    tid = ctx.tenant.id
    conds = [Pack.tenant_id == tid]
    if status != "all":
        conds.append(Pack.status == status)
    if q and q.strip():
        p = like_pattern(q)
        conds.append(or_(Pack.name.ilike(p, escape="\\"), Pack.code.ilike(p, escape="\\"), Pack.description.ilike(p, escape="\\")))
    if tag_ids:
        conds.append(_tag_filter(Pack.id, PackTag.__table__, tid, tag_ids, tags_mode))
    async with ctx.session() as s:
        total = await s.scalar(select(func.count()).select_from(Pack).where(*conds))
        packs = (await s.scalars(
            select(Pack).where(*conds).order_by(func.lower(Pack.name), Pack.id).limit(limit).offset(offset)
        )).all()
        return {"items": await _packs_payload(s, ctx, list(packs)), "total": int(total or 0), "limit": limit, "offset": offset}


async def create_pack(ctx: TenantContext, data: dict[str, Any]) -> dict[str, Any]:
    tid = ctx.tenant.id
    name = _name(data.get("name"))
    code = _code(data.get("code"))
    async with ctx.session() as s:
        lines = await _check_pack_items(s, tid, data.get("items") or [])
        p = Pack(
            tenant_id=tid, code=code, name=name, description=_opt_text(data.get("description")),
            price=parse_money(data["price"]), created_by=ctx.user.id,
        )
        s.add(p)
        await _flush(s, _pack_errors(code))
        await _set_pack_items(s, tid, p.id, lines)
        groups = _tag_groups(data.get("tags"))
        if groups:
            await tagsvc.replace(s, tid, "pack", p.id, await tagsvc.resolve(s, tid, groups))
        s.add(ctx.audit("catalog.pack_created", "pack", str(p.id), {"name": name, "code": code, "items": len(lines)}))
        return await _pack_detail(s, ctx, p.id)


async def update_pack(ctx: TenantContext, pack_id: UUID, changes: dict[str, Any]) -> dict[str, Any]:
    """`items`, si viene, reemplaza la lista completa."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        p = await _pack(s, tid, pack_id, lock=True)
        changed = []
        if "name" in changes and _name(changes["name"]) != p.name:
            p.name = _name(changes["name"])
            changed.append("name")
        if "code" in changes and _code(changes["code"]) != p.code:
            p.code = _code(changes["code"])
            changed.append("code")
        if "description" in changes and _opt_text(changes["description"]) != p.description:
            p.description = _opt_text(changes["description"])
            changed.append("description")
        if changes.get("price") is not None and parse_money(changes["price"]) != p.price:
            p.price = parse_money(changes["price"])
            changed.append("price")
        await _flush(s, _pack_errors(p.code))
        if changes.get("items") is not None:
            lines = await _check_pack_items(s, tid, changes["items"])
            current = {(pi.item_id, pi.quantity) for pi in (await s.scalars(
                select(PackItem).where(PackItem.tenant_id == tid, PackItem.pack_id == p.id)
            )).all()}
            if current != set(lines):
                await _set_pack_items(s, tid, p.id, lines)
                changed.append("items")
        groups = _tag_groups(changes.get("tags"))
        if groups:
            before = (await tagsvc.grouped(s, tid, "pack", [p.id]))[p.id]
            await tagsvc.replace(s, tid, "pack", p.id, await tagsvc.resolve(s, tid, groups))
            if (await tagsvc.grouped(s, tid, "pack", [p.id]))[p.id] != before:
                changed.append("tags")
        if changed and not {"name", "code", "description", "price"} & set(changed):
            await s.execute(Pack.__table__.update().where(Pack.id == p.id, Pack.tenant_id == tid).values(updated_at=func.now()))
        if changed:
            s.add(ctx.audit("catalog.pack_updated", "pack", str(p.id), {"name": p.name, "fields": sorted(changed)}))
        return await _pack_detail(s, ctx, p.id)


async def set_pack_status(ctx: TenantContext, pack_id: UUID, status: str) -> dict[str, Any]:
    """Desarchivar un pack exige que todos sus items estén activos (409 con cuáles no)."""
    tid = ctx.tenant.id
    async with ctx.session() as s:
        p = await _pack(s, tid, pack_id, lock=True)
        if status == "active" and p.status != "active":
            current = (await s.scalars(select(PackItem).where(PackItem.tenant_id == tid, PackItem.pack_id == p.id))).all()
            await _check_pack_items(s, tid, [{"item_id": pi.item_id, "quantity": pi.quantity} for pi in current])
        if p.status != status:
            p.status = status
            action = "catalog.pack_archived" if status == "archived" else "catalog.pack_unarchived"
            s.add(ctx.audit(action, "pack", str(p.id), {"name": p.name}))
        await s.flush()
        return await _pack_detail(s, ctx, p.id)



# ================================================== para otros módulos (reservas)
# Leen y bloquean elementos y packs dentro de la transacción del que llama (`s`), sin que ese
# módulo consulte las tablas del catálogo. Bloqueos siempre en orden de id: evita deadlocks.


@dataclass(frozen=True)
class ItemSnapshot:
    id: UUID
    code: str | None
    name: str
    status: str
    stock_quantity: int
    rental_price: Decimal


@dataclass(frozen=True)
class PackSnapshot:
    id: UUID
    code: str | None
    name: str
    status: str
    price: Decimal
    components: tuple[tuple[UUID, int], ...]  # (item_id, cantidad por pack), ordenados por item_id


LockMode = Literal["update", "key_share"] | None


def _locked(query, lock: LockMode):
    if lock == "update":
        return query.with_for_update()
    if lock == "key_share":  # lo que toma una FK al insertar: no deja borrar ni cambiar el id
        return query.with_for_update(read=True, key_share=True)
    return query


async def item_snapshots(
    s: AsyncSession, tenant_id: UUID, item_ids: Iterable[UUID], *, lock: LockMode = None,
) -> dict[UUID, ItemSnapshot]:
    """Los elementos pedidos que existen (de cualquier estado). `lock="update"`: FOR UPDATE, para
    serializar a quienes reservan stock de esos elementos."""
    ids = sorted(set(item_ids))
    if not ids:
        return {}
    rows = (await s.scalars(_locked(
        select(Item).where(Item.tenant_id == tenant_id, Item.id.in_(ids)).order_by(Item.id), lock,
    ))).all()
    return {
        it.id: ItemSnapshot(it.id, it.code, it.name, it.status, it.stock_quantity, it.rental_price) for it in rows
    }


async def pack_snapshots(
    s: AsyncSession, tenant_id: UUID, pack_ids: Iterable[UUID], *, lock: LockMode = None,
) -> dict[UUID, PackSnapshot]:
    """Los packs pedidos que existen, con sus componentes actuales."""
    ids = sorted(set(pack_ids))
    if not ids:
        return {}
    packs = (await s.scalars(_locked(
        select(Pack).where(Pack.tenant_id == tenant_id, Pack.id.in_(ids)).order_by(Pack.id), lock,
    ))).all()
    comps: dict[UUID, list[tuple[UUID, int]]] = {p.id: [] for p in packs}
    for pi in (await s.scalars(
        select(PackItem).where(PackItem.tenant_id == tenant_id, PackItem.pack_id.in_(ids)).order_by(PackItem.item_id)
    )).all():
        comps[pi.pack_id].append((pi.item_id, pi.quantity))
    return {p.id: PackSnapshot(p.id, p.code, p.name, p.status, p.price, tuple(comps[p.id])) for p in packs}


async def cover_keys(s: AsyncSession, tenant_id: UUID, kind: Literal["item", "pack"], ids: Iterable[UUID]) -> dict[UUID, str]:
    """Clave en el bucket de la miniatura de portada de cada elemento o pack que tiene foto."""
    return await imagesvc.cover_keys(s, tenant_id, kind, list(set(ids)))


async def ids_by_code(s: AsyncSession, tenant_id: UUID, kind: Literal["item", "pack"], codes: Iterable[str]) -> dict[str, UUID]:
    """Código → id de los elementos o packs que existen (los códigos no distinguen mayúsculas)."""
    model = Item if kind == "item" else Pack
    codes = list(set(codes))
    if not codes:
        return {}
    rows = await s.execute(select(model.code, model.id).where(model.tenant_id == tenant_id, model.code.in_(codes)))
    return {code: id_ for code, id_ in rows.all()}


async def item_ids_in_category(s: AsyncSession, tenant_id: UUID, category_id: UUID) -> list[UUID]:
    """Elementos (de cualquier estado) de la categoría y sus subcategorías. 404 si no existe."""
    await _category(s, tenant_id, category_id)
    cats = await descendant_ids(s, tenant_id, category_id)
    return list((await s.scalars(
        select(Item.id).where(Item.tenant_id == tenant_id, Item.category_id.in_(cats)).order_by(Item.id)
    )).all())


__all__ = [
    "BULK_MAX",
    "ITEM_SORTS",
    "ITEM_STATUSES",
    "RELATION_KINDS",
    "UNIT_STATUSES",
    "ItemFilters",
    "ItemSnapshot",
    "PackSnapshot",
    "add_relation",
    "after_lock",
    "bulk_update_items",
    "cover_keys",
    "create_category",
    "create_item",
    "create_pack",
    "create_unit",
    "delete_category",
    "delete_tag",
    "delete_unit",
    "descendant_ids",
    "get_item",
    "get_pack",
    "item_ids_in_category",
    "item_snapshots",
    "list_categories",
    "list_items",
    "list_packs",
    "list_tags",
    "list_units",
    "merge_tag",
    "money",
    "pack_snapshots",
    "parse_money",
    "remove_relation",
    "rename_tag",
    "set_item_status",
    "set_pack_status",
    "update_category",
    "update_item",
    "update_pack",
    "update_unit"
]
