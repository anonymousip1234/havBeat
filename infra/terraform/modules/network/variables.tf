variable "vnet_name" {
  type        = string
  description = "Pass module.naming.virtual_network_name."
}

variable "resource_group_name" {
  type        = string
  description = "Pass module.resource_group.name. This module never creates its own resource group."
}

variable "location" {
  type        = string
  description = "Azure region — pass the environment's var.location."
}

variable "address_space" {
  type        = string
  description = "VNet CIDR, e.g. 10.10.0.0/20. Must fully contain both subnet CIDRs below with no overlap between them. See docs/infrastructure/terraform.md for the sizing rationale and the exact per-environment allocation."
}

variable "container_apps_subnet_cidr" {
  type        = string
  description = "Subnet reserved for the future Container Apps environment's infrastructure subnet (Phase 6). Sized /23 (512 addresses) per Microsoft's own recommended production sizing for VNet-integrated Container Apps environments — the documented minimum is /27, but /23 avoids ever needing a disruptive resize once real traffic exists."
}

variable "postgres_subnet_cidr" {
  type        = string
  description = "Subnet delegated to Microsoft.DBforPostgreSQL/flexibleServers for the future Postgres Flexible Server (Phase 4B). Sized /28 (16 addresses) — Azure's documented minimum for a Flexible Server delegated subnet, sufficient for a primary plus a high-availability standby with room to spare."
}

variable "tags" {
  type        = map(string)
  description = "Tags for the VNet. Subnets do not carry their own tags — Azure subnets don't support them."
  default     = {}
}
