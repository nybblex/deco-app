"""Exporta el OpenAPI de la API sin levantar el servidor ni conectarse a la base.

    uv run python -m app.export_openapi > ../web/src/api/openapi.json

Lo usa `pnpm api:gen` (web/) para generar el cliente tipado. La salida es estable (no depende
de APP_VERSION ni del ambiente): el CI la compara con la que está commiteada.
"""

import json
import os
import sys


def main() -> None:
    # Settings exige DATABASE_URL, pero exportar el esquema no toca la base.
    os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://openapi:openapi@localhost:1/openapi")
    from app.main import create_app

    spec = create_app().openapi()
    spec["info"]["version"] = "api"
    sys.stdout.write(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
