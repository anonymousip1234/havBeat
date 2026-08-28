# One User Assigned Managed Identity. Phase 5B only — this module creates the
# identity itself and nothing else: no role assignments, no Key Vault secrets,
# no Container App to attach it to. See docs/infrastructure/terraform.md's
# Managed Identity section for the full architecture (what wires into this,
# and where).
#
# User-assigned, not system-assigned, deliberately. A system-assigned identity
# is created and destroyed as a byproduct of the resource it's attached to
# (here, a future Container App) — its lifecycle is that resource's lifecycle,
# nothing more. That's the wrong shape for what this identity needs to do:
#
#   - Its lifecycle must be independent of the Container App, because this
#     phase creates and grants permissions to the identity *before* any
#     Container App exists to attach it to (Phase 6). A system-assigned
#     identity cannot exist yet — there's nothing for it to be a byproduct of.
#   - Permissions (the Key Vault Secrets User / AcrPull role assignments below)
#     need to be established now, once, ahead of deployment — not re-granted
#     every time a Container App revision replaces the previous one.
#   - A Container Apps revision replacement destroys and recreates the app
#     resource itself; a system-assigned identity tied to that resource would
#     be destroyed and recreated right along with it, requiring its role
#     assignments to be redone on every deploy. A user-assigned identity is a
#     standalone resource a new revision simply re-attaches to — unaffected by
#     the app resource's own replacement.
#   - It can be referenced by other infrastructure modules (this one's outputs
#     feed the role assignments each environment's root wires up) independently
#     of whether the Container App that will eventually use it exists yet.
#
# Exactly one identity is created per call to this module — no per-resource
# duplication, no identity-per-service-within-an-environment. Both the future
# api and web Container Apps in a given environment share this one identity,
# the same way they'll share one Container Apps environment (Phase 6) — a
# second identity would only be justified by an actual need for *different*
# permissions between them, which doesn't exist today.
resource "azurerm_user_assigned_identity" "this" {
  name                = var.name
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags
}
