# The Container Apps Environment shared by every app in a given environment
# (api, web, ...). Split out of modules/container-apps/ so that module can be
# a lean one-app-per-call module instead — see that module's own header
# comment for why. This module owns exactly one resource.

resource "azurerm_container_app_environment" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location

  # Null-able (Consumption-only environments don't require VNet integration
  # at all), but this environment's actual callers pass the existing
  # snet-container-apps subnet unchanged — see variables.tf's own comment for
  # why that subnet needs zero modification to work here.
  infrastructure_subnet_id = var.infrastructure_subnet_id

  # Optional, verified against the installed provider schema, not assumed —
  # see variables.tf. Omitting this is valid; it just means container logs
  # have nowhere to land.
  log_analytics_workspace_id = var.log_analytics_workspace_id

  tags = var.tags
}
