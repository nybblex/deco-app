"""Permisos por rol, auditoría "vía rol de plataforma" y el seed de ejemplo."""

import os
import subprocess
import sys

import pytest
from catalog_helpers import admin, world  # noqa: F401
from conftest import BACKEND

ZERO = "00000000-0000-0000-0000-000000000000"


def _writes(item_id: str, pack_id: str, cat_id: str, tag_id: str) -> list[tuple[str, str, dict | None]]:
    """Una escritura por endpoint (con datos que, con permiso, darían 2xx o un error de dominio)."""
    return [
        ("POST", "/categories", {"name": "Nueva"}),
        ("PATCH", f"/categories/{cat_id}", {"name": "Otra"}),
        ("DELETE", f"/categories/{ZERO}", None),
        ("PATCH", f"/tags/{tag_id}", {"name": "Otra"}),
        ("POST", f"/tags/{tag_id}/merge", {"into_tag_id": ZERO}),
        ("DELETE", f"/tags/{ZERO}", None),
        ("POST", "/items", {"name": "X", "rental_price": "1.00"}),
        ("PATCH", f"/items/{item_id}", {"notes": "x"}),
        ("PATCH", "/items/bulk", {"item_ids": [item_id], "set": {"rental_price": "2.00"}}),
        ("POST", f"/items/{item_id}/archive", None),
        ("POST", f"/items/{item_id}/unarchive", None),
        ("POST", f"/items/{item_id}/units", {"code": "U"}),
        ("PATCH", f"/items/{item_id}/units/{ZERO}", {"notes": "x"}),
        ("DELETE", f"/items/{item_id}/units/{ZERO}", None),
        ("POST", f"/items/{item_id}/relations", {"related_item_id": ZERO, "kind": "requires"}),
        ("DELETE", f"/items/{item_id}/relations/{ZERO}/requires", None),
        ("POST", "/packs", {"name": "P", "price": "1.00", "items": [{"item_id": item_id}]}),
        ("PATCH", f"/packs/{pack_id}", {"name": "Q"}),
        ("POST", f"/packs/{pack_id}/archive", None),
        ("POST", f"/packs/{pack_id}/unarchive", None),
    ]


@pytest.fixture()
async def datos(world):  # noqa: F811
    owner = await world.as_("owner@x.test")
    cat = await owner.category("Cat")
    item = await owner.item("Item", tags={"colors": ["Rosa"]})
    pack = await owner.pack("Pack", [(item["id"], 1)])
    return {"item": item["id"], "pack": pack["id"], "cat": cat["id"], "tag": item["tags"]["colors"][0]["id"]}


@pytest.mark.parametrize("role", ["seller", "logistics"])
async def test_seller_y_logistics_leen_pero_no_escriben(world, datos, role):  # noqa: F811
    cat = await world.as_(f"{role}@x.test")
    assert (await cat.get("/items"))["total"] == 1
    await cat.get(f"/items/{datos['item']}")
    await cat.get("/categories")
    await cat.get("/tags")
    await cat.get("/packs")
    await cat.get(f"/packs/{datos['pack']}")
    for method, path, body in _writes(datos["item"], datos["pack"], datos["cat"], datos["tag"]):
        await cat.error(method, path, 403, "auth.forbidden", json=body)


@pytest.mark.parametrize("email", ["manager@x.test", "owner@x.test", "admin@x.test", "superadmin@x.test"])
async def test_escriben_manager_owner_y_plataforma(world, datos, email):  # noqa: F811
    cat = await world.as_(email)
    for method, path, body in _writes(datos["item"], datos["pack"], datos["cat"], datos["tag"]):
        r = await cat.req(method, path, json=body)
        assert r.status_code != 403, (method, path, r.text)
        assert r.status_code < 500, (method, path, r.text)


async def test_sin_acceso_al_negocio_es_404(world, datos):  # noqa: F811
    other = await world.as_("owner-b@x.test", "tenant-a")
    await other.error("GET", "/items", 404, "platform.tenant_not_found")
    anon = await world.make_client()
    r = await anon.get("/api/tenants/tenant-a/catalog/items")
    assert (r.status_code, r.json()["error"]["code"]) == (401, "auth.not_authenticated")


async def test_admin_via_rol_de_plataforma_queda_auditado(world):  # noqa: F811
    cat = await world.as_("admin@x.test")
    it = await cat.item("Desde plataforma")
    owner = await world.as_("owner@x.test")
    await owner.patch(f"/items/{it['id']}", {"notes": "x"})
    with admin(world.pg) as c:
        rows = c.execute(
            "SELECT a.action, a.actor_user_id, a.actor_platform_role, a.tenant_id FROM platform.audit_log a"
            " WHERE a.action LIKE 'catalog.%' ORDER BY a.id"
        ).fetchall()
    assert rows == [
        ("catalog.item_created", world.ids["admin"], "admin", world.ids["a"]),
        ("catalog.item_updated", world.ids["owner"], None, world.ids["a"]),
    ]


