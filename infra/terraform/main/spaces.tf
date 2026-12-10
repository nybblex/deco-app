# Backups de todas las bases (prefijo por app). Retención por lifecycle.
resource "digitalocean_spaces_bucket" "backups" {
  name   = "${var.name_prefix}-infra-backups"
  region = var.spaces_region
  acl    = "private"

  lifecycle_rule {
    id      = "deco-14d"
    enabled = true
    prefix  = "deco/"
    expiration {
      days = 14
    }
  }

  lifecycle_rule {
    id      = "platform-14d"
    enabled = true
    prefix  = "platform/"
    expiration {
      days = 14
    }
  }

  lifecycle {
    prevent_destroy = true
  }
}

# Imágenes de catálogo de Deco Eventos (prod). Privado: se sirve con URLs firmadas.
# El de test, la CORS y las keys de los dos están en media.tf.
resource "digitalocean_spaces_bucket" "deco_media" {
  name   = "${var.name_prefix}-deco-media"
  region = var.spaces_region
  acl    = "private"

  lifecycle {
    prevent_destroy = true
  }
}
