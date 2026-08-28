variable "name" {
  type        = string
  description = "Identity name — pass module.naming.user_assigned_identity_name. Not globally unique — Azure requires only 3-128 chars, alphanumeric/hyphens/underscores/periods, unique within its resource group — so, unlike the Storage Account/ACR/Key Vault/Postgres names, no uniqueness suffix is needed or appended here."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group this identity belongs to — pass module.resource_group.name. This module never creates its own resource group."
}

variable "location" {
  type        = string
  description = "Azure region — pass the environment's var.location, never hardcode here."
}

variable "tags" {
  type        = map(string)
  description = "Tags for the identity. Callers should merge their own component tag onto the environment's common tag set."
  default     = {}
}
