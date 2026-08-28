# One Container Apps Environment (Consumption-only — no `workload_profile`
# block, deliberately omitted) and one Container App inside it. Phase 6.
#
# Every identity/registry/vault reference here is an EXISTING resource from
# another module (identity/, acr/, key-vault/) — this module creates none of
# those, and grants no new RBAC. The three role assignments the attached
# identity needs (AcrPull, Key Vault Secrets User, Cognitive Services OpenAI
# User — Phase 5B/5C-3D) already exist, each already scoped to exactly the
# resource this module's caller passes in.

resource "azurerm_container_app_environment" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location

  # Null-able (Consumption-only environments don't require VNet integration
  # at all), but this environment's actual callers pass the existing
  # snet-container-apps subnet unchanged — see variables.tf's own comment for
  # why that subnet needs zero modification to work here.
  infrastructure_subnet_id = var.infrastructure_subnet_id

  # Optional, verified against the installed provider schema, not assumed —
  # see variables.tf. Omitting this is valid; it just means container logs
  # have nowhere to land.
  log_analytics_workspace_id = var.log_analytics_workspace_id

  tags = var.tags
}

resource "azurerm_container_app" "api" {
  name                         = var.container_app_name
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id

  # Single, not Multiple — dev has no need for weighted traffic-split
  # revisions; every deploy simply becomes the new one-and-only revision.
  revision_mode = "Single"

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  # Identity-based pull only — no admin_username/admin_password anywhere,
  # matching modules/acr's own admin_enabled = false. AcrPull is already
  # granted to this identity.
  registry {
    server   = var.acr_login_server
    identity = var.identity_id
  }

  # Each entry: Container-App-local secret name -> full Key Vault secret URI.
  # The platform resolves these at container start using `identity` below —
  # Key Vault Secrets User (already granted) is the only permission this
  # needs. No secret VALUE is ever an argument here, a variable, or anything
  # this module's state could expose beyond the URI itself (not sensitive).
  dynamic "secret" {
    for_each = var.key_vault_secret_refs
    content {
      name                = secret.key
      key_vault_secret_id = secret.value
      identity            = var.identity_id
    }
  }

  template {
    min_replicas = var.min_replicas
    max_replicas = var.max_replicas

    container {
      name   = "api"
      image  = var.container_image
      cpu    = var.cpu
      memory = var.memory

      # Non-secret configuration — AI_PROVIDER, AZURE_OPENAI_ENDPOINT,
      # AZURE_OPENAI_DEPLOYMENT, AZURE_CLIENT_ID, CORS_ORIGINS, etc. Plain
      # `value`, no secret reference involved.
      dynamic "env" {
        for_each = var.plain_env_vars
        content {
          name  = env.key
          value = env.value
        }
      }

      # Secret-backed configuration — JWT_SECRET, DATABASE_URL. `secret_name`
      # points at one of the `secret` blocks above by its Container-App-local
      # name, never a literal value.
      dynamic "env" {
        for_each = var.secret_env_vars
        content {
          name        = env.key
          secret_name = env.value
        }
      }

      # /health is deliberately DB-free and fast (see apps/api/app/main.py's
      # own docstring: "Process liveness. Does not touch the database") and
      # already exempted from the app's own rate limiter — safe for repeated
      # probe traffic on both checks, not just liveness.
      liveness_probe {
        transport = "HTTP"
        path      = "/health"
        port      = var.target_port
      }

      readiness_probe {
        transport = "HTTP"
        path      = "/health"
        port      = var.target_port
      }
    }
  }

  ingress {
    # No default in variables.tf — see that file's own comment. Whoever calls
    # this module makes this trade-off explicitly, every time.
    external_enabled = var.external_ingress
    target_port      = var.target_port
    transport        = "auto"

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  # No `lifecycle.ignore_changes` on the container image, deliberately: until
  # a CI/CD pipeline exists to deploy new revisions outside Terraform (not
  # built yet — see docs/infrastructure/terraform.md's Container Apps
  # section), Terraform *is* the only thing that ever changes this app's
  # image, so there is nothing for it to spuriously fight over. Add this only
  # if and when that actually becomes true, not preemptively — same reasoning
  # modules/postgres/main.tf's own zone `ignore_changes` comment already
  # applies to a different attribute.

  tags = var.tags
}

# A dedicated, manually-triggered job — never a migration-on-startup step
# inside azurerm_container_app.api above. See variables.tf's own comment on
# why (concurrency risk once max_replicas > 1; the wrong layer regardless of
# replica count). Reuses the exact same identity/registry/secret/env wiring
# as the API app, unchanged, so the two configurations cannot drift apart.
resource "azurerm_container_app_job" "migrate" {
  name                         = var.migration_job_name
  resource_group_name          = var.resource_group_name
  location                     = var.location
  container_app_environment_id = azurerm_container_app_environment.this.id
  replica_timeout_in_seconds   = var.migration_job_timeout_seconds
  # 0, deliberately: a failed migration should surface immediately, not
  # retry blindly against a database that may now be in a partially-migrated
  # state — a human should look at why it failed before it runs again.
  replica_retry_limit = 0

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  registry {
    server   = var.acr_login_server
    identity = var.identity_id
  }

  dynamic "secret" {
    for_each = var.key_vault_secret_refs
    content {
      name                = secret.key
      key_vault_secret_id = secret.value
      identity            = var.identity_id
    }
  }

  # Manual trigger only — this job never runs on a schedule or in response to
  # an event. It's started deliberately (an operator today; a CI/CD step
  # later), never automatically.
  manual_trigger_config {
    parallelism              = 1
    replica_completion_count = 1
  }

  template {
    container {
      name   = "migrate"
      image  = var.container_image
      cpu    = var.cpu
      memory = var.memory

      # Overrides the image's own default CMD (bare uvicorn — see apps/api/
      # Dockerfile) with the migration command instead. This is the one
      # place in this module that runs the image as anything other than the
      # API server.
      command = ["alembic"]
      args    = ["upgrade", "head"]

      dynamic "env" {
        for_each = var.plain_env_vars
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = var.secret_env_vars
        content {
          name        = env.key
          secret_name = env.value
        }
      }
    }
  }

  tags = var.tags
}
