variable "container_app_environment_id" {
  type        = string
  description = "The EXISTING Container Apps Environment's resource ID to deploy into — pass module.container_apps_environment.id. This module creates no environment of its own (see modules/container-apps-environment/), so more than one call to this module (api, web, ...) can share one environment without creating a second one."
}

variable "container_app_name" {
  type        = string
  description = "The Container App's own name — distinct from container_name below and from the environment's own name. E.g. \"havbeat-api\", \"havbeat-web\"."
}

variable "container_name" {
  type        = string
  description = "The container's own name inside the app's template block (e.g. \"api\", \"web\") — REQUIRED, no default, so every call site names it explicitly rather than this module guessing an app-specific value."
}

variable "resource_group_name" {
  type        = string
  description = "Pass module.resource_group.name."
}

variable "location" {
  type        = string
  description = "Azure region — pass the environment's var.location. Only used by the (optional) migration job; the Container App resource itself takes its region from the environment it deploys into."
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
  description = "module.identity.id — the identity's own resource ID (not principal_id, not client_id; see modules/identity/outputs.tf's own three-IDs warning). Attached to the Container App itself, and passed again as registry.identity and every secret.identity below — one identity, three attachment points, matching the three existing role assignments. Every app in a given environment shares this same identity (see modules/identity's own header comment)."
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
  description = "Non-secret environment variables (name -> value), e.g. AI_PROVIDER, AZURE_OPENAI_ENDPOINT, AZURE_CLIENT_ID, API_BASE_URL. Never put a secret value here — use secret_env_vars below instead."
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
  description = "Must match the image's own Dockerfile EXPOSE. Defaults to 8000 (apps/api/Dockerfile); apps/web's own call site must override this to 3000 (apps/web/Dockerfile)."
  default     = 8000
}

variable "health_check_path" {
  type        = string
  description = "HTTP path used for both liveness_probe and readiness_probe, on target_port. Defaults to \"/health\" (apps/api's own liveness endpoint — DB-free, rate-limit-exempt). Any other app must pass its own real unauthenticated path (e.g. apps/web passes \"/\", its unauthenticated marketing page)."
  default     = "/health"
}

# --------------------------------------------------------------------------- #
# Ingress — deliberately no default. docs/infrastructure/terraform.md's own
# target architecture specifies the API as internal-ingress-only (web carries
# public ingress) — but web's own Container App did not exist in any phase
# built before this one, so internal-only would have made this environment's
# own first deployment unreachable and unverifiable. Forcing an explicit
# value here means that trade-off is made once, visibly, by whoever calls
# this module — never silently defaulted either way.
# --------------------------------------------------------------------------- #

variable "external_ingress" {
  type        = bool
  description = "REQUIRED, no default. true = reachable from the public internet; false = only reachable from inside the same Container Apps environment (e.g. by another app in it)."
}

# --------------------------------------------------------------------------- #
# Migration job — a dedicated azurerm_container_app_job, manually triggered,
# never a migration-on-startup step inside the app itself. Reuses the same
# image/identity/registry/secrets/env vars as the app (variables above)
# rather than taking its own copies — the migration job needs the exact same
# runtime configuration to import `app.core.config.settings` cleanly
# (alembic/env.py reads DATABASE_URL from that same Settings object), and
# duplicating those maps at the call site would be a second place they could
# drift out of sync. See docs/infrastructure/terraform.md's Container Apps
# section for the full reasoning against per-replica startup migrations
# (concurrency risk once max_replicas > 1; wrong layer regardless).
#
# Optional — defaults to false. Only the API's call site sets this true; an
# app with no database of its own (web) gets no job at all.
# --------------------------------------------------------------------------- #

variable "create_migration_job" {
  type        = bool
  description = "Whether this call site should also create a manually-triggered `alembic upgrade head` job alongside the app. Defaults to false — only set true for an app that owns database migrations (the API)."
  default     = false
}

variable "migration_job_name" {
  type        = string
  description = "The Container App Job's own name — distinct from container_app_name above. Only meaningful (and only actually required) when create_migration_job = true; left null otherwise causes no error since the resource itself is never created."
  default     = null
}

variable "migration_job_timeout_seconds" {
  type        = number
  description = "REQUIRED by the resource itself (azurerm_container_app_job.replica_timeout_in_seconds has no provider-side default — verified against the installed schema) when create_migration_job = true. 600 (10 minutes) is comfortably above what `alembic upgrade head` needs for this schema's current migration count, with margin for a cold container start."
  default     = 600
}

variable "tags" {
  type    = map(string)
  default = {}
}
