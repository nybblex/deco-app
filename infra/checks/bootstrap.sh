#!/usr/bin/env bash
# Chequeo del bootstrap de un droplet. Uso:
#   ./infra/checks/bootstrap.sh <ip> <stack_dir>
#   ej: ./infra/checks/bootstrap.sh 203.0.113.10 deco
set -uo pipefail

HOST="${1:?ip del droplet}"
STACK="${2:?stack_dir (platform | deco)}"
fails=0

ok()   { printf '  \033[32mOK\033[0m   %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$1"; fails=$((fails + 1)); }

echo "== $HOST ($STACK)"

# root no debe poder entrar
if ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new root@"$HOST" true 2>/dev/null; then
  fail "root puede entrar por SSH"
else
  ok "root bloqueado"
fi

# Todo lo demás se chequea como deploy
remote=$(ssh -o BatchMode=yes -o ConnectTimeout=5 deploy@"$HOST" STACK="$STACK" 'bash -s' <<'EOF'
check() { if eval "$2" >/dev/null 2>&1; then echo "OK|$1"; else echo "FAIL|$1"; fi; }
check "cloud-init terminó"            "test -f /var/lib/bootstrap-done && cloud-init status | grep -q done"
check "docker anda sin sudo"          "docker info"
check "docker compose instalado"      "docker compose version"
check "logs de docker rotan"          "docker info --format '{{.LoggingDriver}}' | grep -q json-file && grep -q max-size /etc/docker/daemon.json"
check "swap activa (/swapfile)"       "swapon --show | grep -q /swapfile"
check "sshd: PermitRootLogin no"      "sudo sshd -T | grep -qx 'permitrootlogin no'"
check "sshd: PasswordAuthentication no" "sudo sshd -T | grep -qx 'passwordauthentication no'"
check "fail2ban activo"               "systemctl is-active --quiet fail2ban"
check "unattended-upgrades activo"    "grep -q 'Unattended-Upgrade \"1\"' /etc/apt/apt.conf.d/20auto-upgrades"
check "zona horaria UTC"              "timedatectl show -p Timezone --value | grep -qx 'Etc/UTC'"
check "/srv/$STACK es de deploy"      "test \"\$(stat -c %U /srv/$STACK)\" = deploy"
check "agente de monitoreo de DO"     "systemctl is-active --quiet do-agent"
EOF
)

if [ -z "$remote" ]; then
  fail "no se pudo entrar como deploy"
else
  while IFS='|' read -r status msg; do
    [ "$status" = OK ] && ok "$msg" || fail "$msg"
  done <<< "$remote"
fi

echo
if [ "$fails" -eq 0 ]; then echo "Todo OK"; else echo "$fails chequeo(s) fallaron"; exit 1; fi
