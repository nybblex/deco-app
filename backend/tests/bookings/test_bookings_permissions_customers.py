"""Permisos por rol, auditoría vía rol de plataforma, clientes (teléfono, búsqueda, baja) y el
listado con filtros."""

import pytest
from bookings_helpers import actions, admin, custom, item, shop, world  # noqa: F401

ZERO = "00000000-0000-0000-0000-000000000000"


def _writes(b: str, customer: str, payment: str) -> list[tuple[str, str, dict | None]]:
    return [
        ("POST", "/customers", {"name": "Nuevo"}),
        ("PATCH", f"/customers/{customer}", {"notes": "x"}),
        ("DELETE", f"/customers/{ZERO}", None),
        ("POST", "/bookings", {"customer_id": customer, "title": "T", "setup_start": "2030-01-01T10:00:00Z",
                               "event_start": "2030-01-01T11:00:00Z", "event_end": "2030-01-01T12:00:00Z",
                               "pickup_end": "2030-01-01T13:00:00Z"}),
        ("PATCH", f"/bookings/{b}", {"notes": "x"}),
        ("PUT", f"/bookings/{b}/lines", {"lines": []}),
        ("POST", f"/bookings/{b}/transition", {"to": "quoted"}),
        ("POST", f"/bookings/{b}/payments", {"kind": "deposit", "amount": "1.00", "method": "cash"}),
        ("DELETE", f"/bookings/{b}/payments/{payment}", None),
        ("PATCH", "/bookings/settings", {"deposit_percent": "40"}),
    ]


@pytest.fixture()
async def datos(shop):  # noqa: F811
    o = shop.owner
    c = await o.customer("Sofía", "7012-3456")
    b = await o.booking([item(shop.esfera["id"])], customer_id=c["id"])
    b = await o.post(f"/bookings/{b['id']}/payments", {"kind": "deposit", "amount": "1.00", "method": "cash"})
    return {"booking": b["id"], "customer": c["id"], "payment": b["payments"][0]["id"]}


async def test_logistics_solo_lee(shop, datos):  # noqa: F811
    lo = await shop.as_("logistics@x.test")
    assert (await lo.get("/bookings"))["total"] == 1
    await lo.get(f"/bookings/{datos['booking']}")
    await lo.get("/customers")
    await lo.get(f"/customers/{datos['customer']}")
    await lo.get("/bookings/upcoming")
    await lo.get("/bookings/settings")
    await lo.get("/calendar", params={"start": "2030-05-01", "end": "2030-05-31"})
    await lo.get("/availability", params={"start": "2030-05-01", "end": "2030-05-31"})
    for method, path, body in _writes(datos["booking"], datos["customer"], datos["payment"]):
        await lo.error(method, path, 403, "auth.forbidden", json=body)


async def test_seller_cotiza_y_confirma_pero_no_lo_de_manage(shop, datos):  # noqa: F811
    seller = await shop.as_("seller@x.test")
    manage_only = {"DELETE /bookings/{b}/payments/{p}", "PATCH /bookings/settings"}
    b, c, p = datos["booking"], datos["customer"], datos["payment"]
    for method, path, body in _writes(b, c, p):
        r = await seller.req(method, path, json=body)
        key = f"{method} {path.replace(b, '{b}').replace(p, '{p}')}"
        if key in manage_only:
            assert r.status_code == 403, (key, r.text)
        else:
            assert r.status_code < 300 or r.json()["error"]["code"] != "auth.forbidden", (key, r.text)
    # (las escrituras de arriba vaciaron las líneas) cotiza y confirma
    await seller.put(f"/bookings/{b}/lines", {"lines": [item(shop.esfera["id"])]})
    await seller.to(b, "quoted")
    assert (await seller.to(b, "confirmed"))["status"] == "confirmed"


@pytest.mark.parametrize("email", ["manager@x.test", "owner@x.test", "admin@x.test", "superadmin@x.test"])
async def test_manage_y_plataforma_hacen_todo(shop, datos, email):  # noqa: F811
    api = await shop.as_(email)
    for method, path, body in _writes(datos["booking"], datos["customer"], datos["payment"]):
        r = await api.req(method, path, json=body)
        assert r.status_code != 403 and r.status_code < 500, (method, path, r.text)


async def test_sin_acceso_404_y_anonimo_401(shop):  # noqa: F811
    other = await shop.as_("owner-b@x.test", "tenant-a")
    await other.error("GET", "/bookings", 404, "platform.tenant_not_found")
    anon = await shop.w.make_client()
    r = await anon.get("/api/tenants/tenant-a/bookings")
    assert (r.status_code, r.json()["error"]["code"]) == (401, "auth.not_authenticated")


