"""Disponibilidad: pico de uso con barrido, bordes, packs por sus componentes copiados, cotizaciones
que no bloquean, exclude_booking_id, el endpoint y el calendario."""

from datetime import UTC, datetime, timedelta

from app.modules.bookings.availability import peak
from bookings_helpers import at, item, pack, shop, window, world  # noqa: F401


def _d(h: int) -> datetime:
    return datetime(2030, 1, 1, tzinfo=UTC) + timedelta(hours=h)


def test_peak_barrido():
    ws, we = _d(0), _d(24)
    # Se solapan: suman
    assert peak([(_d(1), _d(5), 2), (_d(3), _d(8), 1)], ws, we) == 3
    # No se solapan entre sí: no suman aunque las dos caigan en la ventana
    assert peak([(_d(1), _d(3), 2), (_d(4), _d(8), 2)], ws, we) == 2
    # Borde: una termina justo cuando empieza otra
    assert peak([(_d(1), _d(4), 2), (_d(4), _d(8), 2)], ws, we) == 2
    # El pico dentro de la ventana (lo de afuera no cuenta)
    assert peak([(_d(1), _d(3), 5), (_d(2), _d(10), 1), (_d(9), _d(12), 1)], _d(4), _d(11)) == 2
    assert peak([(_d(1), _d(3), 5)], _d(3), _d(6)) == 0
    assert peak([], ws, we) == 0


async def test_solapadas_suman_y_las_que_no_no(shop):  # noqa: F811
    o, arco = shop.owner, shop.arco["id"]
    await o.confirmed([item(arco)], day=0)
    await o.confirmed([item(arco)], day=3)
    # Ventana de 0 a 5: hay dos reservas, pero nunca a la vez → pico 1
    r = await o.get("/availability", params={"item_ids": [arco], "start": at(0, 0), "end": at(5, 0)})
    (a,) = r["items"]
    assert (a["stock"], a["peak_reserved"], a["available"]) == (2, 1, 1)
    assert [b["code"] for b in a["bookings"]] == ["R-0001", "R-0002"]
    assert a["bookings"][0]["customer"]["name"] == "Cliente de prueba"
    # Una tercera que se pisa con la primera: pico 2, disponible 0
    await o.confirmed([item(arco)], day=0, title="Otra")
    r = await o.get("/availability", params={"item_ids": [arco], "start": at(0, 0), "end": at(5, 0)})
    assert (r["items"][0]["peak_reserved"], r["items"][0]["available"]) == (2, 0)


async def test_borde_una_termina_cuando_empieza_otra(shop):  # noqa: F811
    o, mesa = shop.owner, shop.mesa["id"]  # stock 1
    await o.confirmed([item(mesa)], day=0)  # retiro termina el día 1 a las 10:00
    b = await o.booking([item(mesa)], day=1, setup_start=at(1, 10), event_start=at(1, 16))
    assert b["warnings"] == [] and b["lines"][0]["availability"][0]["available"] == 1
    await o.to(b["id"], "quoted")
    await o.to(b["id"], "confirmed")
    # Un minuto antes sí se pisa
    c = await o.booking([item(mesa)], day=1, setup_start=at(1, 9, 59), event_start=at(1, 16))
    assert c["lines"][0]["availability"][0]["conflict"] is True


async def test_cotizaciones_y_borradores_no_bloquean(shop):  # noqa: F811
    o, mesa = shop.owner, shop.mesa["id"]
    q = await o.booking([item(mesa)])
    await o.to(q["id"], "quoted")
    await o.booking([item(mesa)])  # borrador
    r = await o.get("/availability", params={"item_ids": [mesa], "start": at(0, 0), "end": at(2, 0)})
    assert r["items"][0]["peak_reserved"] == 0
    # Y se puede confirmar otra en la misma ventana
    await o.confirmed([item(mesa)])
    # Ahora la cotización avisa el conflicto al leerla
    q = await o.get(f"/bookings/{q['id']}")
    assert q["has_conflict"] is True and q["warnings"][0]["params"]["available"] == 0


async def test_packs_cuentan_por_sus_componentes_copiados(shop):  # noqa: F811
    o, cat = shop.owner, shop.cat
    b = await o.confirmed([pack(shop.pack["id"], 2)])  # 2 arcos + 8 esferas
    r = await o.get("/availability", params={
        "item_ids": [shop.arco["id"], shop.esfera["id"]], "start": at(0, 0), "end": at(2, 0),
    })
    assert {a["item"]["name"]: a["peak_reserved"] for a in r["items"]} == {"Arco dorado": 2, "Esfera rosa": 8}

    # El pack cambia después (ya no lleva arco, lleva 1 esfera): la reserva sigue con su copia
    await cat.patch(f"/packs/{shop.pack['id']}", {"items": [{"item_id": shop.esfera["id"], "quantity": 1}],
                                                 "price": "99.00"})
    r = await o.get("/availability", params={"item_ids": [shop.arco["id"]], "start": at(0, 0), "end": at(2, 0)})
    assert r["items"][0]["peak_reserved"] == 2
    d = await o.get(f"/bookings/{b['id']}")
    assert d["lines"][0]["unit_price"] == "60.00"
    assert {c["item"]["name"]: c["quantity"] for c in d["lines"][0]["components"]} == {
        "Arco dorado": 1, "Esfera rosa": 4,
    }
    # Un pack nuevo en la reserva toma la composición actual
    d = await o.put(f"/bookings/{b['id']}/lines", {"lines": [{"id": d["lines"][0]["id"], "quantity": 2},
                                                            pack(shop.pack["id"])]})
    assert [len(x["components"]) for x in d["lines"]] == [2, 1]
    assert d["lines"][1]["unit_price"] == "99.00"


