# Caddy con el plugin DNS de DigitalOcean (certificados por DNS-01).
# Lo usan plataforma (gRPC de Hatchet en la IP privada) y Deco (wildcard de tenants).
# Versiones fijadas (ver "Versiones de imágenes" en infra/README.md). El plugin va por
# pseudo-versión de Go: sin ella, xcaddy baja el último commit en cada build.
ARG CADDY_VERSION=2.11.9
ARG CADDY_DNS_DO_VERSION=v0.0.0-20250606074528-04bde2867106

FROM caddy:${CADDY_VERSION}-builder AS builder
ARG CADDY_DNS_DO_VERSION
RUN xcaddy build --with github.com/caddy-dns/digitalocean@${CADDY_DNS_DO_VERSION}

FROM caddy:${CADDY_VERSION}
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
