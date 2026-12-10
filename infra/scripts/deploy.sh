#!/usr/bin/env bash
# Deploy de Deco (api + worker + migraciones + console web) a un ambiente.
#
# Uso: ./infra/scripts/deploy.sh <prod|test> <sha>
#   sha: tag de ghcr.io/nybblex/deco-backend y ghcr.io/nybblex/deco-web (mismo sha; lo
#   imprime build-images.sh)
#
# Pasos (corta en el primer error):
#   1. push-deco.sh (archivos, .env, postgres)
#   2. docker login en GHCR + pull de las dos imágenes nuevas
#   3. ¿hay migraciones pendientes? en prod, backup antes de migrar
#   4. migrate (alembic upgrade head). Si falla, la versión anterior sigue corriendo.
#   5. release.env ← imágenes nuevas (las anteriores quedan en release.prev.env); up de proxy,
#      api, worker y web
#   6. /health público con la versión nueva, api healthy en Docker, /health/deep desde adentro
#      y /console/ → 200 con HTML
# Si 5 o 6 fallan: logs y el comando de rollback. No hay rollback automático.
#
# Entorno (CI): DECO_HOST (en vez de terraform) y SKIP_ENV_SYNC=1 (no sube el .env y
# corta en el paso 1 si el droplet no lo tiene). Ver push-deco.sh.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"

SHA="${2:-}"
if ! [[ "$SHA" =~ ^[0-9a-f]{7,40}$ ]]; then
  echo "Uso: $0 <prod|test> <sha>   (sha corto del commit; ver build-images.sh)" >&2
  exit 2
fi
NEW_IMAGE="$BACKEND_REPO:$SHA"
NEW_WEB_IMAGE="$WEB_REPO:$SHA"
HEALTH_TIMEOUT_S=90
CONSOLE_TIMEOUT_S=60

step() { printf '\n== [%s] %s\n' "$DECO_ENV" "$*"; }
die()  { printf '\nERROR [%s]: %s\n' "$DECO_ENV" "$*" >&2; exit 1; }
# Corre un script en el droplet; $1.. quedan como argumentos posicionales del script remoto.
remote() { ssh deploy@"$HOST" bash -s -- "$@"; }

# ------------------------------------------------------------------ 1
step "1/6 push-deco.sh"
"$ROOT/infra/scripts/push-deco.sh" "$DECO_ENV" || die "push-deco.sh falló. No se tocó api ni worker."

PREV_IMAGE="$(ssh deploy@"$HOST" 'sed -n "s/^BACKEND_IMAGE=//p" /srv/deco/release.env | tail -n1')"
echo "Versión actual: ${PREV_IMAGE:-(ninguna)}"
echo "Versión nueva:  $NEW_IMAGE + $NEW_WEB_IMAGE"

# ------------------------------------------------------------------ 2
step "2/6 docker login ghcr.io + pull"
remote <<'EOF' || die "docker login en ghcr.io falló. Revisá GHCR_USER y GHCR_PULL_TOKEN (read:packages) en el .env del ambiente."
set -euo pipefail
cd /srv/deco
set -a; . ./.env; set +a
: "${GHCR_USER:?falta GHCR_USER en .env}" "${GHCR_PULL_TOKEN:?falta GHCR_PULL_TOKEN en .env}"
# El token entra por stdin: no queda en la línea de comandos ni en el historial.
printf '%s' "$GHCR_PULL_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin >/dev/null
echo "login OK"
EOF

remote "$NEW_IMAGE" "$NEW_WEB_IMAGE" <<'EOF' || die "No se pudo bajar $NEW_IMAGE o $NEW_WEB_IMAGE. ¿Existen? (build-images.sh las sube)"
set -euo pipefail
cd /srv/deco
BACKEND_IMAGE="$1" WEB_IMAGE="$2" docker compose --env-file .env --env-file release.env pull --quiet api web </dev/null
echo "pull OK"
EOF

