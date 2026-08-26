# Modules

- `naming/` — pure name-string computation, added in Phase 1. No Azure resources,
  no provider requirement.

Reserved for later phases, one module per Azure resource type, each called by every
environment that needs it with that environment's own variable values:

- `resource-group/` — Phase 2
- `acr/` — Phase 3
- `postgres/` — Phase 4
- `key-vault/`, `identity/` — Phase 5
- `container-apps/` — Phase 6
- `monitoring/` — Phase 7

Not created yet. Do not add resource logic here ahead of the phase that needs it —
this directory stays empty of a given module until that module's phase actually
requires it, so `terraform validate` never has to account for infrastructure no
environment references yet.
