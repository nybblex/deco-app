#!/usr/bin/env bash
# Corre Alembic desde tu máquina contra el Postgres de Deco, por túnel SSH.
# El deploy NO lo usa (corre el contenedor `migrate` de la imagen); queda para
# inspeccionar o para emergencias.
#
# Uso: ./infra/scripts/db-migrate.sh <prod|test> [comando de alembic]   (default: upgrade head)
#   ./infra/scripts/db-migrate.sh test current
#   ./infra/scripts/db-migrate.sh prod history
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"
shift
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
echo "== [$DECO_ENV] alembic $*"
uv run alembic "$@"
if [ "$1" = "upgrade" ] || [ "$1" = "downgrade" ]; then uv run alembic current; fi
