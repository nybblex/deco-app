"""RLS y FKs compuestas de TODAS las tablas del catálogo, como app_rw (la app)."""

import importlib.util

import psycopg
import pytest
from app.modules.catalog import service, tags
from catalog_helpers import admin, app_rw, set_ctx, world  # noqa: F401
from conftest import BACKEND

MIGRATION = BACKEND / "migrations" / "versions" / "0005_catalog.py"


def _migration():
    spec = importlib.util.spec_from_file_location("m0005", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_listas_de_la_migracion_coinciden_con_el_servicio():
    m = _migration()
    assert m.TAG_KINDS == tags.TAG_KINDS
    assert m.ITEM_STATUSES == service.ITEM_STATUSES
    assert m.UNIT_STATUSES == service.UNIT_STATUSES
    assert m.RELATION_KINDS == service.RELATION_KINDS


TABLES = _migration().TABLES


async def _catalogo(w, slug: str, sufijo: str) -> None:
    """Una fila (al menos) en cada tabla del catálogo del negocio."""
    cat = await w.as_("owner@x.test" if slug == "tenant-a" else "owner-b@x.test", slug)
    c = await cat.category(f"Cat {sufijo}")
    a = await cat.item(f"Item {sufijo}", category_id=c["id"], tags={"colors": ["Rosa"]}, track_units=True)
    b = await cat.item(f"Otro {sufijo}")
    await cat.post(f"/items/{a['id']}/units", {"code": "U1"})
    await cat.post(f"/items/{a['id']}/relations", {"related_item_id": b["id"], "kind": "goes_with"})
    await cat.pack(f"Pack {sufijo}", [(a["id"], 1)], tags={"themes": ["Boda"]})


@pytest.fixture()
async def dos_catalogos(world):  # noqa: F811
    await _catalogo(world, "tenant-a", "A")
    await _catalogo(world, "tenant-b", "B")
    return world


@pytest.mark.parametrize("table", TABLES)
async def test_aislamiento_por_tabla(dos_catalogos, table):
    w = dos_catalogos
    a, b = w.ids["a"], w.ids["b"]
    with admin(w.pg) as c:
        total_a = c.execute(f"SELECT count(*) FROM catalog.{table} WHERE tenant_id = %s", (a,)).fetchone()[0]
    assert total_a > 0, table
    with app_rw(w.pg) as c:
        set_ctx(c, tenant_id=b)
        assert c.execute(f"SELECT count(*) FROM catalog.{table} WHERE tenant_id = %s", (a,)).fetchone()[0] == 0
        assert c.execute(f"SELECT count(*) FROM catalog.{table} WHERE tenant_id <> %s", (b,)).fetchone()[0] == 0
        set_ctx(c, tenant_id=a)
        assert c.execute(f"SELECT count(*) FROM catalog.{table}").fetchone()[0] == total_a
        set_ctx(c)
        assert c.execute(f"SELECT count(*) FROM catalog.{table}").fetchone()[0] == 0
        # Ni modificar ni borrar lo de otro negocio
        set_ctx(c, tenant_id=b)
        assert c.execute(f"DELETE FROM catalog.{table} WHERE tenant_id = %s", (a,)).rowcount == 0


def _ids(c, table: str, tenant_id, col: str = "id"):
    return c.execute(f"SELECT {col} FROM catalog.{table} WHERE tenant_id = %s LIMIT 1", (tenant_id,)).fetchone()[0]


# (descripción, SQL con %(a)s = tenant A y referencias de B)
CROSS_TENANT = [
    ("item con categoría de B",
     "INSERT INTO catalog.items (tenant_id, name, rental_price, category_id) VALUES (%(a)s, 'x', 1, %(cat_b)s)"),
    ("subcategoría con padre de B",
     "INSERT INTO catalog.categories (tenant_id, name, parent_id) VALUES (%(a)s, 'x', %(cat_b)s)"),
    ("item_tags con etiqueta de B",
     "INSERT INTO catalog.item_tags (tenant_id, item_id, tag_id) VALUES (%(a)s, %(item_a)s, %(tag_b)s)"),
    ("item_tags con item de B",
     "INSERT INTO catalog.item_tags (tenant_id, item_id, tag_id) VALUES (%(a)s, %(item_b)s, %(tag_a)s)"),
    ("pack_tags con etiqueta de B",
     "INSERT INTO catalog.pack_tags (tenant_id, pack_id, tag_id) VALUES (%(a)s, %(pack_a)s, %(tag_b)s)"),
    ("pack_items con item de B",
     "INSERT INTO catalog.pack_items (tenant_id, pack_id, item_id, quantity) VALUES (%(a)s, %(pack_a)s, %(item_b)s, 1)"),
    ("pack_items con pack de B",
     "INSERT INTO catalog.pack_items (tenant_id, pack_id, item_id, quantity) VALUES (%(a)s, %(pack_b)s, %(item_a)s, 1)"),
    ("relación con item de B",
     ("INSERT INTO catalog.item_relations (tenant_id, item_id, related_item_id, kind)"
      " VALUES (%(a)s, %(item_a)s, %(item_b)s, 'requires')")),
    ("unidad de un item de B",
     "INSERT INTO catalog.item_units (tenant_id, item_id, code) VALUES (%(a)s, %(item_b)s, 'X')"),
]


@pytest.mark.parametrize(("desc", "sql"), CROSS_TENANT, ids=[d for d, _ in CROSS_TENANT])
async def test_fk_compuesta_impide_referenciar_otro_negocio(dos_catalogos, desc, sql):
    """Falla en la base aunque el servicio se equivoque: como la app con el contexto de A, y
    también como superusuario (sin RLS de por medio)."""
    w = dos_catalogos
    a, b = w.ids["a"], w.ids["b"]
    with admin(w.pg) as c:
        params = {
            "a": a, "cat_b": _ids(c, "categories", b), "tag_a": _ids(c, "tags", a), "tag_b": _ids(c, "tags", b),
            "item_a": _ids(c, "items", a), "item_b": _ids(c, "items", b),
            "pack_a": _ids(c, "packs", a), "pack_b": _ids(c, "packs", b),
        }
    with app_rw(w.pg) as c:
        set_ctx(c, tenant_id=a)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            c.execute(sql, params)
    with admin(w.pg) as c, pytest.raises(psycopg.errors.ForeignKeyViolation):
        c.execute(sql, params)


async def test_no_se_inserta_en_otro_negocio(dos_catalogos):
    w = dos_catalogos
    with app_rw(w.pg) as c:
        set_ctx(c, tenant_id=w.ids["a"])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("INSERT INTO catalog.tags (tenant_id, kind, name, normalized_name) VALUES (%s, 'tag', 'x', 'x')",
                      (w.ids["b"],))


async def test_item_en_un_pack_no_se_puede_borrar(dos_catalogos):
    w = dos_catalogos
    with app_rw(w.pg) as c:
        set_ctx(c, tenant_id=w.ids["a"])
        (item_id,) = c.execute("SELECT item_id FROM catalog.pack_items LIMIT 1").fetchone()
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            c.execute("DELETE FROM catalog.items WHERE id = %s", (item_id,))


async def test_checks_de_la_base(dos_catalogos):
    w = dos_catalogos
    a = w.ids["a"]
    for sql in (
        "INSERT INTO catalog.items (tenant_id, name, rental_price) VALUES (%(a)s, 'x', -1)",
        "INSERT INTO catalog.items (tenant_id, name, rental_price, stock_quantity) VALUES (%(a)s, 'x', 1, -1)",
        "INSERT INTO catalog.items (tenant_id, name, rental_price, status) VALUES (%(a)s, 'x', 1, 'borrado')",
        "INSERT INTO catalog.items (tenant_id, name, rental_price) VALUES (%(a)s, '  ', 1)",
        "INSERT INTO catalog.tags (tenant_id, kind, name, normalized_name) VALUES (%(a)s, 'material', 'x', 'x')",
        "INSERT INTO catalog.packs (tenant_id, name, price) VALUES (%(a)s, 'x', -0.01)",
        "UPDATE catalog.pack_items SET quantity = 0",
        "UPDATE catalog.item_relations SET related_item_id = item_id",
        "UPDATE catalog.item_units SET status = 'perdida'",
    ):
        with admin(w.pg) as c, pytest.raises(psycopg.errors.CheckViolation):
            c.execute(sql, {"a": a})
