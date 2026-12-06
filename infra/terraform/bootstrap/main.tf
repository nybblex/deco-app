# Bootstrap: crea SOLO el bucket donde vive el state de terraform/main.
# Se corre una vez, con state local (este state es trivial: si se pierde,
# se reimporta el bucket con `terraform import`).
#
# Credenciales por variables de entorno:
#   DIGITALOCEAN_TOKEN, SPACES_ACCESS_KEY_ID, SPACES_SECRET_ACCESS_KEY

terraform {
  required_version = ">= 1.6"
  required_providers {
    digitalocean = {
      source  = "digitalocean/digitalocean"
      version = "~> 2.40"
    }
  }
}

provider "digitalocean" {}

variable "name_prefix" {
  description = "Prefijo único para nombres de buckets (los nombres de Spaces son globales por región)"
  type        = string
}

variable "spaces_region" {
  description = "Región de Spaces (NYC2 no tiene Spaces)"
  type        = string
  default     = "nyc3"
}

resource "digitalocean_spaces_bucket" "tfstate" {
  name   = "${var.name_prefix}-tfstate"
  region = var.spaces_region
  acl    = "private"

  versioning {
    enabled = true
  }

  lifecycle {
    prevent_destroy = true
  }
}

output "state_bucket" {
  value = digitalocean_spaces_bucket.tfstate.name
}

output "state_endpoint" {
  value = "https://${var.spaces_region}.digitaloceanspaces.com"
}
