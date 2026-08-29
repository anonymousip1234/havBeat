# Phase 4B: + PostgreSQL Flexible Server. Phase 5A: + Key Vault (vault only —
# no secrets, no identity, no RBAC assignments yet). Phase 5B: + one User
# Assigned Managed Identity for this environment, plus the two RBAC role
# assignments that grant it (only) Key Vault Secrets User on this
# environment's vault and AcrPull on this environment's registry. Phase 5C-1:
# the PostgreSQL administrator password is now Terraform-generated (one
# `random_password`, never a human-supplied `TF_VAR_postgres_administrator_
# password`) and the *same* generated value is used both as PostgreSQL's own
# `administrator_password` and as this vault's `postgres-admin-password`
# secret — never two independently generated passwords. JWT_SECRET is
# untouched by this phase (see docs/infrastructure/terraform.md's JWT Secret
# Bootstrap section). Phase 5C-3D: + one Azure OpenAI account and model
# deployment for this environment, plus the role assignment granting this
# environment's identity (only) Cognitive Services OpenAI User on it. Phase
# 5C-3E migrated the application itself onto that identity (Microsoft Entra
# ID / DefaultAzureCredential, apps/api/app/ai/provider.py) — AZURE_OPENAI_
# API_KEY is now an explicit, optional fallback only, never required. Phase 6:
# + Container Apps environment/app + a dedicated, manually-triggered
# migration job (module.container_apps, below, both), a minimal Log
# Analytics workspace for their logs, and a second Key Vault secret
# (`database-url`) composed for the app's own DATABASE_URL setting.
#
# PostgreSQL initially stayed in public-access mode when Container Apps was
# first stood up — a switch to private/VNet-integrated access is a genuine
# destroy-and-recreate on Azure Flexible Server (no in-place public<->private
# migration exists, verified against Microsoft's own documented behavior),
# and that phase's own brief was explicit: do not do that automatically as a
# side effect of standing up Container Apps. That switch has since happened,
# as its own separate, deliberate operation, while the database was still
# empty (module.postgres's delegated_subnet_id/vnet_id below) — Postgres is
# now private, and module.container_apps (VNet-integrated into the same VNet
# since it was first built) can reach it over private, in-VNet connectivity.
# Monitoring beyond this one workspace lands starting Phase 7.

locals {
  # Hardcoded, not a variable — see the comment in variables.tf for why.
  environment = "dev"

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

  # Private/VNet-integrated access — see this file's header comment for the
  # full sequencing (Container Apps was stood up first with Postgres still
  # public; this switch happened afterward, deliberately, as its own
  # destroy-and-recreate, while the database was still empty). Reuses the
  # snet-postgresql subnet module.network created back in Phase 4A
  # specifically for this. public_network_access_enabled is left at the
  # module's own default (false) rather than stated here — the module
  # already forces it false whenever delegated_subnet_id is set
  # (`local.use_private_access`), and stating it explicitly here would just
  # be a second, redundant place that same decision could drift out of sync
  # from. postgres_allowed_public_ips / the module's firewall-rule resource
  # are now moot (private mode has no public firewall to configure).
  delegated_subnet_id = module.network.postgres_subnet_id
  vnet_id             = module.network.vnet_id

  enable_deletion_lock = false

  tags = merge(local.common_tags, { component = "data" })
}

module "key_vault" {
  source = "../../modules/key-vault"

  name                = module.naming.key_vault_name
  resource_group_name = module.resource_group.name
  location            = var.location

