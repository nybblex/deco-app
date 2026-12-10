"""Items: alta con etiquetas, código, montos, búsqueda, filtros, orden, paginado y archivado."""

import pytest
from catalog_helpers import actions, admin, world  # noqa: F401


@pytest.fixture()
async def owner(world):  # noqa: F811
    return await world.as_("owner@x.test")


async def test_crear_item_completo(owner, world):  # noqa: F811
    cat = await owner.category("Esferas")
    await owner.item("Previa", tags={"colors": ["Rosa"]})
    it = await owner.post("/items", {
        "code": " ESF-R40 ", "name": "  Esfera metálica rosa 40 cm ", "description": "Brillante",
        "category_id": cat["id"], "size_label": "40 cm", "material": "Metal", "weight_kg": "1.25",
        "length_cm": "40", "width_cm": 40.5, "height_cm": "40.0", "stock_quantity": 12,
        "rental_price": "6", "replacement_cost": "25.5", "setup_minutes": 2, "notes": "  ",
        "tags": {"colors": ["rosa", "Plateado"], "styles": ["Glam"], "themes": ["Quince años"], "tags": []},
    })
    assert it["code"] == "ESF-R40"
    assert it["name"] == "Esfera metálica rosa 40 cm"
    assert it["category"] == {"id": cat["id"], "name": "Esferas"}
    assert (it["rental_price"], it["replacement_cost"], it["currency"]) == ("6.00", "25.50", "USD")
    assert (it["weight_kg"], it["length_cm"], it["width_cm"], it["height_cm"]) == ("1.25", "40.0", "40.5", "40.0")
    assert (it["stock_quantity"], it["track_units"], it["status"], it["notes"]) == (12, False, "active", None)
    # "rosa" reutiliza la existente ("Rosa"); "Plateado" es nueva
    assert [t["name"] for t in it["tags"]["colors"]] == ["Plateado", "Rosa"]
    assert [t["name"] for t in it["tags"]["themes"]] == ["Quince años"]
    assert it["tags"]["tags"] == []
    assert it["units"] == [] and it["packs"] == [] and it["warnings"] == []
    assert it["relations"] == {"outgoing": [], "incoming": []}
    assert await owner.get(f"/items/{it['id']}") == it
    with admin(world.pg) as c:
        (created_by,) = c.execute("SELECT created_by FROM catalog.items WHERE id = %s", (it["id"],)).fetchone()
    assert created_by == world.ids["owner"]
    assert "catalog.item_created" in actions(world.pg)


async def test_montos_como_string_nunca_float(owner):
    for bad in (25.5, 25, "25.555", "-1", "1e3", "", "25,00", "12345678901"):
        await owner.error("POST", "/items", 422, "common.invalid_request", json={"name": "X", "rental_price": bad})
    it = await owner.item("X", "0.1")
    assert it["rental_price"] == "0.10"
    it = await owner.patch(f"/items/{it['id']}", {"rental_price": "1234567890.99"})
    assert it["rental_price"] == "1234567890.99"
    await owner.error("PATCH", f"/items/{it['id']}", 422, "common.invalid_request", json={"rental_price": 3.3})
    await owner.error("PATCH", f"/items/{it['id']}", 422, "common.invalid_request", json={"rental_price": None})
    await owner.error("POST", "/items", 422, "common.invalid_request", json={"name": "X"})


async def test_codigo_unico_por_negocio(owner, world):  # noqa: F811
    a = await owner.item("A", code="ESF-1")
    err = await owner.error("POST", "/items", 409, "catalog.item_code_taken",
                            json={"name": "B", "rental_price": "1.00", "code": "esf-1"})
    assert err["params"] == {"code": "esf-1"}
    b = await owner.item("B", code="ESF-2")
    await owner.error("PATCH", f"/items/{b['id']}", 409, "catalog.item_code_taken", json={"code": "ESF-1"})
    # Sin código (o vacío) no choca
    await owner.item("C", code="")
    await owner.item("D")
    # Repetible entre negocios
    other = await world.as_("owner-b@x.test", "tenant-b")
    assert (await other.item("Otro", code="ESF-1"))["code"] == "ESF-1"
    # El mismo item puede quedarse con su código
    assert (await owner.patch(f"/items/{a['id']}", {"code": "esf-1"}))["code"] == "esf-1"


