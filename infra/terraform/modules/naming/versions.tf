terraform {
  required_version = "~> 1.15.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }

  # No `provider "azurerm" {}` block here, deliberately: this is a child module,
  # meant to be called by a root that already configures the provider (every
  # environment does). A module declaring its own provider block is a documented
  # Terraform anti-pattern for anything reusable — it stops inheriting the caller's
  # configuration.
  #
  # Confirmed empirically (not just assumed): `terraform init -backend=false` +
  # `terraform validate` still succeed run directly in this directory, with no
  # provider block and no credentials — validate doesn't require a resolvable
  # provider configuration, only `plan`/`apply` do. So this module stays in the CI
  # validation matrix standalone, same as before this data source was added.
}
