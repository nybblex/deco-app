"""Recorrido básico: cliente al vuelo, líneas, totales, disponibilidad por línea y pagos."""

from bookings_helpers import admin, custom, item, pack, shop, world  # noqa: F401


async def test_reserva_completa(shop):  # noqa: F811
    o = shop.owner
    b = await o.post("/bookings", {
        "customer": {"name": "  Sofía   Hernández ", "phone": "7012-3456"},
        "title": "Quince de Valeria", "setup_start": "2030-05-04T09:00:00-06:00",
        "event_start": "2030-05-04T16:00:00-06:00", "event_end": "2030-05-04T23:00:00-06:00",
        "pickup_end": "2030-05-05T10:00:00-06:00", "venue_address": "Club Campestre",
        "lines": [item(shop.arco["id"]), pack(shop.pack["id"], 2), custom("Flete", "25.50"),
                  custom("Descuento", "-10.00")],
    })
    assert (b["number"], b["code"], b["status"], b["title"]) == (1, "R-0001", "draft", "Quince de Valeria")
    assert b["customer"]["name"] == "Sofía Hernández" and b["customer"]["phone"] == "+50370123456"
    assert b["setup_start"] == "2030-05-04T09:00:00-06:00"
    assert [x["kind"] for x in b["lines"]] == ["item", "pack", "custom", "custom"]
    arco, pk, _flete, _desc = b["lines"]
    assert (arco["description"], arco["unit_price"], arco["line_total"]) == ("Arco dorado", "35.00", "35.00")
    assert (pk["description"], pk["unit_price"], pk["line_total"], pk["quantity"]) == ("Pack arco", "60.00", "120.00", 2)
    assert {(c["item"]["name"], c["quantity"], c["total_quantity"]) for c in pk["components"]} == {
        ("Arco dorado", 1, 2), ("Esfera rosa", 4, 8),
    }
    assert (b["subtotal"], b["discount_total"], b["total"]) == ("180.50", "10.00", "170.50")
    assert (b["deposit_percent"], b["deposit_amount"], b["deposit_manual"]) == ("50.00", "85.25", False)
    assert (b["paid_total"], b["balance"], b["currency"]) == ("0.00", "170.50", "USD")
    # El arco se pide 3 veces (1 suelto + 2 en packs) y hay 2: conflicto (avisa, no bloquea)
    assert arco["availability"] == [{
        "item_id": shop.arco["id"], "needed": 3, "stock": 2, "reserved": 0, "available": 2, "conflict": True,
    }]
    assert {a["item_id"] for a in pk["availability"]} == {shop.arco["id"], shop.esfera["id"]}
    assert b["has_conflict"] is True
    assert [w["code"] for w in b["warnings"]] == ["bookings.warning.insufficient_stock"]
    assert "Arco dorado" in b["warnings"][0]["message"]
    assert await o.get(f"/bookings/{b['id']}") == b

    # Pagos: seña, saldo y devolución
    b = await o.post(f"/bookings/{b['id']}/payments", {"kind": "deposit", "amount": "85.25", "method": "transfer"})
    b = await o.post(f"/bookings/{b['id']}/payments",
                     {"kind": "balance", "amount": "100", "method": "cash", "paid_on": "2030-05-04", "note": "Efectivo"})
    b = await o.post(f"/bookings/{b['id']}/payments", {"kind": "refund", "amount": "14.75", "method": "cash"})
    assert (b["paid_total"], b["refunded_total"], b["deposit_paid"], b["balance"]) == (
        "170.50", "14.75", "85.25", "0.00",
    )
    assert [p["kind"] for p in b["payments"]][-1] in ("refund", "balance")


async def test_numeracion_correlativa_por_negocio(shop, world):  # noqa: F811
    o = shop.owner
    assert [(await o.booking())["code"] for _ in range(3)] == ["R-0001", "R-0002", "R-0003"]
    other = await shop.as_("owner-b@x.test", "tenant-b")
    assert (await other.booking())["code"] == "R-0001"
    assert (await o.get("/bookings/settings"))["next_code"] == "R-0004"
