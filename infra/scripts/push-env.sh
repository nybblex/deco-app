#!/usr/bin/env bash
# Sube SOLO el .env de un stack a su droplet (scp + chmod 600). No corre docker compose: no
# recrea ni reinicia nada.
#
# Uso: ./infra/scripts/push-env.sh <prod|test|platform>
#
# Sirve para variables que se leen en cada corrida (BACKUP_*, RESTORE_*, DEEP_PUSH_URL: las
# leen los scripts de backup y el deep check). Lo que usan los contenedores (DATABASE_URL,
# tokens de la app...) recién se aplica cuando se recrean: push-deco/deploy o push-platform.
# $REMOTE se expande del lado local a propósito.
# shellcheck disable=SC2029
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
case "${1:-}" in
  prod|test)
    # shellcheck source=infra/scripts/lib/env.sh
    . "$ROOT/infra/scripts/lib/env.sh" "$1"
    REMOTE=/srv/deco/.env
    ;;
  platform)
    ENV_FILE="${PLATFORM_ENV_FILE:-$HOME/.config/deco/platform.env}"
    HOST="$(
      if [ -z "${AWS_ACCESS_KEY_ID:-}" ] && [ -f "$HOME/.config/deco/infra.env" ]; then
        # shellcheck disable=SC1091
        . "$HOME/.config/deco/infra.env" >/dev/null 2>&1
      fi
      terraform -chdir="$ROOT/infra/terraform/main" output -raw platform_ipv4 2>/dev/null
    )" || true
    [[ "$HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "No pude obtener la IP de plataforma (terraform output platform_ipv4)" >&2; exit 1; }
    REMOTE=/srv/platform/.env
    ;;
  *) echo "Uso: $0 <prod|test|platform>" >&2; exit 2 ;;
esac

[ -f "$ENV_FILE" ] || { echo "Falta $ENV_FILE" >&2; exit 1; }
ssh deploy@"$HOST" "test -d $(dirname "$REMOTE")" || { echo "No existe $(dirname "$REMOTE") en $HOST: primero push-deco/push-platform" >&2; exit 1; }

# A un temporal y mv: el .env nunca queda a medio escribir ni con otros permisos.
scp -q "$ENV_FILE" deploy@"$HOST":"$REMOTE.tmp"
ssh deploy@"$HOST" "chmod 600 $REMOTE.tmp && mv $REMOTE.tmp $REMOTE"
echo "$(basename "$ENV_FILE") → deploy@$HOST:$REMOTE (600). No se reinició nada."
