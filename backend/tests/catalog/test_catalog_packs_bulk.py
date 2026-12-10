"""Packs y edición en lote."""

import pytest
from catalog_helpers import actions, admin, world  # noqa: F401


@pytest.fixture()
async def owner(world):  # noqa: F811
    return await world.as_("owner@x.test")


# --------------------------------------------------------------------------- packs


async def test_crear_pack_con_suma_de_referencia(owner, world):  # noqa: F811
    arco = await owner.item("Arco dorado", "35.00")
    esfera = await owner.item("Esfera rosa", "6.00")
    p = await owner.pack("Pack quince", [(arco["id"], 1), (esfera["id"], 6)], price="60",
                         code="PK-15", description="Arco y esferas", tags={"themes": ["Quince años"]})
    assert (p["code"], p["price"], p["currency"], p["status"]) == ("PK-15", "60.00", "USD", "active")
    assert p["items_rental_total"] == "71.00"  # 35 + 6 × 6
    assert p["item_count"] == 2
    assert [(i["name"], i["quantity"], i["rental_price"]) for i in p["items"]] == [
        ("Arco dorado", 1, "35.00"), ("Esfera rosa", 6, "6.00")]
    assert [t["name"] for t in p["tags"]["themes"]] == ["Quince años"]
    assert await owner.get(f"/packs/{p['id']}") == p
    await owner.error("POST", "/packs", 409, "catalog.pack_code_taken",
                      json={"name": "Otro", "price": "1.00", "code": "pk-15", "items": [{"item_id": arco["id"]}]})
    assert "catalog.pack_created" in actions(world.pg)


async def test_pack_sin_items_o_con_items_invalidos(owner, world):  # noqa: F811
    a = await owner.item("A")
    archivado = await owner.item("Viejo")
    await owner.post(f"/items/{archivado['id']}/archive", expect=200)
    await owner.error("POST", "/packs", 400, "catalog.pack_empty", json={"name": "P", "price": "1.00", "items": []})
    await owner.error("POST", "/packs", 400, "catalog.pack_duplicate_item", json={
        "name": "P", "price": "1.00", "items": [{"item_id": a["id"]}, {"item_id": a["id"], "quantity": 2}]})
    err = await owner.error("POST", "/packs", 409, "catalog.pack_archived_items", json={
        "name": "P", "price": "1.00", "items": [{"item_id": a["id"]}, {"item_id": archivado["id"]}]})
    assert err["params"] == {"names": "Viejo", "count": 1}
    other = await world.as_("owner-b@x.test", "tenant-b")
    ajeno = await other.item("Ajeno")
    err = await owner.error("POST", "/packs", 404, "catalog.items_not_found", json={
        "name": "P", "price": "1.00", "items": [{"item_id": a["id"]}, {"item_id": ajeno["id"]}]})
    assert err["params"] == {"count": 1}
    await owner.error("POST", "/packs", 422, "common.invalid_request", json={
        "name": "P", "price": 10, "items": [{"item_id": a["id"]}]})
    await owner.error("POST", "/packs", 422, "common.invalid_request", json={
        "name": "P", "price": "1.00", "items": [{"item_id": a["id"], "quantity": 0}]})
    p = await owner.pack("P", [(a["id"], 1)])
    # Editar: tampoco acepta archivados ni lista vacía
    await owner.error("PATCH", f"/packs/{p['id']}", 409, "catalog.pack_archived_items",
                      json={"items": [{"item_id": archivado["id"]}]})
    await owner.error("PATCH", f"/packs/{p['id']}", 400, "catalog.pack_empty", json={"items": []})
    await owner.error("PATCH", f"/packs/{p['id']}", 422, "common.invalid_request", json={"items": None})


async def test_editar_pack_reemplaza_items(owner, world):  # noqa: F811
    a = await owner.item("A", "10.00")
    b = await owner.item("B", "5.00")
    c = await owner.item("C", "1.00")
    p = await owner.pack("P", [(a["id"], 1), (b["id"], 2)], tags={"colors": ["Rosa"]})
    r = await owner.patch(f"/packs/{p['id']}", {
        "name": "Pack nuevo", "price": "15.5", "items": [{"item_id": c["id"], "quantity": 3}, {"item_id": a["id"]}],
    })
    assert (r["name"], r["price"], r["items_rental_total"]) == ("Pack nuevo", "15.50", "13.00")
    assert [(i["name"], i["quantity"]) for i in r["items"]] == [("A", 1), ("C", 3)]
    assert [t["name"] for t in r["tags"]["colors"]] == ["Rosa"]
    with admin(world.pg) as cn:
        data = cn.execute(
            "SELECT data FROM platform.audit_log WHERE action = 'catalog.pack_updated'"
        ).fetchone()[0]
    assert data["fields"] == ["items", "name", "price"]


async def test_archivar_y_desarchivar_pack(owner):
    a = await owner.item("A")
    p = await owner.pack("P", [(a["id"], 1)])
    assert (await owner.post(f"/packs/{p['id']}/archive", expect=200))["status"] == "archived"
    assert (await owner.get("/packs"))["total"] == 0
    assert (await owner.get("/packs", params={"status": "archived"}))["total"] == 1
    # Con un item archivado no se puede reactivar
    await owner.post(f"/items/{a['id']}/archive", expect=200)
    await owner.error("POST", f"/packs/{p['id']}/unarchive", 409, "catalog.pack_archived_items")
    await owner.post(f"/items/{a['id']}/unarchive", expect=200)
    assert (await owner.post(f"/packs/{p['id']}/unarchive", expect=200))["status"] == "active"


