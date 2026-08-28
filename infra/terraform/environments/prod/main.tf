# Phase 4B: + PostgreSQL Flexible Server (private access, via the delegated
# subnet + private DNS zone module.postgres creates — see variables.tf).
# Phase 5A: + Key Vault (vault only — no secrets, no identity, no RBAC
# assignments yet). Phase 5B: + one User Assigned Managed Identity for this
# environment, plus the two RBAC role assignments that grant it (only) Key
# Vault Secrets User on this environment's vault and AcrPull on this
# environment's registry. Phase 5C-1: the PostgreSQL administrator password is
# now Terraform-generated (one `random_password`, never a human-supplied
# `TF_VAR_postgres_administrator_password`) and the *same* generated value is
# used both as PostgreSQL's own `administrator_password` and as this vault's
# `postgres-admin-password` secret — never two independently generated
# passwords. JWT_SECRET is untouched by this phase (see docs/infrastructure/
# terraform.md's JWT Secret Bootstrap section). Phase 5C-3D: + one Azure
# OpenAI account and model deployment for this environment, plus the role
# assignment granting this environment's identity (only) Cognitive Services
# OpenAI User on it — infrastructure only; the application still authenticates
# with AZURE_OPENAI_API_KEY until Phase 5C-3E migrates it. Container Apps and
# monitoring land starting Phase 6/7, each as a call to a module under
# ../../modules/.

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

  # Falls back to this environment's own var.location unless a model/deployment
  # combination genuinely isn't available there — see variables.tf. A variable
  # default cannot reference another variable, which is why this fallback is a
  # local instead of being expressed directly in azure_openai_location's own
  # default value.
  azure_openai_location = coalesce(var.azure_openai_location, var.location)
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

# The one generated PostgreSQL administrator password for this environment —
# see docs/infrastructure/terraform.md's PostgreSQL "Secret handling" section
# for the full rationale. Never referenced by more than the two places below
# (module.postgres's own `administrator_password` and the Key Vault secret
# after it); no second `random_password` resource for the "same" credential
# exists anywhere in this root.
#
# Complexity settings satisfy Azure Postgres Flexible Server's own requirement
# (8-128 chars, at least 3 of the 4 categories upper/lower/digit/special) with
# margin to spare. `override_special` deliberately excludes characters that are
# significant in a `postgresql://user:password@host/db` connection string or a
# shell/YAML context (` @ : / ? # [ ] % " ' \`) so the generated value never
# needs URL-encoding or escaping wherever it's later assembled into
# `DATABASE_URL` — a real, verified Azure Postgres constraint and a real,
# verified connection-string-safety concern, not a guessed restriction.
resource "random_password" "postgres_admin" {
  length           = 32
  special          = true
  min_upper        = 1
  min_lower        = 1
  min_numeric      = 1
  min_special      = 1
  override_special = "!$^*()-_=+~"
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
  administrator_password = random_password.postgres_admin.result
  # Private access: no public_network_access_enabled / allowed_public_ips —
  # setting delegated_subnet_id is what puts the module into private mode.
  delegated_subnet_id = module.network.postgres_subnet_id
  vnet_id             = module.network.vnet_id
  # The one environment where this is true — see variables.tf and
  # docs/infrastructure/terraform.md's Deletion protection section.
  enable_deletion_lock = true

  tags = merge(local.common_tags, { component = "data" })
}

module "key_vault" {
  source = "../../modules/key-vault"

  name                = module.naming.key_vault_name
  resource_group_name = module.resource_group.name
  location            = var.location

  sku                        = var.key_vault_sku
  soft_delete_retention_days = var.key_vault_soft_delete_retention_days
  # The one environment where this is true — see variables.tf and
  # docs/infrastructure/terraform.md's Key Vault section for why, and for the
  # irreversibility this implies.
  purge_protection_enabled = var.key_vault_purge_protection_enabled
  # public_network_access_enabled left at the module's default (true) — no
  # private endpoint in any environment yet, see variables.tf and
  # docs/infrastructure/terraform.md.

  tags = merge(local.common_tags, { component = "security" })
}

