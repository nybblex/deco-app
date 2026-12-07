#!/usr/bin/env bash
# Sube el stack de Deco al droplet y lo levanta.
# Uso: ./infra/scripts/push-deco.sh
# Requiere: ~/.config/deco/deco.env (ver infra/deco/.env.example)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ENV_FILE="${DECO_ENV_FILE:-$HOME/.config/deco/deco.env}"
HOST="$(terraform -chdir="$ROOT/infra/terraform/main" output -raw deco_ipv4)"

[ -f "$ENV_FILE" ] || { echo "Falta $ENV_FILE (copiá infra/deco/.env.example y completalo)"; exit 1; }

echo "== Subiendo a deploy@$HOST:/srv/deco"
ssh deploy@"$HOST" 'sudo install -d -o deploy -g deploy -m 750 /srv/deco /srv/db'
rsync -az --delete --exclude '.env' "$ROOT/infra/deco/" deploy@"$HOST":/srv/deco/
rsync -az --delete "$ROOT/infra/db/" deploy@"$HOST":/srv/db/
scp -q "$ENV_FILE" deploy@"$HOST":/srv/deco/.env
ssh deploy@"$HOST" 'chmod 600 /srv/deco/.env'

echo "== Arranque"
ssh deploy@"$HOST" 'cd /srv/deco && docker compose pull --ignore-buildable && docker compose up -d --remove-orphans --wait && docker compose ps'
