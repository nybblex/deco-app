# Alertas nativas de DigitalOcean (gratis, requieren monitoring = true).
# También son el chequeo externo del droplet de plataforma: si se cae,
# Uptime Kuma se cae con él.

locals {
  droplet_ids = [
    digitalocean_droplet.platform.id,
    digitalocean_droplet.deco.id,
  ]

  alert_rules = {
    cpu = {
      type        = "v1/insights/droplet/cpu"
      value       = 90
      window      = "10m"
      description = "CPU > 90% por 10 min"
    }
    memory = {
      type        = "v1/insights/droplet/memory_utilization_percent"
      value       = 90
      window      = "5m"
      description = "Memoria > 90% por 5 min"
    }
    disk = {
      type        = "v1/insights/droplet/disk_utilization_percent"
      value       = 80
      window      = "5m"
      description = "Disco > 80%"
    }
  }
}

resource "digitalocean_monitor_alert" "droplets" {
  for_each = local.alert_rules

  alerts {
    email = [var.alert_email]
  }

  type        = each.value.type
  compare     = "GreaterThan"
  value       = each.value.value
  window      = each.value.window
  entities    = local.droplet_ids
  enabled     = true
  description = each.value.description
}
