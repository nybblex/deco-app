"""Helpers de los tests de reservas: el mundo del catálogo (dos negocios, un usuario por rol) más
un cliente con el prefijo `/api/tenants/{slug}` y un catálogo chico para reservar."""

import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "catalog"))

from catalog_helpers import Cat, actions, admin, app_rw, set_ctx, world

__all__ = [
    "SV", "Api", "Shop", "actions", "admin", "app_rw", "at", "custom", "item", "pack", "set_ctx", "shop", "window", "world",
]

SV = ZoneInfo("America/El_Salvador")
BASE = date(2030, 5, 4)  # un sábado lejano: las reservas de los tests no chocan con "hoy"


def at(day: int, hour: int, minute: int = 0, base: date = BASE) -> str:
    """ISO 8601 con el offset de El Salvador (-06:00)."""
    return datetime.combine(base + timedelta(days=day), time(hour, minute), SV).isoformat()


def window(day: int = 0, base: date = BASE, **override: str) -> dict[str, str]:
    """Montaje 09:00, evento 16:00-23:00, retiro al día siguiente 10:00."""
    out = {
        "setup_start": at(day, 9, base=base), "event_start": at(day, 16, base=base),
        "event_end": at(day, 23, base=base), "pickup_end": at(day + 1, 10, base=base),
    }
    return {**out, **override}


class Api(Cat):
    """Cliente de /api/tenants/{slug}/... (reservas, clientes, disponibilidad, calendario)."""

    async def req(self, method: str, path: str, expect: int | None = None, **kw):
        r = await self.client.request(method, f"/api/tenants/{self.slug}{path}", **kw)
        if expect is not None:
            assert r.status_code == expect, (method, path, r.status_code, r.text)
        return r

    async def customer(self, name: str = "Sofía", phone: str | None = None, **fields) -> dict:
        return await self.post("/customers", {"name": name, "phone": phone, **fields})

    async def booking(self, lines: list[dict] | None = None, day: int = 0, customer_id: str | None = None,
                      title: str = "Cumple", base: date = BASE, **fields) -> dict:
        who = {"customer_id": customer_id} if customer_id else {"customer": {"name": "Cliente de prueba"}}
        body = {**who, "title": title, **window(day, base), "lines": lines or [], **fields}
        return await self.post("/bookings", body)

    async def to(self, booking_id: str, status: str, expect: int = 200, **fields) -> dict:
        body = {"to": status, **fields}
        if status == "cancelled" and "cancel_reason" not in fields:
            body["cancel_reason"] = "Prueba"
        r = await self.req("POST", f"/bookings/{booking_id}/transition", expect, json=body)
        return r.json()

    async def confirmed(self, lines: list[dict], day: int = 0, **kw) -> dict:
        b = await self.booking(lines, day, **kw)
        await self.to(b["id"], "quoted")
        return await self.to(b["id"], "confirmed")


def item(item_id: str, quantity: int = 1) -> dict:
    return {"kind": "item", "item_id": item_id, "quantity": quantity}


def pack(pack_id: str, quantity: int = 1) -> dict:
    return {"kind": "pack", "pack_id": pack_id, "quantity": quantity}


def custom(description: str, price: str, quantity: int = 1) -> dict:
    return {"kind": "custom", "description": description, "unit_price": price, "quantity": quantity}


@dataclass
class Shop:
    """Negocio A con un catálogo chico: arco (stock 2), esfera (10), mesa (1) y un pack
    (1 arco + 4 esferas)."""

    w: Any
    owner: Api
    cat: Cat
    arco: dict
    esfera: dict
    mesa: dict
    pack: dict

    async def as_(self, email: str, slug: str = "tenant-a") -> Api:
        c = await self.w.as_(email, slug)
        return Api(c.client, slug)


@pytest.fixture()
async def shop(world) -> Shop:
    cat = await world.as_("owner@x.test")
    arco = await cat.item("Arco dorado", "35.00", stock_quantity=2)
    esfera = await cat.item("Esfera rosa", "6.00", stock_quantity=10)
    mesa = await cat.item("Mesa imperial", "45.00", stock_quantity=1)
    p = await cat.pack("Pack arco", [(arco["id"], 1), (esfera["id"], 4)], price="60.00")
    return Shop(world, Api(cat.client, "tenant-a"), cat, arco, esfera, mesa, p)
