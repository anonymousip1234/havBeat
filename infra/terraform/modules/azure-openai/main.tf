# One Azure OpenAI (Cognitive Services) account plus one model deployment under
# it. Phase 5C-3D — infrastructure only. No role assignment lives here (see the
# module-level comment below); no API key is ever read from, or written to, any
# output of this module; application code still authenticates with
# AZURE_OPENAI_API_KEY until Phase 5C-3E migrates it — this module exists so
# that migration has somewhere real to point at.

resource "azurerm_cognitive_account" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  kind                = "OpenAI"
  sku_name            = var.sku_name

  # Required for Azure AD/Entra ID token authentication against this account to
  # work at all (verified against the azurerm provider's own documentation,
  # not assumed) — some Azure OpenAI client libraries resolve the endpoint via
  # this subdomain rather than the account name directly. Set equal to the
  # account's own (already globally-unique) name — see variables.tf's
  # description of why this module tracks one name, not two.
  custom_subdomain_name = var.name

  public_network_access_enabled = var.public_network_access_enabled

  # The actual point of this migration. false by default — see variables.tf.
  # Disabling this at the resource level means a leaked or manually-generated
  # API key authenticates nothing, regardless of application code; RBAC +
  # Managed Identity (the role assignment each environment root adds, scoped
  # to this account) becomes the only way in.
  local_auth_enabled = var.local_auth_enabled

  # No `identity` block: that would give *this account* its own identity to
  # authenticate *outward* as (e.g. to reach a customer-managed encryption key
  # in Key Vault) — a different, unrelated scenario from this migration's
  # actual direction, which is the *application's* existing Managed Identity
  # (Phase 5B) authenticating *inward* to this account. Not needed here.
  #
  # No `network_acls` block: no private endpoint or IP allow-list exists yet,
  # consistent with `public_network_access_enabled` above and with Phase 5A's
  # identical posture for Key Vault.

  tags = var.tags

  # No admin_key/primary_access_key/secondary_access_key referenced anywhere
  # in this module — deliberately. Azure still generates this key material on
  # the account regardless of local_auth_enabled (a platform behavior no
  # Terraform argument suppresses), but nothing in this module's resources,
  # variables, or outputs ever reads, stores, or exposes it. Same reasoning as
  # modules/acr's `admin_enabled = false` and its own "no admin credential
  # outputs" comment.
}

resource "azurerm_cognitive_deployment" "this" {
  name                 = var.deployment_name
  cognitive_account_id = azurerm_cognitive_account.this.id

  model {
    format  = var.model_format
    name    = var.model_name
    version = var.model_version
  }

  sku {
    name     = var.deployment_sku_name
    capacity = var.deployment_capacity
  }

  version_upgrade_option = var.version_upgrade_option
}

# --------------------------------------------------------------------------- #
# No azurerm_role_assignment in this module, deliberately — following the
# exact Phase 5B precedent (Key Vault Secrets User / AcrPull): a role
# assignment that scopes *this* account's ID to *another* module's identity
# principal spans two resource types this module has no reason to know about.
# Each environment's own root wires that up directly — see environments/{dev,
# staging,prod}/main.tf and docs/infrastructure/terraform.md's Azure OpenAI
# section.
# --------------------------------------------------------------------------- #
