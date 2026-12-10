"""Auth: login, cookie, sesiones, logout, me, contraseña, CSRF, rate limit y locale."""

import pytest
from app.core.security import token_hash
from platform_helpers import PASSWORD, admin, login, user

INVALID = {"code": "auth.invalid_credentials", "message": "El correo o la contraseña no son correctos.", "params": {}}


def _cookie_header(r) -> str:
    [h] = [v for k, v in r.headers.multi_items() if k == "set-cookie"]
    return h


# ------------------------------------------------------------------------- login


async def test_login_ok(app_db, make_client):
    with admin(app_db) as c:
        uid = user(c, "ana@deco.test", "admin", password=PASSWORD)
    api = await make_client()
    r = await api.post("/api/auth/login", json={"email": " ANA@deco.test ", "password": PASSWORD})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"] == {
        "id": str(uid), "email": "ana@deco.test", "name": "ana", "locale": "es", "platform_role": "admin",
    }
    assert body["tenants"] == []
    token = api.cookies.get("__Host-deco_session")
    assert token
    with admin(app_db) as c:
        last_login = c.execute("SELECT last_login_at FROM platform.users").fetchone()[0]
        rows = c.execute("SELECT token_hash, user_id, ip::text, expires_at - created_at FROM platform.sessions").fetchall()
    assert last_login is not None
    assert len(rows) == 1
    assert bytes(rows[0][0]) == token_hash(token)  # en la base, solo el hash
    assert rows[0][1:3] == (uid, "203.0.113.7/32")
    assert rows[0][3].days == 30
    assert (await api.get("/api/auth/me")).json() == body


@pytest.mark.parametrize("caso", ["password_mal", "no_existe", "deshabilitado", "sin_password"])
async def test_login_falla_siempre_igual(app_db, make_client, caso):
    with admin(app_db) as c:
        user(c, "ok@x.test", password=PASSWORD)
        user(c, "off@x.test", status="disabled", password=PASSWORD)
        user(c, "nopass@x.test")
    email, password = {
        "password_mal": ("ok@x.test", "otra-clave-larga"),
        "no_existe": ("nadie@x.test", PASSWORD),
        "deshabilitado": ("off@x.test", PASSWORD),
        "sin_password": ("nopass@x.test", PASSWORD),
    }[caso]
    api = await make_client()
    r = await api.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 401
    assert r.json() == {"error": INVALID}
    assert "set-cookie" not in r.headers
    r = await api.post("/api/auth/login", json={"email": email, "password": password},
                       headers={"Accept-Language": "en"})
    assert r.json()["error"]["message"] == "The email or password is incorrect."


async def test_login_sin_usuario_igual_verifica_un_hash(app_db, make_client, monkeypatch):
    """Usuario inexistente o sin contraseña: se paga un verify de argon2 igual (tiempo parejo)."""
    from app.modules.platform import auth

    calls = []
    real = auth.verify_password

    def spy(h, p):
        calls.append(h)
        return real(h, p)

    monkeypatch.setattr(auth, "verify_password", spy)
    with admin(app_db) as c:
        user(c, "nopass@x.test")
    api = await make_client()
    for email in ("nadie@x.test", "nopass@x.test"):
        await api.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert len(calls) == 2
    assert all(h and h.startswith("$argon2id$") for h in calls)


# ------------------------------------------------------------------------ cookie


async def test_cookie_https(app_db, make_client):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client(base_url="https://deco.example.test")
    h = _cookie_header(await login(api, "a@x.test"))
    parts = [p.strip().lower() for p in h.split(";")]
    assert h.startswith("__Host-deco_session=")
    assert {"secure", "httponly", "samesite=lax", "path=/"} <= set(parts)
    assert not any(p.startswith("domain") for p in parts)
    assert "max-age=2592000" in parts


