#!/usr/bin/env bash
# Chequeo del stack de plataforma. Uso: ./infra/checks/platform.sh
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TF="terraform -chdir=$ROOT/infra/terraform/main"
DOMAIN="${PLATFORM_DOMAIN:-ops.autoflex.app}"
PLATFORM="$($TF output -raw platform_ipv4)"
DECO="$($TF output -raw deco_ipv4)"
fails=0

ok()   { printf '  \033[32mOK\033[0m   %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$1"; fails=$((fails + 1)); }
check() { if eval "$2" >/dev/null 2>&1; then ok "$1"; else fail "$1"; fi; }

echo "== Contenedores (platform)"
ps_out=$(ssh deploy@"$PLATFORM" 'cd /srv/platform && docker compose ps --format "{{.Service}} {{.State}} {{.Health}}"')
for svc in caddy postgres hatchet-lite uptime-kuma; do
  line=$(grep "^$svc " <<< "$ps_out")
  if grep -q running <<< "$line" && ! grep -q unhealthy <<< "$line"; then ok "$svc corriendo"; else fail "$svc: ${line:-no está}"; fi
done

echo "== HTTPS público (certificado válido)"
check "dashboard https://hatchet.$DOMAIN responde"  "curl -fsS -o /dev/null --max-time 10 https://hatchet.$DOMAIN"
check "uptime kuma https://status.$DOMAIN responde" "curl -sS -o /dev/null --max-time 10 -w '%{http_code}' https://status.$DOMAIN | grep -qE '^(200|302)$'"
check "http redirige a https"                       "curl -sS -o /dev/null --max-time 10 -w '%{http_code}' http://hatchet.$DOMAIN | grep -qE '^30[18]$'"

echo "== gRPC de Hatchet"
check "grpc.$DOMAIN resuelve a IP privada (10.x)" "dig +short grpc.$DOMAIN | grep -q '^10\.'"
grpc_tls=$(ssh deploy@"$DECO" "echo | timeout 10 openssl s_client -connect grpc.$DOMAIN:7443 -servername grpc.$DOMAIN -alpn h2 2>&1")
if grep -qE "subject=.*CN ?= ?grpc\.$DOMAIN" <<< "$grpc_tls" \
   && grep -q "ALPN protocol: h2" <<< "$grpc_tls" \
   && ! grep -qi "alert" <<< "$grpc_tls"; then
  ok "desde deco: certificado válido y h2 en grpc.$DOMAIN:7443"
else
  fail "desde deco: grpc.$DOMAIN:7443 sin certificado o sin h2 (ver: docker compose logs caddy | grep grpc)"
fi
check "desde Internet: 7443 cerrado en la IP pública" \
  "python3 -c \"import socket,sys; s=socket.socket(); s.settimeout(5); sys.exit(1 if s.connect_ex(('$PLATFORM',7443))==0 else 0)\""

echo
if [ "$fails" -eq 0 ]; then echo "Todo OK"; else echo "$fails chequeo(s) fallaron"; exit 1; fi