# ------------------------------------------------------------------ 3
step "3/6 migraciones pendientes"
# Imprime "<current> <heads>" (current = "ninguna" si la base no tiene migraciones).
# La salida de alembic es "<rev> (head)"; los logs van a stderr.
# OJO: el script remoto llega por stdin (bash -s); todo `docker compose run/exec` adentro
# lleva </dev/null para no tragarse el resto del script.
alembic_state() {
  remote "$1" <<'EOF'
set -euo pipefail
cd /srv/deco
dc() { BACKEND_IMAGE="$IMG" docker compose --env-file .env --env-file release.env "$@" </dev/null; }
IMG="$1"
current=$(dc run --rm -T migrate alembic current 2>/tmp/deco-alembic.err | awk 'NF{print $1; exit}') \
  || { tail -n 20 /tmp/deco-alembic.err >&2; exit 1; }
heads=$(dc run --rm -T migrate alembic heads 2>/tmp/deco-alembic.err | awk 'NF{print $1}' | paste -sd, -) \
  || { tail -n 20 /tmp/deco-alembic.err >&2; exit 1; }
[ -n "$heads" ] || { echo "alembic heads no devolvió nada" >&2; exit 1; }
echo "${current:-ninguna} ${heads}"
EOF
}
mig="$(alembic_state "$NEW_IMAGE")" || die "No pude leer el estado de Alembic (alembic current/heads con la imagen nueva)."
read -r MIG_CURRENT MIG_HEADS <<< "$mig"
[ -n "${MIG_CURRENT:-}" ] && [ -n "${MIG_HEADS:-}" ] || die "Estado de Alembic ilegible: '$mig'"
echo "Base: $MIG_CURRENT   Imagen nueva: $MIG_HEADS"

if [ "$MIG_CURRENT" = "$MIG_HEADS" ]; then
  echo "Sin migraciones pendientes."
elif [ "$DECO_ENV" = prod ]; then
  step "3/6 backup antes de migrar (pg-backup@deco)"
  ssh deploy@"$HOST" 'sudo systemctl start pg-backup@deco.service && sudo journalctl -u pg-backup@deco.service -n 4 --no-pager -o cat' \
    || die "El backup falló: no se migra. Ver: ssh deploy@$HOST 'journalctl -u pg-backup@deco.service -n 50'"
else
  echo "Hay migraciones pendientes. Test no tiene backups: se migra directo."
fi

# ------------------------------------------------------------------ 4
step "4/6 migrate (alembic upgrade head)"
remote "$NEW_IMAGE" <<'EOF' || die "La migración falló. No se cambió la versión: la anterior (${PREV_IMAGE:-ninguna}) sigue corriendo."
set -euo pipefail
cd /srv/deco
BACKEND_IMAGE="$1" docker compose --env-file .env --env-file release.env run --rm -T migrate </dev/null
EOF

# ------------------------------------------------------------------ 5 y 6
on_fail() {
  printf '\nERROR [%s]: %s\n' "$DECO_ENV" "$1" >&2
  echo
  echo "---- últimos logs (api, worker, proxy)"
  ssh deploy@"$HOST" 'cd /srv/deco && docker compose --env-file .env --env-file release.env logs --tail 40 --no-color api worker; docker compose --env-file .env --env-file release.env logs --tail 15 --no-color proxy web' || true
  echo
  if [ -n "$PREV_IMAGE" ] && [ "$PREV_IMAGE" != "$NEW_IMAGE" ] && [ "$PREV_IMAGE" != "$BACKEND_IMAGE_PLACEHOLDER" ]; then
    echo "Rollback (las migraciones son compatibles hacia atrás):"
    echo "  ./infra/scripts/deploy.sh $DECO_ENV ${PREV_IMAGE##*:}"
  else
    echo "No hay versión anterior a la que volver en $DECO_ENV."
  fi
  exit 1
}

step "5/6 release.env + up (proxy, api, worker, web)"
remote "$NEW_IMAGE" "$NEW_WEB_IMAGE" "$BACKEND_IMAGE_PLACEHOLDER" "$WEB_IMAGE_PLACEHOLDER" <<'EOF' || on_fail "No se pudo levantar la versión nueva."
set -euo pipefail
cd /srv/deco
new="$1"; new_web="$2"; placeholder="$3"; web_placeholder="$4"
cur=$(sed -n 's/^BACKEND_IMAGE=//p' release.env | tail -n1)
if [ -n "$cur" ] && [ "$cur" != "$new" ]; then
  cp release.env release.prev.env
fi
printf 'BACKEND_IMAGE=%s\nWEB_IMAGE=%s\n' "$new" "$new_web" > release.env.tmp && mv release.env.tmp release.env

