"""RLS de memberships, invitations y audit_log, como app_rw (la app)."""

import psycopg
import pytest
from app.core.security import token_hash
from platform_helpers import admin, app_rw, membership, set_ctx, tenant, user


@pytest.fixture()
def datos(app_db):
    with admin(app_db) as c:
        a, b, z = tenant(c, "tenant-a"), tenant(c, "tenant-b"), tenant(c, "tenant-z")
        u, v = user(c, "u@x.test"), user(c, "v@x.test")
        ms = {
            "Au": membership(c, a, u, "owner"),
            "Bu": membership(c, b, u, "broker"),
            "Av": membership(c, a, v, "seller"),
            "Zv": membership(c, z, v, "owner"),
        }
    return {"a": a, "b": b, "z": z, "u": u, "v": v, **ms}


def _ids(c, sql="SELECT id FROM platform.memberships"):
    return {r[0] for r in c.execute(sql).fetchall()}


def test_memberships_rls(app_db, datos):
    d = datos
    with app_rw(app_db) as c:
        set_ctx(c, tenant_id=d["a"])
        assert _ids(c) == {d["Au"], d["Av"]}

        set_ctx(c, user_id=d["u"])
        assert _ids(c) == {d["Au"], d["Bu"]}  # las de U en todos sus tenants

        set_ctx(c, tenant_id=d["z"], user_id=d["u"])
        assert _ids(c) == {d["Au"], d["Bu"], d["Zv"]}  # las del tenant + las propias

        set_ctx(c)
        assert _ids(c) == set()
    with app_rw(app_db) as c:  # transacción nueva: el contexto anterior no queda
        assert _ids(c) == set()


def test_memberships_insert_con_tenant_ajeno_falla(app_db, datos):
    d = datos
    with app_rw(app_db) as c:
        set_ctx(c, tenant_id=d["a"], user_id=d["u"])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(
                "INSERT INTO platform.memberships (tenant_id, user_id, role) VALUES (%s, %s, 'owner')",
                (d["z"], d["u"]),
            )
    # Con solo app.user_id tampoco se puede insertar (ni en un tenant propio)
    with app_rw(app_db) as c:
        set_ctx(c, user_id=d["u"])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(
                "INSERT INTO platform.memberships (tenant_id, user_id, role) VALUES (%s, %s, 'owner')",
                (d["z"], d["u"]),
            )
    # En el tenant del contexto sí (y el default de tenant_id es el del contexto)
    with app_rw(app_db) as c:
        set_ctx(c, tenant_id=d["z"])
        c.execute("INSERT INTO platform.memberships (user_id, role) VALUES (%s, 'manager')", (d["u"],))
        assert c.execute(
            "SELECT tenant_id FROM platform.memberships WHERE user_id = %s AND role = 'manager'", (d["u"],)
        ).fetchone()[0] == d["z"]


def test_memberships_con_solo_user_id_no_se_modifican_ni_borran(app_db, datos):
    d = datos
    with app_rw(app_db) as c:
        set_ctx(c, user_id=d["u"])
        assert c.execute("UPDATE platform.memberships SET role = 'owner'").rowcount == 0
        assert c.execute("DELETE FROM platform.memberships").rowcount == 0
        # Mover una membresía propia a otro tenant: bloqueado
        set_ctx(c, tenant_id=d["a"], user_id=d["u"])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("UPDATE platform.memberships SET tenant_id = %s WHERE id = %s", (d["b"], d["Au"]))
    with admin(app_db) as c:
        assert c.execute("SELECT count(*) FROM platform.memberships").fetchone()[0] == 4


def _invitation(c, tenant_id, email, token):
    return c.execute(
        "INSERT INTO platform.invitations (tenant_id, email, role, token_hash, expires_at)"
        " VALUES (%s, %s, 'owner', %s, now() + interval '7 days') RETURNING id",
        (tenant_id, email, token_hash(token)),
    ).fetchone()[0]


def test_invitations_rls(app_db, datos):
    d = datos
    with admin(app_db) as c:
        ia1 = _invitation(c, d["a"], "1@x.test", "token-a1")
        ia2 = _invitation(c, d["a"], "2@x.test", "token-a2")
        ib = _invitation(c, d["b"], "3@x.test", "token-b")

    sql = "SELECT id FROM platform.invitations"
    with app_rw(app_db) as c:
        set_ctx(c)
        assert _ids(c, sql) == set()

        set_ctx(c, invite_token_hash=token_hash("token-a1"))
        assert _ids(c, sql) == {ia1}

        set_ctx(c, invite_token_hash=token_hash("token-inexistente"))
        assert _ids(c, sql) == set()

        set_ctx(c, tenant_id=d["b"])
        assert _ids(c, sql) == {ib}  # no ve las de A

        set_ctx(c, tenant_id=d["a"])
        assert _ids(c, sql) == {ia1, ia2}

        # Con solo el token se lee, pero no se modifica
        set_ctx(c, invite_token_hash=token_hash("token-a1"))
        assert c.execute("UPDATE platform.invitations SET accepted_at = now()").rowcount == 0

        # Insertar en un tenant ajeno: bloqueado
        set_ctx(c, tenant_id=d["b"])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            _invitation(c, d["a"], "4@x.test", "token-x")


def test_audit_log_aislado_por_tenant(app_db, datos):
    d = datos
    with app_rw(app_db) as c:
        for t, n in ((d["a"], 2), (d["b"], 1)):
            set_ctx(c, tenant_id=t)
            for i in range(n):
                c.execute(
                    "INSERT INTO platform.audit_log (action, entity, entity_id) VALUES ('x.done', 'x', %s)",
                    (str(i),),
                )
    sql = "SELECT tenant_id, count(*) FROM platform.audit_log GROUP BY 1"
    with app_rw(app_db) as c:
        set_ctx(c, tenant_id=d["a"])
        assert c.execute(sql).fetchall() == [(d["a"], 2)]
        set_ctx(c, tenant_id=d["b"])
        assert c.execute(sql).fetchall() == [(d["b"], 1)]
        set_ctx(c, user_id=d["u"])
        assert c.execute(sql).fetchall() == []
        set_ctx(c)
        assert c.execute(sql).fetchall() == []
        set_ctx(c, tenant_id=d["a"])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("INSERT INTO platform.audit_log (tenant_id, action, entity) VALUES (%s, 'x', 'x')", (d["b"],))


def test_tablas_globales_sin_rls_y_app_rw_lee(app_db, datos):
    with app_rw(app_db) as c:
        assert c.execute("SELECT count(*) FROM platform.tenants").fetchone()[0] == 3
        assert c.execute("SELECT count(*) FROM platform.users").fetchone()[0] == 2
        assert c.execute("SELECT count(*) FROM platform.sessions").fetchone()[0] == 0
    with admin(app_db) as c:
        rows = c.execute(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'platform' AND c.relkind = 'r' AND c.relname <> 'alembic_version'"
            " ORDER BY 1"
        ).fetchall()
    assert rows == [
        ("audit_log", True, True), ("invitations", True, True), ("memberships", True, True),
        ("platform_audit_log", False, False), ("sessions", False, False), ("tenants", False, False),
        ("user_tokens", False, False), ("users", False, False),
    ]
