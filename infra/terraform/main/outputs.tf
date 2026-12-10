output "platform_ipv4" {
  value = digitalocean_droplet.platform.ipv4_address
}

output "platform_private_ipv4" {
  value = digitalocean_droplet.platform.ipv4_address_private
}

output "deco_ipv4" {
  value = digitalocean_droplet.deco.ipv4_address
}

output "deco_private_ipv4" {
  value = digitalocean_droplet.deco.ipv4_address_private
}

output "deco_test_ipv4" {
  value = digitalocean_droplet.deco_test.ipv4_address
}

output "deco_test_private_ipv4" {
  value = digitalocean_droplet.deco_test.ipv4_address_private
}

output "spaces_endpoint" {
  value = "https://${var.spaces_region}.digitaloceanspaces.com"
}

output "buckets" {
  value = {
    backups         = digitalocean_spaces_bucket.backups.name
    deco_media      = digitalocean_spaces_bucket.deco_media.name
    deco_media_test = digitalocean_spaces_bucket.deco_media_test.name
  }
}

output "hatchet_grpc_address" {
  description = "Valor para SERVER_GRPC_BROADCAST_ADDRESS y HATCHET_CLIENT_HOST_PORT"
  value       = "grpc.${var.platform_domain}:7443"
}

output "ssh" {
  value = {
    platform  = "ssh deploy@${digitalocean_droplet.platform.ipv4_address}"
    deco      = "ssh deploy@${digitalocean_droplet.deco.ipv4_address}"
    deco-test = "ssh deploy@${digitalocean_droplet.deco_test.ipv4_address}"
  }
}

output "nameservers" {
  description = "Delegar las zonas a estos NS (paso manual en el registrador o zona padre)"
  value       = ["ns1.digitalocean.com", "ns2.digitalocean.com", "ns3.digitalocean.com"]
}
