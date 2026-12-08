#!/usr/bin/env bash
# Deep check de Deco: /health/deep desde ADENTRO del contenedor api (db + Hatchet, igual que
# deploy.sh) y push del resultado a Uptime Kuma (monitor "deco <env> deep").
#
# Corre en el droplet (deco-deep-check.timer, cada 5 min). Lee DEEP_PUSH_URL de /srv/deco/.env
# en cada corrida; si no está, sale sin error. Nunca imprime la URL (tiene el token).
# Instalar/actualizar: ./infra/scripts/install-deep-check.sh <prod|test>
set -uo pipefail

DECO_DIR=/srv/deco
MAX_MSG=200
RETRY_AFTER_S=20

url="$(sed -n 's/^DEEP_PUSH_URL=//p' "$DECO_DIR/.env" 2>/dev/null | tail -n1)"
url="${url%\"}"; url="${url#\"}"
if [ -z "$url" ]; then
  echo "DEEP_PUSH_URL no está en $DECO_DIR/.env: nada que avisar."
  exit 0
fi

cd "$DECO_DIR" || exit 1

# check_deep: /health/deep desde adentro del api. Deja el resultado en status (up|down),
# ping (ms de Hatchet) y msg. El script de Python entra por stdin.
check_deep() {
  local out rc line
  out="$(timeout 90 docker compose --env-file .env --env-file release.env exec -T api python - 2>&1 <<'PY'
import json, urllib.error, urllib.request
try:
    r = urllib.request.urlopen("http://localhost:8000/health/deep", timeout=30)
    code, body = r.status, r.read()
except urllib.error.HTTPError as e:
    code, body = e.code, e.read()
except Exception as e:
    print(f"down\t\tapi no responde: {type(e).__name__}")
    raise SystemExit
try:
    d = json.loads(body)
except ValueError:
    print(f"down\t\tHTTP {code}, respuesta no JSON")
    raise SystemExit
db, h = d.get("db") or {}, d.get("hatchet") or {}
def part(name, c):
    return f"{name} {c.get('ms', '?')}ms" if c.get("ok") else f"{name} ERROR {c.get('error', '?')}"
status = "up" if code == 200 and d.get("status") == "ok" else "down"
print(f"{status}\t{h.get('ms', '')}\t{d.get('version', '?')} | {part('db', db)} | {part('hatchet', h)}")
PY
)"
  rc=$?
  line="$(grep -E $'^(up|down)\t' <<< "$out" | tail -n1)"
  if [ -n "$line" ]; then
    IFS=$'\t' read -r status ping msg <<< "$line"
  else
    # No llegó a correr el Python: contenedor caído, compose roto, timeout (rc 124)...
    status=down ping=""
    msg="no se pudo consultar el api (rc=$rc): $(head -n1 <<< "$out")"
  fi
}

# Un fallo suelto (worker reiniciando en un deploy, un timeout aislado) no avisa: se reintenta
# una vez a los RETRY_AFTER_S. Si vuelve a fallar, se manda UN solo push down con el error real
# (el monitor de Kuma tiene 0 reintentos: ese push pasa a DOWN y el aviso lleva este mensaje).
check_deep
if [ "$status" = down ]; then
  echo "deep: down, reintento en ${RETRY_AFTER_S}s | ${msg:0:$MAX_MSG}"
  sleep "$RETRY_AFTER_S"
  check_deep
fi
msg="${msg:0:$MAX_MSG}"
[[ "$ping" =~ ^[0-9]+(\.[0-9]+)?$ ]] || ping=""

echo "deep: $status | $msg"
args=(--data-urlencode "status=$status" --data-urlencode "msg=$msg")
[ -n "$ping" ] && args+=(--data-urlencode "ping=$ping")
# Los errores de curl muestran el host o el código HTTP, no la URL con el token.
if curl -fsS -m 15 -G "$url" "${args[@]}" -o /dev/null; then
  echo "push a Kuma OK"
else
  echo "push a Kuma FALLÓ" >&2
  exit 1
fi
