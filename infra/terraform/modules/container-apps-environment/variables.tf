variable "name" {
  type        = string
  description = "Container Apps Environment name — pass module.naming.container_apps_environment_name (or an equivalent computed name; this module does not compute its own)."
}

variable "resource_group_name" {
  type        = string
  description = "Pass module.resource_group.name."
}

variable "location" {
  type        = string
  description = "Azure region — pass the environment's var.location."
}

# --------------------------------------------------------------------------- #
# Networking — Consumption-only, deliberately. See modules/container-apps's
# own README note / docs/infrastructure/terraform.md's Container Apps section
# for the full reasoning: a Consumption-only environment must NOT have its
# subnet delegated (unlike a Workload Profiles environment, which requires
# delegation to Microsoft.App/environments) and needs only a /23 at minimum —
# verified against Microsoft's own documented requirement, not assumed. The
# existing `snet-container-apps` subnet (module.network, Phase 4A) already
# satisfies both: no delegation block, /23. Passing it here requires zero
# changes to that subnet.
# --------------------------------------------------------------------------- #

variable "infrastructure_subnet_id" {
  type        = string
  description = "module.network.container_apps_subnet_id. Null is a valid value (no VNet integration at all) but is not this environment's actual choice — dev integrates so the app can reach Postgres privately; see the Postgres module's delegated_subnet_id for the other half of that connection."
  default     = null
}

variable "log_analytics_workspace_id" {
  type        = string
  description = "Optional — verified directly against the installed azurerm provider schema (v4.81.0): log_analytics_workspace_id is Optional, not Required, on azurerm_container_app_environment. Omit for the cheapest possible dev posture; without it, container logs have no destination to land in, which is a real debuggability cost, not just a formality."
  default     = null
}

variable "tags" {
  type    = map(string)
  default = {}
}
