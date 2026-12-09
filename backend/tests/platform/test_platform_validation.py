"""Validaciones (servicio y CHECKs de la base), i18n y respuesta de errores de dominio."""

import json

import httpx
import psycopg
import pytest
from app.core.errors import DomainError
from app.core.i18n import (
    CATALOG_DIR,
    SUPPORTED_LOCALES,
    catalog,
    parse_accept_language,
    t,
)
from app.modules.platform import service
from platform_helpers import admin, app_rw

VALID_SLUGS = ["abc", "deco-eventos", "a1b", "0-9", "x" * 40, "fiestas-2027"]
INVALID_SLUGS = ["", "ab", "-abc", "abc-", "a_b", "con espacio", "ñandu", "x" * 41, "a.b"]


# --------------------------------------------------------------------- servicio


@pytest.mark.parametrize("slug", VALID_SLUGS)
def test_slug_valido(slug):
    assert service.validate_slug(slug) == slug


def test_slug_se_normaliza():
    assert service.validate_slug("  Deco-Eventos ") == "deco-eventos"


@pytest.mark.parametrize("slug", INVALID_SLUGS)
def test_slug_invalido(slug):
    with pytest.raises(DomainError) as e:
        service.validate_slug(slug)
    assert e.value.code == "platform.slug_invalid"


@pytest.mark.parametrize("slug", sorted(service.RESERVED_SLUGS))
def test_slug_reservado(slug):
    with pytest.raises(DomainError) as e:
        service.validate_slug(slug)
    assert e.value.code == "platform.slug_reserved"
    assert e.value.params == {"slug": slug}


def test_timezone():
    assert service.validate_timezone("America/El_Salvador") == "America/El_Salvador"
    assert service.validate_timezone("UTC") == "UTC"
    for bad in ("", "Mars/Olympus", "america/el_salvador", "../etc/passwd", "GMT+99"):
        with pytest.raises(DomainError) as e:
            service.validate_timezone(bad)
        assert e.value.code == "platform.timezone_invalid"


def test_locale():
    assert service.validate_locale("es") == "es"
    assert service.validate_locale("EN") == "en"
    for bad in ("", "pt", "es-AR", "english"):
        with pytest.raises(DomainError) as e:
            service.validate_locale(bad)
        assert e.value.code == "platform.locale_invalid"