  sku                        = var.key_vault_sku
  soft_delete_retention_days = var.key_vault_soft_delete_retention_days
  purge_protection_enabled   = var.key_vault_purge_protection_enabled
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

# Phase 6: the application (apps/api/app/core/config.py's `Settings.
# DATABASE_URL`) expects one complete connection string, never separate
# host/user/password fields — verified directly against that code, not
# assumed. `postgres-admin-password` above holds only the bare password, so
# it cannot be used as DATABASE_URL as-is; this is a second Key Vault secret,
# composed from the *same* random_password.postgres_admin value (never a
# second, independently generated password — same one-source-of-truth
# reasoning as the secret above) plus module.postgres's own fqdn/database_name
# outputs. The trailing `?ssl=require` is required, verified against this
# repo's actual installed driver stack, not the (incompatible) libpq
# `sslmode` convention: SQLAlchemy's asyncpg dialect (`create_connect_args`)
# forwards a DATABASE_URL's query string verbatim as kwargs to
# `asyncpg.connect()`, whose own parameter handling recognizes `ssl` (parsed
# via its `SSLMode` enum, accepting the string "require" directly) but has no
# `sslmode` keyword at all outside its separate DSN-string parsing path,
# which SQLAlchemy's per-field connection method never uses. Without this,
# the deployed app would fail to connect to a server that itself already
# requires secure transport (`require_secure_transport = "ON"`, set by
# module.postgres unconditionally).
resource "azurerm_key_vault_secret" "database_url" {
  name = "database-url"
  value = format(
    "postgresql+asyncpg://%s:%s@%s:5432/%s?ssl=require",
    var.postgres_administrator_login,
    random_password.postgres_admin.result,
    module.postgres.fqdn,
    module.postgres.database_name,
  )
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

# Minimal Log Analytics workspace, scoped to this environment's Container
# Apps logs — not the broader monitoring/alerting/dashboards buildout
# reserved for Phase 7 (see infra/terraform/modules/README.md). PerGB2018 is
# the standard pay-as-you-go SKU (no fixed daily/monthly commitment); 30 days
# is Azure's own typical minimum retention for it — both stated explicitly
# rather than left to whatever the provider/platform default happens to be,
# same convention module.postgres's require_ssl config already follows.
# Optional at the module level (infra/terraform/modules/container-apps/
# variables.tf's log_analytics_workspace_id has no forced requirement — see
# that file for why), but this environment's own root chooses to include one:
# without it, container logs would have nowhere to land at all.
resource "azurerm_log_analytics_workspace" "container_apps" {
  name                = module.naming.log_analytics_workspace_name
  resource_group_name = module.resource_group.name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = 30

  tags = merge(local.common_tags, { component = "monitoring" })
}

# Phase 6 (split into environment + api + web call sites once apps/web got
# its own Container App). The shared Container Apps Environment — hosts both
# apps below, created once here rather than once per app (see
# infra/terraform/modules/container-apps-environment/'s own header comment).
module "container_apps_environment" {
  source = "../../modules/container-apps-environment"

  name                = module.naming.container_apps_environment_name
  resource_group_name = module.resource_group.name
  location            = var.location

  # Reuses the existing snet-container-apps subnet unmodified — verified
  # (docs/infrastructure/terraform.md's Container Apps section) that a
  # Consumption-only environment must NOT have this subnet delegated and
  # needs only a /23, which is exactly this subnet's existing, untouched
  # shape. This is the other half of Postgres's own private-mode switch
  # (module.postgres, above): both this environment and the Postgres server
  # now sit in the same VNet, so the api app and its migration job below
  # reach the database over private, in-VNet connectivity only — never a
  # public endpoint, never a NAT Gateway.
  infrastructure_subnet_id   = module.network.container_apps_subnet_id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.container_apps.id

  # No component tag — genuinely shared by every app below, not "the api's".
  tags = local.common_tags
}

# The API workload itself. Creates no identity, registry, or vault of its
# own — every attachment point below (`identity_id`) reuses module.identity,
# already granted exactly the three roles this app needs (above). No new
# azurerm_role_assignment is required by this module or this call — see
# infra/terraform/modules/container-apps/main.tf's own header comment.
module "container_apps_api" {
  source = "../../modules/container-apps"

  container_app_environment_id = module.container_apps_environment.id
  container_app_name           = "${var.application_name}-api"
  container_name               = "api"
  resource_group_name          = module.resource_group.name
  location                     = var.location

  identity_id          = module.identity.id
  acr_login_server     = module.acr.login_server
  container_image      = var.container_apps_image
  create_migration_job = true
  migration_job_name   = "${var.application_name}-api-migrate"

  # Override the module's own scale-to-zero default (0): verified live that
  # every idle-then-request gap pays a real cold-start cost (Python/Uvicorn
  # boot, module imports, a fresh Managed Identity token acquisition on the
  # first AI call) — several real seconds of latency on whichever request
  # happens to land first after any quiet period. One warm replica removes
  # that entirely, at the cost of continuous (still cheap: 0.25 vCPU/0.5Gi)
  # compute instead of genuinely $0 while idle. Deliberately not applied to
  # container_apps_web below — only the API's cold start was reported as a
  # real problem.
  min_replicas = 1

  key_vault_secret_refs = {
    # jwt-secret has no Terraform resource (bootstrapped manually, by design
    # — see docs/infrastructure/terraform.md's JWT Secret Bootstrap section),
    # so its URI is built from module.key_vault.uri directly rather than
    # referenced from a resource this root doesn't have.
    "jwt-secret"   = "${module.key_vault.uri}secrets/jwt-secret"
    "database-url" = azurerm_key_vault_secret.database_url.versionless_id
  }

  plain_env_vars = {
    ENVIRONMENT             = "dev"
    AI_PROVIDER             = "azure_openai"
    AZURE_OPENAI_ENDPOINT   = module.azure_openai.endpoint
    AZURE_OPENAI_DEPLOYMENT = module.azure_openai.deployment_name
    AZURE_CLIENT_ID         = module.identity.client_id
    LOG_LEVEL               = "INFO"
    LOG_FORMAT              = "json"
    # Was left at Settings' own built-in default (30s) — verified live to be
    # too tight for this assistant's own architecture: app.ai.orchestrator
    # runs a tool-calling loop of up to AI_MAX_TOOL_ITERATIONS (6) sequential
    # Azure OpenAI round-trips per turn, and a single SDK-internal 429 retry
    # backoff alone can consume 7-15s of that budget — every real turn in
    # testing hit the 30s ceiling and tripped the circuit breaker
    # (AI_CIRCUIT_BREAKER_THRESHOLD=5 consecutive failures -> 60s lockout),
    # independent of whether azure_openai_deployment_capacity was enough.
    AI_REQUEST_TIMEOUT_SECONDS = "60"
    # Deliberately NOT module.container_apps_web.fqdn: that would create a
    # real cycle (web's own API_BASE_URL below needs container_apps_api.fqdn
    # in return — verified: `terraform validate` rejects the direct-reference
    # version with an actual Cycle error, not a hypothetical one). Predicted
    # instead, the same way apps/web/Dockerfile's own NEXT_PUBLIC_APP_URL
    # build-arg is predicted: a Container App's FQDN is always
    # "<container_app_name>.<environment default_domain>", and
    # container_app_name is this config's own literal, not something Azure
    # assigns — so this depends only on the environment, never on the web
    # module itself. Harmless either way once external_ingress below is
    # eventually flipped to false, since nothing browser-side calls this API
    # cross-origin anyway — apps/web/src/lib/api/client.ts is server-side only.
    CORS_ORIGINS = "https://${var.application_name}-web.${module.container_apps_environment.default_domain}"
  }

  secret_env_vars = {
    JWT_SECRET   = "jwt-secret"
    DATABASE_URL = "database-url"
  }

  # No default in the module itself (see its variables.tf) — this
  # environment's own explicit choice: stays `true` even now that web exists,
  # deliberately, as a working fallback (direct curl/`/docs` access) while
  # web's own API_BASE_URL wiring is first verified end-to-end. Flip to
  # false — matching docs/infrastructure/terraform.md's target architecture
  # (API internal-only, web is the public entry point) — as its own,
  # separate, deliberate apply once web is confirmed healthy.
  external_ingress = var.container_apps_external_ingress

  tags = merge(local.common_tags, { component = "api" })
}

# The web (Next.js) workload. Reuses module.identity unchanged — AcrPull is
# all it needs; it never touches Postgres, Key Vault secrets, or Azure OpenAI
# directly, only calls the API server-side (apps/web/src/lib/api/client.ts).
# No new azurerm_role_assignment, no new Key Vault secret — nothing in
# apps/web/.env.example is secret-shaped.
module "container_apps_web" {
  source = "../../modules/container-apps"

  container_app_environment_id = module.container_apps_environment.id
  container_app_name           = "${var.application_name}-web"
  container_name               = "web"
  resource_group_name          = module.resource_group.name
  location                     = var.location

  identity_id      = module.identity.id
  acr_login_server = module.acr.login_server
  container_image  = var.container_apps_web_image
  # create_migration_job left at its default (false) — web has no database.

  # Same override, same reasoning as container_apps_api above: verified live
  # that scale-to-zero (the module's own default, min_replicas = 0) pays a
  # real cold-start cost on the first request after any idle gap — a plain
  # `curl` to the web app's own FQDN took ~17s cold, before Playwright's own
  # 30s navigation timeout was even raised to account for it. One warm
  # replica removes that entirely, at the cost of continuous (still cheap:
  # 0.25 vCPU/0.5Gi) compute instead of genuinely $0 while idle.
  min_replicas = 1

  plain_env_vars = {
    # The API's own FQDN, reachable in-VNet (same Container Apps
    # environment) regardless of the API's own external_ingress setting.
    API_BASE_URL = "https://${module.container_apps_api.fqdn}"
    # AUTH_COOKIE_DOMAIN deliberately omitted — host-only cookies are
    # correct; no custom domain exists anywhere in this environment yet.
    # AI_REQUEST_TIMEOUT_MS deliberately omitted — apps/web/src does not
    # currently read it.
  }

  target_port       = 3000 # apps/web/Dockerfile EXPOSE 3000, not the module's 8000 (API) default.
  health_check_path = "/"  # apps/web's unauthenticated marketing page — module defaults to "/health" (API-only).
  external_ingress  = var.container_apps_web_external_ingress

  tags = merge(local.common_tags, { component = "web" })
}
