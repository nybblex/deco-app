#!/usr/bin/env bash
# Corre infra/db/init.sql en el Postgres de Deco (idempotente: se puede repetir).
# También sirve para rotar contraseñas: cambiarlas en el .env, push-deco.sh y db-init.sh.
# Uso: ./infra/scripts/db-init.sh <prod|test>
# $DC (lib/env.sh) se expande del lado local a propósito.
# shellcheck disable=SC2029
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"

# Las contraseñas salen del .env del droplet y entran a psql por variables de entorno.
ssh deploy@"$HOST" "
  set -euo pipefail
  cd /srv/deco
  set -a; . ./.env; set +a
  $DC exec -T \
    -e APP_OWNER_PASSWORD -e APP_RW_PASSWORD -e APP_RO_PASSWORD \
    postgres psql -X -q -U postgres -d app -f /opt/db/init.sql
"
echo "[$DECO_ENV] init.sql aplicado"