# ---------------------------------------------------------------------------- seed


def _cli(*args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HATCHET_CLIENT_TOKEN"}
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *args], cwd=BACKEND, env=env, capture_output=True, text=True,
        timeout=120, check=False,
    )


def _counts(pg) -> dict[str, int]:
    with admin(pg) as c:
        return {
            t: c.execute(f"SELECT count(*) FROM catalog.{t}").fetchone()[0]
            for t in ("categories", "tags", "items", "item_tags", "item_units", "item_relations", "packs", "pack_items")
        }


async def test_seed_idempotente(world):  # noqa: F811
    with admin(world.pg) as c:
        c.execute("UPDATE platform.tenants SET slug = 'demo' WHERE slug = 'tenant-a'")
    p = _cli("seed-demo-catalog", "--tenant", "demo")
    assert p.returncode == 0, p.stderr
    assert p.stdout.startswith("Seeded demo catalog for tenant demo: created 10 categories, 33 items, 5 units")
    first = _counts(world.pg)
    assert first["items"] >= 30 and first["packs"] == 3 and first["categories"] >= 6
    with admin(world.pg) as c:
        tracked = c.execute(
            "SELECT code, stock_quantity FROM catalog.items WHERE track_units ORDER BY code"
        ).fetchall()
        sub = c.execute("SELECT count(*) FROM catalog.categories WHERE parent_id IS NOT NULL").fetchone()[0]
    assert tracked == [("NEO-001", 2), ("PED-002", 3)]
    assert sub >= 2

    # Lo editado a mano no se pisa; lo borrado se vuelve a crear.
    with admin(world.pg) as c:
        c.execute("UPDATE catalog.items SET rental_price = 99 WHERE code = 'ARC-001'")
        c.execute("DELETE FROM catalog.item_relations WHERE kind = 'requires'")
    p = _cli("seed-demo-catalog", "--tenant", "demo")
    assert p.returncode == 0, p.stderr
    assert "created 0 categories, 0 items, 0 units, 2 relations, 0 packs" in p.stdout
    p = _cli("seed-demo-catalog", "--tenant", "demo")
    assert p.stdout.strip() == "Demo catalog for tenant demo is already complete: nothing to do"
    assert _counts(world.pg) == first
    with admin(world.pg) as c:
        assert c.execute("SELECT rental_price FROM catalog.items WHERE code = 'ARC-001'").fetchone()[0] == 99
        assert c.execute(
            "SELECT count(*) FROM platform.audit_log WHERE action = 'catalog.demo_seeded'"
        ).fetchone()[0] == 2

    # Y la API lo lee bien
    cat = await world.as_("seller@x.test", "demo")
    page = await cat.get("/items", params={"q": "esfera", "limit": 100})
    assert page["total"] >= 5
    packs = await cat.get("/packs")
    assert {p["code"] for p in packs["items"]} == {"PK-BODA", "PK-CUMPLE", "PK-BABY"}


async def test_seed_se_niega_fuera_de_demo(world):  # noqa: F811
    p = _cli("seed-demo-catalog", "--tenant", "tenant-a")
    assert p.returncode == 1
    assert p.stderr.strip() == "error: tenant tenant-a is not `demo`; pass --force to seed it anyway"
    assert _counts(world.pg)["items"] == 0
    p = _cli("seed-demo-catalog", "--tenant", "tenant-a", "--force")
    assert p.returncode == 0, p.stderr
    assert _counts(world.pg)["items"] > 0
    p = _cli("seed-demo-catalog", "--tenant", "no-existe")
    assert p.returncode == 1
    assert "[platform.tenant_not_found]" in p.stderr


async def test_seed_sobre_un_catalogo_existente(world):  # noqa: F811
    """Reutiliza lo que ya hay (categorías por nombre, items por código) y no mete items
    archivados en los packs."""
    with admin(world.pg) as c:
        c.execute("UPDATE platform.tenants SET slug = 'demo' WHERE slug = 'tenant-a'")
    owner = await world.as_("owner@x.test", "demo")
    await owner.category("decoración")
    previo = await owner.item("Mi esfera", "9.00", code="esf-r25")
    await owner.post(f"/items/{previo['id']}/archive", expect=200)
    p = _cli("seed-demo-catalog", "--tenant", "demo")
    assert p.returncode == 0, p.stderr
    assert "created 9 categories, 32 items" in p.stdout
    d = await owner.get(f"/items/{previo['id']}")
    assert (d["name"], d["rental_price"], d["status"]) == ("Mi esfera", "9.00", "archived")
    cumple = next(x for x in (await owner.get("/packs"))["items"] if x["code"] == "PK-CUMPLE")
    assert "ESF-R25" not in {line["code"] for line in cumple["items"]}
    assert len(cumple["items"]) == 5
