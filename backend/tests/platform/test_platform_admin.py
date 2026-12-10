"""Administración de plataforma: negocios, usuarios, brokers, roles y auditoría de plataforma."""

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


@pytest.fixture()
def plat(app_db):
    with admin(app_db) as c:
        d = {
            "super": user(c, "super@x.test", "superadmin", password=PASSWORD),
            "admin": user(c, "admin@x.test", "admin", password=PASSWORD),
            "admin2": user(c, "admin2@x.test", "admin", password=PASSWORD),
            "ana": user(c, "ana@x.test", password=PASSWORD),
        }
        d["t1"], d["t2"], d["t3"] = tenant(c, "uno", "Uno"), tenant(c, "dos", "Dos"), tenant(c, "tres", "Tres")
        membership(c, d["t1"], d["ana"], "owner")
    return d


@pytest.fixture()
def as_(make_client):
    async def f(who):
        api = await make_client()
        await login(api, who if "@" in who else f"{who}@x.test")
        return api
    return f


# ======================================================================= negocios


async def test_crear_negocio(app_db, plat, as_):
    adm = await as_("admin")
    r = await adm.post("/api/admin/tenants", json={
        "slug": "nuevo", "name": "Nuevo", "owner_email": "duenio@new.test", "owner_name": "Dueño",
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["tenant"]["slug"] == "nuevo" and body["tenant"]["timezone"] == "America/El_Salvador"
    assert [o["email"] for o in body["tenant"]["owners"]] == ["duenio@new.test"]
    assert body["tenant"]["owners"][0]["status"] == "invited"
    inv = await adm.get(f"/api/auth/invitations/{token_of(body['owner_invitation_link'])}")
    assert inv.json() == {"tenant": {"name": "Nuevo", "slug": "nuevo"}, "role": "owner",
                          "email": "duenio@new.test", "needs_password": True}
    assert actions(app_db, "platform_audit_log") == ["tenant.created"]
    with admin(app_db) as c:
        assert c.execute("SELECT actor_platform_role FROM platform.audit_log WHERE action = 'tenant.created'"
                         ).fetchone()[0] == "admin"
    r = await adm.post("/api/admin/tenants", json={"slug": "nuevo", "name": "X", "owner_email": "x@x.test", "owner_name": "X"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "platform.slug_taken")
    assert (await (await as_("ana")).post("/api/admin/tenants", json={})).status_code == 403


async def test_listar_negocios_con_filtros_y_resumen(app_db, plat, as_):
    with admin(app_db) as c:
        c.execute("UPDATE platform.tenants SET status = 'suspended' WHERE slug = 'tres'")
    sa = await as_("super")
    await (await as_("ana")).patch("/api/tenants/uno", json={"name": "Uno bis"})  # actividad en uno
    r = await sa.get("/api/admin/tenants")
    items = {t["slug"]: t for t in r.json()["items"]}
    assert r.json()["total"] == 3
    assert items["uno"]["active_members"] == 1 and items["uno"]["last_activity_at"] is not None
    assert items["dos"]["active_members"] == 0 and items["dos"]["last_activity_at"] is None
    r = await sa.get("/api/admin/tenants", params={"status": "suspended"})
    assert [t["slug"] for t in r.json()["items"]] == ["tres"]
    r = await sa.get("/api/admin/tenants", params={"status": "borrado"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.status_invalid")
    r = await sa.get("/api/admin/tenants", params={"limit": 201})
    assert r.status_code == 422


async def test_detalle_de_negocio(app_db, plat, as_):
    with admin(app_db) as c:
        for i, role in enumerate(("seller", "seller", "manager")):
            membership(c, plat["t1"], user(c, f"m{i}@x.test"), role)
        membership(c, plat["t1"], user(c, "br@x.test"), "broker")
    r = await (await as_("admin")).get(f"/api/admin/tenants/{plat['t1']}")
    d = r.json()
    assert d["members_by_role"] == {"owner": 1, "seller": 2, "manager": 1, "broker": 1}
    assert d["active_members"] == 5
    assert [o["email"] for o in d["owners"]] == ["ana@x.test"]
    assert [b["email"] for b in d["brokers"]] == ["br@x.test"]
    r = await (await as_("admin")).get("/api/admin/tenants/00000000-0000-0000-0000-000000000000")
    assert (r.status_code, r.json()["error"]["code"]) == (404, "platform.tenant_not_found")


async def test_patch_negocio_admin(app_db, plat, as_):
    r = await (await as_("admin")).patch(f"/api/admin/tenants/{plat['t2']}", json={"timezone": "UTC"})
    assert r.status_code == 200 and r.json()["timezone"] == "UTC"
    with admin(app_db) as c:
        assert c.execute("SELECT tenant_id, actor_platform_role FROM platform.audit_log WHERE action = 'tenant.updated'"
                         ).fetchall() == [(plat["t2"], "admin")]
    r = await (await as_("admin")).patch(f"/api/admin/tenants/{plat['t2']}", json={"timezone": "Nope"})
    assert r.status_code == 400


async def test_suspender_reactivar_borrar_solo_superadmin(app_db, plat, as_):
    adm, sa, ana = await as_("admin"), await as_("super"), await as_("ana")
    t1 = plat["t1"]
    for method, path in (("POST", f"/api/admin/tenants/{t1}/suspend"), ("POST", f"/api/admin/tenants/{t1}/reactivate"),
                         ("DELETE", f"/api/admin/tenants/{t1}")):
        r = await adm.request(method, path, json={"confirm_slug": "uno"})
        assert (r.status_code, r.json()["error"]["code"]) == (403, "auth.forbidden")

    r = await sa.post(f"/api/admin/tenants/{t1}/suspend")
    assert r.json()["status"] == "suspended"
    assert (await ana.get("/api/tenants/uno")).status_code == 404  # el owner pierde acceso
    assert (await sa.get("/api/tenants/uno")).status_code == 200  # plataforma entra igual
    await sa.post(f"/api/admin/tenants/{t1}/reactivate")
    assert (await ana.get("/api/tenants/uno")).status_code == 200

    for body in (None, {"confirm_slug": "dos"}, {"confirm_slug": ""}):
        r = await sa.request("DELETE", f"/api/admin/tenants/{t1}", json=body)
        assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.confirm_mismatch")
    assert (await sa.request("DELETE", f"/api/admin/tenants/{t1}", json={"confirm_slug": "UNO"})).status_code == 204
    assert (await sa.get(f"/api/admin/tenants/{t1}")).status_code == 404
    assert (await ana.get("/api/tenants/uno")).status_code == 404
    assert "uno" not in [t["slug"] for t in (await sa.get("/api/admin/tenants")).json()["items"]]
    assert actions(app_db, "platform_audit_log") == ["tenant.suspended", "tenant.reactivated", "tenant.deleted"]


# ======================================================================= usuarios


async def test_listar_usuarios(app_db, plat, as_):
    with admin(app_db) as c:
        br = user(c, "broker@x.test")
        membership(c, plat["t1"], br, "broker")
        membership(c, plat["t2"], br, "broker")
        membership(c, plat["t3"], br, "broker", status="disabled")
        user(c, "off@x.test", status="disabled")
    adm = await as_("admin")
    r = await adm.get("/api/admin/users")
    body = r.json()
    assert body["total"] == 6
    by_email = {u["email"]: u for u in body["items"]}
    assert by_email["broker@x.test"]["access"] == {"tenants": 2, "roles": {"broker": 2}}
    assert by_email["ana@x.test"]["access"] == {"tenants": 1, "roles": {"owner": 1}}
    assert by_email["broker@x.test"]["has_password"] is False
    assert "password_hash" not in str(body)

    async def emails(**params):
        return [u["email"] for u in (await adm.get("/api/admin/users", params=params)).json()["items"]]

    assert await emails(platform_role="admin") == ["admin@x.test", "admin2@x.test"]
    assert await emails(platform_role="none") == ["ana@x.test", "broker@x.test", "off@x.test"]
    assert await emails(status="disabled") == ["off@x.test"]
    assert await emails(q="ADMIN2") == ["admin2@x.test"]
    assert await emails(limit=2, offset=1) == ["admin2@x.test", "ana@x.test"]
    assert (await adm.get("/api/admin/users", params={"platform_role": "owner"})).status_code == 400


async def test_brokers(app_db, plat, as_, make_client):
    adm = await as_("admin")
    r = await adm.post("/api/admin/users/brokers", json={
        "email": "Bro@x.test", "name": "Bro", "tenant_ids": [str(plat["t1"]), str(plat["t2"])],
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert [t["slug"] for t in body["tenants"]] == ["dos", "uno"]
    link = body["activation_link"]
    assert link and "/console/account/" in link

    bro = await make_client()
    r = await bro.post(f"/api/auth/account-tokens/{token_of(link)}/use", json={"password": "clave-del-broker"})
    assert r.status_code == 200, r.text
    assert sorted((t["slug"], t["access"]) for t in r.json()["tenants"]) == [("dos", "broker"), ("uno", "broker")]
    assert (await bro.get("/api/tenants/tres")).status_code == 404
    bro_id = r.json()["user"]["id"]

    # Cambio de cartera: [dos, tres] → uno se deshabilita, tres se asigna
    r = await adm.put(f"/api/admin/users/{bro_id}/broker-tenants", json={"tenant_ids": [str(plat["t2"]), str(plat["t3"])]})
    assert r.status_code == 200, r.text
    assert sorted(t["slug"] for t in r.json()["tenants"]) == ["dos", "tres"]
    me = (await bro.get("/api/auth/me")).json()
    assert sorted(t["slug"] for t in me["tenants"]) == ["dos", "tres"]
    with admin(app_db) as c:
        rows = c.execute(
            "SELECT t.slug, a.action, a.actor_platform_role FROM platform.audit_log a"
            " JOIN platform.tenants t ON t.id = a.tenant_id WHERE a.action LIKE 'broker.%' ORDER BY a.id"
        ).fetchall()
    assert rows == [
        ("uno", "broker.assigned", "admin"), ("dos", "broker.assigned", "admin"),
        ("tres", "broker.assigned", "admin"), ("uno", "broker.unassigned", "admin"),
    ]
    # Un broker existente con contraseña no recibe link
    r = await adm.post("/api/admin/users/brokers", json={"email": "bro@x.test", "name": "Bro", "tenant_ids": [str(plat["t1"])]})
    assert r.status_code == 201 and r.json()["activation_link"] is None
    # El negocio no lo puede tocar
    with admin(app_db) as c:
        mid = c.execute("SELECT id FROM platform.memberships WHERE user_id = %s AND tenant_id = %s",
                        (bro_id, plat["t1"])).fetchone()[0]
    r = await (await as_("ana")).patch(f"/api/tenants/uno/members/{mid}", json={"status": "disabled"})
    assert r.status_code == 403


async def test_brokers_conflictos(app_db, plat, as_):
    adm = await as_("admin")
    r = await adm.post("/api/admin/users/brokers", json={"email": "admin2@x.test", "name": "A", "tenant_ids": [str(plat["t1"])]})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "platform.user_is_platform")
    r = await adm.post("/api/admin/users/brokers", json={"email": "ana@x.test", "name": "Ana", "tenant_ids": [str(plat["t1"])]})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "platform.already_member")  # ya es owner de uno
    r = await adm.post("/api/admin/users/brokers", json={"email": "b@x.test", "name": "B", "tenant_ids": []})
    assert r.status_code == 422
    r = await adm.put(f"/api/admin/users/{plat['admin2']}/broker-tenants", json={"tenant_ids": []})
    assert r.status_code == 409


async def test_reset_link_restricciones(app_db, plat, as_):
    adm, sa = await as_("admin"), await as_("super")
    assert (await adm.post(f"/api/admin/users/{plat['ana']}/reset-link")).status_code == 201
    r = await adm.post(f"/api/admin/users/{plat['admin2']}/reset-link")
    assert (r.status_code, r.json()["error"]["code"]) == (403, "auth.forbidden")
    r = await adm.post(f"/api/admin/users/{plat['admin']}/reset-link")
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.cannot_target_self")
    assert (await sa.post(f"/api/admin/users/{plat['admin2']}/reset-link")).status_code == 201
    r = await sa.post(f"/api/admin/users/{plat['super']}/reset-link")
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.cannot_target_self")
    r = await sa.post("/api/admin/users/00000000-0000-0000-0000-000000000000/reset-link")
    assert (r.status_code, r.json()["error"]["code"]) == (404, "platform.user_not_found")
    assert actions(app_db, "platform_audit_log") == ["user.reset_link_created"] * 2
    assert "/console/account/" not in str((await sa.get("/api/admin/audit")).json())  # nunca el link


async def test_deshabilitar_usuario_revoca_sesiones(app_db, plat, as_):
    adm, ana = await as_("admin"), await as_("ana")
    r = await adm.patch(f"/api/admin/users/{plat['ana']}", json={"status": "disabled"})
    assert r.status_code == 200 and r.json()["status"] == "disabled"
    assert (await ana.get("/api/auth/me")).status_code == 401
    with admin(app_db) as c:
        assert c.execute("SELECT count(*) FROM platform.sessions WHERE user_id = %s AND revoked_at IS NULL",
                         (plat["ana"],)).fetchone()[0] == 0
    await adm.patch(f"/api/admin/users/{plat['ana']}", json={"status": "active"})
    await login(await as_("admin"), "ana@x.test")
    # admin no toca usuarios de plataforma; nadie a sí mismo
    assert (await adm.patch(f"/api/admin/users/{plat['super']}", json={"status": "disabled"})).status_code == 403
    sa = await as_("super")
    assert (await sa.patch(f"/api/admin/users/{plat['super']}", json={"status": "disabled"})).status_code == 400
    assert (await sa.patch(f"/api/admin/users/{plat['admin2']}", json={"status": "disabled"})).status_code == 200
    assert actions(app_db, "platform_audit_log") == ["user.disabled", "user.enabled", "user.disabled"]


async def test_platform_role(app_db, plat, as_):
    adm, sa = await as_("admin"), await as_("super")
    r = await adm.patch(f"/api/admin/users/{plat['ana']}/platform-role", json={"platform_role": "admin"})
    assert r.status_code == 403
    r = await sa.patch(f"/api/admin/users/{plat['super']}/platform-role", json={"platform_role": "admin"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.cannot_target_self")
    r = await sa.patch(f"/api/admin/users/{plat['ana']}/platform-role", json={"platform_role": "superadmin"})
    assert r.status_code == 200 and r.json()["platform_role"] == "superadmin"
    r = await sa.patch(f"/api/admin/users/{plat['ana']}/platform-role", json={"platform_role": None})
    assert r.status_code == 200 and r.json()["platform_role"] is None
    r = await sa.patch(f"/api/admin/users/{plat['ana']}/platform-role", json={"platform_role": "owner"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.role_invalid")
    with admin(app_db) as c:
        rows = c.execute("SELECT data->>'from', data->>'to' FROM platform.platform_audit_log ORDER BY id").fetchall()
    assert rows == [(None, "superadmin"), ("superadmin", None)]


async def test_ultimo_superadmin(app_db, plat, as_):
    with admin(app_db) as c:
        c.execute("UPDATE platform.users SET platform_role = 'superadmin' WHERE email = 'admin2@x.test'")
    s1 = await as_("super")
    # Uno baja al otro: queda uno, que ya no puede bajarse a sí mismo
    assert (await s1.patch(f"/api/admin/users/{plat['admin2']}/platform-role", json={"platform_role": "admin"})).status_code == 200
    with admin(app_db) as c:
        c.execute("UPDATE platform.users SET platform_role = 'superadmin' WHERE email = 'admin2@x.test'")
        # Un superadmin deshabilitado no cuenta: el único activo es super
        c.execute("UPDATE platform.users SET status = 'disabled' WHERE email = 'admin2@x.test'")
    # admin2 deshabilitado: bajarlo no toca la regla
    assert (await s1.patch(f"/api/admin/users/{plat['admin2']}/platform-role", json={"platform_role": None})).status_code == 200


async def test_ultimo_superadmin_concurrente(app_db, plat, as_, monkeypatch):
    with admin(app_db) as c:
        c.execute("UPDATE platform.users SET platform_role = 'superadmin' WHERE email = 'admin2@x.test'")
    s1, s2 = await as_("super"), await as_("admin2")
    slow_after_lock(monkeypatch)
    r1, r2 = await asyncio.gather(
        s1.patch(f"/api/admin/users/{plat['admin2']}/platform-role", json={"platform_role": "admin"}),
        s2.patch(f"/api/admin/users/{plat['super']}/platform-role", json={"platform_role": "admin"}),
    )
    assert sorted([r1.status_code, r2.status_code]) == [200, 409]
    assert {r1.json().get("error", {}).get("code"), r2.json().get("error", {}).get("code")} >= {"platform.last_superadmin"}
    with admin(app_db) as c:
        assert c.execute("SELECT count(*) FROM platform.users WHERE platform_role = 'superadmin' AND status = 'active'"
                         ).fetchone()[0] == 1


async def test_deshabilitar_superadmin_concurrente(app_db, plat, as_, monkeypatch):
    with admin(app_db) as c:
        c.execute("UPDATE platform.users SET platform_role = 'superadmin' WHERE email = 'admin2@x.test'")
    s1, s2 = await as_("super"), await as_("admin2")
    slow_after_lock(monkeypatch)
    r1, r2 = await asyncio.gather(
        s1.patch(f"/api/admin/users/{plat['admin2']}", json={"status": "disabled"}),
        s2.patch(f"/api/admin/users/{plat['super']}", json={"status": "disabled"}),
    )
    assert sorted([r1.status_code, r2.status_code]) == [200, 409]
    with admin(app_db) as c:
        assert c.execute("SELECT count(*) FROM platform.users WHERE platform_role = 'superadmin' AND status = 'active'"
                         ).fetchone()[0] == 1


async def test_crear_usuario_de_plataforma(app_db, plat, as_):
    body = {"email": "nuevo@x.test", "name": "Nuevo", "platform_role": "admin"}
    assert (await (await as_("admin")).post("/api/admin/users/platform", json=body)).status_code == 403
    sa = await as_("super")
    r = await sa.post("/api/admin/users/platform", json=body)
    assert r.status_code == 201
    assert r.json()["user"]["platform_role"] == "admin" and r.json()["user"]["has_password"] is False
    assert r.json()["activation_link"]
    r = await sa.post("/api/admin/users/platform", json=body)
    assert (r.status_code, r.json()["error"]["code"]) == (409, "platform.email_taken")
    assert actions(app_db, "platform_audit_log") == ["platform_user.created"]


async def test_auditoria_de_plataforma_solo_superadmin(app_db, plat, as_):
    sa = await as_("super")
    await sa.post(f"/api/admin/tenants/{plat['t2']}/suspend")
    r = await (await as_("admin")).get("/api/admin/audit")
    assert (r.status_code, r.json()["error"]["code"]) == (403, "auth.forbidden")
    r = await sa.get("/api/admin/audit")
    body = r.json()
    assert body["total"] == 1
    assert body["items"][0]["action"] == "tenant.suspended"
    assert body["items"][0]["actor"]["email"] == "super@x.test"
