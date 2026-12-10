"""Unidades individuales (stock derivado) y relaciones entre items."""

import asyncio

import pytest
from catalog_helpers import actions, admin, world  # noqa: F401


@pytest.fixture()
async def owner(world):  # noqa: F811
    return await world.as_("owner@x.test")


# ------------------------------------------------------------------------ unidades


async def test_stock_derivado_de_unidades(owner, world):  # noqa: F811
    it = await owner.item("Pedestal de mármol", track_units=True)
    assert (it["stock_quantity"], it["track_units"]) == (0, True)
    base = f"/items/{it['id']}/units"
    a = await owner.post(base, {"code": "PED-A"})
    b = await owner.post(base, {"code": "PED-B", "status": "maintenance", "notes": "Esquina astillada"})
    await owner.post(base, {"code": "PED-C"})
    assert (await owner.get(f"/items/{it['id']}"))["stock_quantity"] == 3  # maintenance cuenta
    r = await owner.patch(f"{base}/{a['id']}", {"status": "retired"})
    assert r["status"] == "retired"
    detail = await owner.get(f"/items/{it['id']}")
    assert detail["stock_quantity"] == 2
    assert [u["code"] for u in detail["units"]] == ["PED-A", "PED-B", "PED-C"]
    assert detail["units"][1]["notes"] == "Esquina astillada"
    await owner.delete(f"{base}/{b['id']}")
    assert (await owner.get(f"/items/{it['id']}"))["stock_quantity"] == 1
    assert [u["code"] for u in await owner.get(base)] == ["PED-A", "PED-C"]
    # Código único por item (sin mayúsculas) y repetible en otro item
    err = await owner.error("POST", base, 409, "catalog.unit_code_taken", json={"code": "ped-a"})
    assert err["params"] == {"code": "ped-a"}
    otro = await owner.item("Otro", track_units=True)
    await owner.post(f"/items/{otro['id']}/units", {"code": "PED-A"})
    await owner.error("POST", base, 422, "common.invalid_request", json={"code": "X", "status": "perdida"})
    await owner.error("POST", base, 400, "catalog.unit_code_required", json={"code": "  "})
    await owner.error("PATCH", f"{base}/{b['id']}", 404, "catalog.unit_not_found", json={"notes": "x"})
    assert {"catalog.unit_created", "catalog.unit_updated", "catalog.unit_deleted"} <= set(actions(world.pg))


async def test_stock_no_editable_a_mano_con_unidades(owner):
    await owner.error("POST", "/items", 400, "catalog.stock_managed_by_units",
                      json={"name": "X", "rental_price": "1.00", "track_units": True, "stock_quantity": 3})
    it = await owner.item("X", track_units=True)
    await owner.error("PATCH", f"/items/{it['id']}", 400, "catalog.stock_managed_by_units", json={"stock_quantity": 5})
    await owner.error("PATCH", f"/items/{it['id']}", 422, "common.invalid_request", json={"stock_quantity": None})
    # Sin unidades: el stock se edita a mano y la API de unidades no aplica
    suelto = await owner.item("Suelto", stock_quantity=4)
    assert (await owner.patch(f"/items/{suelto['id']}", {"stock_quantity": 7}))["stock_quantity"] == 7
    await owner.error("GET", f"/items/{suelto['id']}/units", 409, "catalog.units_not_tracked")
    await owner.error("POST", f"/items/{suelto['id']}/units", 409, "catalog.units_not_tracked", json={"code": "A"})


async def test_cambio_de_modo(owner):
    it = await owner.item("Neón", stock_quantity=5)
    # false → true sin unidades: stock 0, con aviso
    r = await owner.patch(f"/items/{it['id']}", {"track_units": True})
    assert (r["track_units"], r["stock_quantity"]) == (True, 0)
    assert [w["code"] for w in r["warnings"]] == ["catalog.warning.stock_reset_no_units"]
    base = f"/items/{it['id']}/units"
    for code in ("A", "B"):
        await owner.post(base, {"code": code})
    # true → false: conserva el número; después se edita a mano
    r = await owner.patch(f"/items/{it['id']}", {"track_units": False})
    assert (r["track_units"], r["stock_quantity"], r["units"], r["warnings"]) == (False, 2, [], [])
    r = await owner.patch(f"/items/{it['id']}", {"stock_quantity": 9})
    assert r["stock_quantity"] == 9
    # false → true con unidades: el stock vuelve a ser el de las unidades, sin aviso
    r = await owner.patch(f"/items/{it['id']}", {"track_units": True})
    assert (r["stock_quantity"], r["warnings"], len(r["units"])) == (2, [], 2)
    # Pasar a manual y fijar el stock en el mismo PATCH
    r = await owner.patch(f"/items/{it['id']}", {"track_units": False, "stock_quantity": 1})
    assert r["stock_quantity"] == 1


