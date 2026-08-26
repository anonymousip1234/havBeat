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
