#!/usr/bin/env bash
# Escribe MEDIA_S3_* (fotos del catálogo) en el .env local de un ambiente, a partir de los outputs
# de Terraform (media.tf). No imprime ningún valor: los secretos van de terraform al archivo por
# variables de entorno de un proceso hijo, nunca por argumentos ni por la salida.
#
# Uso: ./infra/scripts/write-media-env.sh <prod|test>
# Después: ./infra/scripts/push-deco.sh <env> y deploy.sh <env> <sha actual> (api y worker leen
# MEDIA_S3_* al arrancar). Ver infra/README.md, "Fotos del catálogo".
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"
[ -f "$ENV_FILE" ] || { echo "Falta $ENV_FILE" >&2; exit 1; }

TF="terraform -chdir=$ROOT/infra/terraform/main"
(
  if [ -z "${AWS_ACCESS_KEY_ID:-}" ] && [ -f "$HOME/.config/deco/infra.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "$HOME/.config/deco/infra.env" >/dev/null 2>&1
    set +a
  fi
  MEDIA_S3_ENDPOINT="$($TF output -raw spaces_endpoint)"
  MEDIA_S3_BUCKET="$($TF output -json media | python3 -c "import json,sys; print(json.load(sys.stdin)['$DECO_ENV']['bucket'])")"
  MEDIA_S3_ACCESS_KEY_ID="$($TF output -raw "media_${DECO_ENV}_access_key")"
  MEDIA_S3_SECRET_ACCESS_KEY="$($TF output -raw "media_${DECO_ENV}_secret_key")"
  MEDIA_S3_REGION="$($TF output -raw spaces_endpoint | sed -E 's#https://([a-z0-9]+)\..*#\1#')"
  for v in MEDIA_S3_ENDPOINT MEDIA_S3_BUCKET MEDIA_S3_ACCESS_KEY_ID MEDIA_S3_SECRET_ACCESS_KEY MEDIA_S3_REGION; do
    [ -n "${!v}" ] || { echo "terraform no devolvió $v (¿falta el apply de media.tf?)" >&2; exit 1; }
  done
  export MEDIA_S3_ENDPOINT MEDIA_S3_BUCKET MEDIA_S3_ACCESS_KEY_ID MEDIA_S3_SECRET_ACCESS_KEY MEDIA_S3_REGION
  ENV_FILE="$ENV_FILE" python3 - <<'PY'
import os
keys = ["MEDIA_S3_ENDPOINT", "MEDIA_S3_REGION", "MEDIA_S3_BUCKET", "MEDIA_S3_ACCESS_KEY_ID", "MEDIA_S3_SECRET_ACCESS_KEY"]
path = os.environ["ENV_FILE"]
comment = "# Fotos del catálogo (las escribe infra/scripts/write-media-env.sh)"
lines = [line for line in open(path).read().splitlines() if line.split("=", 1)[0] not in keys and line != comment]
while lines and not lines[-1].strip():
    lines.pop()
lines += ["", comment, *(f"{k}={os.environ[k]}" for k in keys)]
fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
os.write(fd, ("\n".join(lines) + "\n").encode())
os.close(fd)
os.chmod(path, 0o600)
PY
)
echo "[$DECO_ENV] MEDIA_S3_* escritas en $ENV_FILE (valores no mostrados)."
echo "Siguiente: ./infra/scripts/push-deco.sh $DECO_ENV && ./infra/scripts/deploy.sh $DECO_ENV <sha actual>"
