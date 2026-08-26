# Deliberately no admin_username/admin_password outputs — admin_enabled is false,
# so those attributes are never populated by Azure in the first place, and nothing
# here would expose a credential even if a future edit tried to reference them.

output "id" {
  value = azurerm_container_registry.this.id
}

output "name" {
  value = azurerm_container_registry.this.name
}

output "login_server" {
  description = "e.g. crhavbeatdev<suffix>.azurecr.io — the hostname images are pushed to and pulled from."
  value       = azurerm_container_registry.this.login_server
}
