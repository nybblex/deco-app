"""Guardas: tenant_context, grupos de roles, roles de plataforma, audit "via platform role",
y que la sesión no deje una conexión abierta durante un StreamingResponse."""

from typing import Annotated

import pytest
from app.modules.platform.deps import (
    ANY_MEMBER,
    MANAGE,
    OPERATE,
    OWNER_LEVEL,
    SELL,
    CurrentUser,
    TenantContext,
    require_platform_role,
    require_tenant_roles,
)
from fastapi import Depends
from fastapi.responses import StreamingResponse
from platform_helpers import PASSWORD, admin, login, membership, tenant, user

GROUPS = {"owner_level": OWNER_LEVEL, "manage": MANAGE, "sell": SELL, "operate": OPERATE, "any": ANY_MEMBER}
ROLES = ("superadmin", "admin", "broker", "owner", "manager", "seller", "logistics")

# Lo que dice el diseño, escrito a mano (no derivado de las constantes).
EXPECTED = {
    "owner_level": {"superadmin", "admin", "broker", "owner"},
    "manage": {"superadmin", "admin", "broker", "owner", "manager"},
    "sell": {"superadmin", "admin", "broker", "owner", "manager", "seller"},
    "operate": {"superadmin", "admin", "broker", "owner", "manager", "logistics"},
    "any": set(ROLES),
}


def test_grupos():
    for name, group in GROUPS.items():
        assert set(group) == EXPECTED[name], name


def _app():
    from app.main import create_app

    app = create_app()
    for name, group in GROUPS.items():
        async def probe(ctx: Annotated[TenantContext, Depends(require_tenant_roles(group))]):
            return {"role": ctx.role}

        app.get(f"/api/tenants/{{slug}}/_test/{name}")(probe)

    @app.get("/api/admin/_test/superadmin")
    async def only_superadmin(_: Annotated[object, Depends(require_platform_role("superadmin"))]):
        return {"ok": True}

    @app.post("/api/tenants/{slug}/_test/audit")
    async def write_audit(ctx: Annotated[TenantContext, Depends(require_tenant_roles(ANY_MEMBER))]):
        async with ctx.session() as s:
            s.add(ctx.audit("test.done", "test", "1", {"x": 1}))
        return {"ok": True}

    @app.get("/api/_test/stream")
    async def stream(_: CurrentUser):
        from app.core.db import get_engine

        async def gen():
            # Durante el stream no tiene que quedar ninguna conexión tomada del pool.
            yield f"checkedout={get_engine().pool.checkedout()}"

        return StreamingResponse(gen(), media_type="text/plain")

    return app


@pytest.fixture()
def mundo(app_db):
    """Tenants A y B; un usuario por rol con membresía en A (broker también en B); uno sin nada."""
    with admin(app_db) as c:
        a, b = tenant(c, "tenant-a", "Alfa"), tenant(c, "tenant-b", "Beta")
        tenant(c, "tenant-c", "Gamma")
        users = {}
        for role in ROLES:
            platform = role if role in ("superadmin", "admin") else None
            users[role] = user(c, f"{role}@x.test", platform, password=PASSWORD)
            if not platform:
                membership(c, a, users[role], role)
        membership(c, b, users["broker"], "broker")
        users["nadie"] = user(c, "nadie@x.test", password=PASSWORD)
    return {"a": a, "b": b, **users}


async def _as(make_client, email):
    api = await make_client(app=_app())
    await login(api, email)
    return api


async def test_get_tenant(app_db, make_client, mundo):
    for role, via in [("owner", False), ("broker", False), ("seller", False), ("admin", True), ("superadmin", True)]:
        api = await _as(make_client, f"{role}@x.test")
        r = await api.get("/api/tenants/tenant-a")
        assert r.status_code == 200, (role, r.text)
        assert r.json() == {
            "id": str(mundo["a"]), "slug": "tenant-a", "name": "Alfa", "timezone": "America/El_Salvador",
            "default_locale": "es", "currency": "USD", "country": "SV", "role": role, "via_platform_role": via,
        }


