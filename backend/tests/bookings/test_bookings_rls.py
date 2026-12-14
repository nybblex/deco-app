"""RLS y FKs compuestas de TODAS las tablas de reservas, como app_rw (la app), y los CHECKs."""

import importlib.util

import psycopg
import pytest
from app.modules.bookings import logistics, service
from bookings_helpers import Api, admin, app_rw, custom, item, pack, set_ctx, world  # noqa: F401
from conftest import BACKEND

VERSIONS = BACKEND / "migrations" / "versions"


def _migration(name: str = "0007_bookings"):
    spec = importlib.util.spec_from_file_location(f"m{name}", VERSIONS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_listas_de_la_migracion_coinciden_con_el_servicio():
    m, m8 = _migration(), _migration("0008_bookings_logistics")
    assert m.BOOKING_STATUSES == service.BOOKING_STATUSES
    assert m8.LINE_KINDS == service.LINE_KINDS  # 0008 sumó los de logística
    assert m8.LOGISTICS_CONCEPTS == logistics.CONCEPTS
    assert m.PAYMENT_KINDS == service.PAYMENT_KINDS
    assert m.PAYMENT_METHODS == service.PAYMENT_METHODS


TABLES = (
    _migration().TABLES + _migration("0008_bookings_logistics").TABLES + _migration("0009_bookings_quote_link").TABLES
)


async def _reservas(w, slug: str, sufijo: str) -> None:
    """Al menos una fila en cada tabla del módulo para el negocio."""
    cat = await w.as_("owner@x.test" if slug == "tenant-a" else "owner-b@x.test", slug)
    it = await cat.item(f"Item {sufijo}", stock_quantity=5)
    pk = await cat.pack(f"Pack {sufijo}", [(it["id"], 1)])
    api = Api(cat.client, slug)
    b = await api.booking([item(it["id"]), pack(pk["id"]), custom("Flete", "5.00")], title=f"Reserva {sufijo}")
    await api.post(f"/bookings/{b['id']}/payments", {"kind": "deposit", "amount": "5.00", "method": "cash"})
    await api.get("/bookings/settings")
    zone = await api.post("/booking-zones", {"name": f"Zona {sufijo}", "transport_out_price": "10"})
    await api.post("/booking-surcharges", {"name": f"Noche {sufijo}", "start_time": "19:00", "end_time": "00:00",
                                           "setup_extra": "5"})
    await api.patch(f"/bookings/{b['id']}", {"zone_id": zone["id"]})
    # Cotizada, con link y aceptada por el cliente (desde la página pública, sin sesión)
    await api.to(b["id"], "quoted")
    link = await api.post(f"/bookings/{b['id']}/quote-link", expect=200)
    token = link["url"].rsplit("/", 1)[1]
    version = (await api.get(f"/bookings/{b['id']}"))["quote_version"]
    r = await api.client.post(f"/q/{token}/accept", data={"name": f"Cliente {sufijo}", "agree": "1",
                                                           "quote_version": str(version)})
    assert r.status_code == 303, r.text


@pytest.fixture()
async def dos_negocios(world):  # noqa: F811
    await _reservas(world, "tenant-a", "A")
    await _reservas(world, "tenant-b", "B")
    return world


@pytest.mark.parametrize("table", TABLES)
async def test_aislamiento_por_tabla(dos_negocios, table):
    w = dos_negocios
    a, b = w.ids["a"], w.ids["b"]
    with admin(w.pg) as c:
        total_a = c.execute(f"SELECT count(*) FROM bookings.{table} WHERE tenant_id = %s", (a,)).fetchone()[0]
    assert total_a > 0, table
    with app_rw(w.pg) as c:
        set_ctx(c, tenant_id=b)
        assert c.execute(f"SELECT count(*) FROM bookings.{table} WHERE tenant_id = %s", (a,)).fetchone()[0] == 0
        assert c.execute(f"SELECT count(*) FROM bookings.{table} WHERE tenant_id <> %s", (b,)).fetchone()[0] == 0
        set_ctx(c, tenant_id=a)
        assert c.execute(f"SELECT count(*) FROM bookings.{table}").fetchone()[0] == total_a
        set_ctx(c)
        assert c.execute(f"SELECT count(*) FROM bookings.{table}").fetchone()[0] == 0
        set_ctx(c, tenant_id=b)
        assert c.execute(f"DELETE FROM bookings.{table} WHERE tenant_id = %s", (a,)).rowcount == 0


def _one(c, table: str, tenant_id, col: str = "id", where: str = "TRUE"):
    return c.execute(
        f"SELECT {col} FROM {table} WHERE tenant_id = %s AND {where} LIMIT 1", (tenant_id,),
    ).fetchone()[0]


_BOOKING = ("INSERT INTO bookings.bookings (tenant_id, number, customer_id, title, setup_start, event_start,"
            " event_end, pickup_end, deposit_percent) VALUES (%(a)s, 99, {customer}, 'x', now(),"
            " now() + interval '1 hour', now() + interval '2 hours', now() + interval '3 hours', 50)")
_LINE = ("INSERT INTO bookings.booking_lines (tenant_id, booking_id, kind, item_id, pack_id, description, quantity,"
         " unit_price, line_total) VALUES (%(a)s, {booking}, '{kind}', {item}, {pack}, 'x', 1, 1, 1)")

CROSS_TENANT = [
    ("reserva con cliente de B", _BOOKING.format(customer="%(customer_b)s")),
    ("línea en reserva de B", _LINE.format(booking="%(booking_b)s", kind="custom", item="NULL", pack="NULL")),
    ("línea con elemento de B", _LINE.format(booking="%(booking_a)s", kind="item", item="%(item_b)s", pack="NULL")),
    ("línea con pack de B", _LINE.format(booking="%(booking_a)s", kind="pack", item="NULL", pack="%(pack_b)s")),
    ("componente de una línea de B",
     ("INSERT INTO bookings.booking_line_components (tenant_id, line_id, item_id, quantity)"
      " VALUES (%(a)s, %(line_b)s, %(item_a)s, 1)")),
    ("componente con elemento de B",
     ("INSERT INTO bookings.booking_line_components (tenant_id, line_id, item_id, quantity)"
      " VALUES (%(a)s, %(line_a)s, %(item_b)s, 1)")),
    ("reserva con zona de B", "UPDATE bookings.bookings SET zone_id = %(zone_b)s WHERE tenant_id = %(a)s"),
    ("link de una reserva de B",
     ("INSERT INTO bookings.booking_quote_links (tenant_id, booking_id, token, token_hash)"
      " VALUES (%(a)s, %(booking_b)s, repeat('x', 43), '\\x01')")),
    ("aceptación de una reserva de B",
     ("INSERT INTO bookings.booking_acceptances (tenant_id, booking_id, quote_version, total, deposit_amount,"
      " terms_text, customer_name) VALUES (%(a)s, %(booking_b)s, 1, 1, 1, 'x', 'x')")),
    ("pago de una reserva de B",
     ("INSERT INTO bookings.payments (tenant_id, booking_id, kind, amount, paid_on, method)"
      " VALUES (%(a)s, %(booking_b)s, 'deposit', 1, current_date, 'cash')")),
]


@pytest.mark.parametrize(("desc", "sql"), CROSS_TENANT, ids=[d for d, _ in CROSS_TENANT])
async def test_fk_compuesta_impide_referenciar_otro_negocio(dos_negocios, desc, sql):
    w = dos_negocios
    a, b = w.ids["a"], w.ids["b"]
    with admin(w.pg) as c:
        params = {
            "a": a, "customer_b": _one(c, "bookings.customers", b), "booking_a": _one(c, "bookings.bookings", a),
            "booking_b": _one(c, "bookings.bookings", b), "item_a": _one(c, "catalog.items", a),
            "item_b": _one(c, "catalog.items", b), "pack_b": _one(c, "catalog.packs", b),
            "zone_b": _one(c, "bookings.booking_zones", b),
            "line_a": _one(c, "bookings.booking_lines", a, where="kind = 'pack'"),
            "line_b": _one(c, "bookings.booking_lines", b, where="kind = 'pack'"),
        }
    with app_rw(w.pg) as c:
        set_ctx(c, tenant_id=a)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            c.execute(sql, params)
    with admin(w.pg) as c, pytest.raises(psycopg.errors.ForeignKeyViolation):
        c.execute(sql, params)


async def test_por_la_api_no_se_usa_lo_de_otro_negocio(dos_negocios):
    w = dos_negocios
    with admin(w.pg) as c:
        b = w.ids["b"]
        customer_b, item_b = _one(c, "bookings.customers", b), _one(c, "catalog.items", b)
        pack_b, booking_b = _one(c, "catalog.packs", b), _one(c, "bookings.bookings", b)
    cat = await w.as_("owner@x.test")
    api = Api(cat.client, "tenant-a")
    base = {"title": "T", "setup_start": "2030-01-01T10:00:00Z", "event_start": "2030-01-01T11:00:00Z",
            "event_end": "2030-01-01T12:00:00Z", "pickup_end": "2030-01-01T13:00:00Z"}
    await api.error("POST", "/bookings", 404, "bookings.customer_not_found", json={**base, "customer_id": str(customer_b)})
    own = await api.booking([])
    await api.error("PUT", f"/bookings/{own['id']}/lines", 404, "bookings.item_not_found",
                    json={"lines": [item(str(item_b))]})
    await api.error("PUT", f"/bookings/{own['id']}/lines", 404, "bookings.pack_not_found",
                    json={"lines": [pack(str(pack_b))]})
    await api.error("GET", f"/bookings/{booking_b}", 404, "bookings.booking_not_found")
    await api.error("GET", f"/customers/{customer_b}", 404, "bookings.customer_not_found")
    await api.error("PATCH", f"/bookings/{own['id']}", 404, "bookings.customer_not_found",
                    json={"customer_id": str(customer_b)})
    r = await api.get("/availability", params={"item_ids": [str(item_b)], "start": "2030-01-01", "end": "2030-01-02"})
    assert r["items"] == []


async def test_elemento_en_una_reserva_no_se_borra(dos_negocios):
    w = dos_negocios
    with app_rw(w.pg) as c:
        set_ctx(c, tenant_id=w.ids["a"])
        (item_id,) = c.execute("SELECT item_id FROM bookings.booking_lines WHERE kind = 'item' LIMIT 1").fetchone()
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            c.execute("DELETE FROM catalog.items WHERE id = %s", (item_id,))


async def test_checks_de_la_base(dos_negocios):
    w = dos_negocios
    a = w.ids["a"]
    for sql in (
        "UPDATE bookings.bookings SET event_start = setup_start - interval '1 minute'",
        "UPDATE bookings.bookings SET event_end = event_start",
        "UPDATE bookings.bookings SET pickup_end = event_end - interval '1 minute'",
        "UPDATE bookings.bookings SET status = 'pending'",
        "UPDATE bookings.bookings SET total = total + 1",
        "UPDATE bookings.bookings SET subtotal = 0, discount_total = 1, total = -1",
        "UPDATE bookings.bookings SET status = 'cancelled'",  # sin cancelled_at
        "UPDATE bookings.bookings SET status = 'confirmed'",  # sin confirmed_at
        "UPDATE bookings.bookings SET deposit_percent = 101",
        "UPDATE bookings.booking_lines SET unit_price = -1, line_total = -1 WHERE kind = 'item'",
        "UPDATE bookings.booking_lines SET line_total = line_total + 1",
        "UPDATE bookings.booking_lines SET quantity = 0, line_total = 0",
        "UPDATE bookings.booking_lines SET item_id = NULL WHERE kind = 'item'",
        "UPDATE bookings.booking_lines SET kind = 'item' WHERE kind = 'custom'",
        "UPDATE bookings.booking_line_components SET quantity = 0",
        "UPDATE bookings.payments SET amount = 0",
        "UPDATE bookings.payments SET method = 'bitcoin'",
        "UPDATE bookings.settings SET deposit_percent = -1",
        "UPDATE bookings.customers SET name = ' '",
        "UPDATE bookings.booking_zones SET setup_price = -1",
        "UPDATE bookings.booking_zones SET name = ''",
        "UPDATE bookings.booking_time_surcharges SET end_time = start_time",
        "UPDATE bookings.booking_time_surcharges SET teardown_extra = -1",
        "UPDATE bookings.settings SET quote_validity_days = 0",
        "UPDATE bookings.settings SET setup_duration_minutes = -1",
        "UPDATE bookings.booking_lines SET kind = 'logistics' WHERE kind = 'custom'",  # sin concepto
        "UPDATE bookings.booking_lines SET logistics_concept = 'setup' WHERE kind = 'custom'",
        "UPDATE bookings.booking_lines SET logistics_concept = 'flete' WHERE kind = 'logistics'",
        "UPDATE bookings.bookings SET quote_version = -1",
        "UPDATE bookings.settings SET quote_terms = repeat('x', 10001)",
        "UPDATE bookings.booking_quote_links SET token = 'corto'",
        "UPDATE bookings.booking_acceptances SET customer_name = ' '",
        "UPDATE bookings.booking_acceptances SET quote_version = -1",
    ):
        with admin(w.pg) as c, pytest.raises(psycopg.errors.CheckViolation):
            c.execute(sql + " WHERE tenant_id = %(a)s" if "WHERE" not in sql else sql + " AND tenant_id = %(a)s",
                      {"a": a})
    # Número y teléfono únicos por negocio
    with admin(w.pg) as c, pytest.raises(psycopg.errors.UniqueViolation):
        c.execute("UPDATE bookings.customers SET phone = '+50370000000' WHERE tenant_id = %s", (a,))
        c.execute("INSERT INTO bookings.customers (tenant_id, name, phone) VALUES (%s, 'Otro', '+50370000000')", (a,))


async def test_link_por_token_solo_lee_el_link_activo(dos_negocios):
    """Sin negocio en el contexto, el hash del token deja LEER solo ese link activo (y nada más)."""
    from app.core.security import token_hash

    w = dos_negocios
    a = w.ids["a"]
    with admin(w.pg) as c:
        token, booking_id = c.execute(
            "SELECT token, booking_id FROM bookings.booking_quote_links WHERE tenant_id = %s", (a,),
        ).fetchone()
    with app_rw(w.pg) as c:
        set_ctx(c, quote_token_hash=token_hash(token))
        rows = c.execute("SELECT tenant_id, booking_id FROM bookings.booking_quote_links").fetchall()
        assert rows == [(a, booking_id)]
        # Ni la reserva ni nada del negocio: eso pide app.tenant_id
        for table in ("bookings", "booking_lines", "customers", "booking_acceptances"):
            assert c.execute(f"SELECT count(*) FROM bookings.{table}").fetchone()[0] == 0
        # Solo lectura
        assert c.execute("UPDATE bookings.booking_quote_links SET revoked_at = now()").rowcount == 0
        assert c.execute("DELETE FROM bookings.booking_quote_links").rowcount == 0
        set_ctx(c, quote_token_hash=token_hash(token + "x"))
        assert c.execute("SELECT count(*) FROM bookings.booking_quote_links").fetchone()[0] == 0
        c.rollback()
    with admin(w.pg) as c:
        c.execute("UPDATE bookings.booking_quote_links SET revoked_at = now() WHERE tenant_id = %s", (a,))
    with app_rw(w.pg) as c:
        set_ctx(c, quote_token_hash=token_hash(token))
        assert c.execute("SELECT count(*) FROM bookings.booking_quote_links").fetchone()[0] == 0
