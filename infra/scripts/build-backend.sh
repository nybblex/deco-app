#!/usr/bin/env bash
# Construye la imagen del backend para los droplets (linux/amd64) y la sube a GHCR.
# Tag = sha corto de HEAD. Si ya existe en GHCR no la reconstruye: la misma imagen
# va primero a test y después a prod.
#
# Uso: ./infra/scripts/build-backend.sh        (imprime el sha al final)
# Requiere: árbol limpio y `docker login ghcr.io` con un token con write:packages.
#
# Entorno (CI):
#   IMAGE_TAG=<sha corto>   tag a usar en vez de `git rev-parse --short=7 HEAD`
#   SKIP_CLEAN_CHECK=1      no exige árbol limpio (el checkout del runner es el commit exacto)
#   GITHUB_ACTIONS=true     cache de capas en GitHub Actions (type=gha)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
REPO="ghcr.io/nybblex/deco-backend"
cd "$ROOT"

if [ "${SKIP_CLEAN_CHECK:-0}" != 1 ] && [ -n "$(git status --porcelain)" ]; then
  echo "El árbol tiene cambios sin commitear: la imagen tiene que salir de un commit exacto." >&2
  git status --short >&2
  exit 1
fi

SHA="${IMAGE_TAG:-$(git rev-parse --short=7 HEAD)}"
if ! [[ "$SHA" =~ ^[0-9a-f]{7,40}$ ]]; then
  echo "Tag inválido: '$SHA' (tiene que ser un sha de git)" >&2
  exit 1
fi
IMAGE="$REPO:$SHA"

cache_args=()
if [ "${GITHUB_ACTIONS:-}" = true ]; then
  cache_args=(--cache-from type=gha --cache-to "type=gha,mode=max")
fi

if docker buildx imagetools inspect "$IMAGE" >/dev/null 2>&1; then
  echo "== $IMAGE ya existe en GHCR: no se reconstruye"
else
  echo "== Build y push de $IMAGE (linux/amd64)"
  docker buildx build \
    --platform linux/amd64 \
    --build-arg APP_VERSION="$SHA" \
    ${cache_args[@]+"${cache_args[@]}"} \
    -t "$IMAGE" \
    --push \
    backend
fi

echo
echo "Imagen: $IMAGE"
echo "Siguiente: ./infra/scripts/deploy.sh test $SHA"
