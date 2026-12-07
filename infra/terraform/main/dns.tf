# Las zonas se crean en DigitalOcean DNS. La delegación (registros NS en
# Namecheap o en la zona padre) es un paso manual, una sola vez:
#   ns1.digitalocean.com, ns2.digitalocean.com, ns3.digitalocean.com

resource "digitalocean_domain" "app" {
  name = var.app_domain
}

resource "digitalocean_domain" "platform" {
  name = var.platform_domain
}

# --- App: apex + wildcard para tenants (tenant.app_domain) ---

resource "digitalocean_record" "app_apex" {
  domain = digitalocean_domain.app.id
  type   = "A"
  name   = "@"
  value  = digitalocean_droplet.deco.ipv4_address
  ttl    = 300
}

resource "digitalocean_record" "app_wildcard" {
  domain = digitalocean_domain.app.id
  type   = "A"
  name   = "*"
  value  = digitalocean_droplet.deco.ipv4_address
  ttl    = 300
}

# --- App, ambiente de test: test.app_domain + *.test.app_domain ---

resource "digitalocean_record" "app_test" {
  domain = digitalocean_domain.app.id
  type   = "A"
  name   = "test"
  value  = digitalocean_droplet.deco_test.ipv4_address
  ttl    = 300
}

resource "digitalocean_record" "app_test_wildcard" {
  domain = digitalocean_domain.app.id
  type   = "A"
  name   = "*.test"
  value  = digitalocean_droplet.deco_test.ipv4_address
  ttl    = 300
}

# --- Plataforma ---

resource "digitalocean_record" "hatchet" {
  domain = digitalocean_domain.platform.id
  type   = "A"
  name   = "hatchet"
  value  = digitalocean_droplet.platform.ipv4_address
  ttl    = 300
}

resource "digitalocean_record" "status" {
  domain = digitalocean_domain.platform.id
  type   = "A"
  name   = "status"
  value  = digitalocean_droplet.platform.ipv4_address
  ttl    = 300
}

# gRPC de Hatchet: nombre público que resuelve a la IP privada de la VPC.
# El certificado sale por DNS-01, así que no hace falta exponerlo.
resource "digitalocean_record" "grpc" {
  domain = digitalocean_domain.platform.id
  type   = "A"
  name   = "grpc"
  value  = digitalocean_droplet.platform.ipv4_address_private
  ttl    = 300
}
