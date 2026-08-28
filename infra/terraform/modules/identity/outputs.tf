# Three different IDs come off a User Assigned Identity, and mixing them up is
# a common, easy-to-make mistake — each has exactly one correct use:
#
#   - `id`           — the identity's own Azure *resource* ID
#                      (/subscriptions/.../userAssignedIdentities/uai-...).
#                      Used when *referring to the identity resource itself* —
#                      e.g. attaching it to a Container App via
#                      `identity { identity_ids = [module.identity.id] }`.
#   - `principal_id` — the Azure AD **object ID** of the identity's service
#                      principal. Used as the `principal_id` argument on an
#                      `azurerm_role_assignment` — RBAC grants permissions to
#                      *this*, not to the resource ID above. This is what "who
#                      is being granted the role" means in Azure AD terms.
#   - `client_id`    — the Azure AD **application ID** (sometimes called the
#                      App ID) the identity authenticates *as* at runtime.
#                      This is what the running application/SDK is configured
#                      with to request a token *as* this identity (e.g.
#                      `AZURE_CLIENT_ID` for `DefaultAzureCredential` /
#                      `ManagedIdentityCredential`) — not used by Terraform
#                      itself in this phase, but the value a future
#                      Container App's environment variables will need.
#
# None of these three are secrets — an ID (resource, object, or application)
# identifies a principal, it does not authenticate one. There is no key,
# password, or certificate for a Managed Identity to output in the first
# place; that is the entire point of using one.

output "id" {
  description = "The identity's own Azure resource ID. Pass to a future Container App's `identity.identity_ids`."
  value       = azurerm_user_assigned_identity.this.id
}

output "name" {
  value = azurerm_user_assigned_identity.this.name
}

output "principal_id" {
  description = "Azure AD object ID of the identity's service principal — the value RBAC role assignments (this environment's Key Vault Secrets User / AcrPull, below) grant permissions to."
  value       = azurerm_user_assigned_identity.this.principal_id
}

output "client_id" {
  description = "Azure AD application ID — what a future Container App authenticates *as* at runtime (e.g. AZURE_CLIENT_ID). Not consumed by this phase's Terraform; exposed now because whatever configures the Container App in Phase 6 will need it."
  value       = azurerm_user_assigned_identity.this.client_id
}

output "tenant_id" {
  description = "Azure AD tenant this identity belongs to. Exposed for later modules/application configuration that may need it (e.g. an Azure SDK client instantiated with an explicit tenant) — this module itself has no use for it."
  value       = azurerm_user_assigned_identity.this.tenant_id
}
