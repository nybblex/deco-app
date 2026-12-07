variable "name_prefix" {
  description = "Prefijo único para buckets (el mismo que en bootstrap)"
  type        = string
}

variable "region" {
  description = "Región de los droplets y la VPC"
  type        = string
  default     = "nyc3"
}

variable "spaces_region" {
  description = "Región de Spaces"
  type        = string
  default     = "nyc3"
}

variable "vpc_ip_range" {
  description = "Rango privado de la VPC (no debe pisar otras VPCs de la cuenta)"
  type        = string
  default     = "10.20.0.0/16"
}

variable "droplet_image" {
  type    = string
  default = "ubuntu-24-04-x64"
}

variable "platform_size" {
  type    = string
  default = "s-2vcpu-4gb"
}

variable "deco_size" {
  description = "Fase 0: 2 GB. Para el MVP pasar a s-2vcpu-4gb (resize sin recrear)"
  type        = string
  default     = "s-1vcpu-2gb"
}

variable "deco_test_size" {
  description = "Droplet del ambiente de test de Deco"
  type        = string
  default     = "s-1vcpu-2gb"
}

variable "ssh_key_names" {
  description = "Nombres de claves SSH ya cargadas en la cuenta de DO (se usan para root inicial y para el usuario deploy)"
  type        = list(string)
}

variable "admin_cidrs" {
  description = "IPs/CIDRs desde donde se permite SSH (ej. [\"200.1.2.3/32\"])"
  type        = list(string)
}

variable "alert_email" {
  description = "Email para alertas de CPU/memoria/disco"
  type        = string
}

variable "app_domain" {
  description = "Zona DNS de la app (ej. deco.autoflex.app o dominio propio). Los tenants son subdominios"
  type        = string
}

variable "platform_domain" {
  description = "Zona DNS de plataforma (ej. ops.autoflex.app): hatchet., status., grpc."
  type        = string
}

variable "media_cors_origins" {
  description = "Orígenes que pueden subir/leer media directo al bucket (URLs firmadas desde el navegador)"
  type        = list(string)
  default     = []
}
