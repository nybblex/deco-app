"""Catálogo de ejemplo para el negocio `demo`: `python -m app.cli seed-demo-catalog --tenant demo`.

Idempotente: crea solo lo que falta (categorías por nombre y nivel, items y packs por código,
relaciones y unidades si no existen) y nunca pisa lo que ya está, aunque se haya editado.
Todo en una transacción. Precios en USD, verosímiles para El Salvador.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import tenant_session
from app.core.errors import DomainError
from app.modules.catalog import tags as tagsvc
from app.modules.catalog.models import (
    Category,
    Item,
    ItemRelation,
    ItemUnit,
    Pack,
    PackItem,
)
from app.modules.platform import service as platform_service

DEMO_SLUG = "demo"


class SeedRefused(Exception):
    """El negocio no es `demo` y no se pasó --force."""


# (nombre, categoría padre)
CATEGORIES: Sequence[tuple[str, str | None]] = (
    ("Estructuras", None),
    ("Arcos", "Estructuras"),
    ("Pedestales y cilindros", "Estructuras"),
    ("Decoración", None),
    ("Esferas", "Decoración"),
    ("Números y letras", "Decoración"),
    ("Iluminación", None),
    ("Mobiliario", None),
    ("Textiles", None),
    ("Floreros y centros de mesa", None),
)


@dataclass(frozen=True)
class DemoItem:
    code: str
    name: str
    category: str
    price: str
    stock: int = 1
    size: str | None = None
    material: str | None = None
    replacement: str | None = None
    setup: int | None = None
    colors: tuple[str, ...] = ()
    styles: tuple[str, ...] = ()
    themes: tuple[str, ...] = ()
    units: tuple[tuple[str, str], ...] = ()  # (código, estado): con unidades, el stock sale de acá
    description: str | None = None


ITEMS: Sequence[DemoItem] = (
    DemoItem("ARC-001", "Arco circular dorado 2 m", "Arcos", "35.00", 3, "2 m", "Metal", "180.00", 30,
             ("Dorado",), ("Moderno", "Glam"), ("Boda", "Quince años")),
    DemoItem("ARC-002", "Arco hexagonal blanco 2.2 m", "Arcos", "40.00", 2, "2.2 m", "Metal", "200.00", 30,
             ("Blanco",), ("Moderno", "Minimalista"), ("Boda",)),
    DemoItem("ARC-003", "Arco orgánico para globos 3 m", "Arcos", "25.00", 4, "3 m", "Varilla de PVC", "60.00", 45,
             ("Blanco",), ("Boho",), ("Baby shower", "Cumpleaños")),
    DemoItem("PAN-001", "Panel de madera blanco 2 × 2 m", "Estructuras", "30.00", 3, "2 × 2 m", "Madera", "150.00", 20,
             ("Blanco",), ("Minimalista",), ("Cumpleaños", "Boda")),
    DemoItem("FLO-010", "Pared de flores artificiales 2 × 2 m", "Estructuras", "60.00", 2, "2 × 2 m", "Tela y flores",
             "320.00", 40, ("Rosa", "Blanco"), ("Romántico",), ("Boda", "Quince años")),
    DemoItem("CIL-001", "Set de cilindros blancos (3 piezas)", "Pedestales y cilindros", "30.00", 4,
             "60/80/100 cm", "MDF lacado", "140.00", 15, ("Blanco",), ("Moderno",), ("Cumpleaños", "Baby shower")),
    DemoItem("CIL-002", "Cilindro dorado 80 cm", "Pedestales y cilindros", "12.00", 6, "80 cm", "Metal",
             "70.00", 5, ("Dorado",), ("Glam",), ("Boda",)),
    DemoItem("PED-001", "Pedestal acrílico transparente 60 cm", "Pedestales y cilindros", "10.00", 8, "60 cm",
             "Acrílico", "45.00", 5, ("Transparente",), ("Minimalista",), ("Baby shower", "Boda")),
    DemoItem("PED-002", "Pedestal de mármol blanco 1 m", "Pedestales y cilindros", "25.00", 0, "1 m", "Mármol",
             "250.00", 10, ("Blanco",), ("Clásico",), ("Boda",),
             units=(("PED-002-A", "available"), ("PED-002-B", "available"), ("PED-002-C", "maintenance")),
             description="Pieza delicada: se transporta en caja acolchada."),
    DemoItem("ESF-R40", "Esfera metálica rosa 40 cm", "Esferas", "6.00", 12, "40 cm", "Metal", "25.00", 2,
             ("Rosa",), ("Glam",), ("Quince años", "Cumpleaños")),
    DemoItem("ESF-R25", "Esfera metálica rosa 25 cm", "Esferas", "4.00", 20, "25 cm", "Metal", "15.00", 2,
             ("Rosa",), ("Glam",), ("Quince años", "Cumpleaños")),
    DemoItem("ESF-D40", "Esfera metálica dorada 40 cm", "Esferas", "6.00", 12, "40 cm", "Metal", "25.00", 2,
             ("Dorado",), ("Glam",), ("Boda", "Quince años")),
    DemoItem("ESF-P40", "Esfera metálica plateada 40 cm", "Esferas", "6.00", 10, "40 cm", "Metal", "25.00", 2,
             ("Plateado",), ("Moderno",), ("Boda",)),
    DemoItem("ESF-A30", "Esfera metálica azul 30 cm", "Esferas", "5.00", 10, "30 cm", "Metal", "20.00", 2,
             ("Azul",), ("Moderno",), ("Baby shower",)),
    DemoItem("NUM-001", "Número marquesina con luz LED 1 m", "Números y letras", "15.00", 10, "1 m", "MDF y LED",
             "90.00", 10, ("Blanco",), ("Vintage",), ("Cumpleaños", "Quince años"),
             description="Del 0 al 9; se alquila por número."),
    DemoItem("LET-001", "Letras gigantes «LOVE» con luz", "Números y letras", "45.00", 1, "1.2 m", "MDF y LED",
             "350.00", 15, ("Blanco",), ("Romántico",), ("Boda",)),
    DemoItem("NEO-001", "Neón «Happy Birthday» rosa", "Iluminación", "30.00", 0, "90 × 40 cm", "Acrílico y LED",
             "220.00", 10, ("Rosa",), ("Moderno",), ("Cumpleaños",),
             units=(("NEO-001-A", "available"), ("NEO-001-B", "available"))),
    DemoItem("NEO-002", "Neón «Mr & Mrs» blanco cálido", "Iluminación", "30.00", 1, "80 × 35 cm",
             "Acrílico y LED", "200.00", 10, ("Blanco",), ("Moderno", "Romántico"), ("Boda",)),
    DemoItem("ILU-001", "Guirnalda de luces cálidas 10 m", "Iluminación", "8.00", 10, "10 m", "Cable y LED",
             "18.00", 20, ("Blanco",), ("Boho", "Rústico"), ("Boda", "Cumpleaños")),
    DemoItem("ILU-002", "Candelabro de cristal 5 brazos", "Iluminación", "12.00", 6, "70 cm", "Vidrio",
             "60.00", 5, ("Transparente",), ("Clásico",), ("Boda",)),
    DemoItem("MES-001", "Mesa imperial de madera 2.4 m", "Mobiliario", "45.00", 4, "2.4 × 1 m", "Madera",
             "400.00", 20, ("Natural",), ("Rústico",), ("Boda",)),
    DemoItem("MES-002", "Mesa de postres con frente de espejo", "Mobiliario", "50.00", 2, "1.8 m", "Madera y espejo",
             "380.00", 20, ("Plateado",), ("Glam",), ("Cumpleaños", "Quince años")),
    DemoItem("MES-003", "Mesa cocktail alta blanca", "Mobiliario", "12.00", 10, "1.1 m", "Metal", "80.00", 5,
             ("Blanco",), ("Moderno",), ("Corporativo",)),
    DemoItem("SIL-001", "Silla Tiffany dorada", "Mobiliario", "2.50", 80, None, "Resina", "35.00", 1,
             ("Dorado",), ("Clásico",), ("Boda", "Quince años")),
    DemoItem("SIL-002", "Sillón Luis XV blanco", "Mobiliario", "40.00", 2, None, "Madera tapizada", "450.00", 10,
             ("Blanco",), ("Clásico",), ("Boda",)),
    DemoItem("TEL-001", "Tela de gasa blanca 6 m", "Textiles", "5.00", 20, "6 m", "Gasa", "15.00", 10,
             ("Blanco",), ("Romántico",), ("Boda", "Baby shower")),
    DemoItem("TEL-002", "Mantel de lino beige redondo", "Textiles", "4.00", 30, "Ø 3 m", "Lino", "25.00", 3,
             ("Beige",), ("Rústico",), ("Boda",)),
    DemoItem("TEL-003", "Camino de mesa de terciopelo verde", "Textiles", "3.00", 15, "3 m", "Terciopelo",
             "12.00", 2, ("Verde",), ("Glam",), ("Boda", "Navidad")),
    DemoItem("ALF-001", "Alfombra persa 2 × 3 m", "Textiles", "25.00", 3, "2 × 3 m", "Lana", "300.00", 10,
             ("Rojo",), ("Vintage", "Boho"), ("Boda",)),
    DemoItem("ALF-002", "Alfombra de yute redonda 2 m", "Textiles", "20.00", 2, "Ø 2 m", "Yute", "120.00", 5,
             ("Natural",), ("Boho", "Rústico"), ("Baby shower", "Boda")),
    DemoItem("JAR-001", "Jarrón de vidrio alto 60 cm", "Floreros y centros de mesa", "3.50", 24, "60 cm", "Vidrio",
             "15.00", 2, ("Transparente",), ("Minimalista",), ("Boda",)),
    DemoItem("JAR-002", "Jarrón dorado tipo copa", "Floreros y centros de mesa", "4.50", 12, "40 cm", "Metal",
             "22.00", 2, ("Dorado",), ("Glam", "Clásico"), ("Boda", "Quince años")),
    DemoItem("JAR-003", "Centro de mesa de flores artificiales rosas", "Floreros y centros de mesa", "8.00", 15,
             "35 cm", "Flores artificiales", "30.00", 3, ("Rosa",), ("Romántico",), ("Quince años", "Baby shower")),
)

# (código, código relacionado, tipo, nota)
RELATIONS: Sequence[tuple[str, str, str, str | None]] = (
    ("ESF-R40", "ESF-R25", "goes_with", "Combinar tamaños para dar profundidad"),
    ("ESF-R40", "CIL-001", "goes_with", None),
    ("MES-001", "TEL-003", "goes_with", None),
    ("MES-002", "JAR-003", "goes_with", None),
    ("NEO-001", "PAN-001", "requires", "El neón se cuelga del panel"),
    ("NEO-002", "PAN-001", "requires", "El neón se cuelga del panel"),
    ("ESF-D40", "ESF-P40", "substitutes", None),
    ("ARC-001", "ARC-002", "substitutes", None),
)

# (código, nombre, precio, descripción, [(código de item, cantidad)], temáticas)
PACKS: Sequence[tuple[str, str, str, str, Sequence[tuple[str, int]], tuple[str, ...]]] = (
    ("PK-BODA", "Pack boda clásica", "180.00", "Arco, mesa imperial y ambientación para 20 invitados.",
     (("ARC-002", 1), ("MES-001", 2), ("SIL-001", 20), ("TEL-003", 2), ("JAR-002", 8)), ("Boda",)),
    ("PK-CUMPLE", "Pack cumpleaños neón", "120.00", "Panel con neón, esferas y mesa de postres.",
     (("NEO-001", 1), ("PAN-001", 1), ("ESF-R40", 6), ("ESF-R25", 6), ("CIL-001", 1), ("MES-002", 1)),
     ("Cumpleaños",)),
    ("PK-BABY", "Pack baby shower", "85.00", "Arco orgánico, esferas azules y pedestales.",
     (("ARC-003", 1), ("ESF-A30", 8), ("PED-001", 3), ("TEL-001", 2)), ("Baby shower",)),
)


async def _category_id(s: AsyncSession, tenant_id: UUID, name: str, parent_id: UUID | None) -> UUID | None:
    parent = Category.parent_id.is_(None) if parent_id is None else Category.parent_id == parent_id
    return await s.scalar(
        select(Category.id).where(Category.tenant_id == tenant_id, parent, func.lower(Category.name) == name.lower())
    )


async def _seed(s: AsyncSession, tenant_id: UUID) -> dict[str, int]:
    created = {"categories": 0, "items": 0, "units": 0, "relations": 0, "packs": 0}

    cats: dict[str, UUID] = {}
    for position, (name, parent) in enumerate(CATEGORIES):
        parent_id = cats[parent] if parent else None
        cid = await _category_id(s, tenant_id, name, parent_id)
        if cid is None:
            c = Category(tenant_id=tenant_id, parent_id=parent_id, name=name, position=position)
            s.add(c)
            await s.flush()
            cid = c.id
            created["categories"] += 1
        cats[name] = cid

    items: dict[str, UUID] = {}
    for d in ITEMS:
        iid = await s.scalar(select(Item.id).where(Item.tenant_id == tenant_id, Item.code == d.code))
        if iid is None:
            it = Item(
                tenant_id=tenant_id, code=d.code, name=d.name, description=d.description, category_id=cats[d.category],
                size_label=d.size, material=d.material, stock_quantity=len([u for u in d.units if u[1] != "retired"])
                if d.units else d.stock, track_units=bool(d.units), rental_price=Decimal(d.price),
                replacement_cost=Decimal(d.replacement) if d.replacement else None, setup_minutes=d.setup,
            )
            s.add(it)
            await s.flush()
            iid = it.id
            created["items"] += 1
            resolved = await tagsvc.resolve(s, tenant_id, {"color": d.colors, "style": d.styles, "theme": d.themes})
            await tagsvc.add(s, tenant_id, "item", [iid], [t for ts in resolved.values() for t in ts])
            for code, status in d.units:
                s.add(ItemUnit(tenant_id=tenant_id, item_id=iid, code=code, status=status))
                created["units"] += 1
        items[d.code] = iid

    for a, b, kind, note in RELATIONS:
        rows = [{"tenant_id": tenant_id, "item_id": items[a], "related_item_id": items[b], "kind": kind, "note": note}]
        if kind == "goes_with":
            rows.append({**rows[0], "item_id": items[b], "related_item_id": items[a]})
        r = await s.execute(
            insert(ItemRelation).values(rows).on_conflict_do_nothing().returning(ItemRelation.item_id)
        )
        created["relations"] += 1 if r.all() else 0

    # Un pack no lleva items archivados (regla del servicio): si alguien archivó uno, queda afuera.
    archived = set((await s.scalars(
        select(Item.id).where(Item.tenant_id == tenant_id, Item.id.in_(items.values()), Item.status != "active")
    )).all())
    for code, name, price, description, lines, themes in PACKS:
        active_lines = [(c, q) for c, q in lines if items[c] not in archived]
        if not active_lines or await s.scalar(select(Pack.id).where(Pack.tenant_id == tenant_id, Pack.code == code)):
            continue
        p = Pack(tenant_id=tenant_id, code=code, name=name, price=Decimal(price), description=description)
        s.add(p)
        await s.flush()
        await s.execute(insert(PackItem).values([
            {"tenant_id": tenant_id, "pack_id": p.id, "item_id": items[c], "quantity": q} for c, q in active_lines
        ]))
        resolved = await tagsvc.resolve(s, tenant_id, {"theme": themes})
        await tagsvc.add(s, tenant_id, "pack", [p.id], resolved["theme"])
        created["packs"] += 1
    return created


async def seed_demo_catalog(slug: str, force: bool = False) -> dict[str, Any]:
    """Siembra el catálogo de ejemplo. Se niega (SeedRefused) si el negocio no es `demo`, salvo
    `force`. Devuelve lo que creó (todo en 0 si ya estaba)."""
    tenant = await platform_service.get_tenant_by_slug(slug)
    if tenant is None:
        raise DomainError("platform.tenant_not_found", {"slug": slug}, status_code=404)
    if tenant.slug != DEMO_SLUG and not force:
        raise SeedRefused(tenant.slug)
    async with tenant_session(tenant.id) as s:
        created = await _seed(s, tenant.id)
        if any(created.values()):
            s.add(platform_service.audit_entry(
                tenant_id=tenant.id, action="catalog.demo_seeded", entity="catalog", data=created,
            ))
    return {"tenant": tenant.slug, **created}
