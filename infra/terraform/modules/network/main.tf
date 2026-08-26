# One VNet, two subnets. No NSGs, no private endpoints, no delegation on the
# Container Apps subnet — see the comments on each resource for why, and
# docs/infrastructure/terraform.md for the full CIDR/subnet-sizing rationale.

resource "azurerm_virtual_network" "this" {
  name                = var.vnet_name
  resource_group_name = var.resource_group_name
  location            = var.location
  address_space       = [var.address_space]
  tags                = var.tags
}

# Reserved for the Container Apps environment's infrastructure subnet (Phase 6).
#
# Deliberately NOT delegated to any service in this phase. Azure Container Apps'
# exact subnet-delegation requirement (whether a delegation block is required at
# all, and if so its precise name) depends on which Container Apps deployment mode
# Phase 6 chooses (Consumption-only vs. workload-profiles) and the azurerm provider
# version current at that time — unlike PostgreSQL Flexible Server's delegation
# requirement below, which is long-standing and unambiguous, this is not something
# to assert with confidence today. Phase 6 adds whatever delegation Azure's
# provider schema actually requires when the Container Apps environment resource
# itself is created, informed by its documentation at that time.
resource "azurerm_subnet" "container_apps" {
  name                 = "snet-container-apps"
  resource_group_name  = var.resource_group_name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [var.container_apps_subnet_cidr]
}

# Delegated to Microsoft.DBforPostgreSQL/flexibleServers — this is Azure's actual,
# long-standing, unambiguous requirement for a Postgres Flexible Server deployed
# with private (VNet-integrated) network access. The server itself is not created
# until Phase 4B; this subnet is prepared now so that phase only has to reference
# `postgres_subnet_id`, not design networking under time pressure.
resource "azurerm_subnet" "postgres" {
  name                 = "snet-postgresql"
  resource_group_name  = var.resource_group_name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [var.postgres_subnet_cidr]

  delegation {
    name = "postgres-flexible-server"

    service_delegation {
      name    = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}
