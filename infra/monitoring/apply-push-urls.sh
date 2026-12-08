#!/usr/bin/env bash
# Copia las push URLs de Uptime Kuma (~/.config/deco/kuma-push.env, lo escribe kuma_sync.py)
# a los .env locales de cada stack. Idempotente: reemplaza la línea si existe, la agrega si no.
# Nunca imprime valores.
#
# Uso: ./infra/monitoring/apply-push-urls.sh
# Después, subir solo los .env que cambiaron: ./infra/scripts/push-env.sh <prod|test|platform>
set -euo pipefail

CONF="$HOME/.config/deco"
PUSH_ENV="$CONF/kuma-push.env"
[ -f "$PUSH_ENV" ] || { echo "Falta $PUSH_ENV: correr antes uv run infra/monitoring/kuma_sync.py" >&2; exit 1; }

# get <VAR>: valor de VAR en kuma-push.env (corta si falta)
get() {
  local v
  v="$(sed -n "s/^$1=//p" "$PUSH_ENV" | tail -n1)"
  [ -n "$v" ] || { echo "Falta $1 en $PUSH_ENV" >&2; exit 1; }
  printf '%s' "$v"
}

# set_var <archivo> <VAR> <valor>: reemplaza (dejando una sola) o agrega la línea VAR=valor.
set_var() {
  local file="$1" key="$2" value="$3" tmp
  [ -f "$file" ] || { echo "Falta $file" >&2; exit 1; }
  tmp="$(mktemp "$file.XXXXXX")"
  chmod 600 "$tmp"
  K="$key" V="$value" awk '
    BEGIN { k = ENVIRON["K"]; v = ENVIRON["V"] }
    index($0, k "=") == 1 { if (!done) { print k "=" v; done = 1 } next }
    { print }
    END { if (!done) print k "=" v }
  ' "$file" > "$tmp"
  if cmp -s "$file" "$tmp"; then
    rm -f "$tmp"; echo "  $(basename "$file"): $key sin cambios"
  else
    if grep -q "^$key=" "$file"; then what=actualizada; else what=agregada; fi
    mv "$tmp" "$file"; echo "  $(basename "$file"): $key $what"
  fi
  chmod 600 "$file"
}

set_var "$CONF/deco.env"      DEEP_PUSH_URL    "$(get DEEP_PUSH_URL_PROD)"
set_var "$CONF/deco.env"      BACKUP_PUSH_URL  "$(get BACKUP_PUSH_URL_DECO)"
set_var "$CONF/deco.env"      RESTORE_PUSH_URL "$(get RESTORE_PUSH_URL_DECO)"
set_var "$CONF/deco-test.env" DEEP_PUSH_URL    "$(get DEEP_PUSH_URL_TEST)"
set_var "$CONF/platform.env"  BACKUP_PUSH_URL  "$(get BACKUP_PUSH_URL_PLATFORM)"
set_var "$CONF/platform.env"  RESTORE_PUSH_URL "$(get RESTORE_PUSH_URL_PLATFORM)"
