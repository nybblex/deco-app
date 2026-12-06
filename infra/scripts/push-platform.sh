#!/usr/bin/env bash
# Sube el stack de plataforma al droplet y lo levanta.
# Uso: ./infra/scripts/push-platform.sh
# Requiere: ~/.config/deco/platform.env (ver infra/platform/.env.example)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ENV_FILE="${PLATFORM_ENV_FILE:-$HOME/.config/deco/platform.env}"
TF="terraform -chdir=$ROOT/infra/terraform/main"

[ -f "$ENV_FILE" ] || { echo "Falta $ENV_FILE (copiá infra/platform/.env.example y completalo)"; exit 1; }

HOST="$($TF output -raw platform_ipv4)"
PRIVATE_IP="$($TF output -raw platform_private_ipv4)"

# El .env tiene que tener la IP privada correcta
if ! grep -q "^PRIVATE_IP=$PRIVATE_IP$" "$ENV_FILE"; then
  echo "PRIVATE_IP en $ENV_FILE no coincide con terraform ($PRIVATE_IP). Corregilo y volvé a correr."
  exit 1
fi

echo "== Subiendo a deploy@$HOST:/srv/platform"
ssh deploy@"$HOST" 'sudo install -d -o deploy -g deploy -m 750 /srv/platform /srv/caddy'
rsync -az --delete --exclude '.env' "$ROOT/infra/platform/" deploy@"$HOST":/srv/platform/
rsync -az --delete "$ROOT/infra/caddy/" deploy@"$HOST":/srv/caddy/
scp -q "$ENV_FILE" deploy@"$HOST":/srv/platform/.env
ssh deploy@"$HOST" 'chmod 600 /srv/platform/.env'

echo "== Build de Caddy y arranque"
ssh deploy@"$HOST" 'cd /srv/platform && docker compose build caddy && docker compose pull --ignore-buildable && docker compose up -d --remove-orphans && docker compose ps'
