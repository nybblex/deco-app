# Selección de ambiente de Deco. Se usa con `source`, pasándole el ambiente:
#   . "$ROOT/infra/scripts/lib/env.sh" "${1:-}"; shift
#
# Obligatorio y sin default, para no tocar prod por accidente.
# Define: DECO_ENV, HOST, ENV_FILE, APP_DOMAIN, DC (docker compose del droplet, para ssh)
# y wait_api_healthy.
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

# Imágenes que compose usa si release.env no tiene BACKEND_IMAGE / WEB_IMAGE (ver
# infra/deco/compose.yml). No existen en GHCR: sirven para detectar "nunca se deployó".
# shellcheck disable=SC2034
BACKEND_IMAGE_PLACEHOLDER="ghcr.io/nybblex/deco-backend:sin-release"
# shellcheck disable=SC2034
BACKEND_REPO="ghcr.io/nybblex/deco-backend"
# shellcheck disable=SC2034
WEB_IMAGE_PLACEHOLDER="ghcr.io/nybblex/deco-web:sin-release"
# shellcheck disable=SC2034
WEB_REPO="ghcr.io/nybblex/deco-web"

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

# Espera a que Docker dé el contenedor api por sano. Un contenedor recién recreado queda en
# `starting` hasta su primer healthcheck: se reintenta cada 3 s hasta API_HEALTHY_TIMEOUT_S.
# FAIL: `unhealthy`, contenedor que no está corriendo, o `starting` pasado el límite.
# Imprime "<estado> <segundos>" (ej. "healthy 6"); devuelve 0 solo si quedó healthy.
API_HEALTHY_TIMEOUT_S=60
wait_api_healthy() {
  ssh deploy@"$HOST" bash -s -- "$API_HEALTHY_TIMEOUT_S" <<'EOF'
set -uo pipefail
cd /srv/deco
limit="$1"; start=$SECONDS
while :; do
  id=$(docker compose --env-file .env --env-file release.env ps -q api </dev/null 2>/dev/null)
  st=""
  if [ -n "$id" ]; then
    st=$(docker inspect -f '{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{else}}sin-healthcheck{{end}}' "$id" </dev/null 2>/dev/null)
  fi
  case "$st" in
    running/starting) [ $((SECONDS - start)) -lt "$limit" ] || break; sleep 3 ;;
    running/*) break ;;
    *) st="${st:-no-existe}"; break ;;
  esac
done
st="${st#running/}"
echo "$st $((SECONDS - start))"
[ "$st" = healthy ]
EOF
}

export DECO_ENV HOST ENV_FILE APP_DOMAIN
