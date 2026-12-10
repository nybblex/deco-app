#!/usr/bin/env bash
# Token de Hatchet para el stack local: levanta Hatchet Lite (profile `hatchet` de compose.dev.yml)
# si hace falta, crea un token del tenant por defecto y lo escribe como HATCHET_CLIENT_TOKEN en
# `.env` de la raíz (gitignoreado; compose lo lee solo). No lo imprime.
#
# Uso: ./scripts/dev-hatchet-token.sh
# Respeta COMPOSE_PROJECT_NAME y los DECO_*_PORT del entorno, como compose.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
DC=(docker compose -f compose.dev.yml --profile hatchet)
ENV_FILE="$ROOT/.env"
# Tenant que crea Hatchet Lite al arrancar (el del usuario admin@example.com).
TENANT_ID=707d0855-80ab-4e1f-a156-f1c4546cbf52
PORT="${DECO_HATCHET_PORT:-8888}"

"${DC[@]}" up -d hatchet-lite >/dev/null
printf 'Esperando a Hatchet Lite en :%s' "$PORT"
for _ in $(seq 1 90); do
  if curl -fsS "http://127.0.0.1:$PORT/api/ready" >/dev/null 2>&1; then break; fi
  printf .; sleep 2
done
echo
curl -fsS "http://127.0.0.1:$PORT/api/ready" >/dev/null || { echo "Hatchet Lite no respondió en :$PORT" >&2; exit 1; }

token="$("${DC[@]}" exec -T hatchet-lite /hatchet-admin token create --config /config --tenant-id "$TENANT_ID" \
  | tr -d '\r' | grep -E '^ey[A-Za-z0-9_.-]+$' | tail -1)"
[ -n "$token" ] || { echo "No pude crear el token (hatchet-admin token create)" >&2; exit 1; }

touch "$ENV_FILE"
chmod 600 "$ENV_FILE"
tmp="$(mktemp)"
grep -v '^HATCHET_CLIENT_TOKEN=' "$ENV_FILE" > "$tmp" || true
printf 'HATCHET_CLIENT_TOKEN=%s\n' "$token" >> "$tmp"
cat "$tmp" > "$ENV_FILE"
rm -f "$tmp"
unset token

echo "HATCHET_CLIENT_TOKEN escrito en $ENV_FILE (no se muestra)."
echo "Ahora: docker compose -f compose.dev.yml --profile hatchet --profile worker up -d --build"
