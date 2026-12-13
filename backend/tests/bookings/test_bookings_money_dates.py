"""Plata (precio congelado, descuentos, total ≥ 0, seña, saldo, strings) y fechas (orden, zona
horaria del negocio, filtro de rango por solapamiento)."""

import pytest
from bookings_helpers import admin, at, custom, item, pack, shop, window, world  # noqa: F401


async def test_precio_congelado(shop):  # noqa: F811
    o, cat = shop.owner, shop.cat
    b = await o.booking([item(shop.arco["id"], 2), pack(shop.pack["id"])])
    await cat.patch(f"/items/{shop.arco['id']}", {"rental_price": "99.00"})
    await cat.patch(f"/packs/{shop.pack['id']}", {"price": "1.00"})
    d = await o.get(f"/bookings/{b['id']}")
    assert [x["unit_price"] for x in d["lines"]] == ["35.00", "60.00"] and d["total"] == "130.00"
    # El precio de hoy queda de referencia en cada línea
    assert [x["catalog_price"] for x in d["lines"]] == ["99.00", "1.00"]
    # Reordenar y cambiar cantidades conserva el precio; una línea nueva toma el vigente
    d = await o.put(f"/bookings/{b['id']}/lines", {"lines": [
        {"id": d["lines"][1]["id"], "quantity": 1}, {"id": d["lines"][0]["id"], "quantity": 3, "description": "Arcos"},
        item(shop.arco["id"]),
    ]})
    assert [(x["description"], x["unit_price"], x["position"]) for x in d["lines"]] == [
        ("Pack arco", "60.00", 0), ("Arcos", "35.00", 1), ("Arco dorado", "99.00", 2),
    ]
    assert d["total"] == "264.00"
    # El precio de una línea de elemento no se cambia (para eso, una línea libre negativa)
    await o.error("PUT", f"/bookings/{b['id']}/lines", 400, "bookings.line_price_not_editable",
                  json={"lines": [{"id": d["lines"][0]["id"], "quantity": 1, "unit_price": "1.00"}]})
    # Una línea que no es de la reserva
    other = await o.booking([custom("Flete", "10.00")])
    await o.error("PUT", f"/bookings/{b['id']}/lines", 404, "bookings.line_not_found",
                  json={"lines": [{"id": other["lines"][0]["id"], "quantity": 1}]})


async def test_descuento_solo_en_lineas_libres_y_total_no_negativo(shop):  # noqa: F811
    o = shop.owner
    b = await o.booking([item(shop.esfera["id"], 2), custom("Descuento", "-2.50")])
    assert (b["subtotal"], b["discount_total"], b["total"]) == ("12.00", "2.50", "9.50")
    # Precio en una línea de elemento: 422 (lo rechaza el schema)
    for line in ({**item(shop.esfera["id"]), "unit_price": "-1.00"}, {"kind": "item", "pack_id": shop.pack["id"]},
                 {"kind": "custom", "description": "x"}, {"id": b["lines"][0]["id"], "kind": "custom"}):
        await o.error("PUT", f"/bookings/{b['id']}/lines", 422, "common.invalid_request", json={"lines": [line]})
    for line in (custom("  ", "1.00"), {"kind": "custom", "unit_price": "1.00"}):
        await o.error("PUT", f"/bookings/{b['id']}/lines", 400, "bookings.line_description_required",
                      json={"lines": [line]})
    err = await o.error("PUT", f"/bookings/{b['id']}/lines", 400, "bookings.total_negative",
                        json={"lines": [item(shop.esfera["id"]), custom("Descuento", "-7.00")]})
    assert err["params"] == {"total": "-1.00"}
    assert (await o.get(f"/bookings/{b['id']}"))["total"] == "9.50"  # no cambió nada


