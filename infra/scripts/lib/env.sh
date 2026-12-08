# Selección de ambiente de Deco. Se usa con `source`, pasándole el ambiente:
#   . "$ROOT/infra/scripts/lib/env.sh" "${1:-}"; shift
#
# Obligatorio y sin default, para no tocar prod por accidente.
# Define: DECO_ENV, HOST, ENV_FILE, APP_DOMAIN y DC (docker compose del droplet, para ssh).
#
# HOST: de terraform (output del ambiente), salvo que exista DECO_HOST (CI, donde no hay
# terraform). DECO_HOST es del ambiente que se pasa: el workflow lo toma del environment.
# shellcheck shell=bash

DECO_ENV="${1:-}"
case "$DECO_ENV" in
  prod)
    _tf_output=deco_ipv4
    ENV_FILE="$HOME/.config/deco/deco.env"
    APP_DOMAIN=deco.autoflex.app
    ;;
  test)
    _tf_output=deco_test_ipv4
    ENV_FILE="$HOME/.config/deco/deco-test.env"
    APP_DOMAIN=test.deco.autoflex.app
    ;;
  *)
    echo "Ambiente inválido: '${DECO_ENV}'. Primer argumento obligatorio: prod | test" >&2
    exit 2
    ;;
esac

# Imagen que compose usa si release.env no tiene BACKEND_IMAGE (ver infra/deco/compose.yml).
# shellcheck disable=SC2034
BACKEND_IMAGE_PLACEHOLDER="ghcr.io/nybblex/deco-backend:sin-release"
# shellcheck disable=SC2034
BACKEND_REPO="ghcr.io/nybblex/deco-backend"

if [ -n "${DECO_HOST:-}" ]; then
  HOST="$DECO_HOST"
  if ! [[ "$HOST" =~ ^[A-Za-z0-9.-]+$ ]]; then
    echo "DECO_HOST inválido: '$HOST'" >&2
    exit 1
  fi
  echo "[$DECO_ENV] HOST de DECO_HOST: $HOST" >&2
else
  # El state de Terraform está en Spaces: si no hay credenciales en el entorno, se cargan
  # de infra.env SOLO dentro de esta subshell (no quedan exportadas al resto del script).
  _root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
  HOST="$(
    if [ -z "${AWS_ACCESS_KEY_ID:-}" ] && [ -f "$HOME/.config/deco/infra.env" ]; then
      # shellcheck disable=SC1091
      . "$HOME/.config/deco/infra.env" >/dev/null 2>&1
    fi
    terraform -chdir="$_root/infra/terraform/main" output -raw "$_tf_output" 2>/dev/null
  )" || true
  if ! [[ "$HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "No pude obtener la IP de '$DECO_ENV' (terraform output $_tf_output). ¿Credenciales de infra.env?" >&2
    exit 1
  fi
  unset _root
fi
unset _tf_output

# Todos los compose del droplet cargan los dos env files (secretos + release).
# shellcheck disable=SC2034
DC="cd /srv/deco && docker compose --env-file .env --env-file release.env"

export DECO_ENV HOST ENV_FILE APP_DOMAIN
