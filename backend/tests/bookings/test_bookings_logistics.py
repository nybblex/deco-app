"""Logística por la API: zonas, franjas, líneas generadas y su recálculo, PUT /lines con líneas de
logística, vencimiento de la cotización, tiempos del negocio, permisos y aislamiento."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from bookings_helpers import Api, admin, at, custom, item, pack, shop, world  # noqa: F401

NIGHT = {  # montaje 20:00, evento 21:00–01:00, retiro 01:00–01:30
    "setup_start": at(0, 20), "event_start": at(0, 21), "event_end": at(1, 1), "pickup_end": at(1, 1, 30),
}


async def _logistics(o: Api) -> dict:
    """Las zonas y franjas del seed."""
    ssc = await o.post("/booking-zones", {"name": "San Salvador centro", "transport_out_price": "25",
                                          "transport_back_price": "25", "setup_price": "40", "teardown_price": "15"})
    ste = await o.post("/booking-zones", {"name": "Santa Tecla", "transport_out_price": "35",
                                          "transport_back_price": "35", "setup_price": "40", "teardown_price": "15"})
    every = lambda v: {f"{c}_extra": v for c in ("transport_out", "transport_back", "setup", "teardown")}
    noc = await o.post("/booking-surcharges", {"name": "Nocturno", "start_time": "19:00", "end_time": "00:00",
                                               **every("15")})
    mad = await o.post("/booking-surcharges", {"name": "Madrugada", "start_time": "00:00", "end_time": "06:00",
                                               **every("30")})
    return {"ssc": ssc, "ste": ste, "noc": noc, "mad": mad}


def _log(b: dict) -> list[tuple[str, str, str]]:
    return [(x["kind"], x["logistics_concept"], x["unit_price"]) for x in b["lines"]
            if x["kind"].startswith("logistics")]


@pytest.fixture()
async def conf(shop):  # noqa: F811
    return await _logistics(shop.owner)


# ------------------------------------------------------------------------ zonas


async def test_abm_de_zonas(shop):  # noqa: F811
    o = shop.owner
    z = await o.post("/booking-zones", {"name": "  Santa   Tecla ", "transport_out_price": "35.5"})
    assert (z["name"], z["transport_out_price"], z["setup_price"], z["active"], z["sort_order"], z["in_use"]) == (
        "Santa Tecla", "35.50", "0.00", True, 0, False,
    )
    await o.error("POST", "/booking-zones", 409, "bookings.zone_name_taken", json={"name": "SANTA TECLA"})
    await o.error("POST", "/booking-zones", 422, "common.invalid_request", json={"name": "X", "setup_price": "-1"})
    await o.error("POST", "/booking-zones", 400, "bookings.zone_name_required", json={"name": "   "})
    b = await o.post("/booking-zones", {"name": "Centro"})
    c = await o.post("/booking-zones", {"name": "Lejos"})
    assert [x["name"] for x in await o.get("/booking-zones")] == ["Santa Tecla", "Centro", "Lejos"]

    # Reordenar: todas, en una transacción
    ordered = await o.put("/booking-zones/order", {"ids": [c["id"], z["id"], b["id"]]})
    assert [(x["name"], x["sort_order"]) for x in ordered] == [("Lejos", 0), ("Santa Tecla", 1), ("Centro", 2)]
    await o.error("PUT", "/booking-zones/order", 409, "bookings.zone_order_mismatch", json={"ids": [c["id"]]})
    await o.error("PUT", "/booking-zones/order", 409, "bookings.zone_order_mismatch",
                  json={"ids": [c["id"], c["id"], z["id"]]})

    z = await o.patch(f"/booking-zones/{z['id']}", {"setup_price": "40", "name": "Santa Tecla"})
    assert z["setup_price"] == "40.00"
    await o.error("PATCH", f"/booking-zones/{b['id']}", 409, "bookings.zone_name_taken", json={"name": "lejos"})
    await o.patch(f"/booking-zones/{b['id']}", {"active": False})
    assert [x["name"] for x in await o.get("/booking-zones", params={"active": True})] == ["Lejos", "Santa Tecla"]
    assert [x["name"] for x in await o.get("/booking-zones", params={"active": False})] == ["Centro"]
    await o.delete(f"/booking-zones/{b['id']}")
    assert len(await o.get("/booking-zones")) == 2


async def test_zona_usada_no_se_borra_y_desactivada_sigue_en_la_reserva(shop, conf):  # noqa: F811
    o = shop.owner
    ste = conf["ste"]
    r = await o.booking([item(shop.esfera["id"])], zone_id=ste["id"])
    assert r["zone"] == {"id": ste["id"], "name": "Santa Tecla", "active": True}
    await o.error("DELETE", f"/booking-zones/{ste['id']}", 409, "bookings.zone_in_use")
    assert (await o.get("/booking-zones"))[1]["in_use"] is True

    await o.patch(f"/booking-zones/{ste['id']}", {"active": False})
    r = await o.get(f"/bookings/{r['id']}")
    assert r["zone"] == {"id": ste["id"], "name": "Santa Tecla", "active": False}
    # La reserva la conserva aunque se edite otra cosa (y se puede reenviar la misma)
    r = await o.patch(f"/bookings/{r['id']}", {"title": "Otro", "zone_id": ste["id"]})
    assert r["zone"]["id"] == ste["id"]
    # No se puede elegir una inactiva en otra reserva
    await o.error("POST", "/bookings", 409, "bookings.zone_inactive", json={
        "customer": {"name": "X"}, "title": "T", **NIGHT, "zone_id": ste["id"],
    })
    other = await o.booking([])
    await o.error("PATCH", f"/bookings/{other['id']}", 409, "bookings.zone_inactive", json={"zone_id": ste["id"]})
    await o.error("PATCH", f"/bookings/{other['id']}", 404, "bookings.zone_not_found",
                  json={"zone_id": "00000000-0000-0000-0000-000000000000"})


# ---------------------------------------------------------------------- franjas


async def test_franjas_y_superposicion(shop, conf):  # noqa: F811
    o = shop.owner
    rows = await o.get("/booking-surcharges")
    assert [(x["name"], x["start_time"], x["end_time"], x["setup_extra"]) for x in rows] == [
        ("Madrugada", "00:00", "06:00", "30.00"), ("Nocturno", "19:00", "00:00", "15.00"),
    ]
    await o.error("POST", "/booking-surcharges", 422, "bookings.surcharge_empty",
                  json={"name": "Nada", "start_time": "10:00", "end_time": "10:00"})
    await o.error("POST", "/booking-surcharges", 422, "common.invalid_request",
                  json={"name": "Mal", "start_time": "24:00", "end_time": "10:00"})
    for start, end in (("23:00", "01:00"), ("05:00", "07:00"), ("18:00", "19:01"), ("20:00", "21:00"),
                       ("22:00", "06:00")):
        err = await o.error("POST", "/booking-surcharges", 409, "bookings.surcharge_overlap",
                            json={"name": "Choca", "start_time": start, "end_time": end})
        assert err["params"]["name"] in ("Nocturno", "Madrugada")
    # Tocarse en el borde no es superponerse
    tarde = await o.post("/booking-surcharges", {"name": "Tarde", "start_time": "06:00", "end_time": "19:00",
                                                 "setup_extra": "1"})
    # Una franja inactiva no cuenta, ni al crearla ni contra las demás
    await o.patch(f"/booking-surcharges/{tarde['id']}", {"active": False})
    otra = await o.post("/booking-surcharges", {"name": "Mediodía", "start_time": "11:00", "end_time": "14:00"})
    await o.error("PATCH", f"/booking-surcharges/{tarde['id']}", 409, "bookings.surcharge_overlap",
                  json={"active": True})
    inactiva = await o.post("/booking-surcharges", {"name": "Choca inactiva", "start_time": "12:00",
                                                    "end_time": "13:00", "active": False})
    assert inactiva["active"] is False
    # Editar los horarios valida contra las demás, sin contarse a sí misma
    await o.patch(f"/booking-surcharges/{otra['id']}", {"start_time": "10:00", "end_time": "15:00"})
    await o.error("PATCH", f"/booking-surcharges/{otra['id']}", 409, "bookings.surcharge_overlap",
                  json={"end_time": "20:00"})
    await o.error("PATCH", f"/booking-surcharges/{otra['id']}", 422, "bookings.surcharge_empty",
                  json={"end_time": "10:00"})
    await o.delete(f"/booking-surcharges/{otra['id']}")
    assert len(await o.get("/booking-surcharges")) == 4


# ---------------------------------------------------------- líneas generadas


async def test_cotizacion_nocturna_en_santa_tecla(shop, conf):  # noqa: F811
    """El caso de la verificación: montaje 20:00, retiro 01:00 → ida 35 + 15, montaje 40 + 15,
    vuelta 35 + 30, desmontaje 15 + 30."""
    o = shop.owner
    b = await o.post("/bookings", {
        "customer": {"name": "Sofía"}, "title": "Boda", **NIGHT, "zone_id": conf["ste"]["id"],
        "lines": [item(shop.esfera["id"], 2), custom("Flete extra", "5")],
    })
    assert _log(b) == [
        ("logistics", "transport_out", "35.00"), ("logistics_surcharge", "transport_out", "15.00"),
        ("logistics", "setup", "40.00"), ("logistics_surcharge", "setup", "15.00"),
        ("logistics", "transport_back", "35.00"), ("logistics_surcharge", "transport_back", "30.00"),
        ("logistics", "teardown", "15.00"), ("logistics_surcharge", "teardown", "30.00"),
    ]
    descriptions = [x["description"] for x in b["lines"]]
    assert descriptions[:2] == ["Esfera rosa", "Flete extra"]
    assert descriptions[2] == "Transporte de ida — Santa Tecla"
    assert descriptions[5] == "Recargo horario montaje (Nocturno)"
    assert descriptions[7] == "Recargo horario transporte de vuelta (Madrugada)"
    assert [x["position"] for x in b["lines"]] == list(range(10))
    assert all(x["edited"] is False for x in b["lines"]) and b["logistics_edited"] is False
    assert (b["subtotal"], b["total"]) == ("232.00", "232.00")  # 12 + 5 + 215

    # Sin zona (retiro en el local): sin logística
    b2 = await o.booking([item(shop.esfera["id"])])
    assert b2["zone"] is None and _log(b2) == []


async def test_recalcula_al_cambiar_zona_u_horarios_en_borrador_y_cotizada(shop, conf):  # noqa: F811
    o = shop.owner
    b = await o.booking([item(shop.esfera["id"]), pack(shop.pack["id"]), custom("Descuento", "-2")],
                        zone_id=conf["ssc"]["id"])  # montaje 09:00, retiro 23:00
    assert _log(b) == [
        ("logistics", "transport_out", "25.00"), ("logistics", "setup", "40.00"),
        ("logistics", "transport_back", "25.00"), ("logistics_surcharge", "transport_back", "15.00"),
        ("logistics", "teardown", "15.00"), ("logistics_surcharge", "teardown", "15.00"),
    ]
    others = [(x["id"], x["kind"], x["unit_price"]) for x in b["lines"] if not x["kind"].startswith("logistics")]

    b = await o.patch(f"/bookings/{b['id']}", {"zone_id": conf["ste"]["id"]})
    assert _log(b)[0] == ("logistics", "transport_out", "35.00")
    await o.to(b["id"], "quoted")
    b = await o.patch(f"/bookings/{b['id']}", {"setup_start": at(0, 5)})  # Madrugada
    assert ("logistics_surcharge", "setup", "30.00") in _log(b)
    b = await o.patch(f"/bookings/{b['id']}", {"event_end": at(0, 18), "pickup_end": at(0, 19)})
    assert [x for x in _log(b) if x[1] in ("teardown", "transport_back")] == [
        ("logistics", "transport_back", "35.00"), ("logistics", "teardown", "15.00"),
    ]
    # Las líneas de elementos, packs y manuales no se tocan
    assert [(x["id"], x["kind"], x["unit_price"]) for x in b["lines"]
            if not x["kind"].startswith("logistics")] == others
    # Sacar la zona borra la logística
    b = await o.patch(f"/bookings/{b['id']}", {"zone_id": None})
    assert _log(b) == [] and b["zone"] is None

    # Cambiar otra fecha (inicio del evento) no regenera: mismas filas
    b = await o.patch(f"/bookings/{b['id']}", {"zone_id": conf["ste"]["id"]})
    ids = [x["id"] for x in b["lines"]]
    b = await o.patch(f"/bookings/{b['id']}", {"event_start": at(0, 10)})
    assert [x["id"] for x in b["lines"]] == ids


async def test_confirmada_queda_congelada(shop, conf):  # noqa: F811
    o = shop.owner
    b = await o.confirmed([item(shop.esfera["id"])], zone_id=conf["ste"]["id"])
    before = [(x["id"], x["unit_price"]) for x in b["lines"]]
    await o.patch(f"/booking-zones/{conf['ste']['id']}", {"transport_out_price": "99"})
    b = await o.patch(f"/bookings/{b['id']}", {"setup_start": at(0, 5)})
    assert [(x["id"], x["unit_price"]) for x in b["lines"]] == before
    for status in ("confirmed",):
        err = await o.error("POST", f"/bookings/{b['id']}/logistics/recalculate", 409, "bookings.logistics_frozen")
        assert err["params"]["status"] == status
    await o.to(b["id"], "cancelled")
    await o.error("POST", f"/bookings/{b['id']}/logistics/recalculate", 409, "bookings.logistics_frozen")


async def test_recalcular_toma_la_configuracion_de_hoy(shop, conf):  # noqa: F811
    o = shop.owner
    b = await o.booking([item(shop.esfera["id"])], zone_id=conf["ste"]["id"])
    await o.patch(f"/booking-zones/{conf['ste']['id']}", {"transport_out_price": "50", "teardown_price": "0"})
    await o.patch(f"/booking-surcharges/{conf['noc']['id']}", {"teardown_extra": "0", "transport_back_extra": "1"})
    b = await o.get(f"/bookings/{b['id']}")
    assert _log(b)[0] == ("logistics", "transport_out", "35.00")  # al leer no cambia
    seller = await shop.as_("seller@x.test")
    b = await seller.post(f"/bookings/{b['id']}/logistics/recalculate", None, expect=200)
    assert _log(b) == [
        ("logistics", "transport_out", "50.00"), ("logistics", "setup", "40.00"),
        ("logistics", "transport_back", "35.00"), ("logistics_surcharge", "transport_back", "1.00"),
    ]
    assert b["total"] == "132.00" and b["warnings"] == []  # 6 + 50 + 40 + 35 + 1


# --------------------------------------------------------- PUT /lines y edición


async def test_put_lines_respeta_la_logistica(shop, conf):  # noqa: F811
    o = shop.owner
    b = await o.booking([item(shop.esfera["id"]), custom("Flete", "5")], zone_id=conf["ssc"]["id"])
    _esfera, flete, *logs = b["lines"]
    # Sin las de logística y con una "nueva" de logística sin id: se conservan y se ignora la nueva
    b = await o.put(f"/bookings/{b['id']}/lines", {"lines": [
        {"id": flete["id"], "quantity": 1},
        {"kind": "logistics", "description": "Truco", "unit_price": "1"},
        {"kind": "custom", "description": "Armado", "unit_price": "10"},
    ]})
    assert [x["description"] for x in b["lines"]][:2] == ["Flete", "Armado"]
    assert [x["id"] for x in b["lines"][2:]] == [x["id"] for x in logs]
    assert "Truco" not in {x["description"] for x in b["lines"]}

    # SELL las puede reenviar tal cual, pero no cambiarlas
    seller = await shop.as_("seller@x.test")
    same = [{"id": x["id"]} for x in b["lines"]]
    await seller.put(f"/bookings/{b['id']}/lines", {"lines": same})
    changed = [{"id": x["id"]} for x in b["lines"]]
    changed[2] = {"id": logs[0]["id"], "unit_price": "1.00"}
    await seller.error("PUT", f"/bookings/{b['id']}/lines", 403, "bookings.logistics_line_manage_only",
                       json={"lines": changed})
    # MANAGE sí (precio y descripción); la cantidad no cambia; queda marcada
    manager = await shop.as_("manager@x.test")
    changed[2] = {"id": logs[0]["id"], "unit_price": "20", "description": "Ida con descuento", "quantity": 3}
    b = await manager.put(f"/bookings/{b['id']}/lines", {"lines": changed})
    edited = next(x for x in b["lines"] if x["id"] == logs[0]["id"])
    assert (edited["unit_price"], edited["description"], edited["quantity"], edited["edited"]) == (
        "20.00", "Ida con descuento", 1, True,
    )
    assert b["logistics_edited"] is True
    changed[2] = {"id": logs[0]["id"], "unit_price": "-1"}  # el schema acepta negativos (descuentos)
    await manager.error("PUT", f"/bookings/{b['id']}/lines", 400, "bookings.line_price_negative",
                        json={"lines": changed})
    # Un recálculo la pisa y lo avisa
    b = await o.post(f"/bookings/{b['id']}/logistics/recalculate", None, expect=200)
    assert [w["code"] for w in b["warnings"]] == ["bookings.warning.logistics_overwritten"]
    assert b["logistics_edited"] is False
    assert _log(b)[0] == ("logistics", "transport_out", "25.00")


# ---------------------------------------------------------------- vencimiento


async def test_vencimiento_de_la_cotizacion(shop, world):  # noqa: F811
    o = shop.owner
    with admin(world.pg) as c:
        c.execute("UPDATE platform.tenants SET timezone = 'Asia/Tokyo' WHERE slug = 'tenant-a'")
    await o.patch("/bookings/settings", {"quote_validity_days": 5})
    b = await o.booking([item(shop.esfera["id"])])
    assert b["quote_expires_at"] is None
    tz = ZoneInfo("Asia/Tokyo")
    before = datetime.now(tz).date()
    b = await o.to(b["id"], "quoted")
    after = datetime.now(tz).date()
    expected = {f"{d + timedelta(days=5)}T23:59:59+09:00" for d in (before, after)}
    assert b["quote_expires_at"] in expected
    assert (await o.get("/bookings", params={"status": "quoted"}))["items"][0]["quote_expires_at"] == (
        b["quote_expires_at"]
    )
    # Volver a cotizada desde confirmada lo recalcula con la configuración de hoy
    await o.to(b["id"], "confirmed")
    await o.patch("/bookings/settings", {"quote_validity_days": 1})
    b = await o.to(b["id"], "quoted")
    assert b["quote_expires_at"] in {f"{d + timedelta(days=1)}T23:59:59+09:00" for d in (before, after)}


async def test_settings_de_tiempos_y_vencimiento(shop):  # noqa: F811
    o = shop.owner
    st = await o.get("/bookings/settings")
    assert (st["quote_validity_days"], st["setup_duration_minutes"], st["teardown_duration_minutes"]) == (3, 120, 30)
    st = await o.patch("/bookings/settings", {"quote_validity_days": 7, "setup_duration_minutes": 90,
                                              "teardown_duration_minutes": 45})
    assert (st["quote_validity_days"], st["setup_duration_minutes"], st["teardown_duration_minutes"]) == (7, 90, 45)
    for bad in ({"quote_validity_days": 0}, {"quote_validity_days": 61}, {"setup_duration_minutes": -1},
                {"teardown_duration_minutes": 1441}, {"quote_validity_days": None}):
        await o.error("PATCH", "/bookings/settings", 422, "common.invalid_request", json=bad)
    seller = await shop.as_("seller@x.test")
    await seller.error("PATCH", "/bookings/settings", 403, "auth.forbidden", json={"quote_validity_days": 2})


# ------------------------------------------------------- permisos y aislamiento


async def test_permisos(shop, conf):  # noqa: F811
    b = await shop.owner.booking([item(shop.esfera["id"])], zone_id=conf["ssc"]["id"])
    zid, sid = conf["ssc"]["id"], conf["noc"]["id"]
    writes = [
        ("POST", "/booking-zones", {"name": "Nueva"}),
        ("PATCH", f"/booking-zones/{zid}", {"setup_price": "1"}),
        ("DELETE", f"/booking-zones/{zid}", None),
        ("PUT", "/booking-zones/order", {"ids": [zid]}),
        ("POST", "/booking-surcharges", {"name": "N", "start_time": "07:00", "end_time": "08:00"}),
        ("PATCH", f"/booking-surcharges/{sid}", {"setup_extra": "1"}),
        ("DELETE", f"/booking-surcharges/{sid}", None),
    ]
    for email in ("seller@x.test", "logistics@x.test"):
        api = await shop.as_(email)
        assert len(await api.get("/booking-zones")) == 2
        assert len(await api.get("/booking-surcharges")) == 2
        for method, path, body in writes:
            await api.error(method, path, 403, "auth.forbidden", json=body)
    lo = await shop.as_("logistics@x.test")
    await lo.error("POST", f"/bookings/{b['id']}/logistics/recalculate", 403, "auth.forbidden")
    seller = await shop.as_("seller@x.test")
    await seller.post(f"/bookings/{b['id']}/logistics/recalculate", None, expect=200)
    manager = await shop.as_("manager@x.test")
    await manager.post("/booking-zones", {"name": "De manager"})


async def test_un_negocio_no_ve_las_zonas_ni_franjas_de_otro(shop, conf):  # noqa: F811
    other = await shop.as_("owner-b@x.test", "tenant-b")
    assert await other.get("/booking-zones") == []
    assert await other.get("/booking-surcharges") == []
    await other.error("PATCH", f"/booking-zones/{conf['ssc']['id']}", 404, "bookings.zone_not_found",
                      json={"active": False})
    await other.error("DELETE", f"/booking-surcharges/{conf['noc']['id']}", 404, "bookings.surcharge_not_found")
    await other.error("POST", "/bookings", 404, "bookings.zone_not_found", json={
        "customer": {"name": "X"}, "title": "T", **NIGHT, "zone_id": conf["ssc"]["id"],
    })
    # Mismo nombre en otro negocio: no choca
    await other.post("/booking-zones", {"name": "Santa Tecla"})
