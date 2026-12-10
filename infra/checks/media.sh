#!/usr/bin/env bash
# Chequeo de las fotos del catálogo en un ambiente:
#   - el bucket existe y tiene la CORS de Terraform (con las keys de infra.env);
#   - preflight CORS: el origen del ambiente pasa, uno ajeno no;
#   - la key del ambiente (MEDIA_S3_* del .env local) escribe y borra en su bucket y NO en el
#     del otro ambiente;
#   - el .env del droplet tiene las 5 MEDIA_S3_* (sin mostrarlas).
# Ningún secreto se imprime: viajan a aws-cli por variables de entorno (`docker run -e VAR`).
#
# Uso: ./infra/checks/media.sh <prod|test>
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"
fails=0

ok()   { printf '  \033[32mOK\033[0m   %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$1"; fails=$((fails + 1)); }

AWS_IMAGE=amazon/aws-cli:2.22.35  # = backup/lib.sh
TF="terraform -chdir=$ROOT/infra/terraform/main"
OTHER=$([ "$DECO_ENV" = prod ] && echo test || echo prod)

if [ -z "${AWS_ACCESS_KEY_ID:-}" ] && [ -f "$HOME/.config/deco/infra.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$HOME/.config/deco/infra.env" >/dev/null 2>&1
  set +a
fi
ENDPOINT="$($TF output -raw spaces_endpoint 2>/dev/null)"
MEDIA_JSON="$($TF output -json media 2>/dev/null)"
if [ -z "$ENDPOINT" ] || [ -z "$MEDIA_JSON" ]; then
  echo "No pude leer los outputs de Terraform (spaces_endpoint, media). ¿Falta el apply de media.tf?" >&2
  exit 1
fi
media() { python3 -c "import json,sys; d=json.loads(sys.argv[1]); print($1)" "$MEDIA_JSON"; }
BUCKET="$(media "d['$DECO_ENV']['bucket']")"
OTHER_BUCKET="$(media "d['$OTHER']['bucket']")"
CORS_EXPECTED="$(media "' '.join(sorted(d['$DECO_ENV']['cors']))")"
ORIGIN="https://$APP_DOMAIN"

# aws-cli con las credenciales que ya están en el entorno de la subshell (no por argumentos).
aws_as() {  # aws_as <ACCESS_VAR> <SECRET_VAR> args...
  local ak="$1" sk="$2"; shift 2
  AWS_ACCESS_KEY_ID="${!ak}" AWS_SECRET_ACCESS_KEY="${!sk}" \
    docker run --rm -i -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_DEFAULT_REGION=us-east-1 \
    "$AWS_IMAGE" --endpoint-url "$ENDPOINT" "$@"
}

echo "== [$DECO_ENV] Bucket $BUCKET y CORS (keys de infra)"
if aws_as SPACES_ACCESS_KEY_ID SPACES_SECRET_ACCESS_KEY s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
  ok "existe $BUCKET"
else
  fail "no existe $BUCKET (o las keys de infra no lo ven)"
fi
cors="$(aws_as SPACES_ACCESS_KEY_ID SPACES_SECRET_ACCESS_KEY s3api get-bucket-cors --bucket "$BUCKET" 2>/dev/null)"
got="$(python3 -c "
import json,sys
try: rules=json.loads(sys.argv[1])['CORSRules']
except Exception: print('sin-cors'); sys.exit()
r=rules[0]
print(' '.join(sorted(r.get('AllowedOrigins',[]))), '|', ','.join(sorted(r.get('AllowedMethods',[]))), '|',
      ','.join(r.get('AllowedHeaders',[])), '|', ','.join(r.get('ExposeHeaders',[])), '|', r.get('MaxAgeSeconds'))
" "${cors:-}")"
want="$CORS_EXPECTED | GET,HEAD,PUT | Content-Type | ETag | 3600"
if [ "$got" = "$want" ]; then ok "CORS: $got"; else fail "CORS: '$got' (esperada '$want')"; fi

echo "== [$DECO_ENV] Preflight CORS"
preflight() {  # preflight <origin> → valor de Access-Control-Allow-Origin (o vacío)
  curl -s -o /dev/null -D - -X OPTIONS "$ENDPOINT/$BUCKET/checks/preflight" \
    -H "Origin: $1" -H "Access-Control-Request-Method: PUT" -H "Access-Control-Request-Headers: content-type" \
    | tr -d '\r' | sed -n 's/^[Aa]ccess-[Cc]ontrol-[Aa]llow-[Oo]rigin: //p'
}
acao="$(preflight "$ORIGIN")"
if [ "$acao" = "$ORIGIN" ] || [ "$acao" = "*" ]; then ok "PUT desde $ORIGIN permitido"; else fail "PUT desde $ORIGIN: Access-Control-Allow-Origin='$acao'"; fi
acao="$(preflight "https://evil.example")"
if [ -z "$acao" ]; then ok "PUT desde https://evil.example rechazado"; else fail "PUT desde https://evil.example permitido ('$acao')"; fi

echo "== [$DECO_ENV] Key del ambiente (MEDIA_S3_* de $ENV_FILE)"
(
  # Solo las MEDIA_S3_* del .env, sin ejecutar el resto del archivo.
  while IFS='=' read -r k v; do
    export "$k=$v"
  done < <(grep -E '^MEDIA_S3_(ACCESS_KEY_ID|SECRET_ACCESS_KEY|BUCKET)=' "$ENV_FILE")
  if [ -z "${MEDIA_S3_ACCESS_KEY_ID:-}" ] || [ -z "${MEDIA_S3_SECRET_ACCESS_KEY:-}" ]; then
    echo "  FAIL faltan MEDIA_S3_* en $ENV_FILE (./infra/scripts/write-media-env.sh $DECO_ENV)"; exit 1
  fi
  rc=0
  [ "${MEDIA_S3_BUCKET:-}" = "$BUCKET" ] && echo "  OK   MEDIA_S3_BUCKET=$BUCKET" \
    || { echo "  FAIL MEDIA_S3_BUCKET='${MEDIA_S3_BUCKET:-}' (esperado $BUCKET)"; rc=1; }
  key="checks/media-check-$(date -u +%Y%m%dT%H%M%SZ)"
  if echo ok | aws_as MEDIA_S3_ACCESS_KEY_ID MEDIA_S3_SECRET_ACCESS_KEY s3 cp - "s3://$BUCKET/$key" >/dev/null 2>&1 \
    && aws_as MEDIA_S3_ACCESS_KEY_ID MEDIA_S3_SECRET_ACCESS_KEY s3 rm "s3://$BUCKET/$key" >/dev/null 2>&1; then
    echo "  OK   escribe y borra en $BUCKET"
  else
    echo "  FAIL no puede escribir/borrar en $BUCKET"; rc=1
  fi
  if ! out="$(echo no | aws_as MEDIA_S3_ACCESS_KEY_ID MEDIA_S3_SECRET_ACCESS_KEY s3 cp - "s3://$OTHER_BUCKET/$key" 2>&1)" \
    && grep -q "AccessDenied" <<< "$out"; then
    echo "  OK   NO puede escribir en $OTHER_BUCKET (AccessDenied)"
  else
    echo "  FAIL escribió (o falló por otra cosa) en $OTHER_BUCKET: $(grep -o 'An error occurred ([A-Za-z]*)' <<< "$out")"
    aws_as SPACES_ACCESS_KEY_ID SPACES_SECRET_ACCESS_KEY s3 rm "s3://$OTHER_BUCKET/$key" >/dev/null 2>&1
    rc=1
  fi
  exit $rc
) || fails=$((fails + 1))

echo "== [$DECO_ENV] .env del droplet ($HOST)"
n=$(ssh deploy@"$HOST" "grep -cE '^MEDIA_S3_(ENDPOINT|REGION|BUCKET|ACCESS_KEY_ID|SECRET_ACCESS_KEY)=.+' /srv/deco/.env" 2>/dev/null)
if [ "$n" = 5 ]; then ok "/srv/deco/.env tiene las 5 MEDIA_S3_*"; else fail "/srv/deco/.env tiene ${n:-0}/5 MEDIA_S3_* (push-deco.sh $DECO_ENV)"; fi

echo
if [ "$fails" -eq 0 ]; then echo "Todo OK"; else echo "$fails chequeo(s) fallaron"; exit 1; fi
