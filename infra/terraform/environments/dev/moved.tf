# State-address moves from the pre-web module.container_apps (one module
# that owned both the shared environment and the API app) to its post-web
# split: module.container_apps_environment (environment only) +
# module.container_apps_api (API app + migration job only). Without these,
# Terraform would plan to destroy and recreate the already-live API app and
# its environment as a side effect of this refactor — these blocks make it a
# no-op state rename instead. See docs/infrastructure/terraform.md's
# Container Apps section for the full history.
#
# Gate before ever applying anything in this environment again: `terraform
# plan` must show these three as in-place moves (no diff), and the only
# creates should be module.container_apps_web's own resources. If the plan
# ever shows a destroy/recreate of the API app or its environment, stop —
# do not apply; the addressing below is wrong.

moved {
  from = module.container_apps.azurerm_container_app_environment.this
  to   = module.container_apps_environment.azurerm_container_app_environment.this
}

moved {
  from = module.container_apps.azurerm_container_app.api
  to   = module.container_apps_api.azurerm_container_app.this
}

moved {
  from = module.container_apps.azurerm_container_app_job.migrate
  to   = module.container_apps_api.azurerm_container_app_job.migrate[0]
}
