# This module creates no Azure resources — every output is a string computation.
# `terraform validate` needs no credentials for it either way (data source *reads*
# are a plan/apply-time concern, not a validate-time one) — but this module does now
# require the azurerm provider to be configured by whatever root calls it, so it's
# validated through each environment, not fully standalone. See versions.tf.
#
# The four genuinely globally-unique, non-subscription-scoped names below (storage
# account, container registry, key vault, postgres server) all get
# `local.unique_suffix` appended. Truncation order matters and is deliberate:
# the base/compact name is truncated to (limit - length(suffix)) *before* the
# suffix is appended, so the suffix — the part that actually prevents a global
# collision — is never the part silently cut off if a name ever gets long.

output "resource_group_name" {
  description = "e.g. rg-havbeat-dev — not globally unique (scoped to the subscription), no suffix needed."
  value       = "rg-${local.base}"
}

output "container_registry_name" {
  description = "Azure Container Registry name — alphanumeric only, 5-50 chars, globally unique."
  value       = "${substr("cr${local.compact}", 0, 50 - length(local.unique_suffix))}${local.unique_suffix}"
}

output "storage_account_name" {
  description = "Storage account name — lowercase alphanumeric only, 3-24 chars, globally unique."
  value       = "${substr(local.compact, 0, 24 - length(local.unique_suffix))}${local.unique_suffix}"
}

output "key_vault_name" {
  description = "Key Vault name — 3-24 chars, globally unique."
  value       = "${substr("kv-${local.base}", 0, 24 - length(local.unique_suffix))}${local.unique_suffix}"
}

output "postgres_server_name" {
  description = "Postgres Flexible Server name — 3-63 chars, globally unique (public DNS label even with private network access)."
  value       = "${substr("psql-${local.base}", 0, 63 - length(local.unique_suffix))}${local.unique_suffix}"
}

output "container_apps_environment_name" {
  description = "Shared Container Apps environment name (hosts both the api and web apps)."
  value       = "cae-${local.base}"
}

output "log_analytics_workspace_name" {
  value = "log-${local.base}"
}

output "application_insights_name" {
  value = "appi-${local.base}"
}

output "managed_identity_name" {
  value = "id-${local.base}"
}

output "virtual_network_name" {
  description = "e.g. vnet-havbeat-dev — not globally unique (resource-group-scoped), no suffix needed."
  value       = "vnet-${local.base}"
}
