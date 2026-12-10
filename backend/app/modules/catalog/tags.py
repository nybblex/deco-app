"""Etiquetas libres por negocio (colores, estilos, temáticas y etiquetas sueltas).

- `name` es como lo escribió el usuario (con los espacios colapsados).
- `normalized_name`: minúsculas, sin acentos y con los espacios colapsados. "Rosa", "rosa",
  " rósa " son la misma etiqueta: UNIQUE (tenant_id, kind, normalized_name).
- Los endpoints de items y packs reciben etiquetas por nombre, agrupadas por tipo
  (`colors`, `styles`, `themes`, `tags`): se reutilizan las existentes y se crean las que faltan.
"""

import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import Table, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.modules.catalog.models import ItemTag, PackTag, Tag

TAG_KINDS = ("color", "style", "theme", "tag")  # = migración 0005
# Nombre del grupo en la API → kind en la base.
GROUPS = {"colors": "color", "styles": "style", "themes": "theme", "tags": "tag"}
KIND_GROUP = {v: k for k, v in GROUPS.items()}
TAG_NAME_MAX = 60


def clean_name(name: str) -> str:
    return " ".join((name or "").split())


def normalize(name: str) -> str:
    """Minúsculas, sin acentos (NFKD sin marcas combinantes) y espacios colapsados."""
    decomposed = unicodedata.normalize("NFKD", clean_name(name).casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def validate_tag_name(name: str) -> str:
    cleaned = clean_name(name)
    if not cleaned or len(cleaned) > TAG_NAME_MAX or not normalize(cleaned):
        raise DomainError("catalog.tag_name_invalid", {"max": TAG_NAME_MAX})
    return cleaned


def tag_ref(t: Tag) -> dict[str, Any]:
    return {"id": str(t.id), "name": t.name}


def empty_groups() -> dict[str, list]:
    return {group: [] for group in GROUPS}


async def resolve(s: AsyncSession, tenant_id: UUID, by_kind: Mapping[str, Iterable[str]]) -> dict[str, list[Tag]]:
    """Etiquetas por nombre → filas de `tags` (creando las que faltan). Sin duplicados por tipo,
    en el orden en que llegaron."""
    wanted: dict[str, dict[str, str]] = {}  # kind → normalizado → nombre
    for kind, names in by_kind.items():
        bucket = wanted.setdefault(kind, {})
        for raw in names:
            name = validate_tag_name(raw)
            bucket.setdefault(normalize(name), name)
    rows = [
        {"tenant_id": tenant_id, "kind": kind, "name": name, "normalized_name": norm}
        for kind, bucket in wanted.items() for norm, name in bucket.items()
    ]
    if not rows:
        return {kind: [] for kind in by_kind}
    # ON CONFLICT DO NOTHING: si otra transacción la creó en paralelo, se reutiliza.
    await s.execute(insert(Tag).values(rows).on_conflict_do_nothing(constraint="tags_kind_normalized_name_key"))
    found: dict[tuple[str, str], Tag] = {}
    for kind, bucket in wanted.items():
        if bucket:
            for t in await s.scalars(
                select(Tag).where(Tag.tenant_id == tenant_id, Tag.kind == kind, Tag.normalized_name.in_(bucket))
            ):
                found[(t.kind, t.normalized_name)] = t
    return {kind: [found[(kind, norm)] for norm in wanted.get(kind, {})] for kind in by_kind}


async def find_existing(s: AsyncSession, tenant_id: UUID, by_kind: Mapping[str, Iterable[str]]) -> list[Tag]:
    """Etiquetas que ya existen con esos nombres (sin crear ninguna)."""
    out: list[Tag] = []
    for kind, names in by_kind.items():
        norms = {normalize(n) for n in names if normalize(n)}
        if norms:
            out += (await s.scalars(
                select(Tag).where(Tag.tenant_id == tenant_id, Tag.kind == kind, Tag.normalized_name.in_(norms))
            )).all()
    return out


def _assoc(owner: str) -> tuple[Table, str]:
    if owner == "item":
        return ItemTag.__table__, "item_id"
    return PackTag.__table__, "pack_id"


async def replace(s: AsyncSession, tenant_id: UUID, owner: str, owner_id: UUID, tags: Mapping[str, list[Tag]]) -> None:
    """Reemplaza las etiquetas de un item o pack, solo de los tipos de `tags`."""
    table, col = _assoc(owner)
    kinds = list(tags)
    if not kinds:
        return
    await s.execute(
        delete(table).where(
            table.c.tenant_id == tenant_id, table.c[col] == owner_id,
            table.c.tag_id.in_(select(Tag.id).where(Tag.tenant_id == tenant_id, Tag.kind.in_(kinds))),
        )
    )
    await add(s, tenant_id, owner, [owner_id], [t for ts in tags.values() for t in ts])


async def add(s: AsyncSession, tenant_id: UUID, owner: str, owner_ids: list[UUID], tags: list[Tag]) -> None:
    table, col = _assoc(owner)
    rows = [{"tenant_id": tenant_id, col: oid, "tag_id": t.id} for oid in owner_ids for t in tags]
    if rows:
        await s.execute(insert(table).values(rows).on_conflict_do_nothing())


async def remove(s: AsyncSession, tenant_id: UUID, owner: str, owner_ids: list[UUID], tags: list[Tag]) -> None:
    table, col = _assoc(owner)
    if owner_ids and tags:
        await s.execute(
            delete(table).where(
                table.c.tenant_id == tenant_id, table.c[col].in_(owner_ids),
                table.c.tag_id.in_([t.id for t in tags]),
            )
        )


async def grouped(s: AsyncSession, tenant_id: UUID, owner: str, owner_ids: list[UUID]) -> dict[UUID, dict[str, list]]:
    """Etiquetas de cada item o pack, por grupo (`colors`, ...) y ordenadas por nombre."""
    table, col = _assoc(owner)
    out = {oid: empty_groups() for oid in owner_ids}
    if not owner_ids:
        return out
    rows = await s.execute(
        select(table.c[col], Tag).join(Tag, Tag.id == table.c.tag_id)
        .where(table.c.tenant_id == tenant_id, table.c[col].in_(owner_ids))
        .order_by(Tag.normalized_name)
    )
    for oid, t in rows:
        out[oid][KIND_GROUP[t.kind]].append(tag_ref(t))
    return out
