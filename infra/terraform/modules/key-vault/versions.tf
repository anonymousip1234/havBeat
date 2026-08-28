terraform {
  required_version = "~> 1.15.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }

  # No `provider "azurerm" {}` block here, deliberately — same reasoning as every
  # other child module in this repo (see modules/naming/versions.tf): a reusable
  # module inherits the calling root's provider configuration rather than
  # declaring its own, and `terraform validate` (unlike `plan`/`apply`) doesn't
  # require a resolvable provider configuration either way.
}