async def test_altas_simultaneas_no_pierden_stock(owner, monkeypatch):
    """Dos unidades que se dan de alta a la vez: el item bloqueado serializa el recálculo."""
    from app.modules.catalog import service

    async def slow(rule):
        await asyncio.sleep(0.3)

    monkeypatch.setattr(service, "after_lock", slow)
    it = await owner.item("Pedestal", track_units=True)
    await asyncio.gather(*(owner.post(f"/items/{it['id']}/units", {"code": c}) for c in ("A", "B", "C")))
    assert (await owner.get(f"/items/{it['id']}"))["stock_quantity"] == 3


# ---------------------------------------------------------------------- relaciones


async def test_goes_with_simetrica(owner, world):  # noqa: F811
    a = await owner.item("Esfera rosa 40")
    b = await owner.item("Esfera rosa 25")
    r = await owner.post(f"/items/{a['id']}/relations",
                         {"related_item_id": b["id"], "kind": "goes_with", "note": "Combinar tamaños"})
    assert (r["kind"], r["note"], r["item"]["name"]) == ("goes_with", "Combinar tamaños", "Esfera rosa 25")
    da, db = await owner.get(f"/items/{a['id']}"), await owner.get(f"/items/{b['id']}")
    assert [(x["kind"], x["item"]["name"]) for x in da["relations"]["outgoing"]] == [("goes_with", "Esfera rosa 25")]
    assert [(x["kind"], x["item"]["name"]) for x in db["relations"]["outgoing"]] == [("goes_with", "Esfera rosa 40")]
    assert da["relations"]["incoming"] == db["relations"]["incoming"] == []
    # Ya existe, desde cualquiera de los dos lados
    await owner.error("POST", f"/items/{b['id']}/relations", 409, "catalog.relation_exists",
                      json={"related_item_id": a["id"], "kind": "goes_with"})
    # Baja desde el otro lado: se van las dos filas
    await owner.delete(f"/items/{b['id']}/relations/{a['id']}/goes_with")
    with admin(world.pg) as c:
        assert c.execute("SELECT count(*) FROM catalog.item_relations").fetchone()[0] == 0
    await owner.error("DELETE", f"/items/{a['id']}/relations/{b['id']}/goes_with", 404, "catalog.relation_not_found")
    assert {"catalog.relation_added", "catalog.relation_removed"} <= set(actions(world.pg))


async def test_requires_y_substitutes_dirigidas(owner):
    neon = await owner.item("Neón")
    panel = await owner.item("Panel")
    dorada = await owner.item("Esfera dorada")
    plateada = await owner.item("Esfera plateada")
    await owner.post(f"/items/{neon['id']}/relations", {"related_item_id": panel["id"], "kind": "requires"})
    await owner.post(f"/items/{dorada['id']}/relations", {"related_item_id": plateada["id"], "kind": "substitutes"})
    # La inversa es otra relación (dirigida): se puede crear
    await owner.post(f"/items/{plateada['id']}/relations", {"related_item_id": dorada["id"], "kind": "substitutes"})
    # Mismo par, otro tipo: también
    await owner.post(f"/items/{neon['id']}/relations", {"related_item_id": panel["id"], "kind": "goes_with"})

    dn, dp = await owner.get(f"/items/{neon['id']}"), await owner.get(f"/items/{panel['id']}")
    assert [(x["kind"], x["item"]["name"]) for x in dn["relations"]["outgoing"]] == [
        ("goes_with", "Panel"), ("requires", "Panel")]
    assert dn["relations"]["incoming"] == []
    assert [(x["kind"], x["item"]["name"]) for x in dp["relations"]["outgoing"]] == [("goes_with", "Neón")]
    assert [(x["kind"], x["item"]["name"]) for x in dp["relations"]["incoming"]] == [("requires", "Neón")]
    # Borrar la dirigida desde el lado equivocado: 404 (no existe panel → neón)
    await owner.error("DELETE", f"/items/{panel['id']}/relations/{neon['id']}/requires", 404,
                      "catalog.relation_not_found")
    await owner.delete(f"/items/{neon['id']}/relations/{panel['id']}/requires")
    dp = await owner.get(f"/items/{panel['id']}")
    assert dp["relations"]["incoming"] == []
    assert len(dp["relations"]["outgoing"]) == 1  # goes_with sigue


async def test_relaciones_invalidas(owner, world):  # noqa: F811
    a = await owner.item("A")
    await owner.error("POST", f"/items/{a['id']}/relations", 400, "catalog.relation_self",
                      json={"related_item_id": a["id"], "kind": "requires"})
    await owner.error("POST", f"/items/{a['id']}/relations", 422, "common.invalid_request",
                      json={"related_item_id": a["id"], "kind": "parecido"})
    other = await world.as_("owner-b@x.test", "tenant-b")
    ajeno = await other.item("Ajeno")
    await owner.error("POST", f"/items/{a['id']}/relations", 404, "catalog.item_not_found",
                      json={"related_item_id": ajeno["id"], "kind": "requires"})