async def test_cookie_http_dev(app_db, make_client):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client(base_url="http://localhost:8000")
    h = _cookie_header(await login(api, "a@x.test"))
    parts = [p.strip().lower() for p in h.split(";")]
    assert h.startswith("deco_session=")
    assert "secure" not in parts
    assert {"httponly", "samesite=lax", "path=/"} <= set(parts)
    assert not any(p.startswith("domain") for p in parts)
    assert (await api.get("/api/auth/me")).status_code == 200


# ---------------------------------------------------------------------- sesiones


async def test_me_sin_sesion(make_client):
    api = await make_client()
    r = await api.get("/api/auth/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "auth.not_authenticated"
    api.cookies.set("__Host-deco_session", "token-que-no-existe")
    assert (await api.get("/api/auth/me")).status_code == 401


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE platform.sessions SET last_seen_at = now() - interval '7 days 1 minute'",  # inactividad
        "UPDATE platform.sessions SET expires_at = now() - interval '1 second'",  # absoluto
        "UPDATE platform.sessions SET revoked_at = now()",
        "UPDATE platform.users SET status = 'disabled'",
    ],
    ids=["inactividad", "vencida", "revocada", "usuario_deshabilitado"],
)
async def test_sesion_invalida(app_db, make_client, sql):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client()
    await login(api, "a@x.test")
    with admin(app_db) as c:
        c.execute("UPDATE platform.sessions SET last_seen_at = now() - interval '6 days 23 hours'")
    assert (await api.get("/api/auth/me")).status_code == 200  # dentro de los 7 días
    with admin(app_db) as c:
        c.execute(sql)
    r = await api.get("/api/auth/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "auth.not_authenticated"


async def test_last_seen_se_actualiza_cada_5_minutos(app_db, make_client):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client()
    await login(api, "a@x.test")

    def age():
        with admin(app_db) as c:
            return c.execute("SELECT extract(epoch FROM now() - last_seen_at) FROM platform.sessions").fetchone()[0]

    with admin(app_db) as c:
        c.execute("UPDATE platform.sessions SET last_seen_at = now() - interval '4 minutes'")
    await api.get("/api/auth/me")
    assert 235 < age() < 300  # no se tocó
    with admin(app_db) as c:
        c.execute("UPDATE platform.sessions SET last_seen_at = now() - interval '6 minutes'")
    await api.get("/api/auth/me")
    assert age() < 5  # se actualizó


async def test_logout_revoca_y_es_idempotente(app_db, make_client):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client()
    await login(api, "a@x.test")
    token = api.cookies.get("__Host-deco_session")
    r = await api.post("/api/auth/logout")
    assert r.status_code == 204
    h = _cookie_header(r)
    assert h.startswith('__Host-deco_session=""') and "max-age=0" in h.lower()
    with admin(app_db) as c:
        assert c.execute("SELECT revoked_at IS NOT NULL FROM platform.sessions").fetchone()[0]
    # Con la cookie vieja, la sesión ya no sirve
    api.cookies.set("__Host-deco_session", token)
    assert (await api.get("/api/auth/me")).status_code == 401
    assert (await api.post("/api/auth/logout")).status_code == 204
    api.cookies.clear()
    assert (await api.post("/api/auth/logout")).status_code == 204


async def test_login_con_otra_sesion_la_revoca(app_db, make_client):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
        user(c, "b@x.test", password=PASSWORD)
    api = await make_client()
    await login(api, "a@x.test")
    await login(api, "b@x.test")
    with admin(app_db) as c:
        rows = c.execute(
            "SELECT u.email, s.revoked_at IS NULL FROM platform.sessions s JOIN platform.users u ON u.id = s.user_id"
            " ORDER BY u.email"
        ).fetchall()
    assert rows == [("a@x.test", False), ("b@x.test", True)]
    assert (await api.get("/api/auth/me")).json()["user"]["email"] == "b@x.test"


# ----------------------------------------------------------------- me y password


async def test_patch_me_y_locale_del_usuario(app_db, make_client):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client()
    await login(api, "a@x.test")
    r = await api.patch("/api/auth/me", json={"name": "  Ana María ", "locale": "en"})
    assert r.status_code == 200, r.text
    assert (r.json()["user"]["name"], r.json()["user"]["locale"]) == ("Ana María", "en")

    # Con sesión, el idioma sale del usuario aunque el navegador pida es
    r = await api.patch("/api/auth/me", json={"locale": "pt"}, headers={"Accept-Language": "es"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "platform.locale_invalid"
    assert r.json()["error"]["message"].startswith('The language "pt"')
    r = await api.patch("/api/auth/me", json={"name": " "})
    assert r.json()["error"]["code"] == "platform.name_required"
    with admin(app_db) as c:
        assert c.execute("SELECT name, locale FROM platform.users").fetchone() == ("Ana María", "en")


async def test_cambio_de_password(app_db, make_client):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api, otra = await make_client(), await make_client()
    await login(api, "a@x.test")
    await login(otra, "a@x.test")

    r = await api.post("/api/auth/password", json={"current_password": "mal-mal-mal-mal", "new_password": "x" * 12})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "auth.invalid_current_password")
    r = await api.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "corta"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.password_too_short")
    assert r.json()["error"]["params"] == {"min": 12}

    r = await api.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "nueva-clave-larga"})
    assert r.status_code == 204
    assert (await api.get("/api/auth/me")).status_code == 200  # la actual sigue
    assert (await otra.get("/api/auth/me")).status_code == 401  # las demás, revocadas
    fresh = await make_client()
    r = await fresh.post("/api/auth/login", json={"email": "a@x.test", "password": PASSWORD})
    assert r.status_code == 401
    await login(fresh, "a@x.test", "nueva-clave-larga")


