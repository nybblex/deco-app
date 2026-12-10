#!/usr/bin/env bash
# Construye las imágenes de Deco para los droplets (linux/amd64) y las sube a GHCR:
#   ghcr.io/nybblex/deco-backend:<sha>   (backend/: api, worker, migrate)
#   ghcr.io/nybblex/deco-web:<sha>       (web/: la console en /console)
# Mismo tag = sha corto de HEAD para las dos. Si una ya existe en GHCR no se reconstruye: la
# misma imagen va primero a test y después a prod.
#
# Uso: ./infra/scripts/build-images.sh        (imprime el sha al final)
# Requiere: árbol limpio y `docker login ghcr.io` con un token con write:packages.
#
# Entorno (CI):
#   IMAGE_TAG=<sha corto>   tag a usar en vez de `git rev-parse --short=7 HEAD`
#   SKIP_CLEAN_CHECK=1      no exige árbol limpio (el checkout del runner es el commit exacto)
#   GITHUB_ACTIONS=true     cache de capas en GitHub Actions (type=gha, un scope por imagen)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

if [ "${SKIP_CLEAN_CHECK:-0}" != 1 ] && [ -n "$(git status --porcelain)" ]; then
  echo "El árbol tiene cambios sin commitear: las imágenes tienen que salir de un commit exacto." >&2
  git status --short >&2
  exit 1
fi

SHA="${IMAGE_TAG:-$(git rev-parse --short=7 HEAD)}"
if ! [[ "$SHA" =~ ^[0-9a-f]{7,40}$ ]]; then
  echo "Tag inválido: '$SHA' (tiene que ser un sha de git)" >&2
  exit 1
fi

# build <repo> <contexto> [build-args...]
build() {
  local repo="$1" context="$2"; shift 2
  local image="$repo:$SHA" name="${repo##*/}"
  local cache_args=()
  if [ "${GITHUB_ACTIONS:-}" = true ]; then
    cache_args=(--cache-from "type=gha,scope=$name" --cache-to "type=gha,mode=max,scope=$name")
  fi
  if docker buildx imagetools inspect "$image" >/dev/null 2>&1; then
    echo "== $image ya existe en GHCR: no se reconstruye"
  else
    echo "== Build y push de $image (linux/amd64)"
    docker buildx build \
      --platform linux/amd64 \
      "$@" \
      ${cache_args[@]+"${cache_args[@]}"} \
      -t "$image" \
      --push \
      "$context"
  fi
}

build ghcr.io/nybblex/deco-backend backend --build-arg APP_VERSION="$SHA"
build ghcr.io/nybblex/deco-web web

echo
echo "Imágenes: ghcr.io/nybblex/deco-backend:$SHA y ghcr.io/nybblex/deco-web:$SHA"
echo "Siguiente: ./infra/scripts/deploy.sh test $SHA"
