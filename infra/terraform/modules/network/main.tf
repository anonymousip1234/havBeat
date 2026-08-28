# One VNet, two subnets. No NSGs, no private endpoints — see the comments on
# each resource for why, and docs/infrastructure/terraform.md for the full
# CIDR/subnet-sizing rationale.

resource "azurerm_virtual_network" "this" {
  name                = var.vnet_name
  resource_group_name = var.resource_group_name
  location            = var.location
  address_space       = [var.address_space]
  tags                = var.tags
}

# The Container Apps environment's infrastructure subnet (Phase 6).
#
# Delegated to Microsoft.App/environments — required, confirmed live, not
# assumed from documentation. Phase 6 originally left this subnet
# undelegated on the belief (from published Azure/Terraform guidance at the
# time) that a Consumption-only environment must NOT be delegated, only a
# Workload Profiles environment. That guidance turned out not to hold for
# this subscription/API version: the real `terraform apply` failed with
# `ManagedEnvironmentSubnetDelegationError: The subnet of the environment
# must be delegated to the service 'Microsoft.App/environments'` — a live,
# first-party rejection from Azure's own control plane, which is the
# authority here over any secondary source. Same action
# (`.../subnets/join/action`) as the Postgres subnet's own delegation below,
# just a different service name.
resource "azurerm_subnet" "container_apps" {
  name                 = "snet-container-apps"
  resource_group_name  = var.resource_group_name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [var.container_apps_subnet_cidr]

  delegation {
    name = "container-apps-environment"

    service_delegation {
      name    = "Microsoft.App/environments"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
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

  # Required, not incidental — Azure itself adds this automatically the
  # moment a Postgres Flexible Server is deployed in private/VNet-integrated
  # mode into this subnet (confirmed live: dev's own subnet already has it,
  # despite this resource never declaring it before). Verified against
  # Microsoft's own documented reasoning, not guessed: a privately-networked
  # Flexible Server needs connectivity to Azure Storage for backup and log
  # archival, and this endpoint is how that traffic reaches Storage without
  # leaving the subnet's private routing. Stated explicitly here for the same
  # reason `require_secure_transport = "ON"` is asserted rather than left
  # implicit in modules/postgres — and, verified directly against the
  # installed provider schema, `service_endpoints` is Optional but NOT
  # Computed on azurerm_subnet (the identical modeling gap already documented
  # for `zone` on the Postgres server resource itself): leaving it undeclared
  # means every future plan proposes silently removing a connection the
  # server's own backups actually depend on, not a cosmetic normalization.
  service_endpoints = ["Microsoft.Storage"]

  delegation {
    name = "postgres-flexible-server"

    service_delegation {
      name    = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}
