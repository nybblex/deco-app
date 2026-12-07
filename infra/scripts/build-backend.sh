#!/usr/bin/env bash
# Construye la imagen del backend para los droplets (linux/amd64) y la sube a GHCR.
# Tag = sha corto de HEAD. Si ya existe en GHCR no la reconstruye: la misma imagen
# va primero a test y después a prod.
#
# Uso: ./infra/scripts/build-backend.sh        (imprime el sha al final)
# Requiere: árbol limpio y `docker login ghcr.io` con un token con write:packages.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
REPO="ghcr.io/nybblex/deco-backend"
cd "$ROOT"

if [ -n "$(git status --porcelain)" ]; then
  echo "El árbol tiene cambios sin commitear: la imagen tiene que salir de un commit exacto." >&2
  git status --short >&2
  exit 1
fi

SHA="$(git rev-parse --short=7 HEAD)"
IMAGE="$REPO:$SHA"

if docker buildx imagetools inspect "$IMAGE" >/dev/null 2>&1; then
  echo "== $IMAGE ya existe en GHCR: no se reconstruye"
else
  echo "== Build y push de $IMAGE (linux/amd64)"
  docker buildx build \
    --platform linux/amd64 \
    --build-arg APP_VERSION="$SHA" \
    -t "$IMAGE" \
    --push \
    backend
fi

echo
echo "Imagen: $IMAGE"
echo "Siguiente: ./infra/scripts/deploy.sh test $SHA"
