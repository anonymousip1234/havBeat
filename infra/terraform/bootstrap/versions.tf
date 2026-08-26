terraform {
  required_version = "~> 1.15.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }

  # Deliberately no `backend` block: this root module *creates* the storage account
  # every other root's remote state depends on, so it cannot depend on that same
  # storage account for its own state without a circular dependency. Its state is
  # local, on purpose — see README.md in this directory for the operational
  # consequences of that and how it's mitigated.
}
