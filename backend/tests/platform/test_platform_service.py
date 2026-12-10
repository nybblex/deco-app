"""Servicio de platform contra Postgres real: create_tenant, usuarios, acceso y contraseñas."""

from datetime import UTC, datetime, timedelta

import pytest
from app.core.errors import DomainError
from app.core.security import hash_password, new_token, token_hash, verify_password
from app.modules.platform import service
from app.modules.platform.models import User
from platform_helpers import admin, membership, tenant, user

# ------------------------------------------------------------------- contraseñas


def test_hash_de_password_distinto_cada_vez_y_verificacion():
    h1, h2 = hash_password("correct horse battery"), hash_password("correct horse battery")
    assert h1 != h2
    assert h1.startswith("$argon2id$")
    assert verify_password(h1, "correct horse battery")
    assert verify_password(h2, "correct horse battery")
    assert not verify_password(h1, "wrong horse battery")
    assert not verify_password(None, "x")
    assert not verify_password("no-es-un-hash", "x")


def test_tokens():
    a, b = new_token(), new_token()
    assert a != b and len(a) >= 43
    assert token_hash(a) == token_hash(a) and len(token_hash(a)) == 32
    assert token_hash(a) != token_hash(b)


# ------------------------------------------------------------------ create_tenant


async def test_create_tenant_de_punta_a_punta(app_db):
    sa = await service.create_platform_user("Root@Deco.test", "Root", "superadmin", "x" * 12)
    created = await service.create_tenant(
        slug="Fiestas-SV", name="Fiestas SV", timezone="America/El_Salvador",
        owner_email="Duenia@Fiestas.test", owner_name="Dueña", created_by=sa.id, locale="en",
    )

    with admin(app_db) as c:
        t = c.execute(
            "SELECT id, slug, name, status, timezone, default_locale, currency FROM platform.tenants"
        ).fetchall()
        assert t == [(created.tenant_id, "fiestas-sv", "Fiestas SV", "active", "America/El_Salvador", "en", "USD")]

        u = c.execute(
            "SELECT id, email, name, password_hash, platform_role, locale, status FROM platform.users WHERE id = %s",
            (created.owner_user_id,),
        ).fetchone()
        assert u == (created.owner_user_id, "duenia@fiestas.test", "Dueña", None, None, "en", "active")

        m = c.execute("SELECT tenant_id, user_id, role, status, invited_by FROM platform.memberships").fetchall()
        assert m == [(created.tenant_id, created.owner_user_id, "owner", "invited", sa.id)]

        inv = c.execute(
            "SELECT id, tenant_id, email, role, token_hash, invited_by, expires_at, accepted_at, revoked_at"
            " FROM platform.invitations"
        ).fetchall()
        assert len(inv) == 1
        i = inv[0]
        assert (i[0], i[1], i[2], i[3], i[5]) == (
            created.invitation_id, created.tenant_id, "duenia@fiestas.test", "owner", sa.id,
        )
        assert bytes(i[4]) == token_hash(created.invite_token)
        assert timedelta(days=6, hours=23) < i[6] - datetime.now(UTC) <= timedelta(days=7)
        assert i[7] is None and i[8] is None

        # El token plano no está en ninguna columna de ninguna tabla de platform.
        dump = c.execute(
            "SELECT string_agg(t::text, ' ') FROM ("
            " SELECT row_to_json(x)::text AS t FROM platform.tenants x UNION ALL"
            " SELECT row_to_json(x)::text FROM platform.users x UNION ALL"
            " SELECT row_to_json(x)::text FROM platform.memberships x UNION ALL"
            " SELECT row_to_json(x)::text FROM platform.invitations x UNION ALL"
            " SELECT row_to_json(x)::text FROM platform.audit_log x) s"
        ).fetchone()[0]
        assert created.invite_token not in dump

        a = c.execute(
            "SELECT tenant_id, actor_user_id, actor_platform_role, action, entity, entity_id, data"
            " FROM platform.audit_log"
        ).fetchall()
        assert a == [(
            created.tenant_id, sa.id, "superadmin", "tenant.created", "tenant", str(created.tenant_id),
            {"slug": "fiestas-sv", "name": "Fiestas SV", "owner_email": "duenia@fiestas.test",
             "owner_user_id": str(created.owner_user_id)},
        )]


