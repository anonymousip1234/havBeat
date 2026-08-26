# Phase 4B: + PostgreSQL Flexible Server (private access, via the delegated
# subnet + private DNS zone module.postgres creates — see variables.tf).
# Container Apps, Key Vault, monitoring, and identity land here starting
# Phase 5+, each as a call to a module under ../../modules/.

locals {
  # Hardcoded, not a variable — see the comment in variables.tf for why.
  environment = "prod"

  common_tags = merge(
    {
      application = var.application_name
      environment = local.environment
      managed_by  = "terraform"
      owner       = var.owner
    },
    var.additional_tags,
  )
}

module "naming" {
  source = "../../modules/naming"

  application_name = var.application_name
  environment      = local.environment
}

module "resource_group" {
  source = "../../modules/resource-group"

  name     = module.naming.resource_group_name
  location = var.location
  tags     = local.common_tags
}

module "acr" {
  source = "../../modules/acr"

  name                = module.naming.container_registry_name
  resource_group_name = module.resource_group.name
  location            = var.location
  sku                 = var.acr_sku
  tags                = merge(local.common_tags, { component = "registry" })
}

module "network" {
  source = "../../modules/network"

  vnet_name                  = module.naming.virtual_network_name
  resource_group_name        = module.resource_group.name
  location                   = var.location
  address_space              = var.vnet_address_space
  container_apps_subnet_cidr = var.container_apps_subnet_cidr
  postgres_subnet_cidr       = var.postgres_subnet_cidr
  tags                       = merge(local.common_tags, { component = "networking" })
}

module "postgres" {
  source = "../../modules/postgres"

  name                = module.naming.postgres_server_name
  resource_group_name = module.resource_group.name
  location            = var.location

  postgres_version       = var.postgres_version
  sku_name               = var.postgres_sku_name
  storage_mb             = var.postgres_storage_mb
  backup_retention_days  = var.postgres_backup_retention_days
  high_availability_mode = var.postgres_high_availability_mode
  database_name          = var.postgres_database_name
  administrator_login    = var.postgres_administrator_login
  administrator_password = var.postgres_administrator_password
  # Private access: no public_network_access_enabled / allowed_public_ips —
  # setting delegated_subnet_id is what puts the module into private mode.
  delegated_subnet_id = module.network.postgres_subnet_id
  vnet_id             = module.network.vnet_id
  # The one environment where this is true — see variables.tf and
  # docs/infrastructure/terraform.md's Deletion protection section.
  enable_deletion_lock = true

  tags = merge(local.common_tags, { component = "data" })
}
