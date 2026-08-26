variable "name" {
  type        = string
  description = "Registry name — pass module.naming.container_registry_name. Alphanumeric only, 5-50 chars, globally unique; the naming module already appends the deterministic uniqueness suffix, don't re-derive it here."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group this registry belongs to — pass module.resource_group.name. This module never creates its own resource group."
}

variable "location" {
  type        = string
  description = "Azure region — pass the environment's var.location, never hardcode here."
}

variable "sku" {
  type        = string
  description = "Basic | Standard | Premium. Premium is only needed for private endpoints, network rule sets, or geo-replication — none of which this module implements yet (see versions.tf/main.tf comments)."
  default     = "Basic"

  validation {
    condition     = contains(["Basic", "Standard", "Premium"], var.sku)
    error_message = "sku must be one of: Basic, Standard, Premium."
  }
}

variable "tags" {
  type        = map(string)
  description = "Tags for the registry. Callers should merge their own component tag on top of the environment's common tag set."
  default     = {}
}
