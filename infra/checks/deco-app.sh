#!/usr/bin/env bash
# Chequeo de la app de Deco en un ambiente: contenedores, HTTPS, wildcard, health checks, versión
# y la console (/console).
# Uso: ./infra/checks/deco-app.sh <prod|test>
# $DC (lib/env.sh) se expande del lado local a propósito.
# shellcheck disable=SC2029
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"
fails=0

ok()   { printf '  \033[32mOK\033[0m   %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$1"; fails=$((fails + 1)); }
check() { if eval "$2" >/dev/null 2>&1; then ok "$1"; else fail "$1"; fi; }

echo "== [$DECO_ENV] Release ($HOST)"
release=$(ssh deploy@"$HOST" 'sed -n "s/^BACKEND_IMAGE=//p" /srv/deco/release.env 2>/dev/null | tail -n1')
if [ -z "$release" ] || [ "$release" = "$BACKEND_IMAGE_PLACEHOLDER" ]; then
  echo "  release.env no tiene una imagen real (BACKEND_IMAGE='${release}')."
  echo "  Nunca se deployó en $DECO_ENV: correr ./infra/scripts/deploy.sh $DECO_ENV <sha>"
  exit 1
fi
SHA="${release##*:}"
ok "release.env: $release"
web_release=$(ssh deploy@"$HOST" 'sed -n "s/^WEB_IMAGE=//p" /srv/deco/release.env 2>/dev/null | tail -n1')
if [ "$web_release" = "$WEB_REPO:$SHA" ]; then
  ok "release.env: $web_release (mismo sha)"
else
  fail "WEB_IMAGE en release.env es '${web_release}' (esperado $WEB_REPO:$SHA)"
fi

echo "== [$DECO_ENV] Contenedores"
# Primero el healthcheck de Docker del api: recién recreado está en `starting` unos segundos.
api_health="$(wait_api_healthy)"; api_health_rc=$?
read -r api_state api_secs <<< "$api_health"
ps_out=$(ssh deploy@"$HOST" "$DC ps --format '{{.Service}} {{.State}} {{.Health}}'")
for svc in proxy api worker web; do
  line=$(grep "^$svc " <<< "$ps_out")
  if grep -q running <<< "$line" && ! grep -q unhealthy <<< "$line"; then ok "$svc corriendo"; else fail "$svc: ${line:-no está}"; fi
done
if [ "$api_health_rc" -eq 0 ]; then
  ok "api healthy (${api_secs:-?}s esperando el healthcheck de Docker)"
else
  fail "api no está healthy: ${api_state:-sin respuesta} después de ${api_secs:-?}s (límite ${API_HEALTHY_TIMEOUT_S}s)"
fi

echo "== [$DECO_ENV] HTTPS público (https://$APP_DOMAIN)"
health=$(curl -sS --max-time 10 -w '\n%{http_code}' "https://$APP_DOMAIN/health" 2>&1)
code="${health##*$'\n'}"
json="${health%$'\n'*}"
field() { python3 -c "import json,sys; print(json.loads(sys.stdin.read()).get('$1',''))" <<< "$json" 2>/dev/null; }
if [ "$code" = 200 ] && [ "$(field status)" = ok ]; then
  ok "/health → 200, status ok (certificado válido)"
else
  fail "/health → ${code}: $(head -c 200 <<< "$json")"
fi
version="$(field version)"
if [ "$version" = "$SHA" ]; then ok "versión de /health == release.env ($SHA)"; else fail "versión de /health '${version}' != release.env '$SHA'"; fi

check "wildcard: https://prueba.$APP_DOMAIN/health → 200" \
  "curl -sS -o /dev/null --max-time 10 -w '%{http_code}' https://prueba.$APP_DOMAIN/health | grep -qx 200"
check "/health/deep desde afuera → 404" \
  "curl -sS -o /dev/null --max-time 10 -w '%{http_code}' https://$APP_DOMAIN/health/deep | grep -qx 404"
check "http:// redirige a https://" \
  "curl -sS -o /dev/null --max-time 10 -w '%{http_code} %{redirect_url}' http://$APP_DOMAIN/health | grep -qE '^30[18] https://$APP_DOMAIN/health$'"

echo "== [$DECO_ENV] Console (https://$APP_DOMAIN/console/)"
console_html() {
  curl -sS --max-time 10 -w '\n%{http_code} %{content_type}' "$1" 2>/dev/null
}
# /console/demo no es un archivo: prueba el fallback SPA (sirve index.html).
for path in /console/ /console/demo; do
  out=$(console_html "https://$APP_DOMAIN$path")
  status="${out##*$'\n'}"
  if [[ "$status" == "200 text/html"* ]] && grep -q 'id="root"' <<< "$out"; then
    ok "$path → 200 con el HTML de la console"
  else
    fail "$path → ${status:-sin respuesta}"
  fi
done
check "/ redirige a /console/" \
  "curl -sS -o /dev/null --max-time 10 -w '%{http_code} %{redirect_url}' https://$APP_DOMAIN/ | grep -qE '^30[278] https://$APP_DOMAIN/console/$'"
check "los subdominios de tenant no sirven la console (https://prueba.$APP_DOMAIN/console/ → 404)" \
  "curl -sS -o /dev/null --max-time 10 -w '%{http_code}' https://prueba.$APP_DOMAIN/console/ | grep -qx 404"

robots=$(curl -sS -o /dev/null -D - --max-time 10 "https://$APP_DOMAIN/health" 2>/dev/null | grep -i '^x-robots-tag:')
if [ "$DECO_ENV" = test ]; then
  if [ -n "$robots" ]; then ok "X-Robots-Tag presente (test no se indexa)"; else fail "falta X-Robots-Tag en test"; fi
else
  if [ -z "$robots" ]; then ok "sin X-Robots-Tag (prod se indexa)"; else fail "prod tiene X-Robots-Tag: $robots"; fi
fi

echo "== [$DECO_ENV] /health/deep desde adentro del api (db + Hatchet)"
deep=$(ssh deploy@"$HOST" "$DC exec -T api python -c '
import urllib.request, urllib.error
try:
    r = urllib.request.urlopen(\"http://localhost:8000/health/deep\", timeout=20); code, body = r.status, r.read()
except urllib.error.HTTPError as e:
    code, body = e.code, e.read()
print(code); print(body.decode())
'" 2>&1)
deep_code=$(head -n1 <<< "$deep")
hatchet_ok=$(tail -n +2 <<< "$deep" | python3 -c "import json,sys; print(json.load(sys.stdin)['hatchet']['ok'])" 2>/dev/null)
if [ "$deep_code" = 200 ] && [ "$hatchet_ok" = True ]; then
  ok "/health/deep → 200, hatchet ok"
else
  fail "/health/deep → ${deep_code}: $(tail -n +2 <<< "$deep" | head -c 300)"
fi

echo
if [ "$fails" -eq 0 ]; then echo "Todo OK"; else echo "$fails chequeo(s) fallaron"; exit 1; fi
