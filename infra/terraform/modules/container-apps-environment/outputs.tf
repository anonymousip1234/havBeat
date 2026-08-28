output "id" {
  description = "The Container Apps Environment's own resource ID."
  value       = azurerm_container_app_environment.this.id
}

output "default_domain" {
  description = "Used to predict a not-yet-created Container App's FQDN before its first apply: an app's FQDN is always \"<container_app_name>.<this>\", and this value is fixed the moment the environment exists, before any given app inside it does."
  value       = azurerm_container_app_environment.this.default_domain
}
