variable "name" {
  type        = string
  description = "Vault name — pass module.naming.key_vault_name. Alphanumeric-and-hyphen, 3-24 chars, globally unique; the naming module already appends the deterministic uniqueness suffix, don't re-derive it here."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group this vault belongs to — pass module.resource_group.name. This module never creates its own resource group."
}

variable "location" {
  type        = string
  description = "Azure region — pass the environment's var.location, never hardcode here."
}

variable "sku" {
  type        = string
  description = "standard | premium. Premium only adds HSM-backed keys, which nothing in this app needs yet — standard is sufficient for secrets and certificates."
  default     = "standard"

  validation {
    condition     = contains(["standard", "premium"], var.sku)
    error_message = "sku must be one of: standard, premium."
  }
}

# --------------------------------------------------------------------------- #
# Recovery protection — see docs/infrastructure/terraform.md's Key Vault
# section for the full soft-delete-vs-purge-protection writeup and lifecycle
# consequences. Short version: soft delete itself is not a choice — Azure has
# required it, non-optionally, on every vault since the provider dropped the
# old `soft_delete_enabled` argument. Only its retention window and purge
# protection are actually configurable.
# --------------------------------------------------------------------------- #

variable "soft_delete_retention_days" {
  type        = number
  description = "7-90. How long a deleted vault (or a deleted secret/key/certificate inside it) is recoverable before Azure permanently purges it. Not optional in the sense of on/off — Azure enforces soft delete unconditionally on every vault; this only tunes the retention window."
  default     = 90

  validation {
    condition     = var.soft_delete_retention_days >= 7 && var.soft_delete_retention_days <= 90
    error_message = "soft_delete_retention_days must be between 7 and 90 (Azure's allowed range)."
  }
}

variable "purge_protection_enabled" {
  type        = bool
  description = "Once true and applied, this is irreversible for the life of the vault — Azure does not allow purge protection to be turned back off, and it blocks anyone (including an Owner/subscription admin) from permanently purging a soft-deleted vault or its contents before the retention window above expires. Default false so dev/staging stay fully and immediately destroyable during iteration; the per-environment call (and prod's reasoning specifically) is documented in docs/infrastructure/terraform.md rather than defaulted to true here."
  default     = false
}

# --------------------------------------------------------------------------- #
# Networking — see docs/infrastructure/terraform.md for the future
# private-endpoint hardening path. This phase only ever sets this to true:
# the vault's data plane is protected by Azure RBAC (below), not by network
# isolation, until the Container Apps networking architecture exists.
# --------------------------------------------------------------------------- #

variable "public_network_access_enabled" {
  type        = bool
  description = "true in every environment for this phase — no private endpoint exists yet (deliberately out of scope; see docs). Network isolation is not this phase's protection layer, RBAC authorization is."
  default     = true
}

variable "tags" {
  type        = map(string)
  description = "Tags for the vault. Callers should merge their own component tag onto the environment's common tag set."
  default     = {}
}
