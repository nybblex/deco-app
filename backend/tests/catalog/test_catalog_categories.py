"""Categorías: árbol, nombres entre hermanas, ciclos, filtro con descendientes y borrado."""

import pytest
from catalog_helpers import actions, world  # noqa: F401


@pytest.fixture()
async def owner(world):  # noqa: F811
    return await world.as_("owner@x.test")


async def test_arbol_con_conteos(owner):
    deco = await owner.category("Decoración")
    esferas = await owner.category("Esferas", deco["id"])
    chicas = await owner.category("Chicas", esferas["id"])
    mob = await owner.category("Mobiliario")
    assert (deco["position"], mob["position"], esferas["position"]) == (0, 1, 0)
    await owner.item("Esfera rosa", category_id=esferas["id"])
    await owner.item("Esfera mini", category_id=chicas["id"])
    archivado = await owner.item("Esfera vieja", category_id=chicas["id"])
    await owner.post(f"/items/{archivado['id']}/archive", expect=200)
    await owner.item("Mesa", category_id=mob["id"])

    tree = await owner.get("/categories")
    assert [n["name"] for n in tree] == ["Decoración", "Mobiliario"]
    d = tree[0]
    assert (d["item_count"], d["total_item_count"]) == (0, 2)  # solo activos
    e = d["children"][0]
    assert (e["name"], e["item_count"], e["total_item_count"], e["parent_id"]) == ("Esferas", 1, 2, deco["id"])
    assert e["children"][0]["name"] == "Chicas"
    assert e["children"][0]["children"] == []


async def test_nombre_unico_entre_hermanas_sin_mayusculas(owner):
    deco = await owner.category("Decoración")
    await owner.error("POST", "/categories", 409, "catalog.category_name_taken", json={"name": "DECORACIÓN"})
    # El mismo nombre en otro nivel sí
    await owner.category("decoración", deco["id"])
    otra = await owner.category("Otra")
    await owner.error("PATCH", f"/categories/{otra['id']}", 409, "catalog.category_name_taken",
                      json={"name": "decoración"})
    await owner.error("POST", "/categories", 400, "catalog.name_required", json={"name": "  "})


async def test_mover_y_ciclos(owner, world):  # noqa: F811
    a = await owner.category("A")
    b = await owner.category("B", a["id"])
    c = await owner.category("C", b["id"])
    await owner.error("PATCH", f"/categories/{a['id']}", 409, "catalog.category_cycle", json={"parent_id": c["id"]})
    await owner.error("PATCH", f"/categories/{a['id']}", 409, "catalog.category_cycle", json={"parent_id": a["id"]})
    # Mover C a la raíz y A debajo de C: ahora vale
    moved = await owner.patch(f"/categories/{c['id']}", {"parent_id": None})
    assert moved["parent_id"] is None
    assert (await owner.patch(f"/categories/{a['id']}", {"parent_id": c["id"]}))["parent_id"] == c["id"]
    tree = await owner.get("/categories")
    assert [n["name"] for n in tree] == ["C"]
    assert tree[0]["children"][0]["children"][0]["name"] == "B"
    await owner.error("PATCH", f"/categories/{b['id']}", 404, "catalog.category_not_found",
                      json={"parent_id": "00000000-0000-0000-0000-000000000000"})
    await owner.error("PATCH", f"/categories/{b['id']}", 422, "common.invalid_request", json={"name": None})
    assert "catalog.category_updated" in actions(world.pg)


async def test_archivar_no_toca_items(owner, world):  # noqa: F811
    c = await owner.category("Textiles")
    i = await owner.item("Mantel", category_id=c["id"])
    r = await owner.patch(f"/categories/{c['id']}", {"archived": True})
    assert r["archived"] is True and r["archived_at"]
    item = await owner.get(f"/items/{i['id']}")
    assert (item["status"], item["category"]["id"]) == ("active", c["id"])
    assert (await owner.get("/categories"))[0]["archived"] is True
    assert (await owner.patch(f"/categories/{c['id']}", {"archived": False}))["archived"] is False
    assert {"catalog.category_archived", "catalog.category_unarchived"} <= set(actions(world.pg))


async def test_filtro_por_categoria_incluye_descendientes(owner):
    deco = await owner.category("Decoración")
    esferas = await owner.category("Esferas", deco["id"])
    chicas = await owner.category("Chicas", esferas["id"])
    mob = await owner.category("Mobiliario")
    await owner.item("Guirnalda", category_id=deco["id"])
    await owner.item("Esfera", category_id=esferas["id"])
    await owner.item("Mini", category_id=chicas["id"])
    await owner.item("Mesa", category_id=mob["id"])
    await owner.item("Suelto")

    async def names(cid):
        return [i["name"] for i in (await owner.get("/items", params={"category_id": cid}))["items"]]

    assert await names(deco["id"]) == ["Esfera", "Guirnalda", "Mini"]
    assert await names(esferas["id"]) == ["Esfera", "Mini"]
    assert await names(chicas["id"]) == ["Mini"]
    assert await names(mob["id"]) == ["Mesa"]


async def test_borrar(owner, world):  # noqa: F811
    padre = await owner.category("Padre")
    hija = await owner.category("Hija", padre["id"])
    err = await owner.error("DELETE", f"/categories/{padre['id']}", 409, "catalog.category_not_empty")
    assert err["params"] == {"children": 1, "items": 0}
    i = await owner.item("X", category_id=hija["id"])
    await owner.post(f"/items/{i['id']}/archive", expect=200)  # archivado también cuenta
    err = await owner.error("DELETE", f"/categories/{hija['id']}", 409, "catalog.category_not_empty")
    assert err["params"] == {"children": 0, "items": 1}
    await owner.patch(f"/items/{i['id']}", {"category_id": None})
    await owner.delete(f"/categories/{hija['id']}")
    await owner.delete(f"/categories/{padre['id']}")
    assert await owner.get("/categories") == []
    await owner.error("DELETE", f"/categories/{padre['id']}", 404, "catalog.category_not_found")
    assert actions(world.pg).count("catalog.category_deleted") == 2


async def test_categoria_de_otro_negocio(owner, world):  # noqa: F811
    other = await world.as_("owner-b@x.test", "tenant-b")
    ajena = await other.category("Ajena")
    await owner.error("POST", "/categories", 404, "catalog.category_not_found",
                      json={"name": "X", "parent_id": ajena["id"]})
    await owner.error("POST", "/items", 404, "catalog.category_not_found",
                      json={"name": "X", "rental_price": "1.00", "category_id": ajena["id"]})
    await owner.error("DELETE", f"/categories/{ajena['id']}", 404, "catalog.category_not_found")
