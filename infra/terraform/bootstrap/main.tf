provider "azurerm" {
  features {}
  # No credentials here — resolved from ARM_* environment variables or an active
  # `az login` session, same as every environment root. See ../README.md.

  # Required because of `shared_access_key_enabled = false` below, not optional
  # polish: with storage-account keys disabled, the provider's own post-create
  # "wait for the Blob Service to become available" check (and every later data-
  # plane operation against this storage account — creating the `tfstate`
  # container, etc.) defaults to key-based auth unless told otherwise, and fails
  # with `403 KeyBasedAuthenticationNotPermitted` the moment it tries. This tells
  # the provider to authenticate to Storage data-plane operations as the same
  # Azure AD identity already running `terraform apply` (a human's `az login`
  # session), instead — see ../README.md for the RBAC role that identity needs
  # for this to actually succeed, not just stop erroring at this specific step.
  storage_use_azuread = true
}

# Deliberately NOT using ../modules/naming here: that module's `environment` variable
# is validated to one of dev/staging/prod specifically (see modules/naming/variables.tf)
# because it names resources that belong to exactly one deployment environment. The
# state-storage account isn't that — it holds all three environments' state at once —
# so it gets its own small, directly-computed name below rather than being forced
# through a contract that doesn't fit it.
locals {
  name_base    = "${var.application_name}-tfstate"
  name_compact = lower(replace(local.name_base, "-", ""))
}

# One resource group, dedicated to Terraform's own backend infrastructure — kept
# separate from every application resource group so that access to it can be
# restricted independently (see ../README.md's "protecting production state" section).
resource "azurerm_resource_group" "tfstate" {
  name     = "rg-${local.name_base}"
  location = var.location

  tags = {
    application = var.application_name
    environment = "tfstate"
    managed_by  = "terraform-bootstrap"
    owner       = var.application_name
    component   = "state-backend"
  }
}

resource "azurerm_storage_account" "tfstate" {
  name                = substr(local.name_compact, 0, 24)
  resource_group_name = azurerm_resource_group.tfstate.name
  location            = azurerm_resource_group.tfstate.location

  account_tier             = "Standard"
  account_replication_type = "GRS" # geo-redundant: state survives a regional outage
  min_tls_version          = "TLS1_2"

  # Both together are the actual "protect production state" mechanism at this layer:
  # versioning means an environment's state can be rolled back to any prior write,
  # and soft delete means an accidental blob deletion is recoverable rather than final.
  blob_properties {
    versioning_enabled = true

    delete_retention_policy {
      days = 30
    }
    container_delete_retention_policy {
      days = 30
    }
  }

  # Azure AD (Entra ID) auth only — storage account keys are disabled outright, so
  # there is no long-lived shared secret for state access at all, only per-identity
  # RBAC role assignments (documented in ../README.md). Every environment's backend.tf
  # sets `use_azuread_auth = true` to match.
  shared_access_key_enabled = false

  # Public network access stays enabled for now (see Phase 0.1 §8): a private
  # endpoint would need the VNet infrastructure the api/postgres private-networking
  # work introduces in a later phase. Blob access itself is never anonymous —
  # `allow_nested_items_to_be_public = false` refuses public blob/container ACLs
  # independent of the network-layer setting above, and every access is already
  # Azure-AD-identity-scoped per the key setting above.
  allow_nested_items_to_be_public = false

  tags = {
    application = var.application_name
    environment = "tfstate"
    managed_by  = "terraform-bootstrap"
    owner       = var.application_name
    component   = "state-backend"
  }
}

resource "azurerm_storage_container" "tfstate" {
  name                  = var.state_container_name
  storage_account_id    = azurerm_storage_account.tfstate.id
  container_access_type = "private"
}