async def test_busqueda_filtros_orden_y_paginado(owner):
    rosa = (await owner.item("Esfera rosa", "6.00", code="ESF-R", tags={"colors": ["Rosa"], "styles": ["Glam"]}))
    await owner.item("Esfera dorada", "7.50", code="ESF-D", stock_quantity=3, tags={"colors": ["Dorado"], "styles": ["Glam"]})
    await owner.item("Mesa imperial", "45.00", description="Madera maciza, ideal con esfera", stock_quantity=4,
                     tags={"styles": ["Rústico"]})
    await owner.item("Neón", "30.00", track_units=True, tags={"colors": ["Rosa"]})
    viejo = await owner.item("Esfera vieja", "1.00")
    await owner.post(f"/items/{viejo['id']}/archive", expect=200)
    tag = {t["name"]: t["id"] for t in await owner.get("/tags")}

    async def names(**params):
        return [i["name"] for i in (await owner.get("/items", params=params))["items"]]

    assert await names() == ["Esfera dorada", "Esfera rosa", "Mesa imperial", "Neón"]  # sin archivados
    assert await names(status="archived") == ["Esfera vieja"]
    assert len(await names(status="all")) == 5
    # q: nombre, código y descripción
    assert await names(q="esfera") == ["Esfera dorada", "Esfera rosa", "Mesa imperial"]
    assert await names(q="esf-r") == ["Esfera rosa"]
    assert await names(q="%") == []
    # Etiquetas: any / all
    assert await names(tags=[tag["Rosa"], tag["Glam"]]) == ["Esfera dorada", "Esfera rosa", "Neón"]
    assert await names(tags=[tag["Rosa"], tag["Glam"]], tags_mode="all") == ["Esfera rosa"]
    assert await names(tags=[tag["Rosa"], tag["Rosa"]], tags_mode="all") == ["Esfera rosa", "Neón"]
    assert await names(track_units="true") == ["Neón"]
    # Orden
    assert await names(sort="rental_price") == ["Esfera rosa", "Esfera dorada", "Neón", "Mesa imperial"]
    assert (await names(sort="-rental_price"))[0] == "Mesa imperial"
    assert await names(sort="-stock_quantity") == ["Mesa imperial", "Esfera dorada", "Esfera rosa", "Neón"]
    await owner.patch(f"/items/{rosa['id']}", {"notes": "tocado"})
    assert (await names(sort="-updated_at"))[0] == "Esfera rosa"
    await owner.error("GET", "/items", 422, "common.invalid_request", params={"sort": "precio"})
    # Paginado
    page = await owner.get("/items", params={"limit": 2, "offset": 1})
    assert [i["name"] for i in page["items"]] == ["Esfera rosa", "Mesa imperial"]
    assert (page["total"], page["limit"], page["offset"]) == (4, 2, 1)
    assert (await owner.get("/items", params={"q": "esfera", "limit": 1}))["total"] == 3
    await owner.error("GET", "/items", 422, "common.invalid_request", params={"limit": 0})