async def test_create_tenant_reusa_usuario_existente_y_cli_sin_actor(app_db):
    first = await service.create_tenant("uno", "Uno", "UTC", "owner@x.test", "Owner", created_by=None)
    second = await service.create_tenant("dos", "Dos", "UTC", "OWNER@x.test", "Otro nombre", created_by=None)
    assert first.owner_user_id == second.owner_user_id
    assert first.invite_token != second.invite_token
    with admin(app_db) as c:
        assert c.execute("SELECT count(*) FROM platform.users").fetchone()[0] == 1
        assert c.execute("SELECT name FROM platform.users").fetchone()[0] == "Owner"
        rows = c.execute(
            "SELECT actor_user_id, actor_platform_role FROM platform.audit_log ORDER BY id"
        ).fetchall()
        assert rows == [(None, None), (None, None)]


async def test_create_tenant_errores(app_db):
    await service.create_tenant("deco", "Deco", "UTC", "o@x.test", "O", created_by=None)
    cases = [
        ({"slug": "deco"}, "platform.slug_taken"),
        ({"slug": "DECO"}, "platform.slug_taken"),
        ({"slug": "admin"}, "platform.slug_reserved"),
        ({"slug": "a"}, "platform.slug_invalid"),
        ({"timezone": "Nope/Nope"}, "platform.timezone_invalid"),
        ({"locale": "pt"}, "platform.locale_invalid"),
        ({"owner_email": "no-es-mail"}, "platform.email_invalid"),
        ({"name": "  "}, "platform.name_required"),
    ]
    base = {"slug": "otro", "name": "Otro", "timezone": "UTC", "owner_email": "p@x.test", "owner_name": "P", "created_by": None}
    for override, code in cases:
        with pytest.raises(DomainError) as e:
            await service.create_tenant(**{**base, **override})
        assert e.value.code == code, override
    with admin(app_db) as c:
        assert c.execute("SELECT count(*) FROM platform.tenants").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM platform.users").fetchone()[0] == 1


async def test_create_platform_user(app_db):
    u = await service.create_platform_user(" Ana@Deco.test ", "Ana", "admin", "una-clave-larga")
    assert (u.email, u.platform_role, u.status, u.locale) == ("ana@deco.test", "admin", "active", "es")
    assert verify_password(u.password_hash, "una-clave-larga")
    for args, code in [
        (("ana@deco.test", "Ana", "admin", "una-clave-larga"), "platform.email_taken"),
        (("b@deco.test", "B", "owner", "una-clave-larga"), "platform.role_invalid"),
        (("b@deco.test", "B", "admin", "corta"), "platform.password_too_short"),
        (("b@", "B", "admin", "una-clave-larga"), "platform.email_invalid"),
    ]:
        with pytest.raises(DomainError) as e:
            await service.create_platform_user(*args)
        assert e.value.code == code


# ------------------------------------------------------- list_user_tenants / acceso


