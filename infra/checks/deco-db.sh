#!/usr/bin/env bash
# Chequeo del Postgres de Deco: contenedor, exposición, login de roles y test de RLS.
# Uso: ./infra/checks/deco-db.sh <prod|test>
# $DC (lib/env.sh) se expande del lado local a propósito.
# shellcheck disable=SC2029
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"
fails=0

ok()   { printf '  \033[32mOK\033[0m   %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$1"; fails=$((fails + 1)); }

echo "== [$DECO_ENV] Postgres de Deco ($HOST)"

state=$(ssh deploy@"$HOST" "$DC ps postgres --format '{{.State}} {{.Health}}'")
if [[ "$state" == "running healthy" ]]; then ok "postgres corriendo y healthy"; else fail "postgres: ${state:-no está}"; fi

if python3 -c "import socket,sys; s=socket.socket(); s.settimeout(5); sys.exit(1 if s.connect_ex(('$HOST',5432))==0 else 0)"; then
  ok "5432 cerrado desde Internet"
else
  fail "5432 ABIERTO desde Internet"
fi

listen=$(ssh deploy@"$HOST" "ss -ltnH 'sport = :5432' | awk '{print \$4}'")
if [ -n "$listen" ] && ! grep -qv '^127\.0\.0\.1:' <<< "$listen"; then
  ok "en el droplet escucha solo en 127.0.0.1"
else
  fail "5432 escucha en: ${listen:-nada}"
fi

# Login real de cada rol con su contraseña (por TCP, como lo hará la app)
logins=$(ssh deploy@"$HOST" '
  cd /srv/deco; set -a; . ./.env; set +a
  for r in app_owner app_rw app_ro; do
    var=$(echo "$r" | tr a-z A-Z)_PASSWORD
    if docker compose --env-file .env --env-file release.env exec -T -e PGPASSWORD="${!var}" postgres \
         psql -X -h 127.0.0.1 -U "$r" -d app -Atc "select current_user" >/dev/null 2>&1; then
      echo "OK|$r"; else echo "FAIL|$r"; fi
  done
')
while IFS='|' read -r st r; do
  if [ "$st" = OK ]; then ok "login con contraseña: $r"; else fail "login con contraseña: $r"; fi
done <<< "$logins"

echo "== Migraciones (Alembic)"
head=$(cd "$ROOT/backend" && uv run --quiet alembic heads 2>/dev/null | awk '{print $1}')
current=$(ssh deploy@"$HOST" "$DC exec -T postgres psql -X -U postgres -d app -Atc 'select version_num from platform.alembic_version' 2>/dev/null")
if [ -n "$head" ] && [ "$current" = "$head" ]; then
  ok "base en la última migración ($head)"
else
  fail "base en '${current:-sin migrar}', repo en '${head:-?}' (correr infra/scripts/deploy.sh $DECO_ENV <sha>)"
fi

echo "== Test de RLS (infra/db/tests/rls_smoke.sql)"
if out=$(ssh deploy@"$HOST" "$DC exec -T postgres psql -X -U postgres -d app -f /opt/db/tests/rls_smoke.sql" 2>&1); then
  grep -oE "OK   .*" <<< "$out" | sed 's/^OK   //' | while read -r l; do ok "$l"; done
else
  grep -E "OK   |FAIL|ERROR" <<< "$out" | sed 's/^psql:[^:]*:[0-9]*: //'
  fail "rls_smoke.sql"
fi

echo
if [ "$fails" -eq 0 ]; then echo "Todo OK"; else echo "$fails chequeo(s) fallaron"; exit 1; fi
