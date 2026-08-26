# No administrator_password output, no connection-string-with-credentials output —
# deliberately. The FQDN + database name below are enough for whoever configures
# the app's DATABASE_URL to build the connection string themselves, entering the
# password from wherever they got it (the same TF_VAR_... value used to apply
# this module) — Terraform never hands that value back out through an output.

output "server_id" {
  value = azurerm_postgresql_flexible_server.this.id
}

output "server_name" {
  value = azurerm_postgresql_flexible_server.this.name
}

output "fqdn" {
  description = "e.g. psql-havbeat-dev<suffix>.postgres.database.azure.com — the host component of DATABASE_URL. Reachability depends on network mode: publicly resolvable in dev's public-access mode, resolvable only from inside the VNet (via the private DNS zone this module creates) in staging/prod's private-access mode."
  value       = azurerm_postgresql_flexible_server.this.fqdn
}

output "database_name" {
  value = azurerm_postgresql_flexible_server_database.app.name
}

output "private_dns_zone_id" {
  description = "Null in dev (public access mode never creates one)."
  value       = local.use_private_access ? azurerm_private_dns_zone.postgres[0].id : null
}
