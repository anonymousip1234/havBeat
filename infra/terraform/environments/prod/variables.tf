# Note: `environment` is deliberately NOT a variable here (or in staging/prod). Each
# environment directory already IS environment-specific by virtue of which directory
# it is — making it a settable variable would let someone paste staging's tfvars into
# prod's directory and silently get "environment = staging" tags/names on production
# resources. It's hardcoded as a local in main.tf instead, once per environment root.

variable "location" {
  type        = string
  description = "Azure region for every resource in this environment."
  default     = "eastus"
}

variable "application_name" {
  type        = string
  description = "Short application name used as the base of every resource name and tag."
  default     = "havbeat"
}

variable "owner" {
  type        = string
  description = "Tag value identifying who owns these resources."
  default     = "havbeat"
}

variable "additional_tags" {
  type        = map(string)
  description = "Extra tags merged onto the standard set. Component-specific tags (api/web/data/security/monitoring) are added by each resource module in later phases, not here."
  default     = {}
}

variable "acr_sku" {
  type        = string
  description = "Container Registry SKU for this environment. Prod defaults to Standard (dev/staging default to Basic in their own variables.tf)."
  default     = "Standard"

  validation {
    condition     = contains(["Basic", "Standard", "Premium"], var.acr_sku)
    error_message = "acr_sku must be one of: Basic, Standard, Premium."
  }
}

# --- Networking ---------------------------------------------------------------
# dev/staging/prod use disjoint /20 blocks (10.10/10.20/10.30) with wide gaps
# between them, even though environments are never peered — see
# docs/infrastructure/terraform.md for the full CIDR rationale, subnet sizing,
# and how much room each environment has left for future growth.

variable "vnet_address_space" {
  type        = string
  description = "This environment's VNet CIDR."
  default     = "10.30.0.0/20"
}

variable "container_apps_subnet_cidr" {
  type        = string
  description = "Reserved for the future Container Apps environment (Phase 6)."
  default     = "10.30.0.0/23"
}

variable "postgres_subnet_cidr" {
  type        = string
  description = "Delegated to Microsoft.DBforPostgreSQL/flexibleServers for the future Postgres Flexible Server (Phase 4B)."
  default     = "10.30.2.0/28"
}

# --- PostgreSQL -----------------------------------------------------------
# Prod: private access, General Purpose tier (the smallest tier that supports
# HA, even though HA itself defaults off below — see docs/infrastructure/
# terraform.md for the full reasoning on why HA isn't enabled by default), the
# strongest backup retention of the three environments, and the deletion lock.

variable "postgres_version" {
  type    = string
  default = "16" # matches docker-compose.yml and CI's postgres:16 service container
}

variable "postgres_sku_name" {
  type        = string
  description = "Smallest General Purpose SKU — chosen over Burstable specifically because GP is required for high availability, even though HA defaults off below. \"Small production footprint with the ability to scale,\" not a Burstable tier that would need a SKU *change* (not just a variable flip) before HA could ever be turned on."
  default     = "GP_Standard_D2s_v3"
}

variable "postgres_storage_mb" {
  type    = number
  default = 32768 # 32 GiB, Azure's smallest tier — nothing about current usage justifies more yet
}

variable "postgres_backup_retention_days" {
  type        = number
  description = "The strongest of the three environments — 30 days, comfortably inside Azure's 7-35 day allowed range."
  default     = 30
}

variable "postgres_high_availability_mode" {
  type        = string
  description = "Disabled by default, deliberately — see docs/infrastructure/terraform.md. Flipping to \"ZoneRedundant\" roughly doubles compute cost (a standby replica is billed like a second primary); the SKU above already supports it, so this is a one-line change whenever that cost is judged worth it, not a re-provisioning."
  default     = "Disabled"
}

variable "postgres_database_name" {
  type    = string
  default = "havbeat"
}

variable "postgres_administrator_login" {
  type    = string
  default = "havbeat"
}

variable "postgres_administrator_password" {
  type        = string
  description = "REQUIRED. Supply via `TF_VAR_postgres_administrator_password`, never in a committed .tfvars — see docs/infrastructure/terraform.md's Secret handling section. For prod specifically, treat this as a value only a small number of trusted operators ever handle."
  sensitive   = true
}
