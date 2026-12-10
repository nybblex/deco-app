"""País del negocio (migración 0004): validación, CHECK de la base, alta, edición y respuestas.
También la ficha de usuario y el vencimiento de los links de un solo uso (los usa la console)."""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from alembic import command
from app.core.countries import COUNTRY_CODES
from app.core.errors import DomainError
from app.modules.platform import service
from platform_helpers import PASSWORD, admin, login, membership, tenant, user


def test_validate_country():
    assert service.validate_country("SV") == "SV"
    assert service.validate_country(" gt ") == "GT"
    for bad in ("", "XX", "SLV", "S", "1A", "U.S."):
        with pytest.raises(DomainError) as e:
            service.validate_country(bad)
        assert e.value.code == "platform.country_invalid"
    assert {"SV", "GT", "HN", "US", "MX", "AR"} <= COUNTRY_CODES and len(COUNTRY_CODES) == 249


@pytest.mark.parametrize("value", ["sv", "S", "1A"])
def test_base_rechaza_country_mal_formado(migrated_db, value):
    with admin(migrated_db) as c, pytest.raises(psycopg.errors.CheckViolation) as e:
        c.execute("INSERT INTO platform.tenants (slug, name, country) VALUES ('pais-x', 'x', %s)", (value,))
    assert e.value.diag.constraint_name == "tenants_country"


def test_base_rechaza_country_largo(migrated_db):
    with admin(migrated_db) as c, pytest.raises(psycopg.errors.StringDataRightTruncation):
        c.execute("INSERT INTO platform.tenants (slug, name, country) VALUES ('pais-y', 'x', 'SVX')")


def test_migracion_0004_reversible(fresh_db, alembic_cfg):
    command.upgrade(alembic_cfg, "head")
    with fresh_db.admin_conn("app") as c:
        c.execute("INSERT INTO platform.tenants (slug, name) VALUES ('viejo', 'Viejo')")
        assert c.execute("SELECT country FROM platform.tenants").fetchone()[0] == "SV"
    command.downgrade(alembic_cfg, "0003")
    with fresh_db.admin_conn("app") as c:
        cols = [r[0] for r in c.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'platform' AND table_name = 'tenants'"
        ).fetchall()]
        assert "country" not in cols
    command.upgrade(alembic_cfg, "head")
    with fresh_db.admin_conn("app") as c:
        assert c.execute("SELECT country FROM platform.tenants WHERE slug = 'viejo'").fetchone()[0] == "SV"


async def test_create_tenant_con_pais(app_db):
    a = await service.create_tenant("guate", "Guate", "America/Guatemala", "o@x.test", "O", None, country="gt")
    b = await service.create_tenant("salva", "Salva", "UTC", "p@x.test", "P", None)
    with admin(app_db) as c:
        rows = dict(c.execute("SELECT slug, country FROM platform.tenants").fetchall())
    assert rows == {"guate": "GT", "salva": "SV"}
    assert a.invite_expires_at - datetime.now(UTC) > timedelta(days=6, hours=23)
    assert b.tenant_id


@pytest.fixture()
def gente(app_db):
    with admin(app_db) as c:
        t = tenant(c, "alfa", "Alfa")
        d = {"t": t}
        d["owner"] = user(c, "owner@x.test", password=PASSWORD)
        membership(c, t, d["owner"], "owner")
        d["super"] = user(c, "super@x.test", "superadmin", password=PASSWORD)
        d["admin"] = user(c, "admin@x.test", "admin", password=PASSWORD)
    return d


async def _as(make_client, email):
    api = await make_client()
    await login(api, email)
    return api


async def test_pais_en_respuestas_y_edicion(app_db, make_client, gente):
    owner = await _as(make_client, "owner@x.test")
    assert (await owner.get("/api/tenants/alfa")).json()["country"] == "SV"
    r = await owner.patch("/api/tenants/alfa", json={"country": "xx"})
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.country_invalid")
    assert r.json()["error"]["message"] == "El país «XX» no es válido."
    r = await owner.patch("/api/tenants/alfa", json={"country": "gt"})
    assert r.status_code == 200 and r.json()["country"] == "GT"

    adm = await _as(make_client, "admin@x.test")
    r = await adm.patch(f"/api/admin/tenants/{gente['t']}", json={"country": "HN"})
    assert r.json()["country"] == "HN"
    assert (await adm.get(f"/api/admin/tenants/{gente['t']}")).json()["country"] == "HN"
    assert (await adm.get("/api/admin/tenants")).json()["items"][0]["country"] == "HN"
    r = await adm.post("/api/admin/tenants", json={
        "slug": "nuevo", "name": "Nuevo", "country": "US", "owner_email": "n@x.test", "owner_name": "N",
    })
    assert r.status_code == 201 and r.json()["tenant"]["country"] == "US"
    assert r.json()["owner_invitation_expires_at"]
    r = await adm.post("/api/admin/tenants", json={
        "slug": "otro", "name": "Otro", "country": "ZZ", "owner_email": "z@x.test", "owner_name": "Z",
    })
    assert (r.status_code, r.json()["error"]["code"]) == (400, "platform.country_invalid")
    with admin(app_db) as c:
        rows = c.execute(
            "SELECT data->'changes'->'country' FROM platform.audit_log WHERE action = 'tenant.updated' ORDER BY id"
        ).fetchall()
    assert [r[0] for r in rows] == [{"from": "SV", "to": "GT"}, {"from": "GT", "to": "HN"}]


async def test_ficha_de_usuario_y_vencimiento_de_links(app_db, make_client, gente):
    sa = await _as(make_client, "super@x.test")
    r = await sa.get(f"/api/admin/users/{gente['owner']}")
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["email"] == "owner@x.test"
    assert [(m["slug"], m["role"], m["status"], m["tenant_status"]) for m in body["memberships"]] == [
        ("alfa", "owner", "active", "active"),
    ]
    assert (await sa.get("/api/admin/users/00000000-0000-0000-0000-000000000000")).status_code == 404

    r = await sa.post(f"/api/admin/users/{gente['owner']}/reset-link")
    exp = datetime.fromisoformat(r.json()["expires_at"])
    assert timedelta(hours=23, minutes=59) < exp - datetime.now(UTC) <= timedelta(hours=24)

    r = await sa.post("/api/admin/users/platform", json={"email": "p@x.test", "name": "P", "platform_role": "admin"})
    exp = datetime.fromisoformat(r.json()["activation_expires_at"])
    assert timedelta(days=6, hours=23) < exp - datetime.now(UTC) <= timedelta(days=7)

    r = await sa.post("/api/admin/users/brokers", json={"email": "b@x.test", "name": "B", "tenant_ids": [str(gente["t"])]})
    assert r.json()["activation_link"] and r.json()["activation_expires_at"]
    r = await sa.post("/api/admin/users/brokers", json={"email": "owner@x.test", "name": "O", "tenant_ids": [str(gente["t"])]})
    assert r.status_code == 409
