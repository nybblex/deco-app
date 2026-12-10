"""Equipo del negocio: invitaciones, cambios de rol/estado, último owner, aislamiento, datos y audit."""

import asyncio

import pytest
from platform_helpers import (
    PASSWORD,
    actions,
    admin,
    login,
    membership,
    slow_after_lock,
    tenant,
    token_of,
    user,
)

ROLES_IN_A = ("owner", "broker", "manager", "seller", "logistics")


@pytest.fixture()
def neg(app_db):
    """Negocios alfa y beta. En alfa, un usuario por rol; el seller también es logistics en beta.
    owner-b es owner de beta. admin y super son de plataforma."""
    with admin(app_db) as c:
        a, b = tenant(c, "alfa", "Alfa"), tenant(c, "beta", "Beta")
        d = {"a": a, "b": b}
        for role in ROLES_IN_A:
            d[role] = user(c, f"{role}@x.test", password=PASSWORD)
            d[f"m_{role}"] = membership(c, a, d[role], role)
        d["owner-b"] = user(c, "owner-b@x.test", password=PASSWORD)
        d["m_owner_b"] = membership(c, b, d["owner-b"], "owner")
        d["m_seller_b"] = membership(c, b, d["seller"], "logistics")
        d["admin"] = user(c, "admin@x.test", "admin", password=PASSWORD)
    return d


@pytest.fixture()
def as_(make_client):
    async def f(email):
        api = await make_client()
        await login(api, email if "@" in email else f"{email}@x.test")
        return api
    return f


# ------------------------------------------------------------------ invitaciones


INVITE_MATRIX = {
    # actor: {rol invitado: status esperado}
    "owner": {"owner": 201, "manager": 201, "seller": 201, "logistics": 201, "broker": 400},
    "broker": {"owner": 201, "manager": 201, "seller": 201, "logistics": 201, "broker": 400},
    "admin": {"owner": 201, "manager": 201, "seller": 201, "logistics": 201, "broker": 400},
    "manager": {"owner": 403, "manager": 201, "seller": 201, "logistics": 201, "broker": 400},
    "seller": {"owner": 403, "manager": 403, "seller": 403, "logistics": 403, "broker": 403},
    "logistics": {"owner": 403, "manager": 403, "seller": 403, "logistics": 403, "broker": 403},
}


async def test_matriz_de_invitaciones(app_db, neg, as_):
    for actor, expected in INVITE_MATRIX.items():
        api = await as_(actor)
        for role, status in expected.items():
            r = await api.post("/api/tenants/alfa/invitations", json={"email": f"{actor}-{role}@new.test", "role": role})
            assert r.status_code == status, (actor, role, r.text)
            if status == 400:
                assert r.json()["error"]["code"] == "platform.role_not_assignable"
            if status == 403:
                assert r.json()["error"]["code"] == "auth.forbidden"


async def test_invitar_devuelve_link_una_vez_y_se_lista(app_db, neg, as_):
    owner = await as_("owner")
    r = await owner.post("/api/tenants/alfa/invitations", json={"email": " Nueva@New.test ", "role": "seller"})
    assert r.status_code == 201
    body = r.json()
    assert body["link"].startswith("https://deco.example.test/console/invite/")
    assert body["invitation"]["email"] == "nueva@new.test"
    inv = await owner.get(f"/api/auth/invitations/{token_of(body['link'])}")
    assert inv.json()["role"] == "seller"

    members = (await owner.get("/api/tenants/alfa/members")).json()
    assert [i["email"] for i in members["invitations"]] == ["nueva@new.test"]
    assert "link" not in str(members) and "token" not in str(members)
    assert [m["email"] for m in members["items"]] == [f"{r}@x.test" for r in sorted(ROLES_IN_A)]
    assert members["total"] == 5
    assert set(members["items"][0]) == {"membership_id", "user_id", "name", "email", "role", "status", "created_at"}
    assert "member.invited" in actions(app_db)