# -------------------------------------------------------------------------- CSRF


async def test_csrf_origin(app_db, make_client):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client()
    await login(api, "a@x.test")
    for headers in ({"Origin": "https://evil.example"}, {"Origin": "https://tenant.deco.example.test"},
                    {"Origin": "http://deco.example.test"}, {"Origin": ""}):
        r = await api.post("/api/auth/logout", headers=headers)
        assert r.status_code == 403, headers
        assert r.json()["error"] == {
            "code": "auth.bad_origin",
            "message": "No pudimos verificar el origen de la solicitud. Recarga la página e inténtalo de nuevo.",
            "params": {},
        }
    for method in ("PATCH", "PUT", "DELETE"):
        r = await api.request(method, "/api/auth/me", headers={"Origin": "https://evil.example"}, json={})
        assert r.status_code == 403, method
    # GET no se chequea; la sesión sigue viva
    r = await api.get("/api/auth/me", headers={"Origin": "https://evil.example"})
    assert r.status_code == 200
    # Origin correcto (también con barra final o mayúsculas)
    r = await api.patch("/api/auth/me", json={"name": "Ana"}, headers={"Origin": "HTTPS://Deco.Example.Test/"})
    assert r.status_code == 200


async def test_csrf_sin_cookie_no_aplica(app_db, make_client):
    """Sin cookie de sesión no hay nada que robar: el login no exige Origin."""
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client(origin=None)
    await login(api, "a@x.test")
    r = await api.post("/api/auth/logout")  # ahora sí trae la cookie y no trae Origin
    assert r.status_code == 403


async def test_csrf_origen_http_con_puerto(app_db, make_client):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client(base_url="http://localhost:8000")
    await login(api, "a@x.test")
    assert (await api.post("/api/auth/logout", headers={"Origin": "http://localhost:3000"})).status_code == 403
    assert (await api.post("/api/auth/logout")).status_code == 204


# -------------------------------------------------------------------- rate limit