# The *same* random_password.postgres_admin value written into this
# environment's own vault — never a second, independently generated password.
# This is the "└──────────────► Key Vault" arrow in Phase 5C-1's brief; the
# "├──────────────► PostgreSQL" arrow is module.postgres's own
# administrator_password argument, above.
#
# Note for whoever actually runs `terraform apply` against real Azure: writing
# a Key Vault *secret* is a data-plane write, which requires the identity
# running Terraform (a human's `az login` session or a CI service principal)
# to itself hold a data-plane RBAC role on this vault — e.g. `Key Vault
# Secrets Officer` — separately from anything this codebase grants. Phase 5B
# deliberately gave this environment's *application* identity only read access
# (`Key Vault Secrets User`); nothing in this repository grants any identity
# write access, by design (see docs/infrastructure/terraform.md's Managed
# Identity section on least privilege) — that grant is an operator-side action
# taken once, outside Terraform, not something this phase automates.
resource "azurerm_key_vault_secret" "postgres_admin_password" {
  name         = "postgres-admin-password"
  value        = random_password.postgres_admin.result
  key_vault_id = module.key_vault.id
  content_type = "text/plain"
}

module "identity" {
  source = "../../modules/identity"

  name                = module.naming.user_assigned_identity_name
  resource_group_name = module.resource_group.name
  location            = var.location

  tags = merge(local.common_tags, { component = "security" })
}

module "azure_openai" {
  source = "../../modules/azure-openai"

  name                = module.naming.azure_openai_name
  resource_group_name = module.resource_group.name
  # A dedicated location input, not var.location directly — see variables.tf
  # and modules/azure-openai's own variables.tf: model/deployment-type
  # availability is region-specific in ways nothing else in this environment
  # has to consider, so this is deliberately overridable independently of
  # every other resource's shared region. Falls back to var.location unless
  # overridden — see the local.azure_openai_location comment above.
  location = local.azure_openai_location

  local_auth_enabled = var.azure_openai_local_auth_enabled

  deployment_name        = var.azure_openai_deployment_name
  model_name             = var.azure_openai_model_name
  model_version          = var.azure_openai_model_version
  deployment_sku_name    = var.azure_openai_deployment_sku_name
  deployment_capacity    = var.azure_openai_deployment_capacity
  version_upgrade_option = var.azure_openai_version_upgrade_option

  tags = merge(local.common_tags, { component = "ai" })
}

# RBAC role assignments — the actual authorization. `rbac_authorization_enabled`
# on the vault (Phase 5A) only turned on the *mechanism*; these two resources
# are what grant this environment's identity anything at all, and each one is
# deliberately scoped to only this environment's own Key Vault / ACR — never
# module.key_vault or module.acr from a different environment's state, because
# there is no such reference expressible from inside one environment's root.
#
# identity → principal_id → role assignment → scope → permission:
#   module.identity.principal_id (the identity's Azure AD object ID) is *who*
#   is being granted the role; `scope` (this vault's / this registry's own
#   resource ID) is *where* the grant applies; `role_definition_name` is
#   *what* it can do there. All three together are the permission — the
#   identity resource existing, or the vault having RBAC enabled, are not.

resource "azurerm_role_assignment" "identity_key_vault_secrets_user" {
  scope                = module.key_vault.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = module.identity.principal_id
}

resource "azurerm_role_assignment" "identity_acr_pull" {
  scope                = module.acr.id
  role_definition_name = "AcrPull"
  principal_id         = module.identity.principal_id
}

# Phase 5C-3D: the third and final least-privilege grant to this environment's
# identity — read/inference access to this environment's own Azure OpenAI
# account, nothing broader (never subscription, resource group, or a
# different environment's account). Application code doesn't consume this yet
# (Phase 5C-3E); the grant existing ahead of that migration is the same
# "permissions established before deployment" reasoning docs/infrastructure/
# terraform.md's Managed Identity section already gives for the Key Vault and
# ACR grants above.
resource "azurerm_role_assignment" "identity_openai_user" {
  scope                = module.azure_openai.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = module.identity.principal_id
}
