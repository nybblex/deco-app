"""Seed de reservas de ejemplo: idempotente, con la guarda de `demo` y que necesita el catálogo."""

import os
import subprocess
import sys

from bookings_helpers import Api, admin, world  # noqa: F401
from conftest import BACKEND


def _cli(*args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HATCHET_CLIENT_TOKEN"}
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *args], cwd=BACKEND, env=env, capture_output=True, text=True,
        timeout=120, check=False,
    )


def _counts(pg) -> dict[str, int]:
    with admin(pg) as c:
        return {t: c.execute(f"SELECT count(*) FROM bookings.{t}").fetchone()[0]
                for t in ("customers", "bookings", "booking_lines", "booking_line_components", "payments",
                          "booking_zones", "booking_time_surcharges")}


async def test_seed_idempotente(world):  # noqa: F811
    with admin(world.pg) as c:
        c.execute("UPDATE platform.tenants SET slug = 'demo' WHERE slug = 'tenant-a'")
    p = _cli("seed-demo-bookings", "--tenant", "demo")
    assert p.returncode == 1
    assert "the sample catalog is missing" in p.stderr and "run seed-demo-catalog first" in p.stderr
    assert _cli("seed-demo-catalog", "--tenant", "demo").returncode == 0

    p = _cli("seed-demo-bookings", "--tenant", "demo")
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == (
        "Seeded demo bookings for tenant demo: created 3 zones, 2 surcharges, 8 customers, 12 bookings, 11 payments,"
        " 3 quote links, 2 acceptances"
    )
    first = _counts(world.pg)
    with admin(world.pg) as c:
        statuses = dict(c.execute("SELECT status, count(*) FROM bookings.bookings GROUP BY status").fetchall())
    assert statuses == {"draft": 1, "quoted": 3, "confirmed": 5, "completed": 2, "cancelled": 1}

    # Lo editado no se pisa; lo borrado se vuelve a crear
    with admin(world.pg) as c:
        c.execute("UPDATE bookings.bookings SET notes = 'editada' WHERE title = 'Aniversario Martínez'")
        c.execute("DELETE FROM bookings.bookings WHERE title = 'Primera comunión de Isabella'")
    p = _cli("seed-demo-bookings", "--tenant", "demo")
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == (
        "Seeded demo bookings for tenant demo: created 0 zones, 0 surcharges, 0 customers, 1 bookings, 0 payments,"
        " 0 quote links, 0 acceptances"
    )
    p = _cli("seed-demo-bookings", "--tenant", "demo")
    assert p.stdout.strip() == "Demo bookings for tenant demo are already complete: nothing to do"
    assert _counts(world.pg) == first
    with admin(world.pg) as c:
        assert c.execute("SELECT notes FROM bookings.bookings WHERE title = 'Aniversario Martínez'").fetchone()[0] == (
            "editada"
        )
        assert c.execute("SELECT count(*) FROM platform.audit_log WHERE action = 'bookings.demo_seeded'"
                         ).fetchone()[0] == 2

    # Por la API: el arco se agota con dos confirmadas solapadas y la cotización da conflicto
    cat = await world.as_("seller@x.test", "demo")
    api = Api(cat.client, "demo")
    conflicts = (await api.get("/bookings", params={"conflict": True}))["items"]
    assert [b["title"] for b in conflicts] == ["Boda Rivas–Guzmán"]
    confirmed = (await api.get("/bookings", params={"status": ["confirmed"], "q": "Valeria"}))["items"][0]
    detail = await api.get(f"/bookings/{confirmed['id']}")
    arco = next(line for line in detail["lines"] if line["item"] and line["item"]["code"] == "ARC-001")
    assert arco["availability"][0] == {
        "item_id": arco["item"]["id"], "needed": 2, "stock": 3, "reserved": 1, "available": 2, "conflict": False,
    }
    assert detail["warnings"] == [] and detail["paid_total"] == detail["deposit_amount"]
    completed = (await api.get("/bookings", params={"status": ["completed"]}))["items"]
    assert all(b["balance"] == "0.00" for b in completed)
    assert (await api.get("/customers"))["total"] == 8

    # Logística: zonas en orden, franjas, la gala con montaje y retiro nocturnos, vencimientos
    zones = await api.get("/booking-zones")
    assert [(z["name"], z["transport_out_price"], z["setup_price"]) for z in zones] == [
        ("San Salvador centro", "25.00", "40.00"), ("Santa Tecla", "35.00", "40.00"),
        ("Fuera del área metropolitana", "60.00", "50.00"),
    ]
    assert [(x["name"], x["start_time"], x["end_time"]) for x in await api.get("/booking-surcharges")] == [
        ("Madrugada", "00:00", "06:00"), ("Nocturno", "19:00", "00:00"),
    ]
    gala = (await api.get("/bookings", params={"q": "Fundación Luz"}))["items"][0]
    gala = await api.get(f"/bookings/{gala['id']}")
    assert gala["zone"]["name"] == "San Salvador centro"
    assert [(x["description"], x["unit_price"]) for x in gala["lines"] if x["kind"].startswith("logistics")] == [
        ("Transporte de ida — San Salvador centro", "25.00"), ("Recargo horario transporte de ida (Nocturno)", "15.00"),
        ("Montaje — San Salvador centro", "40.00"), ("Recargo horario montaje (Nocturno)", "15.00"),
        ("Transporte de vuelta — San Salvador centro", "25.00"),
        ("Recargo horario transporte de vuelta (Nocturno)", "15.00"),
        ("Desmontaje — San Salvador centro", "15.00"), ("Recargo horario desmontaje (Nocturno)", "15.00"),
    ]
    assert gala["balance"] == "0.00"
    quoted = (await api.get("/bookings", params={"status": ["quoted"]}))["items"]
    assert all(b["quote_expires_at"] for b in quoted)

    # Cotización enviable: las cotizadas con link; una aceptada y otra con la aceptación anulada
    details = {b["title"]: await api.get(f"/bookings/{b['id']}") for b in quoted}
    assert all(d["quote_link_active"] for d in details.values())
    accepted = details["Baby shower de la familia Mejía"]
    assert accepted["accepted_at"] and accepted["last_acceptance"]["customer_name"] == "José Alberto Mejía"
    voided = details["Boda Rivas–Guzmán"]
    assert voided["accepted_at"] is None and voided["quote_version"] == 2
    assert voided["last_acceptance"]["quote_version"] == 1
    assert details["Fiesta de fin de año corporativa"]["last_acceptance"] is None
    awaiting = (await api.get("/bookings", params={"awaiting_deposit": True}))["items"]
    assert [b["title"] for b in awaiting] == ["Baby shower de la familia Mejía"]


async def test_seed_se_niega_fuera_de_demo(world):  # noqa: F811
    p = _cli("seed-demo-bookings", "--tenant", "tenant-a")
    assert p.returncode == 1
    assert p.stderr.strip() == "error: tenant tenant-a is not `demo`; pass --force to seed it anyway"
    assert _cli("seed-demo-catalog", "--tenant", "tenant-a", "--force").returncode == 0
    p = _cli("seed-demo-bookings", "--tenant", "tenant-a", "--force")
    assert p.returncode == 0, p.stderr
    assert _counts(world.pg)["bookings"] == 12
    p = _cli("seed-demo-bookings", "--tenant", "no-existe")
    assert p.returncode == 1 and "[platform.tenant_not_found]" in p.stderr
