variable "name" {
  type        = string
  description = "Account name — pass module.naming.azure_openai_name. 2-64 chars, alphanumeric and hyphens; the naming module already appends the deterministic uniqueness suffix, don't re-derive it here. Also used, unchanged, as this resource's own `custom_subdomain_name` (see main.tf) — there is no reason for these two to ever differ."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group this account belongs to — pass module.resource_group.name. This module never creates its own resource group."
}

variable "location" {
  type        = string
  description = "Azure region. Pass the environment's var.location by default — but Azure OpenAI model/deployment availability varies by region in ways the other resource types in this repo don't have to consider (verified: e.g. gpt-4o-mini's Standard deployment SKU is not offered in every region this repo's environments default to). If the model your environment actually needs isn't available in that region, override this input specifically for this module's call — never silently change the environment's own var.location, which every other resource in the environment still needs to share."
}

# --------------------------------------------------------------------------- #
# Account-level configuration
# --------------------------------------------------------------------------- #

variable "sku_name" {
  type        = string
  description = "Cognitive Services account SKU. \"S0\" is not a cost/tier choice to expose per environment — it is the only sku_name Azure's Cognitive Services resource provider accepts for kind = \"OpenAI\" accounts, a platform constraint, not a decision this module makes. Hardcoded in main.tf instead of exposed as a variable, unlike modules/acr's genuinely multi-valued sku."
  default     = "S0"

  validation {
    condition     = var.sku_name == "S0"
    error_message = "sku_name must be \"S0\" — the only value Azure's Cognitive Services resource provider accepts for an OpenAI-kind account."
  }
}

variable "public_network_access_enabled" {
  type        = bool
  description = "true for now, in every environment — no private endpoint exists yet, same posture Phase 5A already established for Key Vault (public access, protected by RBAC/identity rather than network isolation, until the Container Apps networking architecture justifies a private endpoint). See docs/infrastructure/terraform.md's Azure OpenAI section for the future hardening path."
  default     = true
}

# --------------------------------------------------------------------------- #
# Authentication posture — the whole point of this migration.
# --------------------------------------------------------------------------- #

variable "local_auth_enabled" {
  type        = bool
  description = "false by default, deliberately: disables API-key-based authentication against this account at the Azure resource level, not just by application-code convention. This is the strongest available enforcement of \"the application architecture must not consume API keys\" — a role assignment and application code discipline both express intent, but a disabled local-auth account makes key-based calls fail outright regardless of who tries them. Azure still generates key material for the account either way (that's a platform behavior this module cannot suppress), but with this false, those keys authenticate nothing. Override to true only as a deliberate, temporary bridge if interim key-based testing is genuinely needed before Phase 5C-3E's application migration ships — flip it back once that's done."
  default     = false
}

variable "tags" {
  type        = map(string)
  description = "Tags for the account. Callers should merge their own component tag onto the environment's common tag set."
  default     = {}
}

# --------------------------------------------------------------------------- #
# Model deployment — see docs/infrastructure/terraform.md's Azure OpenAI
# section for the full reasoning behind leaving these required, with no
# default anywhere (including each environment's own variables.tf). Model and
# deployment-type availability by region genuinely changes over time — this
# audit (Phase 5C-3D) verified, via public Azure documentation, that the one
# model name found anywhere in this repository's own code (`gpt-4o-mini`, an
# incidental comment in app/ai/provider.py from a past live-testing session,
# never a formal specification) is NOT available as a "Standard" deployment in
# this repo's default region (eastus) at all, and its "GlobalStandard"
# deployment (which is available in eastus today) is itself scheduled for
# retirement October 1, 2026. Hardcoding it as a default here would mean
# baking in a decision this audit has *specific, dated evidence* is a poor
# one — the responsible choice is to require the operator applying this for
# real to choose a model that is actually current at that time, not whatever
# was true when this module was written.
# --------------------------------------------------------------------------- #

variable "deployment_name" {
  type        = string
  description = "The deployment's own name — an arbitrary label the application's AZURE_OPENAI_DEPLOYMENT config must match, not a model identifier itself. Defaulted, unlike the model/SKU choices below, because there's no availability constraint on a label you choose yourself."
  default     = "chat"
}

variable "model_format" {
  type        = string
  description = "The model catalog format Azure Cognitive Services deployments use for first-party OpenAI models."
  default     = "OpenAI"
}

variable "model_name" {
  type        = string
  description = "REQUIRED, no default anywhere in this repo. See the block comment above: do not default this to a model name found only in an incidental code comment — verify current availability for your target region at the time you actually apply this, then supply it explicitly."
}

variable "model_version" {
  type        = string
  description = "REQUIRED, no default. The underlying azurerm_cognitive_deployment resource technically allows omitting this (Azure would then pick a default version), but this module requires an explicit value deliberately — pinning avoids a silent version change on some future re-apply, and forces the same current-availability check called out for model_name above."
}

variable "deployment_sku_name" {
  type        = string
  description = "REQUIRED, no default. E.g. \"Standard\", \"GlobalStandard\", \"ProvisionedManaged\" — Azure's deployment-type tiers, which is exactly the dimension this audit found to be region- and model-specific and already shifting (see the block comment above). Must be chosen alongside model_name/model_version/location together, not independently."
}

variable "deployment_capacity" {
  type        = number
  description = "Throughput capacity, in the deployment SKU's own units (Standard/GlobalStandard: 1,000 tokens-per-minute per unit). Defaulted, unlike the availability-constrained values above — this is a scaling/cost knob with no \"wrong\" starting value, not an availability decision. 1 is Azure's own smallest unit and this repo's own default posture (cheapest first, scale later) used everywhere else (e.g. modules/postgres's storage_mb, modules/acr's Basic sku)."
  default     = 1
}

variable "version_upgrade_option" {
  type        = string
  description = "How Azure handles this deployment once its pinned model_version is retired. \"OnceNewDefaultVersionAvailable\" (the provider's own default, made explicit here rather than left implicit) auto-migrates to whatever Azure designates as the new default — relevant given this audit found the one model name this repo's code has ever mentioned is already on a retirement timeline. The alternative, \"NoAutoUpgrade\", pins forever and requires a deliberate operator action when the version retires (the deployment simply stops accepting new requests at that point). Neither is a wrong choice; this default only means \"don't silently rely on whatever the provider's own default happens to be\" — it's the same value, just stated instead of implicit."
  default     = "OnceNewDefaultVersionAvailable"

  validation {
    condition     = contains(["OnceNewDefaultVersionAvailable", "OnceCurrentVersionExpired", "NoAutoUpgrade"], var.version_upgrade_option)
    error_message = "version_upgrade_option must be one of: OnceNewDefaultVersionAvailable, OnceCurrentVersionExpired, NoAutoUpgrade (Azure's own allowed values)."
  }
}