async def test_listado_de_packs(owner):
    a = await owner.item("Arco", "30.00")
    b = await owner.item("Mesa", "40.00")
    await owner.pack("Pack boda", [(a["id"], 1), (b["id"], 2)], code="PK-B", tags={"themes": ["Boda"]})
    await owner.pack("Pack cumple", [(a["id"], 1)], description="Para cumpleaños", tags={"themes": ["Cumpleaños"]})
    page = await owner.get("/packs")
    assert [(p["name"], p["items_rental_total"]) for p in page["items"]] == [("Pack boda", "110.00"), ("Pack cumple", "30.00")]
    assert [p["name"] for p in (await owner.get("/packs", params={"q": "pk-b"}))["items"]] == ["Pack boda"]
    assert [p["name"] for p in (await owner.get("/packs", params={"q": "cumpleaños"}))["items"]] == ["Pack cumple"]
    boda = (await owner.get("/tags", params={"kind": "theme", "q": "boda"}))[0]["id"]
    assert [p["name"] for p in (await owner.get("/packs", params={"tags": boda}))["items"]] == ["Pack boda"]
    page = await owner.get("/packs", params={"limit": 1, "offset": 1})
    assert ([p["name"] for p in page["items"]], page["total"]) == (["Pack cumple"], 2)


# ------------------------------------------------------------------- edición en lote


async def test_lote(owner, world):  # noqa: F811
    cat = await owner.category("Esferas")
    a = await owner.item("A", "1.00", tags={"colors": ["Rosa"], "styles": ["Glam"]})
    b = await owner.item("B", "2.00", tags={"colors": ["Azul"]})
    c = await owner.item("C", "3.00")
    ids = [a["id"], b["id"], a["id"]]  # repetidos: cuentan una vez
    r = await owner.patch("/items/bulk", {"item_ids": ids, "set": {
        "category_id": cat["id"], "rental_price": "9.90",
        "add_tags": {"colors": ["Dorado", "rosa"], "themes": ["Boda"]}, "remove_tags": {"styles": ["GLAM"]},
    }})
    assert r == {"updated": 2, "warnings": []}
    for it in (a, b):
        d = await owner.get(f"/items/{it['id']}")
        assert (d["category"]["name"], d["rental_price"]) == ("Esferas", "9.90")
        assert {t["name"] for t in d["tags"]["colors"]} >= {"Dorado", "Rosa"}
        assert [t["name"] for t in d["tags"]["themes"]] == ["Boda"]
        assert d["tags"]["styles"] == []
    assert (await owner.get(f"/items/{c['id']}"))["rental_price"] == "3.00"
    # Sacar la categoría con null
    await owner.patch("/items/bulk", {"item_ids": [a["id"]], "set": {"category_id": None}})
    assert (await owner.get(f"/items/{a['id']}"))["category"] is None
    with admin(world.pg) as cn:
        data = cn.execute(
            "SELECT data FROM platform.audit_log WHERE action = 'catalog.bulk_updated' ORDER BY id LIMIT 1"
        ).fetchone()[0]
    assert (data["count"], sorted(data["item_ids"])) == (2, sorted([a["id"], b["id"]]))
    assert data["fields"] == ["category_id", "rental_price", "add_tags", "remove_tags"]


async def test_lote_es_atomico(owner, world):  # noqa: F811
    a = await owner.item("A", "1.00")
    other = await world.as_("owner-b@x.test", "tenant-b")
    ajeno = await other.item("Ajeno", "5.00")
    for bad in (ajeno["id"], "00000000-0000-0000-0000-000000000000"):
        err = await owner.error("PATCH", "/items/bulk", 404, "catalog.items_not_found",
                                json={"item_ids": [a["id"], bad], "set": {"rental_price": "99.00", "status": "archived"}})
        assert err["params"] == {"count": 1}
    assert (await owner.get(f"/items/{a['id']}"))["rental_price"] == "1.00"
    assert (await other.get(f"/items/{ajeno['id']}"))["rental_price"] == "5.00"
    # Una categoría inexistente tampoco deja nada a medias
    await owner.error("PATCH", "/items/bulk", 404, "catalog.category_not_found", json={
        "item_ids": [a["id"]], "set": {"rental_price": "99.00", "category_id": "00000000-0000-0000-0000-000000000000"}})
    assert (await owner.get(f"/items/{a['id']}"))["rental_price"] == "1.00"
    assert "catalog.bulk_updated" not in actions(world.pg)


async def test_lote_tope_y_archivado(owner):
    a = await owner.item("A")
    p = await owner.pack("Pack", [(a["id"], 1)])
    ids = [f"00000000-0000-0000-0000-{i:012d}" for i in range(501)]
    await owner.error("PATCH", "/items/bulk", 422, "common.invalid_request", json={"item_ids": ids, "set": {}})
    await owner.error("PATCH", "/items/bulk", 422, "common.invalid_request", json={"item_ids": [], "set": {}})
    await owner.error("PATCH", "/items/bulk", 422, "common.invalid_request",
                      json={"item_ids": [a["id"]], "set": {"rental_price": 1.5}})
    r = await owner.patch("/items/bulk", {"item_ids": [a["id"]], "set": {"status": "archived"}})
    assert r["warnings"][0]["params"]["pack_ids"] == [p["id"]]
    assert (await owner.get("/items"))["total"] == 0
