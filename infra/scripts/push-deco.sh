#!/usr/bin/env bash
# Sube el stack de Deco a un ambiente y levanta SOLO postgres.
# api, worker y proxy los levanta deploy.sh (con una imagen concreta).
#
# Uso: ./infra/scripts/push-deco.sh <prod|test>
# Requiere el .env del ambiente (~/.config/deco/deco.env o deco-test.env).
# $DC (lib/env.sh) se expande del lado local a propósito.
# shellcheck disable=SC2029
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"

[ -f "$ENV_FILE" ] || { echo "Falta $ENV_FILE (copiá infra/deco/.env.example y completalo)"; exit 1; }

echo "== [$DECO_ENV] Subiendo a deploy@$HOST:/srv/{deco,caddy,db}"
ssh deploy@"$HOST" 'sudo install -d -o deploy -g deploy -m 750 /srv/deco /srv/caddy /srv/db'
# --inplace: el Caddyfile está montado como archivo; reemplazarlo cambiaría el inode
# y el contenedor seguiría viendo el viejo.
rsync -az --delete --inplace \
  --exclude '.env' --exclude 'release.env' --exclude 'release.prev.env' \
  "$ROOT/infra/deco/" deploy@"$HOST":/srv/deco/
rsync -az --delete "$ROOT/infra/caddy/" deploy@"$HOST":/srv/caddy/
rsync -az --delete "$ROOT/infra/db/" deploy@"$HOST":/srv/db/
scp -q "$ENV_FILE" deploy@"$HOST":/srv/deco/.env
ssh deploy@"$HOST" 'chmod 600 /srv/deco/.env && touch /srv/deco/release.env'

echo "== [$DECO_ENV] Postgres"
ssh deploy@"$HOST" "$DC up -d --wait postgres && $DC ps"
