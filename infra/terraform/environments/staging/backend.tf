terraform {
  # Deliberately empty — a partial configuration. Real values (storage account name,
  # container, blob key, subscription id) are supplied at `terraform init` time via
  # `-backend-config=backend.hcl` (gitignored — see backend.hcl.example in this
  # directory), never committed here. This is what keeps the subscription ID out of
  # source per Phase 1's explicit requirement, and is the only thing that actually
  # differs between dev/staging/prod's otherwise-identical backend.tf files (each
  # environment's backend.hcl points at a different blob `key`).
  backend "azurerm" {}
}