async def test_exclude_booking_id_y_packs_en_el_endpoint(shop):  # noqa: F811
    o = shop.owner
    b = await o.confirmed([item(shop.arco["id"], 2)])
    params = {"pack_ids": [shop.pack["id"]], "start": at(0, 0), "end": at(2, 0)}
    r = await o.get("/availability", params=params)
    assert r["packs"][0]["available"] == 0  # sin arcos libres no se arma ninguno
    assert {a["item"]["name"]: a["available"] for a in r["items"]} == {"Arco dorado": 0, "Esfera rosa": 10}
    r = await o.get("/availability", params={**params, "exclude_booking_id": b["id"]})
    assert r["packs"][0]["available"] == 2  # 2 arcos / 1 y 10 esferas / 4
    assert r["packs"][0]["items"] == [
        {"item_id": i, "quantity": q} for i, q in sorted([(shop.arco["id"], 1), (shop.esfera["id"], 4)])
    ]
    assert r["start"] == at(0, 0)


async def test_archivados_cuentan_y_no_se_agregan(shop):  # noqa: F811
    o, cat = shop.owner, shop.cat
    await o.confirmed([item(shop.mesa["id"])])
    await cat.post(f"/items/{shop.mesa['id']}/archive", expect=200)
    r = await o.get("/availability", params={"item_ids": [shop.mesa["id"]], "start": at(0, 0), "end": at(2, 0)})
    assert r["items"][0]["peak_reserved"] == 1 and r["items"][0]["item"]["status"] == "archived"
    err = await o.error("POST", "/bookings", 409, "bookings.item_archived", json={
        "customer": {"name": "X"}, "title": "T", **window(), "lines": [item(shop.mesa["id"])],
    })
    assert err["params"] == {"name": "Mesa imperial"}
    await cat.post(f"/packs/{shop.pack['id']}/archive", expect=200)
    await o.error("POST", "/bookings", 409, "bookings.pack_archived", json={
        "customer": {"name": "X"}, "title": "T", **window(), "lines": [pack(shop.pack["id"])],
    })


async def test_ventana_invalida(shop):  # noqa: F811
    o = shop.owner
    await o.error("GET", "/availability", 400, "bookings.window_invalid",
                  params={"start": at(2, 0), "end": at(1, 0)})
    await o.error("GET", "/availability", 400, "bookings.window_too_long",
                  params={"start": "2030-01-01", "end": "2031-12-31"})
    await o.error("GET", "/availability", 422, "common.invalid_request",
                  params={"start": "mañana", "end": "2030-01-01"})


async def test_calendario(shop):  # noqa: F811
    o, cat = shop.owner, shop.cat
    c1 = await o.confirmed([item(shop.arco["id"]), pack(shop.pack["id"])], day=1)
    q = await o.booking([item(shop.mesa["id"])], day=2)
    await o.to(q["id"], "quoted")
    week = {"start": "2030-05-04", "end": "2030-05-10"}
    r = await o.get("/calendar", params=week)
    assert [x["item"]["name"] for x in r["items"]] == ["Arco dorado", "Esfera rosa"]
    arco = r["items"][0]
    assert (arco["stock"], arco["peak_reserved"], arco["available"]) == (2, 2, 0)
    assert [(b["code"], b["quantity"], b["status"]) for b in arco["blocks"]] == [(c1["code"], 2, "confirmed")]
    assert arco["blocks"][0]["setup_start"] == at(1, 9)
    # Con cotizadas
    r = await o.get("/calendar", params={**week, "include_quoted": True})
    mesa = next(x for x in r["items"] if x["item"]["name"] == "Mesa imperial")
    assert [(b["status"], b["quantity"]) for b in mesa["blocks"]] == [("quoted", 1)]
    assert mesa["peak_reserved"] == 0
    # Por categoría: aparecen aunque estén libres
    estructuras = await cat.category("Estructuras")
    libre = await cat.item("Arco libre", category_id=estructuras["id"])
    r = await o.get("/calendar", params={**week, "category_id": estructuras["id"]})
    assert [(x["item"]["id"], x["blocks"]) for x in r["items"]] == [(libre["id"], [])]
    r = await o.get("/calendar", params={**week, "item_ids": [shop.mesa["id"]]})
    assert [(x["item"]["name"], x["blocks"]) for x in r["items"]] == [("Mesa imperial", [])]
    # La semana siguiente, vacía
    r = await o.get("/calendar", params={"start": "2030-05-11", "end": "2030-05-17"})
    assert r["items"] == []
