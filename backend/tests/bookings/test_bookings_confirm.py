"""Confirmar: ok, 409 sin stock con el detalle, force solo MANAGE y auditado, concurrencia
(FOR UPDATE) y revalidación al editar una confirmada."""

import asyncio

import pytest
from app.modules.bookings import service
from bookings_helpers import actions, admin, at, item, pack, shop, world  # noqa: F401


async def test_confirmar_ok_y_409_con_detalle(shop):  # noqa: F811
    o = shop.owner
    b = await o.confirmed([item(shop.arco["id"], 2)])
    assert b["status"] == "confirmed" and b["confirmed_at"] and b["overbooking_forced"] is False
    c = await o.booking([pack(shop.pack["id"])], title="Segunda")
    await o.to(c["id"], "quoted")
    err = await o.error("POST", f"/bookings/{c['id']}/transition", 409, "bookings.insufficient_stock",
                        json={"to": "confirmed"})
    assert err["params"]["names"] == "Arco dorado"
    assert err["params"]["items"] == [{
        "item_id": shop.arco["id"], "code": None, "name": "Arco dorado", "needed": 1, "stock": 2, "reserved": 2,
        "available": 0,
    }]
    assert "Arco dorado" in err["message"]
    assert (await o.get(f"/bookings/{c['id']}"))["status"] == "quoted"


@pytest.mark.parametrize("email", ["seller@x.test"])
async def test_force_solo_manage(shop, email):  # noqa: F811
    o = shop.owner
    await o.confirmed([item(shop.mesa["id"])])
    seller = await shop.as_(email)
    c = await seller.booking([item(shop.mesa["id"])], title="Sobreventa")
    await seller.to(c["id"], "quoted")
    await seller.error("POST", f"/bookings/{c['id']}/transition", 403, "auth.forbidden",
                       json={"to": "confirmed", "force": True})
    await seller.error("POST", f"/bookings/{c['id']}/transition", 409, "bookings.insufficient_stock",
                       json={"to": "confirmed"})
    manager = await shop.as_("manager@x.test")
    d = await manager.to(c["id"], "confirmed", force=True)
    assert d["status"] == "confirmed" and d["overbooking_forced"] is True and d["has_conflict"] is True
    assert d["lines"][0]["availability"][0] == {
        "item_id": shop.mesa["id"], "needed": 1, "stock": 1, "reserved": 1, "available": 0, "conflict": True,
    }
    assert [w["code"] for w in d["warnings"]] == ["bookings.warning.insufficient_stock"]
    with admin(shop.w.pg) as c_:
        rows = c_.execute(
            "SELECT action, actor_user_id, data FROM platform.audit_log WHERE action LIKE 'bookings.%%'"
            " AND entity_id = %s ORDER BY id", (c["id"],),
        ).fetchall()
    forced = [r for r in rows if r[0] == "bookings.overbooking_forced"]
    assert len(forced) == 1 and forced[0][1] == shop.w.ids["manager"]
    assert forced[0][2]["items"][0]["name"] == "Mesa imperial" and forced[0][2]["on"] == "confirm"
    assert rows[-1][0] == "bookings.status_changed" and rows[-1][2]["overbooking_forced"] is True
    # Y la disponibilidad queda negativa
    r = await o.get("/availability", params={"item_ids": [shop.mesa["id"]], "start": at(0, 0), "end": at(2, 0)})
    assert r["items"][0]["available"] == -1


async def _concurrent_confirms(shop, monkeypatch) -> list[int]:  # noqa: F811
    o, mesa = shop.owner, shop.mesa["id"]  # stock 1
    ids = []
    for title in ("A", "B"):
        b = await o.booking([item(mesa)], title=title)
        await o.to(b["id"], "quoted")
        ids.append(b["id"])

    # Cada una, con los elementos "bloqueados", espera a que la otra llegue al mismo punto (hasta
    # 1 s). Con FOR UPDATE la otra no puede llegar hasta que la primera termine.
    arrived, both = [], asyncio.Event()

    async def barrier(rule):
        arrived.append(rule)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), 1)
        except TimeoutError:
            pass

    monkeypatch.setattr(service, "after_lock", barrier)
    rs = await asyncio.gather(*(
        o.req("POST", f"/bookings/{bid}/transition", json={"to": "confirmed"}) for bid in ids
    ))
    return sorted(r.status_code for r in rs)