async def test_sena_calculada_vs_manual(shop):  # noqa: F811
    o = shop.owner
    b = await o.booking([custom("Decoración", "99.99")])
    assert (b["deposit_percent"], b["deposit_amount"], b["deposit_manual"]) == ("50.00", "50.00", False)
    b = await o.patch(f"/bookings/{b['id']}", {"deposit_percent": "30"})
    assert b["deposit_amount"] == "30.00"  # 29.997 → 30.00
    b = await o.patch(f"/bookings/{b['id']}", {"deposit_amount": "40.00"})
    assert (b["deposit_amount"], b["deposit_manual"]) == ("40.00", True)
    b = await o.put(f"/bookings/{b['id']}/lines", {"lines": [{"id": b["lines"][0]["id"], "quantity": 2}]})
    assert b["deposit_amount"] == "40.00"  # manual: no se recalcula
    # Si el total baja de la seña manual, avisa
    b = await o.put(f"/bookings/{b['id']}/lines", {"lines": [custom("Chico", "10.00")]})
    assert [w["code"] for w in b["warnings"]] == ["bookings.warning.deposit_above_total"]
    await o.error("PATCH", f"/bookings/{b['id']}", 400, "bookings.deposit_above_total", json={"deposit_amount": "11"})
    b = await o.patch(f"/bookings/{b['id']}", {"deposit_amount": None})
    assert (b["deposit_amount"], b["deposit_manual"], b["warnings"]) == ("3.00", False, [])
    await o.error("PATCH", f"/bookings/{b['id']}", 400, "bookings.deposit_percent_invalid",
                  json={"deposit_percent": "100.01"})
    # El porcentaje del negocio es el default de las nuevas
    s = await o.patch("/bookings/settings", {"deposit_percent": "25"})
    assert s["deposit_percent"] == "25.00"
    n = await o.booking([custom("Algo", "100.00")])
    assert (n["deposit_percent"], n["deposit_amount"]) == ("25.00", "25.00")
    n = await o.booking([custom("Algo", "100.00")], deposit_amount="70.00")
    assert (n["deposit_amount"], n["deposit_manual"]) == ("70.00", True)


async def test_saldo_con_devoluciones_y_pagos(shop):  # noqa: F811
    o = shop.owner
    b = await o.booking([custom("Total", "200.00")])
    for kind, amount in (("deposit", "100.00"), ("other", "50.00"), ("refund", "30.00")):
        b = await o.post(f"/bookings/{b['id']}/payments", {"kind": kind, "amount": amount, "method": "transfer"})
    assert (b["paid_total"], b["refunded_total"], b["balance"]) == ("120.00", "30.00", "80.00")
    pid = next(p["id"] for p in b["payments"] if p["kind"] == "refund")
    seller = await shop.as_("seller@x.test")
    await seller.error("DELETE", f"/bookings/{b['id']}/payments/{pid}", 403, "auth.forbidden")
    await o.delete(f"/bookings/{b['id']}/payments/{pid}")
    assert (await o.get(f"/bookings/{b['id']}"))["balance"] == "50.00"
    await o.error("DELETE", f"/bookings/{b['id']}/payments/{pid}", 404, "bookings.payment_not_found")
    await o.error("POST", f"/bookings/{b['id']}/payments", 400, "bookings.payment_amount_invalid",
                  json={"kind": "deposit", "amount": "0.00", "method": "cash"})


@pytest.mark.parametrize(("path", "body"), [
    ("/payments", {"kind": "deposit", "amount": 10, "method": "cash"}),
    ("/payments", {"kind": "deposit", "amount": "10.001", "method": "cash"}),
    ("/payments", {"kind": "deposit", "amount": "-5", "method": "cash"}),
    ("/payments", {"kind": "tip", "amount": "5", "method": "cash"}),
    ("/lines", {"lines": [{"kind": "custom", "description": "x", "unit_price": 5}]}),
    ("", {"deposit_amount": 10}),
    ("", {"deposit_percent": 50}),
])
async def test_montos_como_string(shop, path, body):  # noqa: F811
    o = shop.owner
    b = await o.booking([])
    method = {"/payments": "POST", "/lines": "PUT", "": "PATCH"}[path]
    await o.error(method, f"/bookings/{b['id']}{path}", 422, "common.invalid_request", json=body)