async def test_ya_miembro_y_reinvitar(app_db, neg, as_):
    owner = await as_("owner")
    r = await owner.post("/api/tenants/alfa/invitations", json={"email": "seller@x.test", "role": "manager"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "platform.already_member")

    first = (await owner.post("/api/tenants/alfa/invitations", json={"email": "z@new.test", "role": "seller"})).json()
    second = (await owner.post("/api/tenants/alfa/invitations", json={"email": "z@new.test", "role": "logistics"})).json()
    assert (await owner.get(f"/api/auth/invitations/{token_of(first['link'])}")).status_code == 404
    assert (await owner.get(f"/api/auth/invitations/{token_of(second['link'])}")).json()["role"] == "logistics"
    assert [i["role"] for i in (await owner.get("/api/tenants/alfa/members")).json()["invitations"]] == ["logistics"]
    assert actions(app_db).count("member.invitation_revoked") == 1

    # Un manager no puede pisar (revocar) una invitación de owner reinvitando
    await owner.post("/api/tenants/alfa/invitations", json={"email": "o@new.test", "role": "owner"})
    manager = await as_("manager")
    r = await manager.post("/api/tenants/alfa/invitations", json={"email": "o@new.test", "role": "seller"})
    assert r.status_code == 403


async def test_resend_y_revoke(app_db, neg, as_):
    owner, manager = await as_("owner"), await as_("manager")
    seller_inv = (await owner.post("/api/tenants/alfa/invitations", json={"email": "s@new.test", "role": "seller"})).json()
    owner_inv = (await owner.post("/api/tenants/alfa/invitations", json={"email": "o@new.test", "role": "owner"})).json()
    sid, oid = seller_inv["invitation"]["id"], owner_inv["invitation"]["id"]

    r = await manager.post(f"/api/tenants/alfa/invitations/{sid}/resend")
    assert r.status_code == 201
    new = r.json()
    assert new["link"] != seller_inv["link"]
    assert (await owner.get(f"/api/auth/invitations/{token_of(seller_inv['link'])}")).status_code == 404
    assert (await owner.get(f"/api/auth/invitations/{token_of(new['link'])}")).status_code == 200
    # La vieja ya no está pendiente
    r = await manager.post(f"/api/tenants/alfa/invitations/{sid}/resend")
    assert (r.status_code, r.json()["error"]["code"]) == (404, "platform.invitation_not_found")

    # Invitaciones de owner: solo OWNER_LEVEL
    assert (await manager.post(f"/api/tenants/alfa/invitations/{oid}/resend")).status_code == 403
    assert (await manager.delete(f"/api/tenants/alfa/invitations/{oid}")).status_code == 403

    assert (await manager.delete(f"/api/tenants/alfa/invitations/{new['invitation']['id']}")).status_code == 204
    assert (await owner.get(f"/api/auth/invitations/{token_of(new['link'])}")).status_code == 404
    assert (await owner.delete(f"/api/tenants/alfa/invitations/{oid}")).status_code == 204
    assert (await owner.get("/api/tenants/alfa/members")).json()["invitations"] == []
    assert (await owner.delete(f"/api/tenants/alfa/invitations/{oid}")).status_code == 404


# --------------------------------------------------------------- cambiar miembros


async def test_cambios_de_rol_y_permisos(app_db, neg, as_):
    owner, manager = await as_("owner"), await as_("manager")
    m = neg

    r = await manager.patch(f"/api/tenants/alfa/members/{m['m_seller']}", json={"role": "logistics"})
    assert r.status_code == 200 and r.json()["role"] == "logistics"
    r = await manager.patch(f"/api/tenants/alfa/members/{m['m_seller']}", json={"role": "manager"})
    assert r.status_code == 403  # manager solo hacia seller/logistics
    assert (await manager.patch(f"/api/tenants/alfa/members/{m['m_owner']}", json={"status": "disabled"})).status_code == 403
    assert (await manager.patch(f"/api/tenants/alfa/members/{m['m_manager']}", json={"role": "seller"})).status_code == 403

    r = await owner.patch(f"/api/tenants/alfa/members/{m['m_seller']}", json={"role": "manager"})
    assert r.status_code == 200 and r.json()["role"] == "manager"
    # broker: ni modificarlo ni asignarlo desde el negocio
    assert (await owner.patch(f"/api/tenants/alfa/members/{m['m_broker']}", json={"role": "seller"})).status_code == 403
    r = await owner.patch(f"/api/tenants/alfa/members/{m['m_logistics']}", json={"role": "broker"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.role_not_assignable")
    r = await owner.patch(f"/api/tenants/alfa/members/{m['m_logistics']}", json={"status": "borrado"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.status_invalid")

    with admin(app_db) as c:
        rows = c.execute(
            "SELECT action, data->>'from', data->>'to' FROM platform.audit_log WHERE action = 'member.role_changed' ORDER BY id"
        ).fetchall()
    assert rows == [("member.role_changed", "seller", "logistics"), ("member.role_changed", "logistics", "manager")]


async def test_deshabilitar_no_toca_otras_membresias(app_db, neg, as_):
    owner = await as_("owner")
    seller = await as_("seller")
    r = await owner.patch(f"/api/tenants/alfa/members/{neg['m_seller']}", json={"status": "disabled"})
    assert r.status_code == 200 and r.json()["status"] == "disabled"
    assert (await seller.get("/api/tenants/alfa")).status_code == 404
    assert (await seller.get("/api/tenants/beta")).status_code == 200  # su otra membresía sigue
    assert (await seller.get("/api/auth/me")).status_code == 200  # el usuario sigue
    r = await owner.patch(f"/api/tenants/alfa/members/{neg['m_seller']}", json={"status": "active"})
    assert r.status_code == 200
    assert (await seller.get("/api/tenants/alfa")).status_code == 200
    assert [a for a in actions(app_db) if a.startswith("member.")] == ["member.disabled", "member.enabled"]


async def test_ultimo_owner(app_db, neg, as_):
    owner = await as_("owner")
    for body in ({"role": "manager"}, {"status": "disabled"}):
        r = await owner.patch(f"/api/tenants/alfa/members/{neg['m_owner']}", json=body)
        assert (r.status_code, r.json()["error"]["code"]) == (409, "platform.last_owner")
    # Con un segundo owner, sí
    await owner.patch(f"/api/tenants/alfa/members/{neg['m_manager']}", json={"role": "owner"})
    r = await owner.patch(f"/api/tenants/alfa/members/{neg['m_owner']}", json={"role": "manager"})
    assert r.status_code == 200
    # El que queda no se puede ir
    new_owner = await as_("manager")
    r = await new_owner.patch(f"/api/tenants/alfa/members/{neg['m_manager']}", json={"status": "disabled"})
    assert r.status_code == 409


async def test_ultimo_owner_concurrente(app_db, neg, as_, monkeypatch):
    owner = await as_("owner")
    await owner.patch(f"/api/tenants/alfa/members/{neg['m_manager']}", json={"role": "owner"})
    other = await as_("manager")  # ahora owner
    slow_after_lock(monkeypatch)
    r1, r2 = await asyncio.gather(
        owner.patch(f"/api/tenants/alfa/members/{neg['m_manager']}", json={"role": "seller"}),
        other.patch(f"/api/tenants/alfa/members/{neg['m_owner']}", json={"status": "disabled"}),
    )
    assert sorted([r1.status_code, r2.status_code]) == [200, 409]
    with admin(app_db) as c:
        n = c.execute(
            "SELECT count(*) FROM platform.memberships WHERE tenant_id = %s AND role = 'owner' AND status = 'active'",
            (neg["a"],),
        ).fetchone()[0]
    assert n == 1


async def test_aislamiento(app_db, neg, as_):
    owner = await as_("owner")
    r = await owner.patch(f"/api/tenants/alfa/members/{neg['m_owner_b']}", json={"status": "disabled"})
    assert (r.status_code, r.json()["error"]["code"]) == (404, "platform.member_not_found")
    r = await owner.get("/api/tenants/beta/members")
    assert (r.status_code, r.json()["error"]["code"]) == (404, "platform.tenant_not_found")
    inv_b = (await (await as_("owner-b")).post(
        "/api/tenants/beta/invitations", json={"email": "q@new.test", "role": "seller"})).json()
    assert (await owner.delete(f"/api/tenants/alfa/invitations/{inv_b['invitation']['id']}")).status_code == 404
    assert (await owner.post(f"/api/tenants/alfa/invitations/{inv_b['invitation']['id']}/resend")).status_code == 404
    assert (await owner.get("/api/tenants/alfa/members")).json()["invitations"] == []


async def test_miembro_invitado_pendiente(app_db, neg, as_):
    with admin(app_db) as c:
        u = user(c, "pend@x.test")
        m = membership(c, neg["a"], u, "seller", status="invited")
    r = await (await as_("owner")).patch(f"/api/tenants/alfa/members/{m}", json={"status": "active"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "platform.member_pending")


# ---------------------------------------------------------------- negocio y audit


async def test_patch_tenant(app_db, neg, as_):
    owner = await as_("owner")
    r = await owner.patch("/api/tenants/alfa", json={"name": "Alfa Eventos", "timezone": "America/Guatemala",
                                                    "default_locale": "en"})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["timezone"], r.json()["default_locale"]) == ("Alfa Eventos", "America/Guatemala", "en")
    for body, code in (({"timezone": "Mars/X"}, "platform.timezone_invalid"), ({"default_locale": "pt"}, "platform.locale_invalid"),
                       ({"name": " "}, "platform.name_required")):
        r = await owner.patch("/api/tenants/alfa", json=body)
        assert (r.status_code, r.json()["error"]["code"]) == (400, code)
    assert (await (await as_("manager")).patch("/api/tenants/alfa", json={"name": "X"})).status_code == 403
    r = await (await as_("admin")).patch("/api/tenants/alfa", json={"name": "Por admin"})
    assert r.status_code == 200 and r.json()["via_platform_role"] is True
    with admin(app_db) as c:
        rows = c.execute(
            "SELECT actor_platform_role, data->'changes'->'name'->>'to' FROM platform.audit_log"
            " WHERE action = 'tenant.updated' ORDER BY id"
        ).fetchall()
    assert rows == [(None, "Alfa Eventos"), ("admin", "Por admin")]


async def test_audit_del_negocio(app_db, neg, as_):
    owner = await as_("owner")
    await owner.post("/api/tenants/alfa/invitations", json={"email": "a1@new.test", "role": "seller"})
    await (await as_("admin")).patch("/api/tenants/alfa", json={"name": "Alfa 2"})
    r = await owner.get("/api/tenants/alfa/audit", params={"limit": 1})
    body = r.json()
    assert (body["total"], body["limit"], body["offset"]) == (2, 1, 0)
    [last] = body["items"]
    assert last["action"] == "tenant.updated"
    assert last["actor"]["name"] == "admin" and last["via_platform_role"] is True
    r = await owner.get("/api/tenants/alfa/audit", params={"offset": 1})
    [first] = r.json()["items"]
    assert first["action"] == "member.invited" and first["via_platform_role"] is False
    assert first["actor"]["email"] == "owner@x.test"
    assert (await (await as_("manager")).get("/api/tenants/alfa/audit")).status_code == 403
    # Solo el del negocio
    assert (await (await as_("owner-b")).get("/api/tenants/beta/audit")).json()["total"] == 0


async def test_aceptar_sin_nombre_un_email_nuevo_usa_el_email(app_db, neg, as_, make_client):
    """El nombre es opcional al aceptar: si el usuario no existía, queda la parte local del email."""
    from platform_helpers import token_of

    owner = await as_("owner")
    inv = (await owner.post("/api/tenants/alfa/invitations", json={"email": "sin.nombre@new.test", "role": "seller"})).json()
    anon = await make_client()
    r = await anon.post(f"/api/auth/invitations/{token_of(inv['link'])}/accept", json={"password": PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["name"] == "sin.nombre"
    assert [t["slug"] for t in r.json()["tenants"]] == ["alfa"]
