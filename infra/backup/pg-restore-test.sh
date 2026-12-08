#!/usr/bin/env bash
# Prueba de restore: baja el último backup, lo restaura en un Postgres temporal y lo valida.
# Uso (en el droplet): /srv/backup/pg-restore-test.sh <deco|platform>
# Lo corre el timer pg-restore-test@<stack>.timer los días 1 y 15 de cada mes.

. /srv/backup/lib.sh "$1"

IMAGE="pgvector/pgvector:0.8.7-pg16-bookworm"
NAME="pg-restore-test-$STACK"

fail() {
  log "FAIL: $*"
  echo "$(date -u +%FT%TZ) FAIL $*" > "$STATUS_DIR/$STACK-restore"
  push_kuma "${RESTORE_PUSH_URL:-}" down "$*"
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  exit 1
}
trap 'fail "error en la línea $LINENO"' ERR

log "buscando el último backup en $BACKUP_PREFIX/"
LATEST=$(s3 ls "s3://$BACKUP_S3_BUCKET/$BACKUP_PREFIX/" | awk '{print $4}' | grep '\.dump$' | sort | tail -1)
[ -n "$LATEST" ] || fail "no hay backups en $BACKUP_PREFIX/"

s3 cp "s3://$BACKUP_S3_BUCKET/$BACKUP_PREFIX/$LATEST" "/data/restore-test.pgdump" --only-show-errors
s3 cp "s3://$BACKUP_S3_BUCKET/$BACKUP_PREFIX/$LATEST.sha256" "/data/restore-test.pgdump.sha256" --only-show-errors
[ "$(sha256sum "$WORK_DIR/restore-test.pgdump" | awk '{print $1}')" = "$(cat "$WORK_DIR/restore-test.pgdump.sha256")" ] \
  || fail "checksum distinto en $LATEST"
log "checksum OK ($LATEST)"

docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" -e POSTGRES_PASSWORD="$(openssl rand -hex 16)" \
  -e POSTGRES_DB=restore --memory 512m -v "$WORK_DIR":/data:ro "$IMAGE" >/dev/null
for _ in $(seq 1 30); do
  docker exec "$NAME" pg_isready -U postgres -d restore >/dev/null 2>&1 && break
  sleep 2
done

# Sin owners ni grants: en el temporal no existen los roles de la app.
docker exec "$NAME" pg_restore -U postgres -d restore --no-owner --no-privileges \
  --exit-on-error /data/restore-test.pgdump || fail "pg_restore falló"

q() { docker exec "$NAME" psql -X -U postgres -d restore -Atc "$1"; }

TABLES=$(q "select count(*) from pg_tables where schemaname not in ('pg_catalog','information_schema')")
[ "$TABLES" -gt 0 ] || fail "el restore no tiene tablas"

VERSION=$(q "select to_regclass('platform.alembic_version') is not null" )
if [ "$VERSION" = "t" ]; then
  VERSION=$(q "select version_num from platform.alembic_version")
  # Toda tabla con tenant_id tiene que tener RLS activado y forzado
  NO_RLS=$(q "select string_agg(n.nspname||'.'||c.relname, ', ')
              from pg_class c join pg_namespace n on n.oid = c.relnamespace
              where c.relkind = 'r'
                and exists (select 1 from pg_attribute a where a.attrelid = c.oid and a.attname = 'tenant_id' and not a.attisdropped)
                and not (c.relrowsecurity and c.relforcerowsecurity)")
  [ -z "$NO_RLS" ] || fail "tablas con tenant_id sin RLS: $NO_RLS"
  DETAIL="alembic $VERSION"
else
  DETAIL="sin alembic"
fi

docker rm -f "$NAME" >/dev/null
rm -f "$WORK_DIR/restore-test.pgdump" "$WORK_DIR/restore-test.pgdump.sha256"

MSG="$LATEST: $TABLES tablas, $DETAIL"
echo "$(date -u +%FT%TZ) OK $MSG" > "$STATUS_DIR/$STACK-restore"
push_kuma "${RESTORE_PUSH_URL:-}" up "$MSG"
log "OK $MSG"
