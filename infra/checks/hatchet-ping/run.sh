#!/usr/bin/env bash
# Corre ping.py en el droplet de Deco (worker por la VPC, como lo harán los workers reales).
# Uso: ./infra/checks/hatchet-ping/run.sh      (te pide el token de Hatchet)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
DECO="$(terraform -chdir="$ROOT/infra/terraform/main" output -raw deco_ipv4)"

if [ -z "${HATCHET_CLIENT_TOKEN:-}" ]; then
  read -rsp "Token de Hatchet (tenant deco-eventos): " HATCHET_CLIENT_TOKEN; echo
fi

scp -q "$ROOT/infra/checks/hatchet-ping/ping.py" deploy@"$DECO":/tmp/infra-ping.py

# El token viaja por stdin, no queda en la línea de comandos ni en el historial remoto.
printf '%s' "$HATCHET_CLIENT_TOKEN" | ssh deploy@"$DECO" '
  TOKEN=$(cat)
  docker run --rm \
    -e HATCHET_CLIENT_TOKEN="$TOKEN" \
    -e HATCHET_CLIENT_TLS_STRATEGY=tls \
    -v /tmp/infra-ping.py:/app/ping.py:ro \
    python:3.12.16-slim-trixie \
    sh -c "pip install -q --root-user-action=ignore --disable-pip-version-check hatchet-sdk==2.0.2 && python /app/ping.py"
'
