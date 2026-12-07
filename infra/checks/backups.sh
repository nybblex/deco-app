#!/usr/bin/env bash
# Chequeo de backups de los dos stacks: timers activos, último backup < 26 h y presente
# en Spaces, y resultado de la última prueba de restore.
# Uso: ./infra/checks/backups.sh
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TF="terraform -chdir=$ROOT/infra/terraform/main"
fails=0

ok()   { printf '  \033[32mOK\033[0m   %s\n' "$1"; }
warn() { printf '  \033[33mWARN\033[0m %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$1"; fails=$((fails + 1)); }

for STACK in platform deco; do
  HOST="$($TF output -raw ${STACK}_ipv4)"
  echo "== $STACK ($HOST)"

  for t in pg-backup pg-restore-test; do
    if ssh deploy@"$HOST" "systemctl is-active --quiet $t@$STACK.timer"; then ok "timer $t@$STACK activo"; else fail "timer $t@$STACK inactivo"; fi
  done

  # Último backup según el status local
  st=$(ssh deploy@"$HOST" "cat /var/lib/pg-backup/status/$STACK-backup 2>/dev/null")
  if [[ "$st" == *" OK "* ]]; then
    ts=${st%% *}
    age_h=$(( ( $(date -u +%s) - $(python3 -c "import datetime,sys;print(int(datetime.datetime.fromisoformat(sys.argv[1].replace('Z','+00:00')).timestamp()))" "$ts") ) / 3600 ))
    file=$(awk '{print $3}' <<< "$st")
    if [ "$age_h" -lt 26 ]; then ok "último backup hace ${age_h} h ($file)"; else fail "último backup hace ${age_h} h"; fi

    # Que exista de verdad en Spaces
    if ssh deploy@"$HOST" "bash -c '. /srv/backup/lib.sh $STACK >/dev/null && s3 ls s3://\$BACKUP_S3_BUCKET/\$BACKUP_PREFIX/$file'" | grep -q "$file"; then
      ok "$file está en Spaces"
    else
      fail "$file NO está en Spaces"
    fi
  else
    fail "último backup: ${st:-nunca corrió}"
  fi

  rt=$(ssh deploy@"$HOST" "cat /var/lib/pg-backup/status/$STACK-restore 2>/dev/null")
  if [[ "$rt" == *" OK "* ]]; then ok "última prueba de restore: ${rt#* OK }"
  elif [ -z "$rt" ]; then warn "prueba de restore nunca corrió (sudo systemctl start pg-restore-test@$STACK.service)"; fails=$((fails + 1))
  else fail "prueba de restore: $rt"; fi
done

echo
if [ "$fails" -eq 0 ]; then echo "Todo OK"; else echo "$fails chequeo(s) fallaron"; exit 1; fi
