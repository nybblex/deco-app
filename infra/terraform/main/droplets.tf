data "digitalocean_ssh_key" "admin" {
  for_each = toset(var.ssh_key_names)
  name     = each.value
}

locals {
  ssh_key_ids     = [for k in data.digitalocean_ssh_key.admin : k.id]
  ssh_public_keys = [for k in data.digitalocean_ssh_key.admin : k.public_key]
}

resource "digitalocean_droplet" "platform" {
  name       = "platform"
  image      = var.droplet_image
  region     = var.region
  size       = var.platform_size
  vpc_uuid   = digitalocean_vpc.main.id
  ssh_keys   = local.ssh_key_ids
  monitoring = true
  ipv6       = true
  tags       = [digitalocean_tag.platform.name]

  user_data = templatefile("${path.module}/../../cloud-init/base.yaml.tftpl", {
    hostname        = "platform"
    stack_dir       = "platform"
    ssh_public_keys = local.ssh_public_keys
  })

  lifecycle {
    # Cambiar cloud-init, claves o imagen NO recrea el droplet en producción.
    ignore_changes = [user_data, ssh_keys, image]
  }
}

resource "digitalocean_droplet" "deco" {
  name       = "deco-eventos"
  image      = var.droplet_image
  region     = var.region
  size       = var.deco_size
  vpc_uuid   = digitalocean_vpc.main.id
  ssh_keys   = local.ssh_key_ids
  monitoring = true
  ipv6       = true
  tags       = [digitalocean_tag.deco_app.name, digitalocean_tag.hatchet_worker.name]

  user_data = templatefile("${path.module}/../../cloud-init/base.yaml.tftpl", {
    hostname        = "deco-eventos"
    stack_dir       = "deco"
    ssh_public_keys = local.ssh_public_keys
  })

  lifecycle {
    ignore_changes = [user_data, ssh_keys, image]
  }
}

# Ambiente de TEST de Deco: mismo patrón que producción. Los tags le aplican el
# firewall de deco y el acceso al gRPC de Hatchet. Sin alertas ni backups.
resource "digitalocean_droplet" "deco_test" {
  name       = "deco-test"
  image      = var.droplet_image
  region     = var.region
  size       = var.deco_test_size
  vpc_uuid   = digitalocean_vpc.main.id
  ssh_keys   = local.ssh_key_ids
  monitoring = true
  ipv6       = true
  tags       = [digitalocean_tag.deco_app.name, digitalocean_tag.hatchet_worker.name]

  user_data = templatefile("${path.module}/../../cloud-init/base.yaml.tftpl", {
    hostname        = "deco-test"
    stack_dir       = "deco"
    ssh_public_keys = local.ssh_public_keys
  })

  lifecycle {
    ignore_changes = [user_data, ssh_keys, image]
  }
}