@pytest.fixture()
def escenario(app_db):
    """3 tenants activos (Alfa, Beta, Gamma) + uno suspendido y uno borrado, y usuarios de cada tipo."""
    with admin(app_db) as c:
        t = {s: tenant(c, s, n) for s, n in [("gamma", "Gamma"), ("alfa", "Alfa"), ("beta", "Beta")]}
        t["susp"] = tenant(c, "susp", "Suspendido", status="suspended")
        t["borrado"] = tenant(c, "borrado", "Borrado")
        c.execute("UPDATE platform.tenants SET deleted_at = now() WHERE slug = 'borrado'")
        u = {
            "superadmin": user(c, "sa@x.test", "superadmin"),
            "admin": user(c, "ad@x.test", "admin"),
            "broker": user(c, "br@x.test"),
            "owner": user(c, "ow@x.test"),
            "disabled": user(c, "off@x.test", status="disabled"),
            "invited": user(c, "inv@x.test"),
        }
        membership(c, t["alfa"], u["broker"], "broker")
        membership(c, t["beta"], u["broker"], "broker")
        membership(c, t["susp"], u["broker"], "broker")
        membership(c, t["gamma"], u["owner"], "owner")
        membership(c, t["alfa"], u["disabled"], "owner")
        membership(c, t["alfa"], u["invited"], "manager", status="invited")
        membership(c, t["beta"], u["invited"], "seller", status="disabled")
    return t, u


async def _user(app_db, user_id) -> User:
    with admin(app_db) as c:
        row = c.execute(
            "SELECT id, email, name, platform_role, status FROM platform.users WHERE id = %s", (user_id,)
        ).fetchone()
    return User(id=row[0], email=row[1], name=row[2], platform_role=row[3], status=row[4])


async def test_list_user_tenants(app_db, escenario):
    t, u = escenario

    async def listed(who):
        return [(x.slug, x.access) for x in await service.list_user_tenants(u[who])]

    todos = ["alfa", "beta", "gamma"]  # activos, por nombre
    assert await listed("superadmin") == [(s, "superadmin") for s in todos]
    assert await listed("admin") == [(s, "admin") for s in todos]
    assert await listed("broker") == [("alfa", "broker"), ("beta", "broker")]  # no gamma ni el suspendido
    assert await listed("owner") == [("gamma", "owner")]
    assert await listed("disabled") == []
    assert await listed("invited") == []  # membresías invited/disabled no cuentan

    first = (await service.list_user_tenants(u["owner"]))[0]
    assert (first.tenant_id, first.name) == (t["gamma"], "Gamma")


async def test_can_access_tenant(app_db, escenario):
    t, u = escenario
    expected = {
        "superadmin": {"alfa": "superadmin", "beta": "superadmin", "gamma": "superadmin",
                       "susp": "superadmin", "borrado": None},
        "admin": {"alfa": "admin", "beta": "admin", "gamma": "admin", "susp": "admin", "borrado": None},
        "broker": {"alfa": "broker", "beta": "broker", "gamma": None, "susp": None, "borrado": None},
        "owner": {"alfa": None, "beta": None, "gamma": "owner", "susp": None, "borrado": None},
        "disabled": {s: None for s in t},
        "invited": {s: None for s in t},
    }
    for who, per_tenant in expected.items():
        usr = await _user(app_db, u[who])
        for slug, role in per_tenant.items():
            assert await service.can_access_tenant(usr, t[slug]) == role, (who, slug)

    # Se relee de la base: deshabilitar al owner le corta el acceso aunque el objeto diga active.
    usr = await _user(app_db, u["owner"])
    with admin(app_db) as c:
        c.execute("UPDATE platform.users SET status = 'disabled' WHERE id = %s", (u["owner"],))
    assert await service.can_access_tenant(usr, t["gamma"]) is None


async def test_updated_at_lo_pone_el_trigger(app_db):
    with admin(app_db) as c:
        tid = tenant(c, "trigger")
        c.execute("UPDATE platform.tenants SET created_at = now() - interval '1 day',"
                  " updated_at = now() - interval '1 day' WHERE id = %s", (tid,))
        before = c.execute("SELECT updated_at FROM platform.tenants WHERE id = %s", (tid,)).fetchone()[0]
        c.execute("UPDATE platform.tenants SET name = 'Otro' WHERE id = %s", (tid,))
        after, created = c.execute(
            "SELECT updated_at, created_at FROM platform.tenants WHERE id = %s", (tid,)
        ).fetchone()
    assert after > before and after > created
