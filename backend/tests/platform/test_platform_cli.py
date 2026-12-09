"""CLI (`python -m app.cli`) contra la base de test, en un proceso aparte (como en el droplet)."""

import os
import re
import subprocess
import sys

from app.core.security import token_hash
from conftest import BACKEND
from platform_helpers import admin


def _cli(*args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HATCHET_CLIENT_TOKEN"}
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *args], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60, check=False,
    )


def test_create_tenant_imprime_el_link(app_db):
    p = _cli("create-tenant", "--slug", "Mi-Negocio", "--name", "Mi Negocio",
             "--owner-email", "owner@negocio.test", "--owner-name", "Owner")
    assert p.returncode == 0, p.stderr
    m = re.search(r"^https://deco\.example\.test/console/invite/([A-Za-z0-9_-]{43})$", p.stdout, re.MULTILINE)
    assert m, p.stdout
    assert "Created tenant mi-negocio" in p.stdout

    with admin(app_db) as c:
        tz, loc = c.execute("SELECT timezone, default_locale FROM platform.tenants").fetchone()
        (h,) = c.execute("SELECT token_hash FROM platform.invitations").fetchone()
    assert (tz, loc) == ("America/El_Salvador", "es")
    assert bytes(h) == token_hash(m.group(1))


def test_create_tenant_error_en_ingles(app_db):
    p = _cli("create-tenant", "--slug", "admin", "--name", "X", "--owner-email", "o@x.test", "--owner-name", "O")
    assert p.returncode == 1
    assert p.stderr.strip() == 'error: The identifier "admin" is reserved. Choose another one. [platform.slug_reserved]'
    assert p.stdout == ""
