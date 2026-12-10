"""`python -m app.export_openapi`: el esquema que usa la console para generar su cliente."""

import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def _export(**env) -> str:
    clean = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "APP_VERSION")}
    p = subprocess.run(
        [sys.executable, "-m", "app.export_openapi"], cwd=BACKEND, env={**clean, **env},
        capture_output=True, text=True, timeout=60, check=True,
    )
    return p.stdout


def test_exporta_sin_base_y_estable():
    out = _export()
    assert out == _export(APP_VERSION="otra", APP_ENV="prod")  # no depende del ambiente
    spec = json.loads(out)
    assert spec["info"]["version"] == "api"
    me = spec["paths"]["/api/auth/me"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert me == {"$ref": "#/components/schemas/MeOut"}
    assert "/api/admin/tenants" in spec["paths"]
