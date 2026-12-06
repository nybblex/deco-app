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

# Imágenes de catálogo de Deco Eventos. Privado: se sirve con URLs firmadas.
resource "digitalocean_spaces_bucket" "deco_media" {
  name   = "${var.name_prefix}-deco-media"
  region = var.spaces_region
  acl    = "private"

  lifecycle {
    prevent_destroy = true
  }
}

# Subida directa desde el navegador con URL firmada (PUT) y lectura (GET).
resource "digitalocean_spaces_bucket_cors_configuration" "deco_media" {
  count  = length(var.media_cors_origins) > 0 ? 1 : 0
  bucket = digitalocean_spaces_bucket.deco_media.id
  region = var.spaces_region

  cors_rule {
    allowed_methods = ["GET", "PUT", "HEAD"]
    allowed_origins = var.media_cors_origins
    allowed_headers = ["*"]
    max_age_seconds = 3600
  }
}
