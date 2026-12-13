"""Transiciones válidas e inválidas, volver a cotizada libera, realizar después del evento,
cancelar (motivo, seña retenida, MANAGE si estaba confirmada) y el cron de autocompletado."""

from datetime import UTC, date, datetime, timedelta

import pytest
from app.modules.bookings import service
from bookings_helpers import Api, admin, item, shop, world  # noqa: F401

PAST = date(2026, 1, 10)  # las del cuadro de transiciones ya terminaron (se pueden realizar)
STATUSES = ("draft", "quoted", "confirmed", "completed", "cancelled")
VALID = {
    ("draft", "quoted"), ("draft", "cancelled"), ("quoted", "confirmed"), ("quoted", "cancelled"),
    ("confirmed", "quoted"), ("confirmed", "completed"), ("confirmed", "cancelled"),
}
PATH = {  # cómo llegar a cada estado desde borrador
    "draft": [], "quoted": ["quoted"], "confirmed": ["quoted", "confirmed"],
    "completed": ["quoted", "confirmed", "completed"], "cancelled": ["cancelled"],
}


def test_tabla_de_transiciones():
    assert {(a, b) for a, tos in service.TRANSITIONS.items() for b in tos} == VALID


@pytest.mark.parametrize("frm", STATUSES)
async def test_todas_las_transiciones(shop, frm):  # noqa: F811
    o = shop.owner
    for to in STATUSES:
        b = await o.booking([item(shop.esfera["id"])], base=PAST, title=f"{frm}-{to}")
        for step in PATH[frm]:
            await o.to(b["id"], step)
        if (frm, to) in VALID:
            d = await o.to(b["id"], to)
            assert d["status"] == to
        else:
            err = await o.error("POST", f"/bookings/{b['id']}/transition", 409, "bookings.invalid_transition",
                                json={"to": to, "cancel_reason": "x"})
            assert err["params"] == {"from": frm, "to": to}


async def test_volver_a_cotizada_libera_el_stock(shop):  # noqa: F811
    o = shop.owner
    a = await o.confirmed([item(shop.mesa["id"])])
    b = await o.booking([item(shop.mesa["id"])], title="Espera")
    await o.to(b["id"], "quoted")
    await o.error("POST", f"/bookings/{b['id']}/transition", 409, "bookings.insufficient_stock",
                  json={"to": "confirmed"})
    a = await o.to(a["id"], "quoted")
    assert a["confirmed_at"] is None and a["has_conflict"] is False
    assert (await o.to(b["id"], "confirmed"))["status"] == "confirmed"
    # Y ahora la que volvió a cotizada muestra el conflicto
    assert (await o.get(f"/bookings/{a['id']}"))["has_conflict"] is True


async def test_sin_lineas_no_se_cotiza_ni_confirma(shop):  # noqa: F811
    o = shop.owner
    b = await o.booking([])
    await o.error("POST", f"/bookings/{b['id']}/transition", 409, "bookings.no_lines", json={"to": "quoted"})
    assert (await o.to(b["id"], "cancelled"))["status"] == "cancelled"


async def test_realizada_solo_despues_del_evento(shop):  # noqa: F811
    o = shop.owner
    b = await o.confirmed([item(shop.esfera["id"])])  # en 2030
    await o.error("POST", f"/bookings/{b['id']}/transition", 409, "bookings.not_finished", json={"to": "completed"})
    p = await o.confirmed([item(shop.esfera["id"])], base=PAST)
    d = await o.to(p["id"], "completed")
    assert d["completed_at"] and d["lines"][0]["availability"] == [] and d["warnings"] == []
    # Solo lectura, salvo los pagos
    await o.error("PATCH", f"/bookings/{p['id']}", 409, "bookings.not_editable", json={"title": "Otro"})
    await o.error("PUT", f"/bookings/{p['id']}/lines", 409, "bookings.not_editable", json={"lines": []})
    d = await o.post(f"/bookings/{p['id']}/payments", {"kind": "balance", "amount": "6.00", "method": "cash"})
    assert d["balance"] == "0.00"


