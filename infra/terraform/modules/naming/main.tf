# Storage accounts, Container Registries, and Key Vaults are unique across ALL of
# Azure, not just this subscription — "havbeat-dev" alone is not enough to guarantee
# that. `azurerm_client_config` reads the subscription Terraform is already
# authenticated against; it requires no extra credentials beyond what `plan`/`apply`
# already need, and — importantly — data source *reads* only happen at plan/apply
# time, never at `validate` time, so this does not break `terraform validate`
# running with zero Azure access (confirmed empirically, not just assumed: see
# docs/infrastructure/terraform.md#deterministic-uniqueness).
data "azurerm_client_config" "current" {}

locals {
  # Human-readable form: used wherever Azure allows hyphens and a generous length
  # (resource groups, Postgres, Container Apps environment, Log Analytics, App
  # Insights, Managed Identity — all well under their limits even at max input length,
  # and none of them are globally unique, so none of them need `unique_suffix`).
  base = "${var.application_name}-${var.environment}"

  # Alphanumeric-only form (no hyphens): required by the two resource types with the
  # tightest, hyphen-free naming rules — Storage Accounts and Container Registries.
  compact = lower(replace("${var.application_name}${var.environment}", "-", ""))

  # Deterministic, stable, non-secret uniqueness suffix — see outputs.tf for exactly
  # which names use it and why, and docs/infrastructure/terraform.md for the full
  # write-up of this algorithm and the alternatives it was chosen over.
  #
  # sha1() of the subscription ID (a GUID, not a secret — it identifies an account,
  # it does not authenticate one) truncated to 6 hex characters: the same
  # subscription always produces the same suffix, forever, with no random_id
  # resource and nothing to persist or coordinate across machines. Truncating a hash
  # rather than using the raw subscription ID means the globally-visible resource
  # name (some of these get public DNS labels) never directly contains or reveals
  # the actual subscription ID.
  unique_suffix = substr(sha1(data.azurerm_client_config.current.subscription_id), 0, 6)
}
