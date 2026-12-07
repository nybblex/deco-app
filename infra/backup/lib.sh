# shellcheck shell=bash
# Funciones comunes de backup/restore. Se usa con: . /srv/backup/lib.sh <stack>
# Carga /srv/backup/<stack>.conf (no secreto) y los BACKUP_* de <STACK_DIR>/.env (secretos).

set -euo pipefail

STACK="${1:?stack (deco | platform)}"
CONF="/srv/backup/$STACK.conf"
[ -f "$CONF" ] || { echo "Falta $CONF"; exit 1; }
# shellcheck disable=SC1090
. "$CONF"

# Solo las variables BACKUP_* del .env del stack
while IFS='=' read -r k v; do
  case "$k" in BACKUP_*|RESTORE_*) export "$k=$v" ;; esac
done < <(grep -E '^(BACKUP|RESTORE)_[A-Z0-9_]+=' "$STACK_DIR/.env" || true)

: "${BACKUP_S3_ACCESS_KEY:?falta BACKUP_S3_ACCESS_KEY en $STACK_DIR/.env}"
: "${BACKUP_S3_SECRET_KEY:?falta BACKUP_S3_SECRET_KEY en $STACK_DIR/.env}"
: "${BACKUP_S3_BUCKET:?falta BACKUP_S3_BUCKET en $STACK_DIR/.env}"
BACKUP_S3_ENDPOINT="${BACKUP_S3_ENDPOINT:-https://nyc3.digitaloceanspaces.com}"

WORK_DIR="/var/lib/pg-backup/$STACK"
STATUS_DIR="/var/lib/pg-backup/status"
mkdir -p "$WORK_DIR" "$STATUS_DIR"

AWS_IMAGE="amazon/aws-cli:2.22.35"

# s3 <args...>: aws s3 dentro de un contenedor, con las keys por variables de entorno
s3() {
  docker run --rm -i --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -e AWS_ACCESS_KEY_ID="$BACKUP_S3_ACCESS_KEY" \
    -e AWS_SECRET_ACCESS_KEY="$BACKUP_S3_SECRET_KEY" \
    -e AWS_DEFAULT_REGION=us-east-1 \
    -v "$WORK_DIR":/data \
    "$AWS_IMAGE" --endpoint-url "$BACKUP_S3_ENDPOINT" s3 "$@"
}

log() { echo "[$(date -u +%FT%TZ)] [$STACK] $*"; }

# push_kuma <url> <status up|down> <msg>: heartbeat a Uptime Kuma (opcional)
push_kuma() {
  local url="${1:-}" status="$2" msg="$3"
  [ -n "$url" ] || return 0
  curl -fsS -m 10 -G "$url" --data-urlencode "status=$status" --data-urlencode "msg=$msg" >/dev/null || true
}
