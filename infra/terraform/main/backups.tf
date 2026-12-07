# Keys de Spaces para los backups: una por droplet, con acceso SOLO al bucket de backups.
# Un droplet comprometido no puede tocar el tfstate ni la media.
# El secret queda en el state de Terraform (bucket privado y versionado) y sale
# como output sensible para copiarlo al .env de cada stack.

resource "digitalocean_spaces_key" "backups_platform" {
  name = "backups-platform"

  grant {
    bucket     = digitalocean_spaces_bucket.backups.name
    permission = "readwrite"
  }
}

resource "digitalocean_spaces_key" "backups_deco" {
  name = "backups-deco"

  grant {
    bucket     = digitalocean_spaces_bucket.backups.name
    permission = "readwrite"
  }
}

output "backups_bucket" {
  value = digitalocean_spaces_bucket.backups.name
}

output "backups_platform_access_key" {
  value     = digitalocean_spaces_key.backups_platform.access_key
  sensitive = true
}

output "backups_platform_secret_key" {
  value     = digitalocean_spaces_key.backups_platform.secret_key
  sensitive = true
}

output "backups_deco_access_key" {
  value     = digitalocean_spaces_key.backups_deco.access_key
  sensitive = true
}

output "backups_deco_secret_key" {
  value     = digitalocean_spaces_key.backups_deco.secret_key
  sensitive = true
}