async def test_cancelar(shop):  # noqa: F811
    o = shop.owner
    b = await o.booking([item(shop.esfera["id"])])
    await o.error("POST", f"/bookings/{b['id']}/transition", 400, "bookings.cancel_reason_required",
                  json={"to": "cancelled", "cancel_reason": "  "})
    d = await o.to(b["id"], "cancelled", cancel_reason="Cambió de fecha")
    assert (d["status"], d["cancel_reason"], d["deposit_retained"]) == ("cancelled", "Cambió de fecha", True)
    assert d["cancelled_at"] and d["has_conflict"] is False
    # La configuración cambia el default; también se puede elegir al cancelar
    await o.patch("/bookings/settings", {"retain_deposit_on_cancel": False})
    c = await o.booking([item(shop.esfera["id"])])
    assert (await o.to(c["id"], "cancelled"))["deposit_retained"] is False
    c = await o.booking([item(shop.esfera["id"])])
    assert (await o.to(c["id"], "cancelled", deposit_retained=True))["deposit_retained"] is True
    with admin(shop.w.pg) as conn:
        (data,) = conn.execute(
            "SELECT data FROM platform.audit_log WHERE action = 'bookings.status_changed' AND entity_id = %s",
            (b["id"],),
        ).fetchone()
    assert data == {"number": 1, "from": "draft", "to": "cancelled", "reason": "Cambió de fecha",
                    "deposit_retained": True}


async def test_cancelar_una_confirmada_es_de_manage(shop):  # noqa: F811
    seller = await shop.as_("seller@x.test")
    b = await seller.confirmed([item(shop.esfera["id"])])
    await seller.error("POST", f"/bookings/{b['id']}/transition", 403, "auth.forbidden",
                       json={"to": "cancelled", "cancel_reason": "x"})
    q = await seller.booking([item(shop.esfera["id"])])
    await seller.to(q["id"], "quoted")
    assert (await seller.to(q["id"], "cancelled"))["status"] == "cancelled"
    manager = await shop.as_("manager@x.test")
    assert (await manager.to(b["id"], "cancelled"))["status"] == "cancelled"


async def test_cron_de_autocompletado(shop):  # noqa: F811
    o = shop.owner
    now = datetime(2030, 5, 10, 12, tzinfo=UTC)
    vieja = await o.confirmed([item(shop.esfera["id"])], day=0)  # retiro 2030-05-05 16:00 UTC
    reciente = await o.confirmed([item(shop.esfera["id"])], day=5)  # retiro 2030-05-10 16:00 UTC: no
    cotizada = await o.booking([item(shop.esfera["id"])], day=0)
    await o.to(cotizada["id"], "quoted")
    cat_b = await shop.w.as_("owner-b@x.test", "tenant-b")
    de_b = await cat_b.item("Silla", stock_quantity=5)
    b_owner = Api(cat_b.client, "tenant-b")
    otra = await b_owner.confirmed([item(de_b["id"])], day=-1)
    assert await service.autocomplete(now) == 2
    assert (await b_owner.get(f"/bookings/{otra['id']}"))["status"] == "completed"
    assert (await o.get(f"/bookings/{vieja['id']}"))["status"] == "completed"
    assert (await o.get(f"/bookings/{reciente['id']}"))["status"] == "confirmed"
    assert (await o.get(f"/bookings/{cotizada['id']}"))["status"] == "quoted"
    assert await service.autocomplete(now) == 0
    assert await service.autocomplete(now + timedelta(days=1)) == 0  # retiro + 24 h = 05-11 16:00 UTC
    assert await service.autocomplete(now + timedelta(days=1, hours=5)) == 1
    with admin(shop.w.pg) as conn:
        rows = conn.execute(
            "SELECT actor_user_id, data FROM platform.audit_log WHERE action = 'bookings.status_changed'"
            " AND data->>'auto' = 'true' ORDER BY id"
        ).fetchall()
    assert [(a, d["to"]) for a, d in rows] == [(None, "completed")] * 3


def test_cron_registrado():
    from app.workers import bookings

    assert bookings.AUTOCOMPLETE_TASK == "bookings-autocomplete"
    assert service.AUTOCOMPLETE_AFTER == timedelta(hours=24)
