output "environment_id" {
  description = "The Container Apps Environment's own resource ID."
  value       = azurerm_container_app_environment.this.id
}

output "environment_default_domain" {
  value = azurerm_container_app_environment.this.default_domain
}

output "container_app_id" {
  value = azurerm_container_app.api.id
}

output "fqdn" {
  description = "The app's own reachable hostname — only meaningful when external_ingress = true (still set even for internal ingress, but then only reachable from inside the same Container Apps environment)."
  value       = azurerm_container_app.api.latest_revision_fqdn
}

output "outbound_ip_addresses" {
  description = "This app's outbound IP address(es) — the value a Postgres firewall rule would need if the private/VNet-integration path (docs/infrastructure/terraform.md's Container Apps section) is not the one in use. Not needed for the VNet-integrated path, where connectivity is private."
  value       = azurerm_container_app.api.outbound_ip_addresses
}

output "migration_job_id" {
  value = azurerm_container_app_job.migrate.id
}

output "migration_job_name" {
  description = "Pass to `az containerapp job start --name <this> --resource-group <rg>` to run migrations manually."
  value       = azurerm_container_app_job.migrate.name
}