# Guardia: nunca levantar api/worker/web sin imágenes reales en release.env.
written=$(sed -n 's/^BACKEND_IMAGE=//p' release.env | tail -n1)
written_web=$(sed -n 's/^WEB_IMAGE=//p' release.env | tail -n1)
if [ -z "$written" ] || [ "$written" = "$placeholder" ] || [ -z "$written_web" ] || [ "$written_web" = "$web_placeholder" ]; then
  echo "release.env no tiene imágenes reales (BACKEND_IMAGE='$written' WEB_IMAGE='$written_web')" >&2
  exit 1
fi

dc() { docker compose --env-file .env --env-file release.env "$@" </dev/null; }
# Sin --build: la imagen de Caddy se construye solo si no existe. Si cambia
# infra/caddy/Dockerfile, borrar la imagen (docker image rm deco-caddy:local) y redeployar.
dc up -d --remove-orphans proxy api worker web
# El Caddyfile se monta como archivo: recargarlo por si cambió.
dc exec -T proxy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
dc ps
EOF

step "6/6 https://$APP_DOMAIN/health (hasta ${HEALTH_TIMEOUT_S}s, version == $SHA) + healthy en Docker"
deadline=$((SECONDS + HEALTH_TIMEOUT_S))
last=""
while :; do
  body="$(curl -sS --max-time 5 -w '\n%{http_code}' "https://$APP_DOMAIN/health" 2>&1 || true)"
  code="${body##*$'\n'}"
  version="$(python3 -c 'import json,sys; print(json.loads(sys.stdin.read()).get("version",""))' <<< "${body%$'\n'*}" 2>/dev/null || true)"
  last="HTTP ${code:-?} version=${version:-?}"
  if [ "$code" = 200 ] && [ "$version" = "$SHA" ]; then
    echo "OK: $last"
    break
  fi
  [ "$SECONDS" -ge "$deadline" ] && on_fail "/health no respondió 200 con version=$SHA en ${HEALTH_TIMEOUT_S}s (último: $last)."
  sleep 3
done

echo "-- healthcheck de Docker del api (hasta ${API_HEALTHY_TIMEOUT_S}s)"
# /health ya responde, pero Docker deja el contenedor en `starting` hasta su primer chequeo.
api_health="$(wait_api_healthy)" \
  || on_fail "El contenedor api no quedó healthy en Docker: '${api_health% *}' después de ${api_health##* }s (límite ${API_HEALTHY_TIMEOUT_S}s)."
echo "OK: api ${api_health% *} en ${api_health##* }s"

echo "-- /health/deep desde adentro del api"
# Hasta 3 intentos: el worker recién levantado tarda unos segundos en registrarse en Hatchet.
for attempt in 1 2 3; do
  deep="$(ssh deploy@"$HOST" 'cd /srv/deco && docker compose --env-file .env --env-file release.env exec -T api python -c "
import urllib.request, urllib.error
try:
    r = urllib.request.urlopen(\"http://localhost:8000/health/deep\", timeout=20); code, body = r.status, r.read()
except urllib.error.HTTPError as e:
    code, body = e.code, e.read()
print(code); print(body.decode())
"' 2>&1)" || true
  deep_code="$(head -n1 <<< "$deep")"
  echo "intento $attempt: $(tail -n +2 <<< "$deep")"
  [ "$deep_code" = 200 ] && break
  [ "$attempt" -lt 3 ] && sleep 10
done
[ "$deep_code" = 200 ] || on_fail "/health/deep respondió ${deep_code:-sin respuesta} (esperado 200)."

echo "-- https://$APP_DOMAIN/console/ → 200 con HTML (hasta ${CONSOLE_TIMEOUT_S}s)"
console_html="$(mktemp)"
deadline=$((SECONDS + CONSOLE_TIMEOUT_S))
while :; do
  console="$(curl -sS --max-time 5 -o "$console_html" -w '%{http_code} %{content_type}' "https://$APP_DOMAIN/console/" 2>&1 || true)"
  if [[ "$console" == "200 text/html"* ]] && grep -q 'id="root"' "$console_html"; then
    echo "OK: $console"
    break
  fi
  [ "$SECONDS" -ge "$deadline" ] && on_fail "/console/ no respondió 200 con el HTML de la console en ${CONSOLE_TIMEOUT_S}s (último: $console)."
  sleep 3
done
rm -f "$console_html"

echo
echo "Deploy OK: $DECO_ENV → $NEW_IMAGE + $NEW_WEB_IMAGE"
echo "Siguiente: ./infra/checks/deco-app.sh $DECO_ENV"
