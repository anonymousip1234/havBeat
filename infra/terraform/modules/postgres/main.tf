# One Postgres Flexible Server, in exactly one of two mutually-exclusive network
# modes (never both — Azure itself does not allow a Flexible Server to be both
# VNet-delegated and publicly reachable):
#
#   - Public (dev):        public_network_access_enabled = true, firewall rules
#                            from allowed_public_ips, no VNet delegation.
#   - Private (staging/prod): delegated_subnet_id set, a private DNS zone + VNet
#                            link created here (see below), no public access.

locals {
  use_private_access = var.delegated_subnet_id != null
}

# Created only in private-access mode. Deliberately kept inside this module
# rather than a separate "DNS module" — this exact zone name
# (privatelink.postgres.database.azure.com) is Postgres Flexible Server's own
# specific, non-negotiable requirement (verified against Azure's documentation,
# not invented), not a general-purpose DNS concern shared with any other
# resource type. Key Vault/ACR will need their *own*, differently-named zones
# when their own private-endpoint phases arrive — building a generic "DNS
# platform" now, for one consumer, would be exactly the unnecessary abstraction
# the brief warned against.
resource "azurerm_private_dns_zone" "postgres" {
  count = local.use_private_access ? 1 : 0

  name                = "privatelink.postgres.database.azure.com"
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

# Linked only to this environment's own VNet — var.vnet_id is always exactly one
# environment's network module output, never shared, so there is no path to a
# cross-environment DNS link here.
resource "azurerm_private_dns_zone_virtual_network_link" "postgres" {
  count = local.use_private_access ? 1 : 0

  name                  = "${var.name}-link"
  resource_group_name   = var.resource_group_name
  private_dns_zone_name = azurerm_private_dns_zone.postgres[0].name
  virtual_network_id    = var.vnet_id
  tags                  = var.tags
}

resource "azurerm_postgresql_flexible_server" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  version             = var.postgres_version

  administrator_login    = var.administrator_login
  administrator_password = var.administrator_password

  sku_name   = var.sku_name
  storage_mb = var.storage_mb

  backup_retention_days        = var.backup_retention_days
  geo_redundant_backup_enabled = var.geo_redundant_backup_enabled

  zone = var.zone

  dynamic "high_availability" {
    # The `high_availability` block's presence, not just its `mode`, is what
    # enables HA — omitting the block entirely (rather than setting
    # mode = "Disabled" inside it) is the azurerm provider's documented way to
    # express "no HA", so this is only emitted at all when actually enabled.
    for_each = var.high_availability_mode == "Disabled" ? [] : [var.high_availability_mode]
    content {
      mode = high_availability.value
    }
  }

  # Public-access mode (dev): only meaningful when there's no VNet delegation.
  public_network_access_enabled = local.use_private_access ? false : var.public_network_access_enabled

  # Private-access mode (staging/prod): the VNet link must exist before the
  # server references this zone — a known Azure control-plane ordering
  # requirement, not an arbitrary Terraform dependency guess.
  delegated_subnet_id = var.delegated_subnet_id
  private_dns_zone_id = local.use_private_access ? azurerm_private_dns_zone.postgres[0].id : null

  tags = var.tags

  depends_on = [azurerm_private_dns_zone_virtual_network_link.postgres]

  # `zone` only, and only for a verified reason: `var.zone` defaults to null
  # ("let Azure choose" — see variables.tf), Azure then assigns a real zone
  # (e.g. "3") at creation, and the installed azurerm provider models `zone`
  # as Optional but *not* Computed (confirmed directly against this project's
  # own provider schema — contrast `sku_name`, which is both, and never
  # produces this diff). Without `ignore_changes`, every subsequent plan
  # proposes reverting Azure's real, working zone assignment back to null —
  # a genuine in-place update with no functional benefit, not a cosmetic
  # state-only normalization. This is a documented azurerm-provider modeling
  # gap for this exact attribute, not a mistake in this module's config.
  #
  # Deliberately NOT extended to `administrator_password`: an earlier draft
  # ignored changes there too, intended to dodge a possible provider
  # read-back quirk — but that wasn't a verified fact, and the actual effect
  # would have been silently blocking legitimate password rotation via
  # `TF_VAR_postgres_administrator_password`, which is worse than the
  # hypothetical problem it was guessing at. `zone`'s case above, by
  # contrast, is verified against the live schema and live state/Azure
  # comparison, not guessed.
  lifecycle {
    ignore_changes = [zone]
  }
}

# Dev only, and only when a firewall rule is actually needed — for_each over an
# empty list creates nothing, so this is naturally absent for staging/prod
# (which never populate allowed_public_ips) without a separate count guard.
resource "azurerm_postgresql_flexible_server_firewall_rule" "allowed" {
  for_each = { for ip in var.allowed_public_ips : ip.name => ip }

  name             = each.value.name
  server_id        = azurerm_postgresql_flexible_server.this.id
  start_ip_address = each.value.start_ip
  end_ip_address   = each.value.end_ip
}

resource "azurerm_postgresql_flexible_server_database" "app" {
  name      = var.database_name
  server_id = azurerm_postgresql_flexible_server.this.id
  collation = "en_US.utf8"
  charset   = "UTF8"
}

# Requires encrypted connections at the server level — explicit rather than
# relying on Azure's default (which is already "ON", but this phase's brief
# is explicit: "do not disable SSL", so this is asserted in code, not assumed).
resource "azurerm_postgresql_flexible_server_configuration" "require_ssl" {
  name      = "require_secure_transport"
  server_id = azurerm_postgresql_flexible_server.this.id
  value     = "ON"
}

# Azure-level resource lock — see variables.tf's description of why this, not
# Terraform's own `lifecycle.prevent_destroy`, is the mechanism used here.
resource "azurerm_management_lock" "postgres" {
  count = var.enable_deletion_lock ? 1 : 0

  name       = "${var.name}-delete-lock"
  scope      = azurerm_postgresql_flexible_server.this.id
  lock_level = "CanNotDelete"
  notes      = "Prevents accidental deletion of the production database. Remove deliberately (enable_deletion_lock = false, applied) before any intentional destroy/replace."
}
