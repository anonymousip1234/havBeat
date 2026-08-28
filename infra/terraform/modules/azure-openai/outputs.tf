# No key/credential outputs, anywhere — deliberately. `azurerm_cognitive_account`
# does expose `primary_access_key`/`secondary_access_key` attributes (Azure
# generates this key material regardless of `local_auth_enabled`, a platform
# behavior this module cannot suppress), but neither is referenced here or
# anywhere else in this module. Same posture as modules/acr's own outputs.tf.

output "id" {
  description = "The account's own resource ID — pass to the environment root's azurerm_role_assignment `scope` (Cognitive Services OpenAI User)."
  value       = azurerm_cognitive_account.this.id
}

output "name" {
  value = azurerm_cognitive_account.this.name
}

output "endpoint" {
  description = "e.g. https://aoai-havbeat-dev<suffix>.openai.azure.com/ — configuration, not a secret. This is what a future Container App's AZURE_OPENAI_ENDPOINT env var would be set to (Phase 6), and what Phase 5C-3E's application code will read once it stops requiring an API key alongside it."
  value       = azurerm_cognitive_account.this.endpoint
}

output "deployment_name" {
  description = "Matches whatever the application's AZURE_OPENAI_DEPLOYMENT config must be set to — an arbitrary label (var.deployment_name), not a model identifier."
  value       = azurerm_cognitive_deployment.this.name
}

output "location" {
  value = azurerm_cognitive_account.this.location
}
