# Proyectos de DO para separar costos en la factura.
# Un recurso pertenece a un solo proyecto.

resource "digitalocean_project" "platform" {
  name        = "platform"
  description = "Infra compartida entre apps: Hatchet, monitoreo, backups"
  purpose     = "Service or API"
  environment = "Production"

  resources = [
    digitalocean_droplet.platform.urn,
    digitalocean_domain.platform.urn,
    digitalocean_spaces_bucket.backups.urn,
  ]
}

resource "digitalocean_project" "deco" {
  name        = "deco-eventos"
  description = "App Deco Eventos"
  purpose     = "Web Application"
  environment = "Production"

  resources = [
    digitalocean_droplet.deco.urn,
    digitalocean_droplet.deco_test.urn,
    digitalocean_domain.app.urn,
    digitalocean_spaces_bucket.deco_media.urn,
  ]
}
