variable "name" {
  type        = string
  description = "Container Apps Environment name — pass module.naming.container_apps_environment_name (or an equivalent computed name; this module does not compute its own)."
}

variable "container_app_name" {
  type        = string
  description = "The Container App's own name — distinct from the environment's name above. One environment can eventually host more than one app (api, web); this module creates exactly one."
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
# Networking — Consumption-only, deliberately. See this module's own README
# note / docs/infrastructure/terraform.md's Container Apps section for the full
# reasoning: a Consumption-only environment must NOT have its subnet delegated
# (unlike a Workload Profiles environment, which requires delegation to
# Microsoft.App/environments) and needs only a /23 at minimum — verified
# against Microsoft's own documented requirement, not assumed. The existing
# `snet-container-apps` subnet (module.network, Phase 4A) already satisfies
# both: no delegation block, /23. Passing it here requires zero changes to
# that subnet.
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

# --------------------------------------------------------------------------- #
# Identity / registry / secrets — every one of these reuses an existing
# resource ID from another module. This module creates no identity, no
# registry, and no vault of its own, and grants no new RBAC — the three role
# assignments each already-referenced resource needs (AcrPull, Key Vault
# Secrets User, Cognitive Services OpenAI User) were already created in
# Phase 5B/5C-3D, scoped to the same identity this module attaches.
# --------------------------------------------------------------------------- #

variable "identity_id" {
  type        = string
  description = "module.identity.id — the identity's own resource ID (not principal_id, not client_id; see modules/identity/outputs.tf's own three-IDs warning). Attached to the Container App itself, and passed again as registry.identity and every secret.identity below — one identity, three attachment points, matching the three existing role assignments."
}

variable "acr_login_server" {
  type        = string
  description = "module.acr.login_server. No admin_username/admin_password anywhere — pull auth is identity-based only (identity_id above, granted AcrPull already)."
}

variable "container_image" {
  type        = string
  description = "Full image reference, e.g. \"crhavbeatdev<suffix>.azurecr.io/havbeat-api:<git-sha>\" (that host part is var.acr_login_server, above). REQUIRED, no default — this module cannot invent an image that doesn't exist yet; a real image must already be pushed to the registry before this module's first successful apply."
}

variable "key_vault_secret_refs" {
  type        = map(string)
  description = "Container-App-local secret name -> full Key Vault secret URI (e.g. { jwt-secret = \"https://kv-havbeat-dev<suffix>.vault.azure.net/secrets/jwt-secret\" }). Each becomes one `secret { key_vault_secret_id = ... }` block, resolved by the platform at container start via identity_id — never a plaintext value in this module, a variable, or Terraform state."
  default     = {}
}

variable "plain_env_vars" {
  type        = map(string)
  description = "Non-secret environment variables (name -> value), e.g. AI_PROVIDER, AZURE_OPENAI_ENDPOINT, AZURE_CLIENT_ID. Never put a secret value here — use secret_env_vars below instead."
  default     = {}
}

variable "secret_env_vars" {
  type        = map(string)
  description = "Environment variable name -> the matching key in key_vault_secret_refs (not the secret's own Container-App-local `secret.name`, which this module derives from the same map key — see main.tf). E.g. { JWT_SECRET = \"jwt-secret\", DATABASE_URL = \"database-url\" }."
  default     = {}
}

# --------------------------------------------------------------------------- #
# Sizing — cheapest viable dev posture. See docs/infrastructure/terraform.md's
# Container Apps section for the full reasoning (scale-to-zero, smallest
# Consumption-plan CPU/memory increment).
# --------------------------------------------------------------------------- #

variable "cpu" {
  type        = number
  description = "vCPU, in the Consumption plan's own units. 0.25 is the smallest increment."
  default     = 0.25
}

variable "memory" {
  type        = string
  description = "Must pair with `cpu` per Azure's fixed CPU:memory ratio table for the Consumption plan — 0.5Gi is the smallest pairing for 0.25 vCPU."
  default     = "0.5Gi"
}

variable "min_replicas" {
  type        = number
  description = "0 — scale-to-zero. Genuinely $0 compute cost while idle, appropriate for a dev environment nobody is continuously hitting."
  default     = 0
}

variable "max_replicas" {
  type        = number
  description = "1 — no load-testing need in dev; caps any cost surprise at a single replica."
  default     = 1
}

variable "target_port" {
  type        = number
  description = "Must match the Dockerfile's own EXPOSE — 8000, verified against apps/api/Dockerfile, not assumed."
  default     = 8000
}

# --------------------------------------------------------------------------- #
# Ingress — deliberately no default. docs/infrastructure/terraform.md's own
# target architecture specifies the API as internal-ingress-only (web carries
# public ingress) — but web's own Container App does not exist in any phase
# built so far, so internal-only would make this environment's own first
# deployment unreachable and unverifiable. Forcing an explicit value here
# means that trade-off is made once, visibly, by whoever calls this module —
# never silently defaulted either way.
# --------------------------------------------------------------------------- #

variable "external_ingress" {
  type        = bool
  description = "REQUIRED, no default. true = reachable from the public internet (the only option that makes this environment's first deployment independently testable, given web's Container App doesn't exist yet); false = matches the documented long-term target architecture, but only once something else in the same environment can reach it."
}

# --------------------------------------------------------------------------- #
# Migration job — a dedicated azurerm_container_app_job, manually triggered,
# never a migration-on-startup step inside the API app itself. Reuses the
# same image/identity/registry/secrets/env vars as the app (variables above)
# rather than taking its own copies — the migration job needs the exact same
# runtime configuration to import `app.core.config.settings` cleanly
# (alembic/env.py reads DATABASE_URL from that same Settings object), and
# duplicating those maps at the call site would be a second place they could
# drift out of sync. See docs/infrastructure/terraform.md's Container Apps
# section for the full reasoning against per-replica startup migrations
# (concurrency risk once max_replicas > 1; wrong layer regardless).
# --------------------------------------------------------------------------- #

variable "migration_job_name" {
  type        = string
  description = "The Container App Job's own name — distinct from container_app_name above."
}

variable "migration_job_timeout_seconds" {
  type        = number
  description = "REQUIRED by the resource itself (azurerm_container_app_job.replica_timeout_in_seconds has no provider-side default — verified against the installed schema). 600 (10 minutes) is comfortably above what `alembic upgrade head` needs for this schema's current migration count, with margin for a cold container start."
  default     = 600
}

variable "tags" {
  type    = map(string)
  default = {}
}
