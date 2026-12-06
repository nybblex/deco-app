# Caddy con el plugin DNS de DigitalOcean (certificados por DNS-01).
# Lo usan plataforma (gRPC de Hatchet en la IP privada) y Deco (wildcard de tenants).
ARG CADDY_VERSION=2

FROM caddy:${CADDY_VERSION}-builder AS builder
RUN xcaddy build --with github.com/caddy-dns/digitalocean

FROM caddy:${CADDY_VERSION}
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
