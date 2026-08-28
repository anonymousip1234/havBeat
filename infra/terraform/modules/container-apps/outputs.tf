output "container_app_id" {
  value = azurerm_container_app.this.id
}

output "fqdn" {
  description = "The app's own reachable hostname — only meaningful when external_ingress = true (still set even for internal ingress, but then only reachable from inside the same Container Apps environment)."
  value       = azurerm_container_app.this.latest_revision_fqdn
}

output "outbound_ip_addresses" {
  description = "This app's outbound IP address(es) — the value a Postgres firewall rule would need if the private/VNet-integration path (docs/infrastructure/terraform.md's Container Apps section) is not the one in use. Not needed for the VNet-integrated path, where connectivity is private."
  value       = azurerm_container_app.this.outbound_ip_addresses
}

output "migration_job_id" {
  value = var.create_migration_job ? azurerm_container_app_job.migrate[0].id : null
}

output "migration_job_name" {
  description = "Pass to `az containerapp job start --name <this> --resource-group <rg>` to run migrations manually. Null when create_migration_job = false."
  value       = var.create_migration_job ? azurerm_container_app_job.migrate[0].name : null
}
