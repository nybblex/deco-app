#!/usr/bin/env bash
# Chequeo del Postgres de Deco: contenedor, exposición, login de roles y test de RLS.
# Uso: ./infra/checks/deco-db.sh
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HOST="$(terraform -chdir="$ROOT/infra/terraform/main" output -raw deco_ipv4)"
fails=0

ok()   { printf '  \033[32mOK\033[0m   %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$1"; fails=$((fails + 1)); }

echo "== Postgres de Deco ($HOST)"

state=$(ssh deploy@"$HOST" 'cd /srv/deco && docker compose ps postgres --format "{{.State}} {{.Health}}"')
[[ "$state" == "running healthy" ]] && ok "postgres corriendo y healthy" || fail "postgres: ${state:-no está}"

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
    if docker compose exec -T -e PGPASSWORD="${!var}" postgres \
         psql -X -h 127.0.0.1 -U "$r" -d app -Atc "select current_user" >/dev/null 2>&1; then
      echo "OK|$r"; else echo "FAIL|$r"; fi
  done
')
while IFS='|' read -r st r; do
  [ "$st" = OK ] && ok "login con contraseña: $r" || fail "login con contraseña: $r"
done <<< "$logins"

echo "== Migraciones (Alembic)"
head=$(cd "$ROOT/backend" && uv run --quiet alembic heads 2>/dev/null | awk '{print $1}')
current=$(ssh deploy@"$HOST" 'cd /srv/deco && docker compose exec -T postgres psql -X -U postgres -d app -Atc "select version_num from platform.alembic_version" 2>/dev/null')
if [ -n "$head" ] && [ "$current" = "$head" ]; then
  ok "base en la última migración ($head)"
else
  fail "base en '${current:-sin migrar}', repo en '${head:-?}' (correr infra/scripts/db-migrate.sh)"
fi

echo "== Test de RLS (infra/db/tests/rls_smoke.sql)"
if out=$(ssh deploy@"$HOST" 'cd /srv/deco && docker compose exec -T postgres psql -X -U postgres -d app -f /opt/db/tests/rls_smoke.sql' 2>&1); then
  grep -oE "OK   .*" <<< "$out" | sed 's/^OK   //' | while read -r l; do ok "$l"; done
else
  grep -E "OK   |FAIL|ERROR" <<< "$out" | sed 's/^psql:[^:]*:[0-9]*: //'
  fail "rls_smoke.sql"
fi

echo
if [ "$fails" -eq 0 ]; then echo "Todo OK"; else echo "$fails chequeo(s) fallaron"; exit 1; fi
