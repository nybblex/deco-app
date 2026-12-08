#!/usr/bin/env bash
# Sube el stack de Deco a un ambiente y levanta SOLO postgres.
# api, worker y proxy los levanta deploy.sh (con una imagen concreta).
#
# Uso: ./infra/scripts/push-deco.sh <prod|test>
# Requiere el .env del ambiente (~/.config/deco/deco.env o deco-test.env).
#
# SKIP_ENV_SYNC=1 (CI): no sube el .env (los .env no están en GitHub); exige que el
# droplet ya tenga /srv/deco/.env. El .env se actualiza siempre desde la Mac.
# $DC (lib/env.sh) se expande del lado local a propósito.
# shellcheck disable=SC2029
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"

SKIP_ENV_SYNC="${SKIP_ENV_SYNC:-0}"
if [ "$SKIP_ENV_SYNC" != 1 ]; then
  [ -f "$ENV_FILE" ] || { echo "Falta $ENV_FILE (copiá infra/deco/.env.example y completalo)"; exit 1; }
fi

echo "== [$DECO_ENV] Subiendo a deploy@$HOST:/srv/{deco,caddy,db}"
ssh deploy@"$HOST" 'sudo install -d -o deploy -g deploy -m 750 /srv/deco /srv/caddy /srv/db'
# --inplace: el Caddyfile está montado como archivo; reemplazarlo cambiaría el inode
# y el contenedor seguiría viendo el viejo.
rsync -az --delete --inplace \
  --exclude '.env' --exclude 'release.env' --exclude 'release.prev.env' \
  "$ROOT/infra/deco/" deploy@"$HOST":/srv/deco/
rsync -az --delete "$ROOT/infra/caddy/" deploy@"$HOST":/srv/caddy/
rsync -az --delete "$ROOT/infra/db/" deploy@"$HOST":/srv/db/
if [ "$SKIP_ENV_SYNC" = 1 ]; then
  echo "== [$DECO_ENV] SKIP_ENV_SYNC=1: no se sube el .env; se usa el que ya está en el droplet"
  if ! ssh deploy@"$HOST" 'test -s /srv/deco/.env'; then
    echo "ERROR [$DECO_ENV]: /srv/deco/.env no existe (o está vacío) en $HOST." >&2
    echo "  El .env se sube desde la Mac: ./infra/scripts/push-deco.sh $DECO_ENV" >&2
    exit 1
  fi
else
  scp -q "$ENV_FILE" deploy@"$HOST":/srv/deco/.env
fi
ssh deploy@"$HOST" 'chmod 600 /srv/deco/.env && touch /srv/deco/release.env'

echo "== [$DECO_ENV] Postgres"
ssh deploy@"$HOST" "$DC up -d --wait postgres && $DC ps"
