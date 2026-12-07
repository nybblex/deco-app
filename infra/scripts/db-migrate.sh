#!/usr/bin/env bash
# Corre las migraciones de Alembic contra el Postgres de Deco, por túnel SSH.
# Provisorio hasta el paso 8: después lo hace el contenedor `migrate` dentro del deploy.
#
# Uso: ./infra/scripts/db-migrate.sh [comando de alembic]   (default: upgrade head)
#   ./infra/scripts/db-migrate.sh current
#   ./infra/scripts/db-migrate.sh history
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ENV_FILE="${DECO_ENV_FILE:-$HOME/.config/deco/deco.env}"
HOST="$(terraform -chdir="$ROOT/infra/terraform/main" output -raw deco_ipv4)"
LOCAL_PORT="${LOCAL_PORT:-15432}"

APP_OWNER_PASSWORD="$(grep '^APP_OWNER_PASSWORD=' "$ENV_FILE" | cut -d= -f2-)"
[ -n "$APP_OWNER_PASSWORD" ] || { echo "Falta APP_OWNER_PASSWORD en $ENV_FILE"; exit 1; }

# Túnel: localhost:$LOCAL_PORT → 127.0.0.1:5432 del droplet
ssh -f -N -o ExitOnForwardFailure=yes -o ControlMaster=yes -o ControlPath="/tmp/deco-db-%C" \
    -L "$LOCAL_PORT:127.0.0.1:5432" deploy@"$HOST"
trap 'ssh -o ControlPath="/tmp/deco-db-%C" -O exit deploy@"$HOST" 2>/dev/null' EXIT

export ALEMBIC_DATABASE_URL="postgresql+psycopg://app_owner:${APP_OWNER_PASSWORD}@127.0.0.1:${LOCAL_PORT}/app"

cd "$ROOT/backend"
if [ "$#" -eq 0 ]; then set -- upgrade head; fi
uv run alembic "$@"
if [ "$1" = "upgrade" ] || [ "$1" = "downgrade" ]; then uv run alembic current; fi