async def test_dos_confirmaciones_simultaneas_terminan_con_una(shop, monkeypatch):  # noqa: F811
    assert await _concurrent_confirms(shop, monkeypatch) == [200, 409]
    page = await shop.owner.get("/bookings", params={"status": ["confirmed"]})
    assert page["total"] == 1


async def test_sin_for_update_la_concurrencia_se_rompe(shop, monkeypatch):  # noqa: F811
    """Control del test anterior: si el bloqueo no existiera, las dos se confirmarían."""
    real = service.catalog.item_snapshots

    async def no_lock(s, tid, ids, *, lock=None):
        return await real(s, tid, ids, lock=None if lock == "update" else lock)

    monkeypatch.setattr(service.catalog, "item_snapshots", no_lock)
    assert await _concurrent_confirms(shop, monkeypatch) == [200, 200]


async def test_editar_una_confirmada_revalida(shop):  # noqa: F811
    o = shop.owner
    await o.confirmed([item(shop.arco["id"])], day=0)
    b = await o.confirmed([item(shop.arco["id"])], day=0, title="Segunda")
    line = b["lines"][0]
    # Pedir un arco más: no hay
    await o.error("PUT", f"/bookings/{b['id']}/lines", 409, "bookings.insufficient_stock",
                  json={"lines": [{"id": line["id"], "quantity": 2}]})
    # Agregar algo que sí hay: ok
    d = await o.put(f"/bookings/{b['id']}/lines", {"lines": [{"id": line["id"], "quantity": 1},
                                                            item(shop.esfera["id"], 3)]})
    assert d["status"] == "confirmed" and d["total"] == "53.00" and d["warnings"] == []
    # Mover las fechas encima de otra reserva que agota la mesa
    await o.confirmed([item(shop.mesa["id"])], day=7)
    d = await o.put(f"/bookings/{b['id']}/lines", {"lines": [{"id": x["id"], "quantity": x["quantity"]}
                                                            for x in d["lines"]] + [item(shop.mesa["id"])]})
    await o.error("PATCH", f"/bookings/{b['id']}", 409, "bookings.insufficient_stock", json={
        "setup_start": at(7, 9), "event_start": at(7, 16), "event_end": at(7, 23), "pickup_end": at(8, 10),
    })
    seller = await shop.as_("seller@x.test")
    await seller.error("PATCH", f"/bookings/{b['id']}", 403, "auth.forbidden",
                       json={"setup_start": at(7, 9), "force": True})
    d = await o.patch(f"/bookings/{b['id']}", {
        "setup_start": at(7, 9), "event_start": at(7, 16), "event_end": at(7, 23), "pickup_end": at(8, 10),
        "force": True,
    })
    assert d["overbooking_forced"] is True and d["has_conflict"] is True
    # Volver a fechas libres: deja de estar forzada
    d = await o.patch(f"/bookings/{b['id']}", {
        "setup_start": at(10, 9), "event_start": at(10, 16), "event_end": at(10, 23), "pickup_end": at(11, 10),
    })
    assert d["overbooking_forced"] is False and d["has_conflict"] is False
    assert actions(shop.w.pg).count("bookings.overbooking_forced") == 1


async def test_si_baja_el_stock_la_confirmada_avisa(shop):  # noqa: F811
    o = shop.owner
    b = await o.confirmed([item(shop.arco["id"], 2)])
    assert (await o.get(f"/bookings/{b['id']}"))["warnings"] == []
    await shop.cat.patch(f"/items/{shop.arco['id']}", {"stock_quantity": 1})
    d = await o.get(f"/bookings/{b['id']}")
    assert d["status"] == "confirmed" and d["has_conflict"] is True
    assert d["warnings"][0]["params"]["available"] == 1
    page = await o.get("/bookings", params={"conflict": True})
    assert [x["id"] for x in page["items"]] == [b["id"]]
    assert (await o.get("/bookings", params={"conflict": False}))["total"] == 0