async def test_editar_campos(owner, world):  # noqa: F811
    cat = await owner.category("Mobiliario")
    it = await owner.item("Mesa", "40.00", size_label="2 m", tags={"colors": ["Blanco"], "styles": ["Moderno"]})
    r = await owner.patch(f"/items/{it['id']}", {
        "name": "Mesa imperial", "size_label": "", "category_id": cat["id"], "replacement_cost": None,
        "tags": {"colors": ["Natural"]},
    })
    assert (r["name"], r["size_label"], r["category"]["name"]) == ("Mesa imperial", None, "Mobiliario")
    assert [t["name"] for t in r["tags"]["colors"]] == ["Natural"]
    assert [t["name"] for t in r["tags"]["styles"]] == ["Moderno"]  # grupo no enviado: sin cambios
    r = await owner.patch(f"/items/{it['id']}", {"category_id": None})
    assert r["category"] is None
    await owner.error("PATCH", f"/items/{it['id']}", 422, "common.invalid_request", json={"status": "archived"})
    await owner.error("PATCH", f"/items/{it['id']}", 400, "catalog.name_required", json={"name": " "})
    await owner.error("PATCH", "/items/00000000-0000-0000-0000-000000000000", 404, "catalog.item_not_found",
                      json={"name": "x"})
    with admin(world.pg) as c:
        data = c.execute(
            "SELECT data FROM platform.audit_log WHERE action = 'catalog.item_updated' ORDER BY id LIMIT 1"
        ).fetchone()[0]
    assert data["fields"] == ["category_id", "name", "size_label", "tags"]


async def test_archivar_con_aviso_de_packs(owner, world):  # noqa: F811
    esfera = await owner.item("Esfera")
    mesa = await owner.item("Mesa")
    p1 = await owner.pack("Pack cumple", [(esfera["id"], 4), (mesa["id"], 1)])
    p2 = await owner.pack("Pack boda", [(esfera["id"], 2)])
    viejo = await owner.pack("Pack viejo", [(esfera["id"], 1)])
    await owner.post(f"/packs/{viejo['id']}/archive", expect=200)

    r = await owner.post(f"/items/{esfera['id']}/archive", expect=200)
    assert r["status"] == "archived"
    (w,) = r["warnings"]
    assert w["code"] == "catalog.warning.item_in_active_packs"
    assert w["params"]["names"] == "Pack boda, Pack cumple"
    assert set(w["params"]["pack_ids"]) == {p1["id"], p2["id"]}
    assert w["message"] == "El elemento está en packs activos: Pack boda, Pack cumple. Revisa esos packs."
    # Archivar lo ya archivado: mismo aviso, sin otra fila de audit
    again = await owner.post(f"/items/{esfera['id']}/archive", expect=200)
    assert again["warnings"][0]["code"] == "catalog.warning.item_in_active_packs"
    # En el detalle (GET) no hay avisos
    assert (await owner.get(f"/items/{esfera['id']}"))["warnings"] == []
    r = await owner.post(f"/items/{esfera['id']}/unarchive", expect=200)
    assert (r["status"], r["warnings"]) == ("active", [])
    # Sin packs: sin aviso
    suelto = await owner.item("Suelto")
    assert (await owner.post(f"/items/{suelto['id']}/archive", expect=200))["warnings"] == []
    # Esfera (una vez: archivar lo ya archivado no audita de nuevo) y suelto
    assert actions(world.pg).count("catalog.item_archived") == 2
    assert actions(world.pg).count("catalog.item_unarchived") == 1


async def test_detalle_con_packs(owner):
    esfera = await owner.item("Esfera")
    p = await owner.pack("Pack", [(esfera["id"], 4)])
    d = await owner.get(f"/items/{esfera['id']}")
    assert d["packs"] == [{"id": p["id"], "code": None, "name": "Pack", "status": "active", "quantity": 4}]


async def test_item_de_otro_negocio_es_404(owner, world):  # noqa: F811
    other = await world.as_("owner-b@x.test", "tenant-b")
    ajeno = await other.item("Ajeno")
    await owner.error("GET", f"/items/{ajeno['id']}", 404, "catalog.item_not_found")
    await owner.error("POST", f"/items/{ajeno['id']}/archive", 404, "catalog.item_not_found")
    assert (await owner.get("/items"))["total"] == 0
