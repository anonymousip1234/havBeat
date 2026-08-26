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
  description = "Container Registry SKU for this environment. Dev/staging default to Basic (cheapest, sufficient for a single-region, non-geo-replicated registry); prod defaults to Standard in its own variables.tf."
  default     = "Basic"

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
  default     = "10.20.0.0/20"
}

variable "container_apps_subnet_cidr" {
  type        = string
  description = "Reserved for the future Container Apps environment (Phase 6)."
  default     = "10.20.0.0/23"
}

variable "postgres_subnet_cidr" {
  type        = string
  description = "Delegated to Microsoft.DBforPostgreSQL/flexibleServers for the future Postgres Flexible Server (Phase 4B)."
  default     = "10.20.2.0/28"
}

# --- PostgreSQL -----------------------------------------------------------
# Staging: private access (via module.network's delegated subnet), matching
# prod's networking pattern — this is the whole point of staging existing:
# validating the private-networking deployment path before it's real for prod.
# Compute stays cheap/Burstable, same as dev — staging validates the pattern,
# not capacity. See docs/infrastructure/terraform.md for the full table.

variable "postgres_version" {
  type    = string
  default = "16" # matches docker-compose.yml and CI's postgres:16 service container
}

variable "postgres_sku_name" {
  type        = string
  description = "Burstable — same reasoning as dev: staging validates the deployment pattern, not compute capacity."
  default     = "B_Standard_B1ms"
}

variable "postgres_storage_mb" {
  type    = number
  default = 32768 # 32 GiB, Azure's smallest tier
}

variable "postgres_backup_retention_days" {
  type        = number
  description = "Stronger than dev's 7 days, since staging is closer to a pre-production environment."
  default     = 14
}

variable "postgres_high_availability_mode" {
  type        = string
  description = "Disabled — the Burstable SKU above doesn't support HA, and staging's purpose is validating the deployment pattern, not availability."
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
  description = "REQUIRED. Supply via `TF_VAR_postgres_administrator_password`, never in a committed .tfvars — see docs/infrastructure/terraform.md's Secret handling section."
  sensitive   = true
}