async def test_rate_limit_por_ip_y_email(app_db, make_client, monkeypatch):
    from app.modules.platform.auth import login_limiter

    now = [1000.0]
    monkeypatch.setattr(login_limiter, "clock", lambda: now[0])
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client()
    for _ in range(5):
        r = await api.post("/api/auth/login", json={"email": "a@x.test", "password": "mal-mal-mal-mal"})
        assert r.status_code == 401
    r = await api.post("/api/auth/login", json={"email": "a@x.test", "password": PASSWORD})
    assert r.status_code == 429  # aunque la contraseña sea correcta
    assert r.json()["error"]["code"] == "auth.too_many_attempts"
    assert r.json()["error"]["params"] == {"minutes": 15}
    assert r.headers["Retry-After"] == "900"

    # Otro email desde la misma IP, y el mismo email desde otra IP: siguen
    r = await api.post("/api/auth/login", json={"email": "b@x.test", "password": PASSWORD})
    assert r.status_code == 401
    other_ip = await make_client(ip="198.51.100.9")
    await login(other_ip, "a@x.test")

    now[0] += 10 * 60
    r = await api.post("/api/auth/login", json={"email": "a@x.test", "password": PASSWORD})
    assert (r.status_code, r.headers["Retry-After"]) == (429, "300")
    now[0] += 5 * 60 + 1  # vencieron los 15 minutos
    await login(api, "a@x.test")


async def test_rate_limit_por_ip(app_db, make_client, monkeypatch):
    from app.modules.platform.auth import login_limiter

    now = [1000.0]
    monkeypatch.setattr(login_limiter, "clock", lambda: now[0])
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client()
    for i in range(30):
        r = await api.post("/api/auth/login", json={"email": f"u{i}@x.test", "password": PASSWORD})
        assert r.status_code == 401
    r = await api.post("/api/auth/login", json={"email": "a@x.test", "password": PASSWORD})
    assert r.status_code == 429
    other_ip = await make_client(ip="198.51.100.9")
    await login(other_ip, "a@x.test")


async def test_login_ok_resetea_el_contador_del_par(app_db, make_client):
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client()
    for _ in range(4):
        await api.post("/api/auth/login", json={"email": "a@x.test", "password": "mal-mal-mal-mal"})
    await login(api, "a@x.test")
    for _ in range(4):
        r = await api.post("/api/auth/login", json={"email": "a@x.test", "password": "mal-mal-mal-mal"})
        assert r.status_code == 401


# ------------------------------------------------------------------- validación


async def test_error_de_validacion_localizado_sin_valores(make_client):
    api = await make_client()
    r = await api.post("/api/auth/login", json={"email": "a@x.test", "password": 123456789012345},
                       headers={"Accept-Language": "en"})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "common.invalid_request"
    assert err["message"] == "Some of the data sent is not valid. Check it and try again."
    assert err["params"] == {"fields": ["password"]}
    assert "123456789012345" not in r.text


async def test_extra_allowed_origins_solo_suma_los_listados(app_db, make_client, monkeypatch):
    """EXTRA_ALLOWED_ORIGINS (solo desarrollo): suma orígenes al chequeo de Origin."""
    monkeypatch.setenv("EXTRA_ALLOWED_ORIGINS", " http://localhost:5173/ , http://localhost:4173")
    with admin(app_db) as c:
        user(c, "a@x.test", password=PASSWORD)
    api = await make_client()
    await login(api, "a@x.test")
    for origin, code in (("http://localhost:5173", 200), ("http://LOCALHOST:4173", 200),
                         ("http://localhost:3000", 403), ("https://deco.example.test", 200)):
        r = await api.patch("/api/auth/me", json={"name": "Ana"}, headers={"Origin": origin})
        assert r.status_code == code, origin


def test_extra_allowed_origins_vacio_por_default(monkeypatch):
    from app.core.config import Settings

    monkeypatch.delenv("EXTRA_ALLOWED_ORIGINS", raising=False)
    assert Settings(database_url="x").extra_allowed_origins == []