async def test_orden_de_las_fechas(shop):  # noqa: F811
    o = shop.owner
    for bad in (
        window(setup_start=at(0, 17)),  # montaje después del inicio
        window(event_end=at(0, 16)),  # termina cuando empieza
        window(pickup_end=at(0, 22)),  # retiro antes del fin
    ):
        await o.error("POST", "/bookings", 400, "bookings.dates_out_of_order",
                      json={"customer": {"name": "X"}, "title": "T", **bad})
    b = await o.booking([])
    await o.error("PATCH", f"/bookings/{b['id']}", 400, "bookings.dates_out_of_order",
                  json={"event_start": at(1, 12)})
    # Montaje = inicio y fin = retiro valen
    await o.post("/bookings", {"customer": {"name": "X"}, "title": "T",
                               **window(setup_start=at(0, 16), pickup_end=at(0, 23))})
    # Sin offset: 422
    await o.error("POST", "/bookings", 422, "common.invalid_request", json={
        "customer": {"name": "X"}, "title": "T", **window(setup_start="2030-05-04T09:00:00"),
    })


async def test_zona_horaria_del_negocio(shop):  # noqa: F811
    """Una reserva del sábado a la noche en El Salvador cae el domingo en UTC; el filtro por día
    usa el día del negocio."""
    o = shop.owner
    b = await o.post("/bookings", {
        "customer": {"name": "X"}, "title": "Sábado noche",
        "setup_start": "2030-05-04T18:00:00-06:00", "event_start": "2030-05-04T20:00:00-06:00",
        "event_end": "2030-05-05T05:30:00Z", "pickup_end": "2030-05-05T05:59:00Z",  # 23:30 y 23:59 del sábado
    })
    assert (b["event_end"], b["pickup_end"]) == ("2030-05-04T23:30:00-06:00", "2030-05-04T23:59:00-06:00")
    with admin(shop.w.pg) as c:
        (utc,) = c.execute("SELECT event_end AT TIME ZONE 'UTC' FROM bookings.bookings WHERE id = %s",
                           (b["id"],)).fetchone()
    assert utc.isoformat() == "2030-05-05T05:30:00"  # en UTC ya es domingo
    sabado = await o.get("/bookings", params={"start": "2030-05-04", "end": "2030-05-04"})
    domingo = await o.get("/bookings", params={"start": "2030-05-05", "end": "2030-05-05"})
    assert b["id"] in [x["id"] for x in sabado["items"]]
    assert b["id"] not in [x["id"] for x in domingo["items"]]


async def test_filtro_de_rango_por_solapamiento(shop):  # noqa: F811
    o = shop.owner
    a = await o.booking([], day=0, title="Día 0")  # 04 09:00 → 05 10:00
    b = await o.booking([], day=3, title="Día 3")  # 07 09:00 → 08 10:00

    async def ids(**params):
        return {x["title"] for x in (await o.get("/bookings", params=params))["items"]}

    assert await ids(start="2030-05-05", end="2030-05-06") == {"Día 0"}  # el retiro del día 0
    assert await ids(start="2030-05-06", end="2030-05-06") == set()
    assert await ids(start="2030-05-01", end="2030-05-31") == {"Día 0", "Día 3"}
    # Borde con instantes: termina 05 10:00 → una ventana que empieza ahí no la incluye
    assert await ids(start=at(1, 10), end=at(2, 0)) == set()
    assert await ids(start=at(1, 9, 59), end=at(2, 0)) == {"Día 0"}
    assert await ids(end="2030-05-04") == {"Día 0"}
    assert await ids(start="2030-05-08") == {"Día 3"}
    assert a and b
