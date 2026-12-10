"""Account tokens: activar cuenta, resetear contraseña, vencimiento, unicidad, concurrencia y CLI."""

import asyncio
import os
import re
import subprocess
import sys

import pytest
from conftest import BACKEND
from platform_helpers import PASSWORD, admin, login, token_of, user

NEW_PASSWORD = "otra-clave-nueva-123"


@pytest.fixture()
def gente(app_db):
    with admin(app_db) as c:
        return {
            "super": user(c, "super@x.test", "superadmin", password=PASSWORD),
            "admin": user(c, "admin@x.test", "admin", password=PASSWORD),
            "ana": user(c, "ana@x.test", password=PASSWORD),
        }


async def _as(make_client, email):
    api = await make_client()
    await login(api, email)
    return api


async def _reset_link(make_client, email="ana@x.test", user_id=None, by="admin@x.test"):
    api = await _as(make_client, by)
    r = await api.post(f"/api/admin/users/{user_id}/reset-link")
    assert r.status_code == 201, r.text
    return r.json()["link"]


async def test_activar_cuenta_de_usuario_de_plataforma(app_db, make_client, gente):
    sa = await _as(make_client, "super@x.test")
    r = await sa.post("/api/admin/users/platform", json={"email": "nuevo@x.test", "name": "Nuevo", "platform_role": "admin"})
    assert r.status_code == 201, r.text
    link = r.json()["activation_link"]
    assert re.fullmatch(r"https://deco\.example\.test/console/account/[A-Za-z0-9_-]{43}", link)
    token = token_of(link)

    anon = await make_client()
    r = await anon.get(f"/api/auth/account-tokens/{token}")
    assert r.json() == {"email": "nuevo@x.test", "name": "Nuevo", "purpose": "activate"}
    r = await anon.post(f"/api/auth/account-tokens/{token}/use", json={"password": "corta"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.password_too_short")

    r = await anon.post(f"/api/auth/account-tokens/{token}/use", json={"password": NEW_PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["platform_role"] == "admin"
    assert (await anon.get("/api/auth/me")).status_code == 200  # quedó logueado

    for r in (await anon.get(f"/api/auth/account-tokens/{token}"),
              await anon.post(f"/api/auth/account-tokens/{token}/use", json={"password": NEW_PASSWORD})):
        assert (r.status_code, r.json()["error"]["code"]) == (404, "auth.account_token_invalid")
    await login(await make_client(), "nuevo@x.test", NEW_PASSWORD)
    with admin(app_db) as c:
        assert c.execute("SELECT used_at IS NOT NULL FROM platform.user_tokens").fetchone()[0]
        (h,) = c.execute("SELECT token_hash FROM platform.user_tokens").fetchone()
        assert token not in bytes(h).hex() and len(bytes(h)) == 32


async def test_reset_revoca_todas_las_sesiones(app_db, make_client, gente):
    s1, s2 = await _as(make_client, "ana@x.test"), await _as(make_client, "ana@x.test")
    token = token_of(await _reset_link(make_client, user_id=gente["ana"]))
    r = await s1.get(f"/api/auth/account-tokens/{token}")
    assert r.json()["purpose"] == "reset"
    r = await s1.post(f"/api/auth/account-tokens/{token}/use", json={"password": NEW_PASSWORD})
    assert r.status_code == 200
    assert (await s1.get("/api/auth/me")).status_code == 200  # sesión nueva en la cookie
    assert (await s2.get("/api/auth/me")).status_code == 401  # las otras, revocadas
    with admin(app_db) as c:
        assert c.execute(
            "SELECT count(*) FILTER (WHERE revoked_at IS NULL), count(*) FROM platform.sessions WHERE user_id = %s",
            (gente["ana"],),
        ).fetchone() == (1, 3)  # 2 viejas revocadas + 1 nueva; la del admin es otro usuario
    fresh = await make_client()
    assert (await fresh.post("/api/auth/login", json={"email": "ana@x.test", "password": PASSWORD})).status_code == 401
    await login(fresh, "ana@x.test", NEW_PASSWORD)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE platform.user_tokens SET expires_at = now() - interval '1 second'",
        "UPDATE platform.user_tokens SET used_at = now()",
        "UPDATE platform.users SET status = 'disabled' WHERE email = 'ana@x.test'",
        None,
    ],
    ids=["vencido", "usado", "usuario_deshabilitado", "inexistente"],
)
async def test_token_invalido(app_db, make_client, gente, sql):
    token = token_of(await _reset_link(make_client, user_id=gente["ana"]))
    if sql:
        with admin(app_db) as c:
            c.execute(sql)
    else:
        token = "x" + token
    anon = await make_client()
    for r in (await anon.get(f"/api/auth/account-tokens/{token}"),
              await anon.post(f"/api/auth/account-tokens/{token}/use", json={"password": NEW_PASSWORD})):
        assert (r.status_code, r.json()["error"]["code"]) == (404, "auth.account_token_invalid")


async def test_vencimientos(app_db, make_client, gente):
    await _reset_link(make_client, user_id=gente["ana"])
    sa = await _as(make_client, "super@x.test")
    await sa.post("/api/admin/users/platform", json={"email": "n@x.test", "name": "N", "platform_role": "admin"})
    with admin(app_db) as c:
        rows = dict(c.execute(
            "SELECT purpose, round(extract(epoch FROM expires_at - created_at) / 3600) FROM platform.user_tokens"
        ).fetchall())
    assert rows == {"reset": 24, "activate": 168}


async def test_uno_nuevo_invalida_el_anterior(app_db, make_client, gente):
    first = token_of(await _reset_link(make_client, user_id=gente["ana"]))
    second = token_of(await _reset_link(make_client, user_id=gente["ana"]))
    anon = await make_client()
    assert (await anon.get(f"/api/auth/account-tokens/{first}")).status_code == 404
    assert (await anon.get(f"/api/auth/account-tokens/{second}")).status_code == 200


async def test_uso_concurrente(app_db, make_client, gente):
    token = token_of(await _reset_link(make_client, user_id=gente["ana"]))
    a, b = await make_client(), await make_client()
    r1, r2 = await asyncio.gather(
        a.post(f"/api/auth/account-tokens/{token}/use", json={"password": "clave-de-a-12345"}),
        b.post(f"/api/auth/account-tokens/{token}/use", json={"password": "clave-de-b-12345"}),
    )
    assert sorted([r1.status_code, r2.status_code]) == [200, 404]
    with admin(app_db) as c:
        assert c.execute(
            "SELECT count(*) FROM platform.sessions WHERE user_id = %s AND revoked_at IS NULL", (gente["ana"],)
        ).fetchone()[0] == 1


def _cli(*args):
    env = {k: v for k, v in os.environ.items() if k != "HATCHET_CLIENT_TOKEN"}
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *args], cwd=BACKEND, env=env,
        capture_output=True, text=True, timeout=60, check=False,
    )


async def test_cli_reset_link(app_db, make_client, gente):
    p = _cli("reset-link", "--email", "ANA@x.test")
    assert p.returncode == 0, p.stderr
    m = re.search(r"^https://deco\.example\.test/console/account/([A-Za-z0-9_-]{43})$", p.stdout, re.MULTILINE)
    assert m, p.stdout
    anon = await make_client()
    r = await anon.get(f"/api/auth/account-tokens/{m.group(1)}")
    assert r.json()["purpose"] == "reset"
    with admin(app_db) as c:
        assert c.execute(
            "SELECT actor_user_id, action, data->>'via' FROM platform.platform_audit_log"
        ).fetchall() == [(None, "user.reset_link_created", "cli")]

    p = _cli("reset-link", "--email", "nadie@x.test")
    assert p.returncode == 1
    assert p.stderr.strip() == "error: We couldn't find that user. [platform.user_not_found]"
