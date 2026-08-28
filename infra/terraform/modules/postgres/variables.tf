variable "name" {
  type        = string
  description = "Server name — pass module.naming.postgres_server_name."
}

variable "resource_group_name" {
  type        = string
  description = "Pass module.resource_group.name."
}

variable "location" {
  type        = string
  description = "Azure region — pass the environment's var.location."
}

variable "postgres_version" {
  type        = string
  description = "Matches the version this app is built and tested against everywhere else (docker-compose, CI's postgres:16 service container) — changing this independently of those would be a real, untested version drift."
  default     = "16"
}

# --------------------------------------------------------------------------- #
# Compute / storage / HA — see docs/infrastructure/terraform.md for the sizing
# rationale per environment. None of these have a "one size fits all" default;
# every environment's own variables.tf sets them explicitly rather than relying
# on a shared default that would be wrong for at least one environment.
# --------------------------------------------------------------------------- #

variable "sku_name" {
  type        = string
  description = "Azure's compute-tier naming, e.g. B_Standard_B1ms (Burstable) or GP_Standard_D2s_v3 (General Purpose — required for high availability)."
}

variable "storage_mb" {
  type        = number
  description = "Storage size in MB. Azure only accepts specific tier values (32768, 65536, 131072, 262144, 524288, 1048576, ...) — an arbitrary number will be rejected by the API at apply time, not by this module."
  default     = 32768 # 32 GiB — Azure's smallest tier, sufficient for every environment today
}

variable "backup_retention_days" {
  type        = number
  description = "7-35, per Azure's allowed range."
  default     = 7

  validation {
    condition     = var.backup_retention_days >= 7 && var.backup_retention_days <= 35
    error_message = "backup_retention_days must be between 7 and 35 (Azure's allowed range)."
  }
}

variable "geo_redundant_backup_enabled" {
  type        = bool
  description = "Cross-region backup redundancy. Deliberately false everywhere — out of scope per this phase's brief (\"do not configure unnecessary cross-region disaster recovery yet\"). Revisit only alongside an actual documented DR requirement, not preemptively."
  default     = false
}

variable "high_availability_mode" {
  type        = string
  description = "Disabled | ZoneRedundant | SameZone. Requires the General Purpose or Memory Optimized tier — Burstable (B_*) does not support HA at all, so this must stay \"Disabled\" whenever sku_name is a Burstable SKU."
  default     = "Disabled"

  validation {
    condition     = contains(["Disabled", "ZoneRedundant", "SameZone"], var.high_availability_mode)
    error_message = "high_availability_mode must be one of: Disabled, ZoneRedundant, SameZone."
  }
}

variable "zone" {
  type        = string
  description = "Availability zone for the primary instance, e.g. \"1\". Null lets Azure choose."
  default     = null
}

# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

variable "database_name" {
  type        = string
  description = "Matches docker-compose's POSTGRES_DB and the app's default DATABASE_URL (see apps/api/app/core/config.py) — keeping this the same name across local dev, CI, and every Azure environment avoids a config-only difference becoming a surprise."
  default     = "havbeat"
}

# --------------------------------------------------------------------------- #
# Administrator credentials — see docs/infrastructure/terraform.md's "Secret
# handling" section for the full reasoning. Short version: there is nowhere
# safe to default this to, so there is no default at all — the caller must
# always supply it explicitly. As of Phase 5C-1 every environment's own root
# supplies a Terraform-generated `random_password` result here, never a
# human-typed value or a committed `.tfvars` — but this module itself stays
# agnostic to where the value came from; it just requires one.
# --------------------------------------------------------------------------- #

variable "administrator_login" {
  type        = string
  description = "Matches docker-compose's POSTGRES_USER convention for continuity with local dev; not itself a secret."
  default     = "havbeat"
}

variable "administrator_password" {
  type        = string
  description = "REQUIRED, no default. As of Phase 5C-1, every environment's root passes its own random_password.postgres_admin.result here — never a human-typed value or a committed .tfvars file. `sensitive = true` only redacts this from Terraform's own CLI output/logs — it does NOT remove the value from the resulting state file. See docs/infrastructure/terraform.md."
  sensitive   = true
}

# --------------------------------------------------------------------------- #
# Networking — exactly one of these two modes, never both.
# --------------------------------------------------------------------------- #

variable "public_network_access_enabled" {
  type        = bool
  description = "Dev only. Must be false whenever delegated_subnet_id is set (staging/prod) — Azure does not allow a Flexible Server to be both VNet-delegated and publicly reachable."
  default     = false
}

variable "allowed_public_ips" {
  type = list(object({
    name     = string
    start_ip = string
    end_ip   = string
  }))
  description = "Firewall allow-list, dev only, only consulted when public_network_access_enabled is true. Never default to 0.0.0.0/0 — see docs/infrastructure/terraform.md for how this list is meant to be maintained (manually, per person who needs access, in dev's gitignored terraform.tfvars)."
  default     = []

  validation {
    condition = alltrue([
      for ip in var.allowed_public_ips : ip.start_ip != "0.0.0.0" || ip.end_ip != "255.255.255.255"
    ])
    error_message = "allowed_public_ips must not contain a 0.0.0.0-255.255.255.255 range (unrestricted public access)."
  }
}

variable "delegated_subnet_id" {
  type        = string
  description = "Staging/prod only — pass the environment's module.network.postgres_subnet_id. Null for dev."
  default     = null
}

variable "vnet_id" {
  type        = string
  description = "Staging/prod only — pass the environment's module.network.vnet_id, for the private DNS zone's VNet link. Null for dev."
  default     = null
}

# --------------------------------------------------------------------------- #
# Deletion protection
# --------------------------------------------------------------------------- #

variable "enable_deletion_lock" {
  type        = bool
  description = "Prod only. Creates an azurerm_management_lock (CanNotDelete) on the server — see docs/infrastructure/terraform.md for why this is used instead of Terraform's own lifecycle.prevent_destroy (which cannot be conditionally set per environment from a shared module — it requires a static literal, not a variable)."
  default     = false
}

variable "tags" {
  type    = map(string)
  default = {}
}
