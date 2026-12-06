terraform {
  required_version = ">= 1.6"

  required_providers {
    digitalocean = {
      source  = "digitalocean/digitalocean"
      version = "~> 2.40"
    }
  }

  # Configuración parcial: los valores van en backend.hcl (ver backend.hcl.example).
  # Credenciales del backend: AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY = keys de Spaces.
  backend "s3" {}
}

# Lee DIGITALOCEAN_TOKEN, SPACES_ACCESS_KEY_ID y SPACES_SECRET_ACCESS_KEY del entorno.
provider "digitalocean" {}
