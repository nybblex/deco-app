resource "digitalocean_vpc" "main" {
  name     = "apps-${var.region}"
  region   = var.region
  ip_range = var.vpc_ip_range
}

resource "digitalocean_tag" "platform" {
  name = "platform"
}

resource "digitalocean_tag" "deco_app" {
  name = "deco-app"
}

# Droplets con este tag pueden hablar con el gRPC de Hatchet.
resource "digitalocean_tag" "hatchet_worker" {
  name = "hatchet-worker"
}