async def test_auditoria_via_rol_de_plataforma(shop):  # noqa: F811
    api = await shop.as_("admin@x.test")
    b = await api.booking([item(shop.esfera["id"])])
    await api.to(b["id"], "quoted")
    with admin(shop.w.pg) as c:
        rows = c.execute(
            "SELECT action, actor_user_id, actor_platform_role FROM platform.audit_log"
            " WHERE action LIKE 'bookings.%%' ORDER BY id"
        ).fetchall()
    assert rows == [
        ("bookings.customer_created", shop.w.ids["admin"], "admin"),
        ("bookings.created", shop.w.ids["admin"], "admin"),
        ("bookings.status_changed", shop.w.ids["admin"], "admin"),
    ]


async def test_auditoria_de_todo(shop):  # noqa: F811
    o = shop.owner
    c = await o.customer("Ana", "7000-0000")
    await o.patch(f"/customers/{c['id']}", {"email": "ana@example.com"})
    b = await o.booking([custom("x", "10.00")], customer_id=c["id"])
    await o.patch(f"/bookings/{b['id']}", {"title": "Otro"})
    b = await o.post(f"/bookings/{b['id']}/payments", {"kind": "deposit", "amount": "5.00", "method": "cash"})
    await o.delete(f"/bookings/{b['id']}/payments/{b['payments'][0]['id']}")
    await o.patch("/bookings/settings", {"deposit_percent": "40"})
    await o.patch("/bookings/settings", {"deposit_percent": "40"})  # sin cambios: no audita
    tmp = await o.customer("Borrar")
    await o.delete(f"/customers/{tmp['id']}")
    assert [a for a in actions(shop.w.pg) if a.startswith("bookings.")] == [
        "bookings.customer_created", "bookings.customer_updated", "bookings.created", "bookings.updated",
        "bookings.payment_added", "bookings.payment_deleted", "bookings.settings_updated",
        "bookings.customer_created", "bookings.customer_deleted",
    ]


# ---------------------------------------------------------------------- clientes


@pytest.mark.parametrize(("raw", "expected"), [
    ("7012-3456", "+50370123456"),
    ("7012 3456", "+50370123456"),
    ("503 7012 3456", "+50370123456"),
    ("+503 7012-3456", "+50370123456"),
    ("00503 70123456", "+50370123456"),
    ("+1 (305) 555-0100", "+13055550100"),
    ("2222-333", "2222-333"),  # no es un número de SV: queda como texto
    ("  int. 23  ", "int. 23"),
    ("   ", None),
])
def test_normalizar_telefono(raw, expected):
    from app.modules.bookings.service import normalize_phone

    assert normalize_phone(raw, "SV") == expected


