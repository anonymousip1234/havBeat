terraform {
  required_version = "~> 1.15.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
    # Phase 5C-1: generates the one PostgreSQL administrator password this
    # environment uses (see main.tf) — a local computation, like modules/naming's
    # suffix, not a call to any Azure API. No credentials of its own, ever.
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}
