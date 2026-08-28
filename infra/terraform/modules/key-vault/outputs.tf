# No secret-value outputs — this module creates zero secrets (intentional, see
# main.tf), so there is nothing of that kind to expose in the first place.

output "id" {
  value = azurerm_key_vault.this.id
}

output "name" {
  value = azurerm_key_vault.this.name
}

output "uri" {
  description = "e.g. https://kv-havbeat-dev<suffix>.vault.azure.net/ — the base URI a Managed Identity or SDK client uses to address this vault, once Phase 5B gives something a reason to."
  value       = azurerm_key_vault.this.vault_uri
}