def test_listas_del_servicio_coinciden_con_la_migracion():
    import importlib.util

    from conftest import BACKEND

    path = BACKEND / "migrations" / "versions" / "0002_platform.py"
    spec = importlib.util.spec_from_file_location("m0002", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert set(m.RESERVED_SLUGS) == service.RESERVED_SLUGS
    assert m.SLUG_RE == service.SLUG_RE.pattern
    assert set(m.PLATFORM_ROLES) == set(service.PLATFORM_ROLES)
    assert set(m.MEMBERSHIP_ROLES) == set(service.MEMBERSHIP_ROLES)
    assert set(m.LOCALES) == set(SUPPORTED_LOCALES)


# ------------------------------------------------------------------------- base


def _insert_tenant(pg, slug):
    with admin(pg) as c:
        c.execute("INSERT INTO platform.tenants (slug, name) VALUES (%s, 'x')", (slug,))


@pytest.mark.parametrize("slug", sorted(service.RESERVED_SLUGS) + ["TEST", "Admin"])
def test_base_rechaza_slug_reservado(migrated_db, slug):
    with pytest.raises(psycopg.errors.CheckViolation) as e:
        _insert_tenant(migrated_db, slug)
    # Las mayúsculas fallan por formato; las minúsculas, por reservado.
    assert e.value.diag.constraint_name in ("tenants_slug_not_reserved", "tenants_slug_format")
    if slug.islower():
        assert e.value.diag.constraint_name == "tenants_slug_not_reserved"


@pytest.mark.parametrize("slug", INVALID_SLUGS + ["Deco"])
def test_base_rechaza_slug_invalido(migrated_db, slug):
    with pytest.raises(psycopg.errors.CheckViolation) as e:
        _insert_tenant(migrated_db, slug)
    assert e.value.diag.constraint_name == "tenants_slug_format"


def test_base_acepta_slug_valido_y_app_rw_tambien_choca_con_el_check(migrated_db):
    with admin(migrated_db) as c:
        c.execute("TRUNCATE platform.tenants CASCADE")
    for slug in VALID_SLUGS:
        _insert_tenant(migrated_db, slug)
    with app_rw(migrated_db) as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO platform.tenants (slug, name) VALUES ('api', 'x')")


def test_base_rechaza_locale_y_roles_invalidos(migrated_db):
    with admin(migrated_db) as c:
        for sql in (
            "INSERT INTO platform.tenants (slug, name, default_locale) VALUES ('loc-x', 'x', 'pt')",
            "INSERT INTO platform.users (email, name, locale) VALUES ('a@x.io', 'a', 'pt')",
            "INSERT INTO platform.users (email, name, platform_role) VALUES ('b@x.io', 'b', 'owner')",
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                c.execute(sql)


# ------------------------------------------------------------------------- i18n


def test_catalogos_tienen_las_mismas_claves():
    keys = {loc: set(json.loads((CATALOG_DIR / f"{loc}.json").read_text())) for loc in SUPPORTED_LOCALES}
    assert keys["es"] == keys["en"]
    assert keys["es"], "catálogo vacío"


def test_todos_los_mensajes_tienen_los_mismos_parametros():
    import string

    def params(s):
        return {f for _, f, _, _ in string.Formatter().parse(s) if f}

    for key, es in catalog("es").items():
        assert params(es) == params(catalog("en")[key]), key


def test_t_fallbacks(monkeypatch):
    assert t("platform.slug_reserved", "en", slug="api") == 'The identifier "api" is reserved. Choose another one.'
    assert t("platform.slug_reserved", "es", slug="api").startswith("El identificador «api»")
    assert t("platform.slug_reserved", "fr", slug="api") == t("platform.slug_reserved", "es", slug="api")
    assert t("no.existe", "en") == "no.existe"
    # Falta en en → es
    monkeypatch.setitem(catalog("es"), "solo.es", "solo en español")
    assert t("solo.es", "en") == "solo en español"
    # Parámetro faltante: queda el placeholder
    assert "{slug}" in t("platform.slug_reserved", "es")


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, "es"),
        ("", "es"),
        ("en", "en"),
        ("en-US,en;q=0.9", "en"),
        ("fr-FR, en;q=0.8, es;q=0.9", "es"),
        ("fr, de", "es"),
        ("es-SV", "es"),
        ("en;q=0, es;q=0.1", "es"),
        ("basura;;;", "es"),
    ],
)
def test_accept_language(header, expected):
    assert parse_accept_language(header) == expected


# ------------------------------------------------------------------ handler HTTP


@pytest.fixture()
async def client(monkeypatch):
    from conftest import clear_app_caches

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://app_rw:x@127.0.0.1:1/app")
    clear_app_caches()
    from app.main import create_app

    app = create_app()

    @app.get("/_test/tenant")
    async def _probe(slug: str = "", timezone: str = "UTC", locale: str = "es"):
        service.validate_slug(slug)
        service.validate_timezone(timezone)
        service.validate_locale(locale)
        return {"ok": True}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
    clear_app_caches()


async def test_error_de_dominio_en_es_por_default(client):
    r = await client.get("/_test/tenant", params={"slug": "deco", "timezone": "Mars/Olympus"})
    assert r.status_code == 400
    assert r.json() == {
        "error": {
            "code": "platform.timezone_invalid",
            "message": "La zona horaria «Mars/Olympus» no es válida.",
            "params": {"timezone": "Mars/Olympus"},
        }
    }


async def test_error_de_dominio_en_ingles(client):
    r = await client.get(
        "/_test/tenant", params={"slug": "deco", "locale": "pt"}, headers={"Accept-Language": "en-US,en;q=0.9"}
    )
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "platform.locale_invalid"
    assert err["message"] == 'The language "pt" is not available. Available languages: es, en.'
    assert err["params"] == {"locale": "pt", "supported": "es, en"}


async def test_error_de_dominio_slug_reservado_es(client):
    r = await client.get("/_test/tenant", params={"slug": "admin"}, headers={"Accept-Language": "es-SV"})
    assert r.json()["error"]["message"] == "El identificador «admin» está reservado. Elige otro."
    r = await client.get("/_test/tenant", params={"slug": "deco"})
    assert r.status_code == 200
