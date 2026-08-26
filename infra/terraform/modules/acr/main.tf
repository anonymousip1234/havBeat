# One Azure Container Registry. Repositories (havbeat-api, havbeat-web) are not
# created here or anywhere in Terraform — ACR creates a repository implicitly the
# first time an image is pushed to that name. Nothing is pushed by this phase.

resource "azurerm_container_registry" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = var.sku

  # No admin account, no long-lived username/password. The eventual deployment
  # architecture (Phase 6+) authenticates Container Apps to this registry via
  # Managed Identity + an `AcrPull` role assignment — there is deliberately no
  # credential of any kind for this module to output or for anything to leak.
  admin_enabled = false

  tags = var.tags
}
