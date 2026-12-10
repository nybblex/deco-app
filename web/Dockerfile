# Console web (ghcr.io/nybblex/deco-web:<sha>): build con Node → servidor estático (Caddy).
# La app vive en /console (Vite `base`); en los droplets, el Caddy de Deco manda /console* acá.
# Versiones fijadas (ver "Versiones de imágenes" en infra/README.md).

FROM node:24.22.3-alpine AS build
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0 \
    PNPM_HOME=/pnpm
RUN corepack enable
WORKDIR /web
# Dependencias primero: esta capa se reusa mientras no cambie el lock.
COPY package.json pnpm-lock.yaml .npmrc ./
RUN --mount=type=cache,id=pnpm,target=/pnpm/store pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM caddy:2.11.9-alpine
# Vincula el paquete de GHCR con el repo (permisos y página del paquete).
LABEL org.opencontainers.image.source=https://github.com/nybblex/deco-app
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=build /web/dist /srv/console
# Sin TLS ni API de admin: solo archivos en :8080, detrás del Caddy de Deco.
USER 65534:65534
ENV XDG_CONFIG_HOME=/tmp/caddy-config XDG_DATA_HOME=/tmp/caddy-data
EXPOSE 8080
