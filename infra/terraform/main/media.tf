# Fotos del catálogo de Deco: un bucket por ambiente, cada uno con su key.
#
# - prod: autoflex-deco-media (spaces.tf); test: autoflex-deco-media-test.
# - Las grants de las keys de Spaces son por bucket, no por prefijo: con buckets separados, la
#   key de test no puede tocar las fotos de prod (y al revés). checks/media.sh lo verifica.
# - Privados: la API devuelve URLs firmadas. El navegador sube directo al bucket con un PUT
#   firmado y lee con GET firmados: de ahí la CORS.
# - Los secrets quedan en el state (bucket privado y versionado) y salen como outputs sensibles;
#   infra/scripts/write-media-env.sh los escribe en el .env de cada ambiente sin mostrarlos.

locals {
  media_cors = {
    prod = ["https://${var.app_domain}", "https://*.${var.app_domain}"]
    # localhost:5173: la console de Vite contra el ambiente de test.
    test = ["https://test.${var.app_domain}", "https://*.test.${var.app_domain}", "http://localhost:5173"]
  }
}

resource "digitalocean_spaces_bucket" "deco_media_test" {
  name   = "${var.name_prefix}-deco-media-test"
  region = var.spaces_region
  acl    = "private"

  lifecycle {
    prevent_destroy = true
  }
}

resource "digitalocean_spaces_bucket_cors_configuration" "deco_media" {
  bucket = digitalocean_spaces_bucket.deco_media.id
  region = var.spaces_region

  cors_rule {
    allowed_methods = ["PUT", "GET", "HEAD"]
    allowed_origins = local.media_cors.prod
    allowed_headers = ["Content-Type"]
    expose_headers  = ["ETag"]
    max_age_seconds = 3600
  }
}

resource "digitalocean_spaces_bucket_cors_configuration" "deco_media_test" {
  bucket = digitalocean_spaces_bucket.deco_media_test.id
  region = var.spaces_region

  cors_rule {
    allowed_methods = ["PUT", "GET", "HEAD"]
    allowed_origins = local.media_cors.test
    allowed_headers = ["Content-Type"]
    expose_headers  = ["ETag"]
    max_age_seconds = 3600
  }
}

resource "digitalocean_spaces_key" "media_deco" {
  name = "media-deco"

  grant {
    bucket     = digitalocean_spaces_bucket.deco_media.name
    permission = "readwrite"
  }
}

resource "digitalocean_spaces_key" "media_deco_test" {
  name = "media-deco-test"

  grant {
    bucket     = digitalocean_spaces_bucket.deco_media_test.name
    permission = "readwrite"
  }
}

output "media" {
  description = "Bucket de fotos y orígenes con CORS por ambiente (las keys: outputs media_*_key)"
  value = {
    prod = { bucket = digitalocean_spaces_bucket.deco_media.name, cors = local.media_cors.prod }
    test = { bucket = digitalocean_spaces_bucket.deco_media_test.name, cors = local.media_cors.test }
  }
}

output "media_prod_access_key" {
  value     = digitalocean_spaces_key.media_deco.access_key
  sensitive = true
}

output "media_prod_secret_key" {
  value     = digitalocean_spaces_key.media_deco.secret_key
  sensitive = true
}

output "media_test_access_key" {
  value     = digitalocean_spaces_key.media_deco_test.access_key
  sensitive = true
}

output "media_test_secret_key" {
  value     = digitalocean_spaces_key.media_deco_test.secret_key
  sensitive = true
}
