#!/usr/bin/env bash
# Instala (o actualiza) los backups en un droplet: scripts, timers de systemd y primer backup.
# Uso: ./infra/scripts/install-backups.sh <deco|platform>
# Requiere BACKUP_S3_* en el .env del stack (ver infra/README.md, paso 7).
set -euo pipefail

STACK="${1:?stack (deco | platform)}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TF="terraform -chdir=$ROOT/infra/terraform/main"
case "$STACK" in
  deco)     HOST="$($TF output -raw deco_ipv4)" ;;
  platform) HOST="$($TF output -raw platform_ipv4)" ;;
  *) echo "stack inválido: $STACK"; exit 1 ;;
esac

echo "== Verificando BACKUP_S3_* en /srv/$STACK/.env"
ssh deploy@"$HOST" "grep -cE '^BACKUP_S3_(ACCESS_KEY|SECRET_KEY|BUCKET)=.+' /srv/$STACK/.env" | grep -qx 3 \
  || { echo "Faltan BACKUP_S3_ACCESS_KEY / BACKUP_S3_SECRET_KEY / BACKUP_S3_BUCKET en el .env de $STACK (y volver a correr push-$STACK.sh)"; exit 1; }

echo "== Subiendo scripts a deploy@$HOST:/srv/backup"
ssh deploy@"$HOST" 'sudo install -d -o deploy -g deploy -m 750 /srv/backup /var/lib/pg-backup'
rsync -az --delete --exclude systemd "$ROOT/infra/backup/" deploy@"$HOST":/srv/backup/
rsync -az "$ROOT/infra/backup/systemd/" deploy@"$HOST":/tmp/pg-backup-units/
ssh deploy@"$HOST" "
  set -e
  chmod 750 /srv/backup/*.sh
  sudo install -m 644 /tmp/pg-backup-units/* /etc/systemd/system/
  rm -rf /tmp/pg-backup-units
  sudo systemctl daemon-reload
  sudo systemctl enable --now pg-backup@$STACK.timer pg-restore-test@$STACK.timer
"

echo "== Primer backup (puede tardar la primera vez: baja la imagen de aws-cli)"
ssh deploy@"$HOST" "sudo systemctl start pg-backup@$STACK.service; sudo journalctl -u pg-backup@$STACK.service -n 8 --no-pager -o cat"

echo "== Timers"
ssh deploy@"$HOST" "systemctl list-timers 'pg-*' --no-pager"
