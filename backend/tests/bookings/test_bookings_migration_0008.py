"""Migraciones 0008 (logística) y 0009 (cotización enviable): expand puro. Las reservas que ya
existían quedan iguales (sin zona, sin vencimiento, versión 0 y sin aceptación), sus líneas libres
siguen siendo `custom` (= manual) y los settings toman los defaults. Y se puede volver atrás."""

from alembic import command

BOOKING_COLS = ("id", "number", "status", "setup_start", "event_start", "event_end", "pickup_end", "subtotal",
                "discount_total", "total", "deposit_amount", "updated_at")
LINE_COLS = ("id", "kind", "item_id", "description", "quantity", "unit_price", "line_total", "position", "updated_at")


def _snapshot(c):
    bookings = c.execute(f"SELECT {', '.join(BOOKING_COLS)} FROM bookings.bookings ORDER BY number").fetchall()
    lines = c.execute(f"SELECT {', '.join(LINE_COLS)} FROM bookings.booking_lines ORDER BY position").fetchall()
    return bookings, lines


def test_reservas_existentes_quedan_iguales(fresh_db, alembic_cfg):
    command.upgrade(alembic_cfg, "0007")
    with fresh_db.admin_conn("app") as c:
        tid = c.execute("INSERT INTO platform.tenants (slug, name) VALUES ('tenant-m', 'M') RETURNING id").fetchone()[0]
        cid = c.execute("INSERT INTO bookings.customers (tenant_id, name) VALUES (%s, 'Sofía') RETURNING id",
                        (tid,)).fetchone()[0]
        item = c.execute("INSERT INTO catalog.items (tenant_id, name, rental_price) VALUES (%s, 'Arco', 35)"
                         " RETURNING id", (tid,)).fetchone()[0]
        c.execute("INSERT INTO bookings.settings (tenant_id, deposit_percent) VALUES (%s, 40)", (tid,))
        bid = c.execute(
            "INSERT INTO bookings.bookings (tenant_id, number, customer_id, title, status, setup_start, event_start,"
            " event_end, pickup_end, subtotal, discount_total, total, deposit_percent, deposit_amount)"
            " VALUES (%s, 1, %s, 'Boda', 'quoted', '2030-05-04 15:00Z', '2030-05-04 22:00Z', '2030-05-05 05:00Z',"
            " '2030-05-05 16:00Z', 60, 5, 55, 50, 27.50) RETURNING id", (tid, cid),
        ).fetchone()[0]
        for pos, (kind, ref, desc, price) in enumerate((
            ("item", item, "Arco", 35), ("custom", None, "Flete", 25), ("custom", None, "Descuento", -5),
        )):
            c.execute(
                "INSERT INTO bookings.booking_lines (tenant_id, booking_id, position, kind, item_id, description,"
                " quantity, unit_price, line_total) VALUES (%s, %s, %s, %s, %s, %s, 1, %s, %s)",
                (tid, bid, pos, kind, ref, desc, price, price),
            )
        before = _snapshot(c)

    command.upgrade(alembic_cfg, "head")
    with fresh_db.admin_conn("app") as c:
        assert _snapshot(c) == before
        assert c.execute("SELECT zone_id, quote_expires_at FROM bookings.bookings").fetchall() == [(None, None)]
        assert c.execute(
            "SELECT kind, logistics_concept, edited FROM bookings.booking_lines ORDER BY position"
        ).fetchall() == [("item", None, False), ("custom", None, False), ("custom", None, False)]
        assert c.execute(
            "SELECT deposit_percent, quote_validity_days, setup_duration_minutes, teardown_duration_minutes"
            " FROM bookings.settings"
        ).fetchone() == (40, 3, 120, 30)
        # 0009 (cotización enviable): sin versión, sin aceptación, sin link ni condiciones propias
        assert c.execute("SELECT quote_version, quote_issued_at, accepted_at FROM bookings.bookings").fetchall() == [
            (0, None, None),
        ]
        assert c.execute("SELECT quote_terms, contact_phone FROM bookings.settings").fetchone() == (None, None)
        assert c.execute("SELECT count(*) FROM bookings.booking_quote_links").fetchone() == (0,)

    command.downgrade(alembic_cfg, "0007")
    with fresh_db.admin_conn("app") as c:
        assert _snapshot(c) == before
