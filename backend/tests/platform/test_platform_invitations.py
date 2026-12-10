"""Invitaciones: ver y aceptar (usuario sin contraseña y con contraseña)."""

import pytest
from app.modules.platform import service
from platform_helpers import PASSWORD, admin, login, user


async def _tenant_con_invitacion(owner_email="duenia@x.test", slug="fiestas"):
    return await service.create_tenant(slug, "Fiestas", "UTC", owner_email, "Dueña", created_by=None)


async def test_ver_invitacion(app_db, make_client):
    created = await _tenant_con_invitacion()
    api = await make_client()
    r = await api.get(f"/api/auth/invitations/{created.invite_token}")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "tenant": {"name": "Fiestas", "slug": "fiestas"}, "role": "owner",
        "email": "duenia@x.test", "needs_password": True,
    }


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE platform.invitations SET expires_at = now() - interval '1 second'",
        "UPDATE platform.invitations SET revoked_at = now()",
        "UPDATE platform.invitations SET accepted_at = now()",
        "UPDATE platform.tenants SET deleted_at = now()",
        None,
    ],
    ids=["vencida", "revocada", "aceptada", "tenant_borrado", "token_inexistente"],
)
async def test_invitacion_invalida(app_db, make_client, sql):
    created = await _tenant_con_invitacion()
    token = created.invite_token
    if sql:
        with admin(app_db) as c:
            c.execute(sql)
    else:
        token = "no-existe-" + token
    api = await make_client()
    for r in (
        await api.get(f"/api/auth/invitations/{token}"),
        await api.post(f"/api/auth/invitations/{token}/accept", json={"password": PASSWORD}),
    ):
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "auth.invitation_invalid"


async def test_aceptar_sin_password_previa(app_db, make_client):
    created = await _tenant_con_invitacion()
    url = f"/api/auth/invitations/{created.invite_token}/accept"
    api = await make_client()

    r = await api.post(url, json={})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "auth.password_required")
    r = await api.post(url, json={"password": "corta"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.password_too_short")

    r = await api.post(url, json={"password": PASSWORD, "name": "Dueña Pérez"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["email"] == "duenia@x.test"
    assert body["user"]["name"] == "Dueña Pérez"
    assert body["tenants"] == [{"id": str(created.tenant_id), "slug": "fiestas", "name": "Fiestas", "access": "owner"}]
    assert api.cookies.get("__Host-deco_session")  # quedó logueada
    assert (await api.get("/api/auth/me")).status_code == 200

    with admin(app_db) as c:
        assert c.execute("SELECT status FROM platform.memberships").fetchone()[0] == "active"
        assert c.execute("SELECT accepted_at IS NOT NULL FROM platform.invitations").fetchone()[0]
        assert c.execute("SELECT password_hash IS NOT NULL, last_login_at IS NOT NULL FROM platform.users"
                         ).fetchone() == (True, True)
        audit = c.execute(
            "SELECT tenant_id, actor_user_id, actor_platform_role, action, entity, data->>'role'"
            " FROM platform.audit_log WHERE action = 'membership.accepted'"
        ).fetchall()
    assert audit == [(created.tenant_id, created.owner_user_id, None, "membership.accepted", "membership", "owner")]

    # Ya aceptada: no se puede reusar
    assert (await api.get(f"/api/auth/invitations/{created.invite_token}")).status_code == 404
    assert (await api.post(url, json={"password": PASSWORD})).status_code == 404
    # Y entra con la contraseña nueva
    await login(await make_client(), "duenia@x.test")


async def test_aceptar_con_password_existente_exige_login_de_ese_usuario(app_db, make_client):
    with admin(app_db) as c:
        user(c, "duenia@x.test", password=PASSWORD)
        user(c, "otro@x.test", password=PASSWORD)
    created = await _tenant_con_invitacion()
    url = f"/api/auth/invitations/{created.invite_token}/accept"

    anon = await make_client()
    r = await anon.get(f"/api/auth/invitations/{created.invite_token}")
    assert r.json()["needs_password"] is False
    r = await anon.post(url, json={"password": "intento-de-pisar-la-clave"})
    assert (r.status_code, r.json()["error"]["code"]) == (401, "auth.login_required_to_accept")

    otro = await make_client()
    await login(otro, "otro@x.test")
    r = await otro.post(url, json={})
    assert (r.status_code, r.json()["error"]["code"]) == (401, "auth.login_required_to_accept")

    duenia = await make_client()
    await login(duenia, "duenia@x.test")
    cookie = duenia.cookies.get("__Host-deco_session")
    r = await duenia.post(url, json={})
    assert r.status_code == 200, r.text
    assert "set-cookie" not in r.headers  # sigue con su sesión
    assert duenia.cookies.get("__Host-deco_session") == cookie
    assert [t["slug"] for t in r.json()["tenants"]] == ["fiestas"]
    # La contraseña no cambió
    await login(await make_client(), "duenia@x.test")
