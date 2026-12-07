#!/usr/bin/env bash
# Corre infra/db/init.sql en el Postgres de Deco (idempotente: se puede repetir).
# También sirve para rotar contraseñas: cambiarlas en deco.env, push-deco.sh y db-init.sh.
# Uso: ./infra/scripts/db-init.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HOST="$(terraform -chdir="$ROOT/infra/terraform/main" output -raw deco_ipv4)"

# Las contraseñas salen del .env del droplet y entran a psql por variables de entorno.
ssh deploy@"$HOST" '
  set -euo pipefail
  cd /srv/deco
  set -a; . ./.env; set +a
  docker compose exec -T \
    -e APP_OWNER_PASSWORD -e APP_RW_PASSWORD -e APP_RO_PASSWORD \
    postgres psql -X -q -U postgres -d app -f /opt/db/init.sql
'
echo "init.sql aplicado"
