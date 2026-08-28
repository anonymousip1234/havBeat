# Modules

- `naming/` — pure name-string computation, added in Phase 1. No Azure resources,
  no provider requirement.
- `resource-group/` — Phase 2
- `acr/` — Phase 3
- `postgres/` — Phase 4
- `key-vault/` — Phase 5A. The vault only — no secrets, no access policies, no
  RBAC role assignments, no Managed Identity. RBAC authorization is enabled on
  the vault (`rbac_authorization_enabled = true`), but nothing is granted access
  yet; that's `identity/`'s job.
- `identity/` — Phase 5B. One `azurerm_user_assigned_identity` per environment,
  nothing else. The three role assignments that actually grant it access (Key
  Vault Secrets User on that environment's vault, AcrPull on that
  environment's registry, Cognitive Services OpenAI User on that
  environment's Azure OpenAI account) are *not* inside this module — they
  reference other modules' resource IDs, so they're wired up in each
  environment's own `main.tf` instead, the same place every other
  cross-module composition in this repo happens.
- `azure-openai/` — Phase 5C-3D. One Cognitive Services (`kind = "OpenAI"`)
  account and one model deployment per environment, `local_auth_enabled =
  false` by default (API-key auth disabled at the resource level — Managed
  Identity via the role assignment above is the only way in). No secrets, no
  API-key outputs, no role assignment (same reasoning as `identity/` above).
  Model name/version/deployment SKU are required inputs with no default
  anywhere — see the module's own `variables.tf` for why guessing one was
  deliberately avoided.

- `container-apps-environment/` — Phase 6, split out in the phase that added
  `apps/web` as a second Container App. One Consumption-only
  `azurerm_container_app_environment`, shared by every app (api, web, ...) in
  a given environment — called once per environment, not once per app.
- `container-apps/` — Phase 6. One `azurerm_container_app` (plus an optional
  manually-triggered migration job, `create_migration_job`) inside an
  EXISTING Container Apps Environment — called once per app (api, web, ...),
  each call passing `container-apps-environment/`'s own `id` output. Creates
  no identity, registry, vault, environment, or role assignment of its own —
  every one of those is an existing resource ID passed in from `identity/`,
  `acr/`, `key-vault/`, `container-apps-environment/` (Phase 5B/5C-3D already
  granted that identity everything it needs). `ingress.external_enabled` and
  `container_image` are required inputs with no default — see the module's
  own `variables.tf` for why (matches `azure-openai/`'s established pattern of
  not defaulting a genuinely environment/timing-dependent choice).

Reserved for a later phase, one module per Azure resource type, each called by every
environment that needs it with that environment's own variable values:

- `monitoring/` — Phase 7

Not created yet. Do not add resource logic here ahead of the phase that needs it —
this directory stays empty of a given module until that module's phase actually
requires it, so `terraform validate` never has to account for infrastructure no
environment references yet.