async def test_clientes(shop):  # noqa: F811
    o = shop.owner
    c = await o.customer("  Sofía   Hernández ", "7012-3456", email=" SOFIA@Example.com ", notes="  ")
    assert (c["name"], c["phone"], c["email"], c["notes"], c["booking_count"]) == (
        "Sofía Hernández", "+50370123456", "sofia@example.com", None, 0,
    )
    err = await o.error("POST", "/customers", 409, "bookings.customer_phone_taken",
                        json={"name": "Otra", "phone": "503 7012 3456"})
    assert err["params"] == {"phone": "+50370123456", "customer_id": c["id"], "name": "Sofía Hernández"}
    await o.error("POST", "/customers", 400, "bookings.name_required", json={"name": "  "})
    await o.error("POST", "/customers", 400, "platform.email_invalid", json={"name": "X", "email": "no"})
    ana = await o.customer("Ana", "7234-5678")
    await o.error("PATCH", f"/customers/{ana['id']}", 409, "bookings.customer_phone_taken",
                  json={"phone": "70123456"})
    await o.error("PATCH", f"/customers/{ana['id']}", 422, "common.invalid_request", json={"name": None})
    ana = await o.patch(f"/customers/{ana['id']}", {"phone": None, "notes": "WhatsApp"})
    assert (ana["phone"], ana["notes"]) == (None, "WhatsApp")
    # Búsqueda por nombre, teléfono (escrito de otra forma) y email
    for q, names in (("sofí", ["Sofía Hernández"]), ("7012 3456", ["Sofía Hernández"]), ("example", ["Sofía Hernández"]),
                     ("a", ["Ana", "Sofía Hernández"])):
        assert [x["name"] for x in (await o.get("/customers", params={"q": q}))["items"]] == names, q
    # Con reservas no se borra; la ficha las lista
    b = await o.booking([], customer_id=c["id"])
    err = await o.error("DELETE", f"/customers/{c['id']}", 409, "bookings.customer_has_bookings")
    assert err["params"] == {"count": 1}
    d = await o.get(f"/customers/{c['id']}")
    assert d["booking_count"] == 1 and [x["id"] for x in d["bookings"]] == [b["id"]]
    assert d["last_booking_at"] == b["event_start"]
    listed = {x["name"]: x for x in (await o.get("/customers"))["items"]}
    assert (listed["Sofía Hernández"]["booking_count"], listed["Sofía Hernández"]["last_booking_at"]) == (
        1, b["event_start"],
    )
    assert (listed["Ana"]["booking_count"], listed["Ana"]["last_booking_at"]) == (0, None)
    await o.delete(f"/customers/{ana['id']}")
    await o.error("GET", f"/customers/{ana['id']}", 404, "bookings.customer_not_found")
    # Al vuelo con un teléfono que ya existe: 409 con el cliente (la UI ofrece usarlo)
    err = await o.error("POST", "/bookings", 409, "bookings.customer_phone_taken", json={
        "customer": {"name": "Sofi", "phone": "70123456"}, "title": "T", "setup_start": "2030-01-01T10:00:00Z",
        "event_start": "2030-01-01T11:00:00Z", "event_end": "2030-01-01T12:00:00Z",
        "pickup_end": "2030-01-01T13:00:00Z",
    })
    assert err["params"]["customer_id"] == c["id"]
    # Ni los dos ni ninguno
    await o.error("POST", "/bookings", 422, "common.invalid_request", json={
        "title": "T", "setup_start": "2030-01-01T10:00:00Z", "event_start": "2030-01-01T11:00:00Z",
        "event_end": "2030-01-01T12:00:00Z", "pickup_end": "2030-01-01T13:00:00Z",
    })


# ---------------------------------------------------------------------- listado


async def test_listado_filtros_y_proximos(shop):  # noqa: F811
    o = shop.owner
    sofia = await o.customer("Sofía Hernández", "7012-3456")
    a = await o.booking([item(shop.esfera["id"])], customer_id=sofia["id"], title="Quince de Valeria", day=0)
    b = await o.booking([item(shop.esfera["id"])], title="Boda Rivas", day=2)
    await o.to(b["id"], "quoted")
    c = await o.confirmed([item(shop.esfera["id"])], title="Cena", day=40)

    async def codes(**params):
        return [x["code"] for x in (await o.get("/bookings", params=params))["items"]]

    assert await codes() == ["R-0003", "R-0002", "R-0001"]
    assert await codes(status=["quoted", "confirmed"]) == ["R-0003", "R-0002"]
    assert await codes(customer_id=sofia["id"]) == ["R-0001"]
    assert await codes(q="r-0002") == ["R-0002"] and await codes(q="R2") == ["R-0002"]
    assert await codes(q="sofía") == ["R-0001"] and await codes(q="boda") == ["R-0002"]
    assert await codes(q="7012 3456") == ["R-0001"]  # el teléfono, escrito de otra forma
    assert await codes(sort="setup_start") == ["R-0001", "R-0002", "R-0003"]
    page = await o.get("/bookings", params={"limit": 2, "offset": 2})
    assert (page["total"], [x["code"] for x in page["items"]]) == (3, ["R-0001"])
    first = (await o.get("/bookings", params={"q": "Quince"}))["items"][0]
    assert first["customer"]["name"] == "Sofía Hernández" and first["total"] == "6.00"
    assert first["balance"] == "6.00" and first["has_conflict"] is False

    assert a and c


async def test_proximos_eventos(shop):  # noqa: F811
    from datetime import datetime

    from bookings_helpers import SV

    o = shop.owner
    today = datetime.now(SV).date()
    q = await o.booking([item(shop.esfera["id"])], base=today, day=3, title="Cotizada")
    await o.to(q["id"], "quoted")
    await o.booking([item(shop.esfera["id"])], base=today, day=3, title="Borrador")
    c = await o.confirmed([item(shop.esfera["id"])], base=today, day=30, title="Lejos")
    await o.confirmed([item(shop.esfera["id"])], base=today, day=-5, title="Pasada")
    assert [x["title"] for x in await o.get("/bookings/upcoming")] == ["Cotizada"]
    assert [x["id"] for x in await o.get("/bookings/upcoming", params={"days": 40})] == [q["id"], c["id"]]
    await o.error("GET", "/bookings/upcoming", 422, "common.invalid_request", params={"days": 0})