async def test_tenant_ajeno_o_inexistente_es_el_mismo_404(app_db, make_client, mundo):
    api = await _as(make_client, "owner@x.test")
    ajeno = await api.get("/api/tenants/tenant-b")
    inexistente = await api.get("/api/tenants/no-existe")
    assert ajeno.status_code == inexistente.status_code == 404
    assert ajeno.json()["error"]["code"] == inexistente.json()["error"]["code"] == "platform.tenant_not_found"
    assert ajeno.json()["error"]["message"] == "No encontramos el negocio «tenant-b»."
    nadie = await _as(make_client, "nadie@x.test")
    assert (await nadie.get("/api/tenants/tenant-a")).status_code == 404
    anon = await make_client(app=_app())
    r = await anon.get("/api/tenants/tenant-a")
    assert (r.status_code, r.json()["error"]["code"]) == (401, "auth.not_authenticated")


async def test_matriz_de_grupos(app_db, make_client, mundo):
    for role in ROLES:
        api = await _as(make_client, f"{role}@x.test")
        for name in GROUPS:
            r = await api.get(f"/api/tenants/tenant-a/_test/{name}")
            if role in EXPECTED[name]:
                assert r.status_code == 200, (role, name, r.text)
                assert r.json() == {"role": role}
            else:
                assert r.status_code == 403, (role, name)
                assert r.json()["error"]["code"] == "auth.forbidden"


async def test_roles_de_plataforma(app_db, make_client, mundo):
    for role, admin_ok, super_ok in [
        ("superadmin", True, True), ("admin", True, False), ("owner", False, False), ("broker", False, False),
    ]:
        api = await _as(make_client, f"{role}@x.test")
        r = await api.get("/api/admin/tenants")
        assert r.status_code == (200 if admin_ok else 403), role
        r = await api.get("/api/admin/_test/superadmin")
        assert r.status_code == (200 if super_ok else 403), role
        if not super_ok:
            assert r.json()["error"]["code"] == "auth.forbidden"
    anon = await make_client(app=_app())
    assert (await anon.get("/api/admin/tenants")).status_code == 401


async def test_admin_lista_tenants_con_busqueda_y_paginado(app_db, make_client, mundo):
    with admin(app_db) as c:
        tenant(c, "suspendido", "Zeta", status="suspended")
        tenant(c, "borrado", "Borrado")
        c.execute("UPDATE platform.tenants SET deleted_at = now() WHERE slug = 'borrado'")
    api = await _as(make_client, "admin@x.test")
    r = await api.get("/api/admin/tenants")
    body = r.json()
    assert [t["slug"] for t in body["items"]] == ["tenant-a", "tenant-b", "tenant-c", "suspendido"]
    assert (body["total"], body["limit"], body["offset"]) == (4, 50, 0)
    assert body["items"][3]["status"] == "suspended"

    r = await api.get("/api/admin/tenants", params={"limit": 2, "offset": 1})
    assert [t["slug"] for t in r.json()["items"]] == ["tenant-b", "tenant-c"]
    assert r.json()["total"] == 4

    assert [t["slug"] for t in (await api.get("/api/admin/tenants", params={"q": "BETA"})).json()["items"]] == ["tenant-b"]
    assert [t["slug"] for t in (await api.get("/api/admin/tenants", params={"q": "tenant-"})).json()["items"]] == [
        "tenant-a", "tenant-b", "tenant-c"]
    assert (await api.get("/api/admin/tenants", params={"q": "%"})).json()["total"] == 0  # comodines escapados

    r = await api.get("/api/admin/tenants", params={"limit": 0})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "common.invalid_request")


async def test_audit_via_platform_role(app_db, make_client, mundo):
    for role in ("admin", "owner", "superadmin"):
        api = await _as(make_client, f"{role}@x.test")
        assert (await api.post("/api/tenants/tenant-a/_test/audit")).status_code == 200
    with admin(app_db) as c:
        rows = c.execute(
            "SELECT u.email, a.actor_platform_role, a.tenant_id FROM platform.audit_log a"
            " JOIN platform.users u ON u.id = a.actor_user_id WHERE a.action = 'test.done' ORDER BY a.id"
        ).fetchall()
    assert rows == [
        ("admin@x.test", "admin", mundo["a"]),
        ("owner@x.test", None, mundo["a"]),
        ("superadmin@x.test", "superadmin", mundo["a"]),
    ]


async def test_stream_no_retiene_conexion(app_db, make_client, mundo):
    api = await _as(make_client, "owner@x.test")
    r = await api.get("/api/_test/stream")
    assert r.status_code == 200
    assert r.text == "checkedout=0"
