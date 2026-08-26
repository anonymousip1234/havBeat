provider "azurerm" {
  features {}
  # No credentials here, ever — see docs/infrastructure/terraform.md#authentication.
  # Resolved from ARM_* environment variables (a service principal, or OIDC federated
  # credentials in CI) or an active `az login` session for a human running this
  # locally. Nothing about this file changes between dev/staging/prod; only which
  # credentials the *caller's environment* happens to provide does.
}
