#!/usr/bin/env bash
# Instala (o actualiza) el deep check de Deco en el droplet de un ambiente:
# /srv/monitoring/deep-check.sh + deco-deep-check.{service,timer} (cada 5 min).
#
# Uso: ./infra/scripts/install-deep-check.sh <prod|test>
# El push va a DEEP_PUSH_URL de /srv/deco/.env (ver infra/monitoring/README.md). Sin esa
# variable el check corre igual y sale sin avisar.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"

echo "== [$DECO_ENV] Subiendo deep-check a deploy@$HOST:/srv/monitoring"
ssh deploy@"$HOST" 'sudo install -d -o deploy -g deploy -m 750 /srv/monitoring && rm -rf /tmp/deco-deep-check-units'
scp -q "$ROOT/infra/monitoring/deep-check.sh" deploy@"$HOST":/srv/monitoring/deep-check.sh
scp -q -r "$ROOT/infra/monitoring/systemd" deploy@"$HOST":/tmp/deco-deep-check-units

ssh deploy@"$HOST" bash -s <<'REMOTE'
set -euo pipefail
chmod 750 /srv/monitoring/deep-check.sh
sudo install -m 644 /tmp/deco-deep-check-units/deco-deep-check.service /tmp/deco-deep-check-units/deco-deep-check.timer /etc/systemd/system/
rm -rf /tmp/deco-deep-check-units
sudo systemctl daemon-reload
sudo systemctl enable --now deco-deep-check.timer
if grep -q '^DEEP_PUSH_URL=.' /srv/deco/.env; then echo "DEEP_PUSH_URL: presente en /srv/deco/.env"; else echo "DEEP_PUSH_URL: NO está en /srv/deco/.env (el check no avisa a Kuma)"; fi
echo "== Corrida inmediata"
sudo systemctl start deco-deep-check.service || true
sudo journalctl -u deco-deep-check.service -n 6 --no-pager -o cat
echo "== Timer"
systemctl list-timers deco-deep-check.timer --no-pager
REMOTE
