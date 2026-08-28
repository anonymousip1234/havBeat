# One Azure Key Vault. Phase 5A only — this module creates the vault itself and
# nothing inside it: no secrets, no access policies, no role assignments, no
# Managed Identity. See docs/infrastructure/terraform.md's Key Vault section for
# the full architecture (what Phase 5B+ layers on top of this).

# Key Vault requires an Azure AD tenant ID at creation. Derived here from the
# subscription Terraform is already authenticated against, the same way
# modules/naming derives the uniqueness suffix from `azurerm_client_config` —
# no extra credential, and this is a data source *read*, so it doesn't affect
# `terraform validate` running with zero Azure access (plan/apply-time only).
data "azurerm_client_config" "current" {}

resource "azurerm_key_vault" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = var.sku

  # RBAC authorization, not legacy access policies. This is the security model
  # for every environment — not something any environment should be able to
  # opt out of, so it's hardcoded here rather than exposed as a variable (same
  # reasoning as modules/acr's `admin_enabled = false`: a security-model
  # decision, not a per-environment tuning knob). The future identity model
  # (Phase 5B/6) grants access exclusively via `azurerm_role_assignment`
  # against this vault's scope — no `azurerm_key_vault_access_policy` resource
  # exists anywhere in this module or is planned for a later one.
  #
  # Named `rbac_authorization_enabled` as of azurerm v4.x — the older
  # `enable_rbac_authorization` name (still what Azure's own docs and most
  # tutorials call it) is deprecated in this provider version and slated for
  # removal in v5.0, so the current, non-deprecated name is used here.
  rbac_authorization_enabled = true

  # Soft delete itself is not a configurable on/off switch — Azure enforces it
  # unconditionally on every Key Vault; only the retention window is a choice.
  soft_delete_retention_days = var.soft_delete_retention_days

  # Irreversible once true and applied — see variables.tf's description and
  # docs/infrastructure/terraform.md for the full lifecycle writeup. Deliberately
  # NOT forced to true here for every environment; each environment's own
  # variables.tf makes (and documents) its own call.
  purge_protection_enabled = var.purge_protection_enabled

  # No private endpoint, no `network_acls` block — leaving `network_acls` unset
  # is the provider/Azure default of "Allow" (public), which is exactly this
  # phase's intended posture: public network access, protected by Azure RBAC on
  # the data plane rather than by network isolation. See docs/infrastructure/
  # terraform.md for the future private-endpoint hardening path.
  public_network_access_enabled = var.public_network_access_enabled

  tags = var.tags
}
