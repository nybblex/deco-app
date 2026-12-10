"""Helpers de los tests del catálogo: un mundo con dos negocios y un usuario por rol, y un
cliente con el prefijo `/api/tenants/{slug}/catalog`."""

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "platform"))

from platform_helpers import (
    PASSWORD,
    actions,
    admin,
    app_rw,
    login,
    membership,
    set_ctx,
    tenant,
    user,
)

__all__ = ["PASSWORD", "Cat", "actions", "admin", "app_rw", "login", "set_ctx", "world"]

TENANT_ROLES = ("owner", "manager", "seller", "logistics")


class Cat:
    """Cliente del catálogo de un negocio."""

    def __init__(self, client, slug: str) -> None:
        self.client = client
        self.slug = slug

    async def req(self, method: str, path: str, expect: int | None = None, **kw):
        r = await self.client.request(method, f"/api/tenants/{self.slug}/catalog{path}", **kw)
        if expect is not None:
            assert r.status_code == expect, (method, path, r.status_code, r.text)
        return r

    async def get(self, path: str, expect: int = 200, **kw) -> Any:
        return (await self.req("GET", path, expect, **kw)).json()

    async def post(self, path: str, json: Any = None, expect: int = 201, **kw) -> Any:
        r = await self.req("POST", path, expect, json=json, **kw)
        return r.json() if r.content else None

    async def patch(self, path: str, json: Any, expect: int = 200, **kw) -> Any:
        return (await self.req("PATCH", path, expect, json=json, **kw)).json()

    async def put(self, path: str, json: Any, expect: int = 200, **kw) -> Any:
        return (await self.req("PUT", path, expect, json=json, **kw)).json()

    async def delete(self, path: str, expect: int = 204, **kw) -> Any:
        r = await self.req("DELETE", path, expect, **kw)
        return r.json() if r.content else None

    async def error(self, method: str, path: str, status: int, code: str, json: Any = None, **kw) -> dict:
        r = await self.req(method, path, json=json, **kw)
        assert r.status_code == status, (r.status_code, r.text)
        err = r.json()["error"]
        assert err["code"] == code, err
        return err

    # Atajos
    async def category(self, name: str, parent_id: str | None = None) -> dict:
        return await self.post("/categories", {"name": name, "parent_id": parent_id})

    async def item(self, name: str, price: str = "10.00", **fields) -> dict:
        return await self.post("/items", {"name": name, "rental_price": price, **fields})

    async def pack(self, name: str, lines: list[tuple[str, int]], price: str = "50.00", **fields) -> dict:
        items = [{"item_id": i, "quantity": q} for i, q in lines]
        return await self.post("/packs", {"name": name, "price": price, "items": items, **fields})


@dataclass
class World:
    pg: Any
    ids: dict[str, Any]
    make_client: Any

    async def as_(self, email: str, slug: str = "tenant-a") -> Cat:
        client = await self.make_client()
        await login(client, email)
        return Cat(client, slug)


@pytest.fixture()
def world(app_db, make_client) -> World:
    """Negocios tenant-a y tenant-b. En A: owner, manager, seller, logistics; en B: owner-b.
    De plataforma: admin y superadmin."""
    with admin(app_db) as c:
        a, b = tenant(c, "tenant-a", "Alfa"), tenant(c, "tenant-b", "Beta")
        ids: dict[str, Any] = {"a": a, "b": b}
        for role in TENANT_ROLES:
            ids[role] = user(c, f"{role}@x.test", password=PASSWORD)
            membership(c, a, ids[role], role)
        ids["owner-b"] = user(c, "owner-b@x.test", password=PASSWORD)
        membership(c, b, ids["owner-b"], "owner")
        for role in ("admin", "superadmin"):
            ids[role] = user(c, f"{role}@x.test", role, password=PASSWORD)
    return World(app_db, ids, make_client)
