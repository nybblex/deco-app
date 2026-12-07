#!/usr/bin/env bash
# Backup de una base: pg_dump -Fc → verificación → Spaces.
# Uso (en el droplet): /srv/backup/pg-backup.sh <deco|platform>
# Lo corre el timer pg-backup@<stack>.timer todos los días.

. /srv/backup/lib.sh "$1"

TS="$(date -u +%Y-%m-%dT%H-%M-%SZ)"
FILE="$PG_DB-$TS.dump"
DEST="s3://$BACKUP_S3_BUCKET/$BACKUP_PREFIX/$FILE"

fail() {
  log "FAIL: $*"
  echo "$(date -u +%FT%TZ) FAIL $*" > "$STATUS_DIR/$STACK-backup"
  push_kuma "${BACKUP_PUSH_URL:-}" down "$*"
  exit 1
}
trap 'fail "error en la línea $LINENO"' ERR

log "pg_dump de $PG_DB"
docker compose --project-directory "$STACK_DIR" exec -T "$PG_SERVICE" \
  pg_dump -U "$PG_USER" -d "$PG_DB" -Fc -Z 6 > "$WORK_DIR/$FILE"

SIZE=$(stat -c %s "$WORK_DIR/$FILE")
[ "$SIZE" -gt 0 ] || fail "dump vacío"

# El archivo se puede leer (catálogo completo)
docker compose --project-directory "$STACK_DIR" exec -T "$PG_SERVICE" \
  pg_restore --list < "$WORK_DIR/$FILE" > /dev/null || fail "pg_restore --list falló"

sha256sum "$WORK_DIR/$FILE" | awk '{print $1}' > "$WORK_DIR/$FILE.sha256"

log "subiendo a $DEST ($SIZE bytes)"
s3 cp "/data/$FILE" "$DEST" --only-show-errors
s3 cp "/data/$FILE.sha256" "$DEST.sha256" --only-show-errors

# Local: quedan solo los 2 últimos
ls -1t "$WORK_DIR"/*.dump 2>/dev/null | tail -n +3 | while read -r f; do rm -f "$f" "$f.sha256"; done

echo "$(date -u +%FT%TZ) OK $FILE $SIZE" > "$STATUS_DIR/$STACK-backup"
push_kuma "${BACKUP_PUSH_URL:-}" up "$FILE $SIZE bytes"
log "OK $FILE"
