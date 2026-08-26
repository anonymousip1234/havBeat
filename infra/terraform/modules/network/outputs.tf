output "vnet_id" {
  value = azurerm_virtual_network.this.id
}

output "vnet_name" {
  value = azurerm_virtual_network.this.name
}

output "vnet_address_space" {
  value = azurerm_virtual_network.this.address_space
}

output "container_apps_subnet_id" {
  description = "For the future Container Apps environment's infrastructure_subnet_id (Phase 6)."
  value       = azurerm_subnet.container_apps.id
}

output "postgres_subnet_id" {
  description = "For the future Postgres Flexible Server's delegated_subnet_id (Phase 4B)."
  value       = azurerm_subnet.postgres.id
}
