output "environment" {
  value = local.environment
}

output "location" {
  value = var.location
}

output "resource_group_id" {
  value = module.resource_group.id
}

output "resource_group_name" {
  value = module.resource_group.name
}

output "resource_group_location" {
  value = module.resource_group.location
}

output "tags" {
  description = "The standard tag set every resource module should merge its own component tag onto."
  value       = local.common_tags
}

output "acr_id" {
  value = module.acr.id
}

output "acr_name" {
  value = module.acr.name
}

output "acr_login_server" {
  value = module.acr.login_server
}

output "vnet_id" {
  value = module.network.vnet_id
}

output "vnet_name" {
  value = module.network.vnet_name
}

output "vnet_address_space" {
  value = module.network.vnet_address_space
}

output "container_apps_subnet_id" {
  value = module.network.container_apps_subnet_id
}

output "postgres_subnet_id" {
  value = module.network.postgres_subnet_id
}

output "postgres_server_id" {
  value = module.postgres.server_id
}

output "postgres_server_name" {
  value = module.postgres.server_name
}

output "postgres_fqdn" {
  value = module.postgres.fqdn
}

output "postgres_database_name" {
  value = module.postgres.database_name
}

output "postgres_private_dns_zone_id" {
  description = "Null in dev — public access mode never creates one."
  value       = module.postgres.private_dns_zone_id
}

output "key_vault_id" {
  value = module.key_vault.id
}

output "key_vault_name" {
  value = module.key_vault.name
}

output "key_vault_uri" {
  value = module.key_vault.uri
}

output "identity_id" {
  description = "Pass to a future Container App's `identity.identity_ids`."
  value       = module.identity.id
}

output "identity_name" {
  value = module.identity.name
}

output "identity_client_id" {
  description = "What a future Container App authenticates as at runtime (e.g. AZURE_CLIENT_ID) — see modules/identity/outputs.tf for how this differs from principal_id and id."
  value       = module.identity.client_id
}

output "identity_principal_id" {
  description = "Azure AD object ID granted Key Vault Secrets User (this vault only) and AcrPull (this registry only) below."
  value       = module.identity.principal_id
}

# No value output for the secret itself — only its non-secret coordinates.
# Whoever configures the deployed application reads the actual password from
# Key Vault directly (`az keyvault secret show`, or the app's own Managed
# Identity at runtime), never from `terraform output`.

output "postgres_admin_password_secret_id" {
  description = "Versioned Key Vault secret ID for the PostgreSQL administrator password — pass to whatever later reads it (e.g. a future Container App's Key Vault secret reference)."
  value       = azurerm_key_vault_secret.postgres_admin_password.id
}

output "postgres_admin_password_secret_name" {
  value = azurerm_key_vault_secret.postgres_admin_password.name
}

# No key/credential output for Azure OpenAI, ever — see modules/azure-openai's
# own outputs.tf. Only non-secret configuration a future Container App (Phase
# 6) and Phase 5C-3E's application migration will need.

output "azure_openai_id" {
  value = module.azure_openai.id
}

output "azure_openai_name" {
  value = module.azure_openai.name
}

output "azure_openai_endpoint" {
  description = "Configuration, not a secret — the future AZURE_OPENAI_ENDPOINT value."
  value       = module.azure_openai.endpoint
}

output "azure_openai_deployment_name" {
  description = "The future AZURE_OPENAI_DEPLOYMENT value."
  value       = module.azure_openai.deployment_name
}

output "log_analytics_workspace_id" {
  value = azurerm_log_analytics_workspace.container_apps.id
}

output "container_apps_environment_id" {
  value = module.container_apps_environment.id
}

output "container_apps_environment_default_domain" {
  description = "Used to predict web's (or any future app's) FQDN before its first apply — an app's FQDN is always \"<container_app_name>.<this>\"."
  value       = module.container_apps_environment.default_domain
}

output "container_app_api_fqdn" {
  description = "Only reachable when var.container_apps_external_ingress is true."
  value       = module.container_apps_api.fqdn
}

output "container_app_web_fqdn" {
  description = "Only reachable when var.container_apps_web_external_ingress is true."
  value       = module.container_apps_web.fqdn
}
