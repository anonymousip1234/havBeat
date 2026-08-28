# Terraform

How havBeat's Azure infrastructure is defined, who owns which layer, and how to
work with it safely. Written after Phase 1, updated after Phase 2 (resource
groups), Phase 3 (Container Registry), Phase 4A (networking foundation), and
Phase 4B (PostgreSQL) — still nothing applied to real Azure; update this doc as
later phases add more.

## The three-way split (don't blur these)

```
Docker           →  builds the APPLICATION ARTIFACT (the api/web images)
Terraform        →  provisions AZURE INFRASTRUCTURE (everything the artifact runs on)
GitHub Actions   →  AUTOMATES both of the above (when to build, when to provision, in what order)
```

Concretely: Terraform never builds a container image, and it never runs
`alembic upgrade head` — that's the deployment pipeline's job, running *inside* an
already-provisioned Container App. Docker never creates a resource group or a
Postgres server. GitHub Actions doesn't decide *what* infrastructure looks like
(that's Terraform's source of truth) — it decides *when* to apply it.

## Directory structure

See [`infra/terraform/README.md`](../../infra/terraform/README.md) for the
directory map itself and why it deviates slightly from a fully-flat layout
(Terraform has no directory-inheritance mechanism, so `environments/dev`,
`staging`, `prod` are each a complete independent root module, not siblings
sharing parent config files).

```
infra/terraform/
├── bootstrap/                One-time, manual, local state — see below
├── modules/
│   ├── naming/                Deterministic name computation, used by every other module
│   ├── resource-group/        Phase 2: one azurerm_resource_group, nothing else
│   ├── acr/                    Phase 3: one azurerm_container_registry, admin disabled
│   ├── network/                Phase 4A: one VNet, two subnets — no NSGs, no delegation
│   │                            on the Container Apps subnet yet (see below)
│   ├── postgres/                Phase 4B: one Flexible Server, one database, and
│   │                             (staging/prod only) the private DNS zone + VNet
│   │                             link its private access mode needs
│   ├── key-vault/                Phase 5A: one vault, RBAC-authorized, zero secrets
│   ├── identity/                 Phase 5B: one User Assigned Managed Identity, nothing else
│   └── azure-openai/             Phase 5C-3D: one Cognitive Services account + one model
│                                   deployment, local (API-key) auth disabled, no secrets
└── environments/
    ├── dev/
    ├── staging/
    └── prod/
        Each creates its own resource group, container registry, VNet,
        PostgreSQL server, Key Vault, Managed Identity, AND Azure OpenAI
        account by calling all eight modules above — plus three
        azurerm_role_assignment resources (Key Vault Secrets User, AcrPull,
        Cognitive Services OpenAI User), wired up directly in each
        environment's own main.tf since each references two other modules'
        resource IDs at once and doesn't belong inside either module or a new
        one.
```

## Environment separation

Each of `dev`, `staging`, `prod` is a genuinely independent Terraform root: its own
`versions.tf`, `providers.tf`, `backend.tf`, `variables.tf`, `outputs.tf`, `main.tf`.
None of them can accidentally read or write another's state, because each points
at a different blob **key** in remote state (below) and none share a `.terraform`
working directory.

The `environment` value itself (`dev`/`staging`/`prod`) is **hardcoded as a local**
inside each environment's own `main.tf`, not exposed as a settable variable. This
is deliberate: if it were a variable, copying `staging`'s `.tfvars` into `prod`'s
directory by mistake would silently tag/name production resources as staging.
Making it structural (tied to which directory you're standing in) removes that
failure mode entirely.

## Resource Groups

Phase 2's only real resource. `modules/resource-group/` is deliberately minimal —
one `azurerm_resource_group`, three inputs (`name`, `location`, `tags`), three
outputs (`id`, `name`, `location`). Every environment calls it once:

```hcl
module "resource_group" {
  source   = "../../modules/resource-group"
  name     = module.naming.resource_group_name   # rg-havbeat-dev / -staging / -prod
  location = var.location
  tags     = local.common_tags
}
```

Every resource module added from Phase 4 onward (Postgres, Key Vault, Container
Apps, monitoring, identity) will be created *inside* this resource group — one
resource group per environment, holding everything that environment owns.
Nothing has been applied yet; this exists in code, validated, not yet real.

## Azure Container Registry

Phase 3. `modules/acr/` is one `azurerm_container_registry`, created inside each
environment's own resource group — **three separate registries, not one shared
one.** dev/staging/prod each get their own `havbeat-dev`/`-staging`/`-prod` ACR,
mirroring the resource-group split, for the same reason: no environment should be
able to affect another's images, and a compromised or misconfigured dev pipeline
should never have a path to production's registry. (Sharing one registry across
environments and relying on tag/scope-map permissions to separate them was
considered and rejected — it's a weaker isolation boundary than separate
registries for a project this size, and there's no cost or operational reason
here that would justify the added complexity of making one registry work safely
across three trust boundaries.)

```hcl
module "acr" {
  source              = "../../modules/acr"
  name                = module.naming.container_registry_name   # crhavbeatdev<suffix>
  resource_group_name = module.resource_group.name
  location            = var.location
  sku                 = var.acr_sku
  tags                = merge(local.common_tags, { component = "registry" })
}
```

### SKU strategy

| Environment | SKU | Why |
|---|---|---|
| dev | Basic | Cheapest tier; no need for geo-replication, private endpoints, or higher throughput at dev scale |
| staging | Basic | Same reasoning as dev — staging validates the deployment pipeline, not registry capacity |
| prod | Standard | More storage and pull throughput than Basic; no current requirement justifies Premium |

None of the three currently need **Premium** — the tier required for geo-replication,
customer-managed encryption keys, private endpoints, or Azure AD-based content
trust/network rule sets. If any of those becomes a real requirement later (private
networking is the most likely candidate — see below), that's a SKU change on the
affected environment's `acr_sku` variable, not a module rewrite.

### Authentication model — no registry credentials, anywhere

`admin_enabled = false` on every registry, in every environment. There is no
registry username, no registry password, no long-lived credential of any kind —
not in Terraform, not in GitHub secrets, not anywhere. The eventual pull path
(Phase 6, once Container Apps exist) is Managed Identity: each Container App gets
a system-assigned identity, and that identity is granted the `AcrPull` role
directly on the registry — Azure handles the token exchange, nothing is ever
typed into a secret store. The eventual push path (a later CI/CD phase) is the
same shape: GitHub Actions authenticates to Azure via OIDC federated credentials
(no stored secret), and that identity is granted `AcrPush` scoped to the specific
registry it needs to push to.

### Networking — public for now, documented hardening path

No private endpoint, no network rule set, no VNet integration in this phase — the
registry is reachable over its public endpoint, protected by Azure AD
authentication (no admin account, no anonymous pull). This matches Phase 0.1's
decision to defer private networking until the Container Apps environment
actually has VNet integration to plug into (Phase 6+); a registry with a private
endpoint but no private network to receive traffic from would add complexity with
no present benefit.

**Future hardening path, when private networking lands**: move the environment's
`acr_sku` to `Premium` (private endpoints require it), add a private endpoint
inside the same VNet the Container Apps environment uses, and add a private DNS
zone (`privatelink.azurecr.io`) linked to that VNet — the same pattern already
documented for Postgres in Phase 0.1's audit. Nothing about the module's inputs
needs to change for this later; `sku` is already a variable.

### Image structure — nothing pushed, nothing created manually

Two repositories are expected to exist eventually: `havbeat-api`, `havbeat-web` —
matching `apps/api`'s and `apps/web`'s existing Dockerfiles. **Neither is created
by Terraform.** ACR repositories aren't a resource type you provision; a
repository simply appears the first time an image is pushed under that name.
Nothing is pushed in this phase — that's a later CI/CD phase, once real Azure
credentials and a build/push pipeline both exist.

### Image tagging policy

`latest` is never the deployment identity. Every image is tagged with its
immutable Git commit SHA:

```
crhavbeatdev<suffix>.azurecr.io/havbeat-api:<git-sha>
crhavbeatdev<suffix>.azurecr.io/havbeat-web:<git-sha>
```

- **Build**: CI builds one image per app per commit on `main` (a later CI/CD
  phase — not implemented yet).
- **Push**: tagged with that commit's full (or short, TBD when implemented) SHA,
  pushed once. Optional human-readable tags (e.g. a semantic version) may exist
  alongside the SHA tag for readability, but they're never what a deployment
  references.
- **Promotion**: staging and production deploy the *same* SHA-tagged image — never
  a rebuild. "Promoting to production" means pointing production's Container App
  revision at an image tag that already exists and was already validated in
  staging, not building a new one.
- **Rollback**: because every previously-deployed SHA tag still exists in the
  registry (nothing is overwritten — SHA tags are immutable by construction, not
  just by policy), rolling back is redeploying a Container App revision pointed at
  an older SHA tag, not rebuilding or restoring anything.

None of build/push/promotion/rollback is implemented yet — this section
establishes the policy so the CI/CD phase that does implement them has an
already-agreed contract to build against, rather than inventing one under
deadline pressure.

### Future Container Apps integration

When Container Apps exist (Phase 6+), each app's Managed Identity is granted
`AcrPull` on its environment's registry, and the Container App references an
image by its full `login_server` + repository + SHA tag — no different from
referencing any other registry, except there's no credential anywhere in that
reference.

## Networking

Phase 4A. `modules/network/` creates one VNet and two subnets per environment —
**no PostgreSQL server, no Container Apps environment yet.** This phase prepares
the network so those two later phases have a subnet to attach to, rather than
designing networking under the time pressure of also standing up a real service.

### Target architecture (once every later phase is built)

```
                              Internet
                                 │
                                 ▼
                    ┌─────────────────────────┐
                    │  Next.js Web Container   │   Phase 6
                    │  App (public ingress)    │
                    └────────────┬─────────────┘
                                 │  VNet-internal call
                                 ▼
                    ┌─────────────────────────┐
                    │  FastAPI Container App    │   Phase 6
                    │  (internal ingress only) │
                    └───┬──────────────────┬───┘
                        │                  │
          private (delegated subnet)        │  Managed Identity
                        │                  │
                        ▼                  ▼
        ┌───────────────────────┐   ┌─────────────┐    ┌───────────────┐
        │  Postgres Flexible     │   │  Key Vault   │    │ Azure OpenAI  │
        │  Server (Phase 4B)     │   │  (Phase 5)   │    │  (Phase 5)    │
        └───────────────────────┘   └─────────────┘    └───────────────┘

  All of the above lives inside ONE VNet per environment (this phase), in two
  subnets: one for the Container Apps environment, one delegated to Postgres.
```

### CIDR strategy

| Environment | VNet CIDR | Addresses |
|---|---|---|
| dev | `10.10.0.0/20` | 4,096 |
| staging | `10.20.0.0/20` | 4,096 |
| prod | `10.30.0.0/20` | 4,096 |

Three disjoint `/20` blocks, not three arbitrary ranges — chosen deliberately over
either a single shared block (which the brief explicitly forbids: no shared VNets)
or three back-to-back blocks (`10.10`, `10.11`, `10.12`, ...), which would make a
future accidental peering or a shared DNS resolver misconfiguration far easier to
get subtly wrong. The gaps (`10.10` → `10.20` → `10.30`) mean any environment could
independently grow all the way to a full `/16` later without ever touching another
environment's range, even though — per the brief — environments are never peered
to each other today or planned to be.

Why `/20` and not bigger or smaller: `/20` comfortably fits both subnets below with
room to roughly *double* the Container Apps subnet and still have thousands of
addresses spare for a future private-endpoints subnet (Key Vault, ACR, Azure
OpenAI private endpoints, once Phase 5+ needs them) — without reserving a `/16`
(65,536 addresses) that nothing in this project's realistic scale would ever use.

### Subnet architecture

| Subnet | CIDR | Addresses | Purpose | Delegation |
|---|---|---|---|---|
| `snet-container-apps` | `.0.0/23` | 512 | Future Container Apps environment infrastructure subnet (Phase 6) | **None yet** — see below |
| `snet-postgresql` | `.2.0/28` | 16 | Future Postgres Flexible Server delegated subnet (Phase 4B) | `Microsoft.DBforPostgreSQL/flexibleServers` |

(`.0.0`/`.2.0` above are relative to each environment's own `/20` — e.g. dev's
Postgres subnet is `10.10.2.0/28`.)

Sizing is tied to real, documented Azure requirements, not padding:
- **Container Apps subnet, `/23` (512 addresses)**: Azure's documented *minimum*
  for a VNet-integrated Container Apps environment subnet is `/27` (32 addresses),
  but Microsoft's own recommendation for production is `/23`, specifically to
  avoid a disruptive resize later as replica count grows. `/23` was chosen because
  it's Microsoft's stated recommendation, not an arbitrary multiple of the minimum.
- **Postgres subnet, `/28` (16 addresses)**: Azure's documented minimum size for a
  Postgres Flexible Server delegated subnet. 16 addresses (Azure reserves 5,
  leaving ~11 usable) is enough for a primary plus a high-availability standby
  with room left over — sized to the actual requirement, not inflated.

No third subnet was created for "future private endpoints," per the brief's own
instruction not to create a subnet without a present, documented purpose — nothing
needing a private endpoint exists yet (Key Vault, Azure OpenAI, and ACR's future
private-endpoint hardening are all later phases). The `/20` has roughly 3,500
addresses free after both subnets above, comfortably enough for that subnet
whenever it's actually needed — reserved by arithmetic, not by a placeholder
resource sitting unused in Azure today.

### PostgreSQL delegation — verified, not assumed

The Postgres subnet's delegation block uses `Microsoft.DBforPostgreSQL/flexibleServers`
with the `Microsoft.Network/virtualNetworks/subnets/join/action` action — this is
Azure's long-standing, unambiguous, well-documented requirement for a Flexible
Server deployed with private (VNet-integrated) access, and is not new or
uncertain. The server itself is not created this phase (Phase 4B).

**The Container Apps subnet intentionally has no delegation block at all.** Unlike
Postgres, whether Azure Container Apps requires an explicit subnet delegation (and
if so, its exact name) is genuinely dependent on which deployment mode Phase 6
chooses (Consumption-only vs. workload-profiles) and the azurerm provider version
in use at that time — this is not a case of "the answer is X but we're deferring
it," it's a case of not asserting a specific technical claim without the
confidence Postgres's requirement above has. Phase 6 adds whatever delegation (if
any) Azure's provider schema actually requires when the Container Apps environment
resource is created.

### Future private DNS (Phase 4B, not this phase)

Postgres Flexible Server with private network access requires a private DNS zone
named exactly **`privatelink.postgres.database.azure.com`** (verified against
Azure's own documented requirement, not invented) linked to the same VNet the
delegated subnet lives in. This phase does not create that DNS zone or the VNet
link — Phase 4B does, using this phase's `vnet_id` output for the link and
`postgres_subnet_id` output for the Flexible Server's `delegated_subnet_id`. This
is exactly the dependency the brief asked this phase to prepare for without
building yet.

### Why no NSGs

Neither subnet requires a Network Security Group to function correctly: subnet
delegation (Postgres) and Container Apps' own environment-level networking are
both independent of NSG attachment, and no live resource exists yet for an NSG to
meaningfully protect. Creating one now would be exactly the kind of placeholder
the brief explicitly warned against. Revisit once Phase 4B/6 create real resources
behind these subnets — an NSG at that point would be a defense-in-depth addition
on top of delegation and the Postgres server's own firewall rules, not a
replacement for either.

### Environment isolation

Each environment's VNet, subnets, and Terraform state are fully independent — no
peering, no shared DNS resolution, no environment referencing another
environment's `vnet_id` or subnet ID anywhere in code. `modules/network` is called
once per environment, each with that environment's own CIDR variables; nothing in
the module or its variables can express a cross-environment reference.

## PostgreSQL

Phase 4B — havBeat's first persistent data service. `modules/postgres/` creates
one `azurerm_postgresql_flexible_server`, one database, and — private-access
environments only — the private DNS zone and VNet link that mode requires.

### Network mode per environment

| Environment | Mode | How |
|---|---|---|
| dev | Public, IP-restricted | `public_network_access_enabled = true` + an explicit firewall allow-list |
| staging | Private | `delegated_subnet_id` set → VNet-integrated, no public endpoint at all |
| prod | Private | Same as staging |

The two modes are mutually exclusive at the Azure API level — a Flexible Server
is either reachable over its public endpoint (with firewall rules) or delegated
into a VNet, never both. The module expresses this as `local.use_private_access
= var.delegated_subnet_id != null`: passing a subnet ID switches the whole
resource into private mode, including forcing `public_network_access_enabled`
to `false` regardless of what was passed in.

**Dev's firewall allow-list** (`postgres_allowed_public_ips`) starts empty and is
never `0.0.0.0`-`255.255.255.255` — the module's own variable validation rejects
that range outright, not just by convention. It's maintained manually: whoever
needs dev database access adds their own IP as an entry in their own gitignored
`terraform.tfvars` (an example is in `dev/terraform.tfvars.example`, commented
out). There's no dynamic "detect my current IP" automation — that would mean
this module depending on an external IP-lookup service, which is more moving
parts than a personal/small-team dev database justifies.

### Environment sizing

| | dev | staging | prod |
|---|---|---|---|
| SKU | `B_Standard_B1ms` (Burstable) | `B_Standard_B1ms` (Burstable) | `GP_Standard_D2s_v3` (General Purpose) |
| Storage | 32 GiB | 32 GiB | 32 GiB |
| Backup retention | 7 days | 14 days | 30 days |
| High availability | Disabled | Disabled | Disabled *(see below)* |
| Deletion lock | No | No | **Yes** |

Staging deliberately stays on the same cheap Burstable tier as dev — staging's
purpose is validating the *private-networking deployment pattern* prod will
also use, not validating compute capacity. Prod moves to General Purpose not
because it needs the extra power today, but because it's the smallest tier that
*can* run high availability later — Burstable can't run HA at all, at any size,
so starting prod there would mean a full tier migration (not a variable flip)
the day HA actually becomes worth turning on.

**High availability is off by default, even in prod.** Enabling
`postgres_high_availability_mode = "ZoneRedundant"` roughly doubles compute cost
(a standby replica is billed like a second primary) — for a fresh, small
production deployment, that felt like a decision worth leaving to you rather
than defaulting to the more expensive choice silently. The SKU already supports
it; turning it on later is a one-line `terraform.tfvars` change, not a
migration.

None of this is applied — these are the settings the *first* `apply` would
create, not settings adjusted after observing real usage.

### PostgreSQL delegation and private DNS — verified, not assumed

Continuing from Phase 4A: the delegated subnet uses
`Microsoft.DBforPostgreSQL/flexibleServers`, Azure's long-standing, unambiguous
requirement — high confidence, not a guess.

The private DNS zone name, **`privatelink.postgres.database.azure.com`**, is
likewise Azure's actual documented requirement for Postgres Flexible Server's
private-access mode (verified, not invented — this is exactly the name Phase 4A
already promised Phase 4B would use). It's created and linked *inside*
`modules/postgres/`, not as a separate general-purpose "DNS module" — this exact
zone name is specific to Postgres, and Key Vault/ACR will need their own,
differently-named zones in their own later phases. Building a shared DNS
abstraction now, for one consumer, would be exactly the unnecessary abstraction
earlier phases have deliberately avoided.

Each environment's zone is linked **only** to that environment's own VNet
(`var.vnet_id`, always one environment's `module.network.vnet_id` output) — no
cross-environment link is expressible in the module's variables. An explicit
`depends_on` ties the server to the VNet link resource: Azure's control plane
needs the link fully established before a Flexible Server can reference that
zone, a known ordering requirement for this exact resource combination, not an
arbitrary Terraform dependency.

### Secret handling

**As of Phase 5C-1, the administrator password is Terraform-generated, not
human-supplied.** Each environment's own root declares exactly one
`random_password.postgres_admin` resource and passes its `.result` to
*both* `module.postgres`'s `administrator_password` argument *and* an
`azurerm_key_vault_secret` (`postgres-admin-password`) in that same
environment's own vault — never two independently generated passwords for
the "same" credential. `postgres_administrator_password` no longer exists as
a Terraform variable in any environment, and
`TF_VAR_postgres_administrator_password` is no longer read anywhere. (The
`administrator_password` variable still exists on `modules/postgres` itself —
the module stays agnostic to where its caller's value came from — but every
actual caller now supplies a generated value, never a human-typed one.)

```
random_password.postgres_admin
      │
      ├──────────────► module.postgres.administrator_password
      │
      └──────────────► azurerm_key_vault_secret.postgres_admin_password
```

**Why generate it once and fan it out, rather than generate it twice**: a
second, independent `random_password` (or a second human-typed value) for "the
same" credential would immediately desynchronize — Postgres would authenticate
against one value while Key Vault told readers a different one. Referencing
one resource's `.result` from two places is what keeps this a single source of
truth; Terraform's own dependency graph (not manual coordination) is what
guarantees the Key Vault secret always reflects whatever Postgres actually
requires at that moment.

**`sensitive = true` still does not mean this value is absent from Terraform
state — and generating it doesn't change that.** `random_password.result` is
marked sensitive by the `random` provider itself (redacting it from CLI
output/logs), but the *raw value* is written into that resource's own state
entry exactly as before, **and now also** into the
`azurerm_key_vault_secret` resource's own state entry (its `value` argument is
an ordinary, non-encrypted attribute as far as Terraform's core and the
azurerm provider are concerned — see this doc's Key Vault section). Moving
from a human-supplied to a Terraform-generated value does not add or remove
any state-file exposure; it removes a human from ever having typed, emailed,
Slacked, or `.bash_history`'d the value themselves, which is a real, distinct
risk-reduction — just not a state-file one.

**What actually protects this value is unchanged**: exactly the mechanisms
Phase 1 already built for remote state (Azure AD/RBAC-only access, no
storage-account-key auth, blob versioning, 30-day soft-delete retention,
separate resource group from every application resource) plus, now, Key
Vault's own soft-delete/purge-protection posture (Phase 5A) and RBAC scoping
(Phase 5B) for the *secret*'s copy specifically. There is still no
password-specific safeguard beyond "protect the systems that hold a copy of
it."

**Who can actually write this secret**: creating/updating the
`azurerm_key_vault_secret` resource is a Key Vault *data-plane write*, which
requires whoever runs `terraform apply` (a human's `az login` session, or —
once one exists — a CI service principal) to hold a data-plane role granting
secret-write on that vault (e.g. `Key Vault Secrets Officer`) — **not**
anything this codebase's own Terraform grants to anyone. Phase 5B's
`Key Vault Secrets User` role assignment is deliberately read-only and belongs
to the *application's* Managed Identity, not to whoever operates Terraform;
this repository does not manage the operator's own RBAC grant (doing so from
inside the thing being applied would mean the applier grants itself
permission, which is its own anti-pattern) — it's a one-time, out-of-band,
manually-performed grant to whichever human or CI identity will actually run
`terraform apply` for real.

**What Phase 5C-1 deliberately leaves alone**: `JWT_SECRET` (still
runtime-only, still not in any Terraform state) and the Azure OpenAI API key
(still elsewhere — see this doc's Managed Identity section on eliminating it
via Entra ID auth instead of migrating it) are both untouched by this phase,
per its own explicit scope.

### Backups and restore

- **Retention** is per-environment (above), all within Azure's allowed 7-35 day
  range — enforced by the module's own variable validation.
- **Point-in-time restore (PITR)** is available automatically, within the
  retention window, via Azure (portal or `az postgres flexible-server
  restore`) — this is an Azure platform capability, not something this
  Terraform module configures beyond setting the retention window itself.
- **What Terraform can and cannot restore**: nothing, directly. A PITR restore
  in Azure creates a **new** server resource from a source server's backup at a
  chosen point in time — modeled in Terraform (if ever needed) as an entirely
  separate `azurerm_postgresql_flexible_server` resource with `create_mode =
  "PointInTimeRestore"`, not an operation on the existing resource. Running
  `terraform apply` on the existing server never restores anything by itself;
  restoring is always a deliberate, separate, manually-invoked action.
- **Cross-region (geo-redundant) backup is explicitly off everywhere**
  (`geo_redundant_backup_enabled = false`) — out of scope per this phase's
  brief, revisited only alongside an actual documented disaster-recovery
  requirement, not preemptively.

### High availability

Covered above (Environment sizing) — off everywhere by default, with prod's SKU
chosen specifically so turning it on later doesn't require re-provisioning.

### Deletion protection

**Terraform's own `lifecycle.prevent_destroy` was considered and not used** —
it's a real Terraform limitation, not a design preference: `prevent_destroy`
must be a static literal (`true` or `false`) written directly into the resource
block, and cannot reference a variable. Since `modules/postgres` is one shared
module called by all three environments, there is no way to make
`prevent_destroy` "true for prod, false for dev/staging" from inside that
shared resource block.

**Instead, `enable_deletion_lock` conditionally creates an
`azurerm_management_lock`** (`CanNotDelete`) scoped to the server — a genuine
Azure-level lock, not a Terraform-only guard. This is arguably *stronger* than
`prevent_destroy` would have been: a Terraform-only guard only stops
Terraform-initiated destroys, while an Azure resource lock stops deletion
attempted through the Portal, the CLI, or any other tool too — and it's exactly
as conditional as needed, since `azurerm_management_lock` is a normal resource
that supports `count`, unlike a lifecycle block. `enable_deletion_lock = true`
only in prod; `false` in dev and staging.

**How an intentional production database replacement/destruction would
actually be performed**: the lock must be removed first, deliberately, as its
own separate step — either by setting `enable_deletion_lock = false` and
applying that change, or directly via `az lock delete`. Only after the lock is
gone does a subsequent `terraform destroy` (or a replace triggered by a
force-new attribute change) have any chance of succeeding. This two-step
requirement is the point: no single command, run by anyone with only Terraform
or Portal access, can delete the production database by accident.

### Terraform state implications

Beyond the administrator password (above), the Postgres resources' state also
contains: the server's FQDN, its resource ID, subnet/VNet IDs it's linked to,
and its configuration (SKU, storage, HA mode, backup retention). None of these
are credentials — they're either public information (the FQDN resolves
publicly even in private-access mode, the *reachability* is what's restricted,
not the name) or plain configuration. The one genuinely sensitive value in this
module's entire footprint is the administrator password, addressed above.
Nothing here is printed to CI logs — this phase's CI job only runs `fmt` and
`validate`, neither of which evaluates or displays variable values.

### TLS / SSL

`azurerm_postgresql_flexible_server_configuration` sets
`require_secure_transport = "ON"` explicitly — asserted in code rather than
relied upon as an assumed default (Azure's own default for this setting is
already "ON", but the brief was explicit: "do not disable SSL," so this is
verified and pinned, not left implicit).

**Expected application connection configuration**: the existing
`DATABASE_URL` format (`postgresql+asyncpg://user:pass@host:port/db`) does not,
today, include an SSL parameter — `apps/api/app/core/config.py` and
`app/db/session.py` were checked, and neither currently passes an `ssl=`
argument to asyncpg. Connecting the *unmodified* application to this Postgres
server will require appending `?ssl=require` (or an equivalent asyncpg/SQLAlchemy
SSL parameter) to the `DATABASE_URL` used for the deployed environment — this is
a **deployment-configuration concern** (setting the right environment variable
value for the target), not an application code change, and is intentionally left
for the CI/CD phase that actually sets `DATABASE_URL` for a deployed Container
App, per this phase's "do not modify application code" constraint.

### Database

One `azurerm_postgresql_flexible_server_database`, named to match
`docker-compose.yml`'s `POSTGRES_DB` and the app's own default `DATABASE_URL`
(both `havbeat`) — chosen for continuity, so the database name is never a
surprise difference between local dev, CI, and any Azure environment.
`en_US.utf8` collation and `UTF8` charset, matching ordinary Postgres defaults.
No schema, no migrations — Alembic remains entirely the application deployment
pipeline's responsibility, run against an already-provisioned server, never by
Terraform.

## Key Vault

Phase 5A — the Key Vault foundation only. `modules/key-vault/` creates one
`azurerm_key_vault` per environment and nothing inside it: no secrets, no
`azurerm_key_vault_access_policy`, no role assignments, no Managed Identity.
Those all land in Phase 5B+, once there's an identity for them to attach to.

```
Application
    ↓
Managed Identity        (Phase 5B — does not exist yet)
    ↓
Azure RBAC               (Phase 5B — no role assignments exist yet)
    ↓
Key Vault                (this phase — exists, empty)
    ↓
Secret                   (Phase 5B — zero secrets exist yet)
```

Every arrow below "Key Vault" in that diagram is Phase 5B's job, not this
phase's. What exists after this phase is the box itself: one vault per
environment, reachable, RBAC-authorized, with nothing stored in it and nobody
(no identity) granted a role against it yet.

### Why one vault per environment

`rg-havbeat-dev` gets `kv-havbeat-dev<suffix>`, `rg-havbeat-staging` gets
`kv-havbeat-staging<suffix>`, `rg-havbeat-prod` gets `kv-havbeat-prod<suffix>` —
the same one-resource-group-per-environment isolation every other module in
this repo already follows, not a new pattern invented for Key Vault. There is
no shared vault, and nothing in any environment's Terraform can reference
another environment's vault — each environment directory only ever calls
`module.key_vault` with its own `module.resource_group.name`.

Once Phase 5B introduces Managed Identity + role assignments, this
per-environment separation is what makes cross-environment access
*architecturally* impossible, not just discouraged by convention: a dev
Managed Identity will only ever be granted a role assignment scoped to
`rg-havbeat-dev`'s vault, because that's the only vault ID that phase's dev
Terraform will ever have in scope. There is no shared identity, no shared role
assignment, and no code path in any environment that resolves another
environment's vault ID.

### RBAC authorization, not access policies

`enable_rbac_authorization = true` is hardcoded inside `modules/key-vault/main.tf`
— not exposed as a variable, deliberately. This is a security-model decision
every environment must share, not a per-environment tuning knob (the same
reasoning `modules/acr` applies to `admin_enabled = false`). No
`azurerm_key_vault_access_policy` resource exists in this module, or is planned
for any later phase — the legacy access-policy model and RBAC authorization
are mutually exclusive on a single vault, and RBAC is the one this
architecture commits to from the start, specifically because it's what
Managed Identity role assignments (Phase 5B) will use to grant access.

**What RBAC authorization means today, concretely: nothing is granted yet.**
Enabling `enable_rbac_authorization` switches on *the mechanism* by which
access will eventually be granted — it does not itself grant any access. With
zero `azurerm_role_assignment` resources anywhere in this codebase (there are
none), no principal — not a Managed Identity, not a human, not even the
Terraform service principal beyond whatever subscription-level roles it
already independently holds outside this module — has been given any
data-plane permission against these vaults by this phase's Terraform. A vault
existing with RBAC enabled and zero role assignments is, in practice, a vault
almost nothing can read or write via its data plane yet.

### Soft delete vs. purge protection — not the same thing

These two settings are easy to conflate and protect against different
failure modes:

- **Soft delete** answers "if this vault (or a secret inside it) is deleted,
  can it be recovered?" It is **not optional** — Azure has required soft
  delete on every Key Vault, unconditionally, since the provider dropped the
  old `soft_delete_enabled` toggle. The only actual choice is
  `soft_delete_retention_days` (7-90): how long a deleted vault stays
  recoverable via `az keyvault recover` before Azure automatically and
  permanently purges it.
- **Purge protection** answers a different question: "during that retention
  window, can anyone — including someone with full subscription Owner
  rights — force an immediate, permanent purge instead of waiting it out?"
  With `purge_protection_enabled = false` (soft delete's default posture),
  yes: `az keyvault purge` can skip the wait entirely. With it `= true`, no
  one can, for any reason, until the retention window elapses on its own.

**The consequence that actually matters operationally:** once
`purge_protection_enabled` is applied as `true`, Azure never allows it to be
set back to `false` for the life of that vault — this is enforced by Azure
itself, not just discouraged by Terraform. It also means the *exact same
vault name* cannot be freely reused immediately after a delete: a purge-protected
vault that's deleted only soft-deletes, and a new vault with that same name
cannot be created until either the old one is explicitly recovered or its
retention window fully expires. That's a real, deliberate trade of fast
iteration for guaranteed recoverability — worth it in prod, not worth it in
dev/staging while the surrounding architecture is still being built.

| Environment | `soft_delete_retention_days` | `purge_protection_enabled` |
|---|---|---|
| dev | 7 (Azure's minimum) | `false` |
| staging | 7 (Azure's minimum) | `false` |
| prod | 90 (Azure's maximum) | **`true`** |

Dev and staging optimize for being fully, immediately destroyable while the
Key Vault/identity architecture is still being iterated on — recreating either
under the same name, right after a delete, must never require waiting out a
retention window or performing a manual recover. Prod takes the opposite,
irreversible trade deliberately: this is the vault a real
`postgres_administrator_password`, `JWT_SECRET`, and Azure OpenAI key will
eventually live in (Phase 5B+), and losing recoverability by accident is a
worse outcome than losing the ability to instantly re-provision it under the
same name.

### Public network access — for now

No private endpoint is created in this phase, in any environment —
`public_network_access_enabled` defaults to `true` on the module and every
environment leaves it there. This is intentional, not deferred by oversight:
the vault's protection layer *this phase* is Azure RBAC on the data plane
(currently granting nobody anything, per above), not network isolation.

**Future hardening path**: once the Container Apps networking architecture
exists (Phase 6), add a private endpoint into each environment's existing
VNet/subnet (`modules/network` already provisions the VNets this would attach
to), set `public_network_access_enabled = false`, and — for staging/prod
specifically, mirroring the pattern `modules/postgres` already established for
its own private-access mode — create the vault-specific private DNS zone
(`privatelink.vaultcore.azure.net`, a different, Key-Vault-specific zone name
from Postgres's own) and VNet link. Not built now because the Container Apps
subnet/environment it would attach to doesn't exist yet — building the private
endpoint ahead of its consumer would be untestable and premature, the same
reasoning that kept ACR and Postgres's own private endpoints out of earlier
phases until each had an actual private-network consumer.

### Secrets — one, as of Phase 5C-1; the rest still zero

Phase 5A created every vault empty, deliberately: writing a real secret before
any Managed Identity existed to read it back out at runtime would have meant a
secret with no consumer and no verified access path. Phase 5B then built that
consumer (the identity) and its access path (`Key Vault Secrets User`, scoped
per-vault). Phase 5C-1 is the first phase to actually write something in: one
`azurerm_key_vault_secret` per environment, `postgres-admin-password`, holding
the *same* value `random_password.postgres_admin` also gives to
`module.postgres.administrator_password` (see the PostgreSQL section's Secret
handling above for the full flow and the operator-RBAC prerequisite for
writing it).

**Still zero**, deliberately, per Phase 5C-1's own explicit scope: `JWT_SECRET`
(runtime-only, no Terraform involvement at all — see this doc's Managed
Identity section) and the Azure OpenAI API key (a future *elimination* via
Entra ID auth, not a migration into a secret — see the Managed Identity
section's RBAC-enabled-≠-granted discussion for the reasoning). Each is its
own later phase, not bundled into this one.

### Terraform state implications

A Key Vault resource's own state contains: its resource ID, name, URI, SKU,
tenant ID (an Azure AD tenant identifier — an org identifier, not a secret,
same category as the subscription ID `modules/naming` already hashes into the
uniqueness suffix), and the boolean/numeric configuration above
(RBAC-enabled, soft-delete retention, purge protection, public-network-access
flag). **None of that is a credential.**

As of Phase 5C-1, one `azurerm_key_vault_secret` resource per environment
*does* exist, and its `value` attribute **is** written into state in
plaintext — an ordinary, non-encrypted resource argument, the same category of
Terraform limitation `modules/postgres`'s `administrator_password` already
hits (documented in the PostgreSQL section above). This is not new exposure
introduced by choosing Key Vault — the same value was already in state via
`module.postgres`'s own resource; the secret resource is a second state
location holding the identical value, not an additional independently-secret
value. State-file protection remains exactly what Phase 1 already built
(Azure AD-only access to the state storage account, blob versioning, 30-day
soft-delete retention) — nothing about this phase's addition changes that
protection or requires a new one.

### Cost

An Azure Key Vault (standard SKU) has no fixed monthly cost — billing is
per-operation (a small per-10,000-operations charge) plus a small monthly
charge per stored secret/key/certificate version. With zero secrets stored and
effectively zero operations against a vault nothing has been granted access
to yet, the cost of this phase, across all three environments, is
negligible — effectively $0 until Phase 5C starts actually reading/writing
secrets at runtime.

## Managed Identity

Phase 5B — the identity and authorization foundation, not secrets themselves.
`modules/identity/` creates one `azurerm_user_assigned_identity` per
environment; each environment's own `main.tf` then grants that identity two
narrowly-scoped RBAC roles against that *same* environment's own Key Vault and
ACR. No secret is created, migrated, or read anywhere in this phase — that's
Phase 5C.

```
                ┌───────────────┐
                │ Managed       │
                │ Identity      │
                └───────┬───────┘
                        │
             ┌──────────┴──────────┐
             ▼                     ▼
       Key Vault                ACR
       Secrets User             AcrPull
```

Continuing Phase 5A's own forward-looking diagram: this phase builds the top
two boxes of `Application → Managed Identity → Azure RBAC → Key Vault →
Secret` — the identity now exists and RBAC now grants it something — but
`Application` and `Secret` are both still empty boxes. Nothing runs as this
identity yet (no Container App exists to attach it), and nothing is stored in
the vault yet for the granted role to actually read.

### User-assigned vs. system-assigned — and why user-assigned here

A **system-assigned** identity is a byproduct of the resource it's attached
to: Azure creates it when that resource is created and destroys it when that
resource is destroyed, with no independent existence in between. A
**user-assigned** identity is its own standalone Azure resource, created and
managed on its own, that other resources *attach to* rather than *own*.

This phase uses user-assigned, deliberately, for reasons that all trace back
to one fact: **the identity has to exist before the Container App that will
eventually use it does.**

- **Independent lifecycle.** Phase 6 (Container Apps) doesn't exist yet. A
  system-assigned identity has nothing to be a byproduct of until then — it
  literally cannot be created this phase. A user-assigned identity has no such
  dependency.
- **Permissions established ahead of deployment.** The Key Vault Secrets User
  / AcrPull role assignments below need to exist *before* anything is deployed,
  so that the very first Container App revision in Phase 6 already has
  everything it needs — not a post-deploy follow-up step.
- **Survives Container App replacement.** A Container Apps revision replace is
  a real destroy/recreate of the app resource. A system-assigned identity tied
  to that resource would be destroyed and recreated with it — meaning its role
  assignments would need to be redone on every single deploy. A user-assigned
  identity is unaffected by the app resource's replacement; the new revision
  just re-attaches to the same standalone identity, same permissions, no
  re-granting.
- **Referenceable by other infrastructure modules.** This module's outputs
  (`principal_id`, `id`) are consumed by this environment's own
  `azurerm_role_assignment` resources today, and will be consumed by the
  Container Apps module's `identity.identity_ids` in Phase 6 — a
  system-assigned identity's principal ID doesn't exist as a referenceable
  value until *after* the resource that owns it has already been created,
  which is the wrong order for granting permissions ahead of deployment.

**No duplicate identities.** Exactly one identity per environment — the future
api and web Container Apps in a given environment will share it, the same way
they'll share one Container Apps environment. A second identity would only be
justified by an actual need for different permissions between the two apps,
which doesn't exist today; creating one preemptively would be exactly the
unnecessary duplication the brief warned against.

### Three IDs, three different jobs

A `azurerm_user_assigned_identity` resource exposes three different
identifiers, and confusing them is an easy mistake:

| | What it is | Used for |
|---|---|---|
| `id` | The identity's own Azure **resource ID** | Referring to the identity resource itself — e.g. a future Container App's `identity.identity_ids` |
| `principal_id` | The identity's Azure AD **object ID** (its service principal) | The `principal_id` argument on an `azurerm_role_assignment` — RBAC grants a role to *this* |
| `client_id` | The identity's Azure AD **application ID** | What the running application authenticates *as* at runtime (e.g. `AZURE_CLIENT_ID` for `DefaultAzureCredential`) |

`resource_id` in the brief's own vocabulary is this module's `id` output —
named `id` here to match the convention every other module in this repo
already uses (`module.acr.id`, `module.key_vault.id`, `module.resource_group.id`).
`tenant_id` is also exposed, for whatever later application configuration
needs an explicit tenant (this module itself has no use for it).

**None of these three are secrets.** An ID identifies a principal; it does not
authenticate one. There is no key, password, certificate, or client secret
anywhere in this module's outputs — that is the entire point of a Managed
Identity over a traditional service principal with a credential to leak.

### RBAC enabled ≠ RBAC granted

Phase 5A's `rbac_authorization_enabled = true` switched the vault onto the
RBAC *authorization model* — it did not, by itself, grant anything to
anyone. Before this phase, zero `azurerm_role_assignment` resources existed
anywhere in this codebase, so no principal (not this identity, not a human,
not even the Terraform service principal beyond whatever it already
independently holds at the subscription level) had any data-plane permission
against these vaults.

The chain that actually produces a permission has five links, and all five
have to be present:

```
identity  →  principal_id  →  role assignment  →  scope  →  permission
```

- **identity** — the `azurerm_user_assigned_identity` resource existing at all.
- **principal_id** — its Azure AD object ID; *who* is being considered for
  access.
- **role assignment** — the `azurerm_role_assignment` resource; the actual,
  concrete grant. This is the link this phase adds that didn't exist before.
- **scope** — *where* the grant applies (one specific vault's or registry's
  resource ID, never a subscription or resource group scope).
- **permission** — what the previous four links, together, add up to. Remove
  any one of them and there is no permission — an identity with no role
  assignment can do nothing; a role assignment with the wrong scope grants
  access to the wrong resource (or, at subscription scope, to everything).

### Role assignments

Two per environment, both least-privilege built-in roles, both scoped to a
single resource:

| Role | Scope | Grants |
|---|---|---|
| `Key Vault Secrets User` | This environment's own Key Vault | Read secret *values* only — no list/create/delete/manage. Deliberately not `Key Vault Administrator` or `Key Vault Secrets Officer`: the running application, later, will only ever need to read a secret it's already been told the name of, never manage the vault's contents. |
| `AcrPull` | This environment's own Container Registry | Pull images only — no push, no delete, no registry management. Exactly what a running Container App needs to start its own container image; nothing else. |

Nothing broader is assigned anywhere in this phase: no `Owner`, no
`Contributor`, no `User Access Administrator`, no subscription- or
resource-group-scoped role of any kind. Every `azurerm_role_assignment` this
phase creates has `scope` set to one specific resource's own resource ID —
never `data.azurerm_subscription.current.id`, never
`module.resource_group.id`.

**PostgreSQL is deliberately untouched by any of this.** The Postgres
administrator credential is a database-level username/password, authenticated
inside Postgres itself — Azure RBAC has no concept of a Postgres row, table,
or database-level grant, so there is no `azurerm_role_assignment` that could
express "this identity can log into Postgres" even in principle. Getting the
application off the human-supplied `TF_VAR_postgres_administrator_password`
and onto this identity is a Phase 5C concern (writing the password, or a
newly-generated one, into a Key Vault secret this identity can then read) —
not something Azure RBAC against the Postgres *resource* could ever
accomplish, no matter which role were chosen.

### Where the role assignments live, and why not inside `modules/identity`

The two `azurerm_role_assignment` resources are **not** inside
`modules/identity/` — they're declared directly in each environment's own
`main.tf`, right after that environment's `module "identity"`, `module
"key_vault"`, and `module "acr"` blocks. A role assignment's `scope` needs a
Key Vault's or ACR's own resource ID, both of which live in *different*
modules than the identity does; passing them in would make `modules/identity`
implicitly aware of, and coupled to, two unrelated resource types it has
nothing to do with creating. Environment roots are exactly where this repo
already composes independently-focused modules together (see how
`environments/dev/main.tf` wires `module.naming`, `module.resource_group`,
`module.acr`, `module.network`, `module.postgres`, and `module.key_vault`
today) — a role assignment spanning two modules' resources is glue, not a new
resource type deserving its own module.

### Environment isolation

Each environment's identity is created inside that environment's own resource
group (no new resource group — the existing one, same as Key Vault), and both
of its role assignments are scoped to `module.key_vault.id` /
`module.acr.id` **from that same environment's own root module** — there is
no Terraform syntax inside `environments/dev/main.tf` capable of referencing
`environments/staging`'s or `environments/prod`'s state at all. This is the
same structural guarantee Phase 5A's per-environment vaults already rely on:
cross-environment access isn't a policy anyone has to remember to avoid, it's
not expressible in the first place.

```
DEV identity        ──Key Vault Secrets User──▶  DEV Key Vault
                    ──AcrPull──────────────────▶  DEV ACR

STAGING identity     ──Key Vault Secrets User──▶  STAGING Key Vault
                     ──AcrPull──────────────────▶  STAGING ACR

PROD identity        ──Key Vault Secrets User──▶  PROD Key Vault
                     ──AcrPull──────────────────▶  PROD ACR
```

No arrow in that diagram ever crosses environments — dev's identity has no
role assignment anywhere staging or prod, and so on for every pair.

### Terraform state implications

An identity's state contains its resource ID, name, `principal_id`,
`client_id`, and `tenant_id` — none of these are credentials (an object/app
ID identifies a principal, it doesn't authenticate one; there is no
key/secret/certificate value for a Managed Identity to have in the first
place). A role assignment's state contains its own resource ID, the
`principal_id` it targets, the `scope` it applies to, and the built-in role's
GUID — again, all identifiers and configuration, not secrets. This phase does
not create any `azurerm_key_vault_secret` resource, so — same as Phase 5A —
there is nothing secret-shaped in state to protect yet. State-file protection
remains exactly what Phase 1 already built.

### Cost

A User Assigned Managed Identity itself has **no cost** — Azure does not
charge for the identity resource or for role assignments. The only cost this
phase could ever introduce is indirect, from the identity actually being used
(Key Vault per-operation billing, described in the Key Vault section above) —
and with no Container App yet running as this identity, actual usage, and
therefore cost, is $0.

## JWT Secret Bootstrap

Phase 5C-2 — unlike the PostgreSQL administrator password (Phase 5C-1), the
JWT signing secret is **never Terraform-managed**. No `random_password`, no
`azurerm_key_vault_secret`, no Terraform variable, output, or state entry
holds its value in any environment, and none should ever be added — see
docs/security.md's "JWT_SECRET" section for the full architectural reasoning.
This section is the operator procedure for getting a real value into each
environment's vault by hand.

```
Secure bootstrap/operator
        ↓
Environment-specific Key Vault
        ↓
JWT secret ("jwt-secret")
        ↓
Future Container Apps Key Vault reference   (Phase 6 — not built yet)
        ↓
JWT_SECRET environment variable
        ↓
FastAPI
```

### Why this one secret stays outside Terraform

The PostgreSQL password exists *because* Azure's control plane requires a
value at server-creation time — Terraform genuinely needs to know it to
create the resource at all. Nothing about `JWT_SECRET` has that property: no
Azure resource takes it as a creation argument, so there is no point in
Terraform's own lifecycle where it would ever need the plaintext. Generating
it via Terraform anyway (a `random_password` written straight to Key Vault)
would work mechanically, but would add a value to Terraform state — the one
thing this phase's brief specifically ruled out for this particular
secret — for no corresponding benefit, since nothing Terraform manages
actually consumes it. A human generating it locally and writing it directly
to Key Vault is simpler *and* keeps Terraform state free of it entirely.

### Secret name and environment isolation

Every environment's vault uses the identical logical secret name,
**`jwt-secret`** — there is no per-environment naming scheme for it (unlike
resource names, which already get an environment segment from
`modules/naming`). Isolation comes entirely from which *vault* the secret
lives in, the same structural guarantee Phase 5A/5B already established:

```
DEV Key Vault      / jwt-secret   (its own independent value)
STAGING Key Vault  / jwt-secret   (its own independent value)
PROD Key Vault     / jwt-secret   (its own independent value)
```

Never generate one value and copy it into more than one vault — that would
silently reintroduce the exact cross-environment coupling Phase 5A/5B's
per-environment vault isolation exists to prevent, just through an operator's
own hands instead of through Terraform.

### Bootstrap procedure

Performed once per environment, by a human operator holding the write
permission described below — never by Terraform, never by CI (no CI/CD
deployment pipeline exists yet regardless).

1. **Generate a cryptographically secure value locally.** A Python one-liner
   matching what `.env.example` already recommends for local development:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(64))"
   ```

2. **Do not let the value linger anywhere it could be recovered later** — not
   this repository, not a `.tfvars` file (committed or gitignored — Terraform
   has no reason to ever see this value, per above), not a Docker image or
   build argument, not a GitHub Actions log. The goal is a value that exists
   in exactly two places once this procedure finishes: the operator's
   terminal output (transient) and the target Key Vault.

3. **Write it directly to the target environment's vault**, without it
   transiting shell history:

   ```bash
   az keyvault secret set \
     --vault-name kv-havbeat-dev<suffix> \
     --name jwt-secret \
     --value "$(python -c 'import secrets; print(secrets.token_urlsafe(64))')"
   ```

   The command substitution `$(...)` means the generated value is passed
   directly from the Python process to `az` as an argument — it is never
   individually typed, echoed, or stored as its own shell variable, and never
   appears as a standalone line in shell history. (A command's full argument
   list can still appear in shell history depending on your shell's history
   settings — this reduces exposure, it does not eliminate every possible
   avenue; a `HISTCONTROL=ignorespace`-style setting or clearing history
   after is a further, optional step, not assumed here.)

   **PowerShell (Windows) equivalent**, since development on this project may
   happen there — `bash`-style command substitution doesn't exist in
   PowerShell 5.1, so a subexpression serves the same purpose:

   ```powershell
   az keyvault secret set `
     --vault-name kv-havbeat-dev<suffix> `
     --name jwt-secret `
     --value "$(python -c 'import secrets; print(secrets.token_urlsafe(64))')"
   ```

   Avoid `Set-Content`/`Out-File` or any step that would write the generated
   value to a file on disk first — the `$(...)` subexpression, exactly as
   above, passes it directly to `az` without an intermediate file.

4. **Verify only that the secret exists — never print its value.** Confirm
   presence and metadata, not content:

   ```bash
   az keyvault secret show --vault-name kv-havbeat-dev<suffix> --name jwt-secret \
     --query "{name:name, version:name, enabled:attributes.enabled, created:attributes.created}"
   ```

   Deliberately no `--query "value"` anywhere in this document, and none
   should ever be added to a real runbook either — showing the value is never
   the verification step; existence and metadata are.

5. **Repeat independently for staging and prod** — a separate
   `secrets.token_urlsafe(64)` call each time, a separate `az keyvault secret
   set` against that environment's own vault each time. Never reuse dev's
   generated value for staging or prod "to save a step" — see environment
   isolation above.

### Operator permissions

Writing a Key Vault secret is a data-plane write, requiring the identity
running these commands (a human's `az login` session — no CI identity exists
yet for this) to hold a data-plane role that permits it — **`Key Vault
Secrets Officer`** on the target vault, granted manually, out-of-band, the
same way Phase 5C-1 already established for the PostgreSQL password secret.
This is **not** granted by any Terraform in this repository, and this repo's
own Terraform should never be extended to grant it: an operator's own write
access is exactly the kind of grant that shouldn't be self-provisioned by the
thing being applied.

**This is deliberately a different role, on a different principal, than
Phase 5B's application-identity grant** — keep the two responsibilities
separate:

| Principal | Role | Can do |
|---|---|---|
| Bootstrap operator (human) | `Key Vault Secrets Officer` | Create/update/delete secret *values* — write access, used only during this manual procedure |
| Application's Managed Identity (Phase 5B) | `Key Vault Secrets User` | Read secret *values* only — no write, no delete, no list-then-modify |

Phase 5B's role assignments are untouched by this phase — no Terraform file
changed as part of this bootstrap procedure or its documentation.

### Secret versioning

Key Vault versions every secret automatically; `az keyvault secret set`
against an existing name creates a **new version** rather than overwriting the
old one in place — the bootstrap command above, run for the very first time
in a given vault, creates version 1.

- **Identify the current version**:
  `az keyvault secret show --vault-name <vault> --name jwt-secret --query
  "id"` returns a versioned URI (`.../secrets/jwt-secret/<version-id>`); the
  unversioned URI (`.../secrets/jwt-secret`) always resolves to whichever
  version is currently marked current/enabled.
- **Create a new version** (a future manual rotation, not automated by this
  phase): re-run the same `az keyvault secret set` command with a freshly
  generated value — Key Vault creates a new version and makes it current;
  the old version remains recoverable (subject to the vault's own soft-delete
  retention, Phase 5A) but is no longer served to a new reader.
- **How Container Apps will consume this (Phase 6, not built yet)**: a
  Container Apps Key Vault secret reference can either pin a specific
  version or track the unversioned URI (auto-resolving to whatever is
  currently current) — that choice, and the actual wiring, is Phase 6's to
  make, not this phase's.
- **What happens to existing application instances on a new version**:
  nothing, automatically. A running process that already read `JWT_SECRET`
  into its environment at startup keeps using the value it started with
  until it is restarted — and per docs/security.md's rotation-blast-radius
  note, every existing access token and refresh-token digest signed under
  the *old* value stops validating the moment any instance switches to the
  new one, forcing every user to re-authenticate. This phase documents that
  consequence; it does not build tooling to stage or soften it (no
  `kid`/keyring support — deferred, per this phase's own scope).

No automated rotation is implemented or scheduled by this phase.

## Azure OpenAI

Phase 5C-3D built the **infrastructure**: `modules/azure-openai/` creates one
Cognitive Services (`kind = "OpenAI"`) account and one model deployment per
environment, and each environment root grants that environment's existing
Managed Identity (Phase 5B) `Cognitive Services OpenAI User` on it. **The
application-side migration onto that infrastructure is now implemented too**
— `AzureOpenAIProvider` authenticates via Microsoft Entra ID
(`DefaultAzureCredential`) by default; see docs/ai-architecture.md's
`AzureOpenAIProvider` section and docs/security.md's "Secrets" section for
the application-side detail. `AZURE_OPENAI_API_KEY` remains only as an
explicit, optional fallback in application configuration — no Terraform
change accompanied this migration, matching this section's own design (the
role assignment and `local_auth_enabled = false` were already in place
before any code consumed them).

```
FastAPI
    ↓
Existing User Assigned Managed Identity   (Phase 5B — unchanged)
    ↓
Cognitive Services OpenAI User             (this phase — granted, unused)
    ↓
Azure OpenAI account + model deployment   (this phase — created, empty of traffic)
```

### Why this account was created fresh, not imported

Unlike the general "is Azure OpenAI Terraform-managed or external?" question
Phase 5C-3B's audit had to leave open for reasons repository evidence alone
couldn't settle, this phase proceeds from an explicit, given fact: **no Azure
subscription, and therefore no Azure OpenAI resource of any kind, existed for
havBeat before this phase** — there was nothing to import, and no external
ownership to reconcile with. `modules/azure-openai` is written the same way
every other resource module in this repo is: fully Terraform-owned from
first creation, consistent with Postgres, Key Vault, ACR, and identity all
being fully Terraform-owned already. If that premise ever changes for a
specific environment (a resource created out-of-band before this repo's
Terraform reached it), Phase 5C-3B's own migration write-up (`terraform
import` + a zero-diff `plan` before trusting the import) is the path — not
anything this phase's code assumes or handles.

### Per-environment resources, no cross-environment reference

Each environment gets its own account and deployment, in that environment's
own resource group — the same one-resource-group-per-environment pattern
every other module already follows:

```
DEV Azure OpenAI resource   ← DEV Managed Identity only
STAGING Azure OpenAI resource ← STAGING Managed Identity only
PROD Azure OpenAI resource  ← PROD Managed Identity only
```

There is no Terraform syntax inside one environment's root capable of
referencing another environment's `module.azure_openai` — the same
structural guarantee already established for Key Vault (Phase 5A) and ACR/
Postgres before it.

### Naming

`modules/naming` gained one new output, `azure_openai_name`, following the
existing deterministic-suffix pattern (`aoai-havbeat-<env><suffix>`) used by
every other globally-unique resource name (Key Vault, ACR, Storage, Postgres).
**Verified, not assumed, against Microsoft's own naming-rules reference**:
the Cognitive Services account's ARM `name` attribute is actually only
resource-group-scoped for uniqueness (like `virtual_network_name` or
`user_assigned_identity_name`, which get no suffix) — but that same value is
reused as the account's `custom_subdomain_name`, and *that* attribute is what
forms the endpoint hostname (`https://<name>.openai.azure.com`) and genuinely
must be globally unique. Reusing one already-safe, suffixed name for both
attributes avoids tracking two different names for one resource — the same
reasoning, applied to a newly-discovered nuance, that keeps this repo to one
naming strategy rather than several.

### Model and deployment decision — left to the operator, deliberately

`modules/azure-openai`'s `model_name`, `model_version`, and
`deployment_sku_name` variables are **required, with no default anywhere —
not in the module, not in any environment's `variables.tf`.** This was a
finding from this phase's own audit, not an oversight:

- The only model name ever mentioned anywhere in this codebase is
  `gpt-4o-mini`, in a single incidental code comment in
  `app/ai/provider.py` describing a past live-testing session — never a
  formal specification, and `AZURE_OPENAI_DEPLOYMENT` itself has always been
  a plain, undefaulted configuration value (`str | None = None`), not a
  hardcoded model choice.
- Checked against current public Azure documentation (not assumed): that
  model's "Standard" deployment type is **not offered in `eastus`** (this
  repo's default region for every environment) at all — only Sweden Central,
  South Africa, and Japan East support it. Its "GlobalStandard" deployment
  type *is* available in `eastus` today, but is itself scheduled for
  retirement **October 1, 2026**.
- Hardcoding either of those as this module's default would mean baking in a
  decision this audit has specific, dated evidence is a poor one. The
  responsible choice, followed here, is to require whoever actually applies
  this for real to pick a model verified-current at that time — `terraform
  validate` passes with these left unset (no value is needed to validate a
  required variable), but `terraform plan`/`apply` will refuse to proceed
  without one, which is the intended behavior, not a defect to fix.

`deployment_name` (an arbitrary label, not a model identifier — defaults to
`"chat"`) and `deployment_capacity` (a throughput scaling knob, defaults to
Azure's own smallest unit, `1`) carry no such constraint and are defaulted
normally.

### Region

Each environment's Azure OpenAI account defaults to that environment's own
`var.location` (`eastus` everywhere today) via a dedicated
`azure_openai_location` variable (default `null`, resolved through a
`coalesce(var.azure_openai_location, var.location)` local — Terraform variable
defaults cannot reference another variable, which is why this fallback is
expressed as a `locals` value rather than directly in the variable
declaration). This is override**able**, independently of every other
resource in the environment, specifically because model/deployment-type
availability is regional in a way nothing else in this environment has to
consider (see above) — but it is never silently changed. If a chosen model
isn't available in `eastus`, set `azure_openai_location` for that one
environment; `var.location` itself, which every other resource in the
environment still depends on, is untouched.

### RBAC design

One role assignment per environment, in that environment's own root
`main.tf` — not inside `modules/azure-openai` or `modules/identity` —
following the exact Phase 5B precedent for cross-resource RBAC composition:

```hcl
resource "azurerm_role_assignment" "identity_openai_user" {
  scope                = module.azure_openai.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = module.identity.principal_id
}
```

`Cognitive Services OpenAI User` grants inference (chat completions,
embeddings) against the one specific account it's scoped to — never resource
group or subscription scope, and never `Cognitive Services OpenAI
Contributor` (which additionally grants deployment/resource management,
unneeded for a pure runtime caller). This is the same least-privilege,
single-resource-scoped pattern already used for `Key Vault Secrets User` and
`AcrPull`.

### No API-key runtime architecture, enforced at the resource level

`local_auth_enabled = false` on every environment's account by default —
this is the actual point of this migration, and the reason it's enforced in
infrastructure rather than left to application-code discipline alone. Azure
still generates key material for the account regardless (a platform behavior
no Terraform argument suppresses — "the account may technically expose API
credentials through Azure" is a fact about the platform, not something this
module can prevent), but with local auth disabled, those keys authenticate
**nothing** against this account. A leaked or manually-generated key is
inert. RBAC + Managed Identity becomes the only functioning path in,
regardless of what any future application code, script, or person with
portal access attempts with a key.

This is a stronger guarantee than "the application doesn't happen to read a
key" would be — it holds even against a mistake, not just against whichever
code path the application happens to take. Overriding `local_auth_enabled`
to `true` is available (as a per-environment variable) only as a
deliberate, temporary bridge — e.g. if interim key-based testing is
genuinely needed — and should be flipped back once that need has passed.

### Relationship to Phase 5B's Managed Identity

Nothing about Phase 5B changes. The same identity that already holds `Key
Vault Secrets User` and `AcrPull` now also holds `Cognitive Services OpenAI
User` — one identity per environment, three narrowly-scoped grants, no new
identity created for this integration. This is exactly the "one identity,
shared across whatever this environment's api/web workloads need" model
Phase 5B's own module comment already described.

### What Phase 5C-3D itself did NOT do (application-side migration since implemented)

Phase 5C-3D, as originally shipped, was infrastructure only:

- **Did not modify application code.** `AzureOpenAIProvider` in
  `app/ai/provider.py` still constructed `AsyncAzureOpenAI(api_key=...)`
  unconditionally. With `local_auth_enabled = false`, that code path would
  have failed authentication against a real deployed account — harmless at
  the time, since no Container App existed yet (Phase 6) to run it.
- **Did not create any secret.** No `azurerm_key_vault_secret` for Azure
  OpenAI, no API key written anywhere, no Terraform output exposing key
  material — confirmed by this module's own `outputs.tf` exposing only `id`,
  `name`, `endpoint`, `deployment_name`, `location`. Still true; unchanged.
- **Did not create Container Apps** or wire the endpoint/deployment name into
  any running workload. Still true, still Phase 6's job.

**The application-side migration described above has since been implemented**
(a separate, application-only change — no `.tf` file was touched by it):
`azure-identity` was added as a dependency, `AzureOpenAIProvider` now
authenticates via this environment's Managed Identity by default
(`DefaultAzureCredential(managed_identity_client_id=...)` +
`get_bearer_token_provider(..., "https://cognitiveservices.azure.com/.default")`
feeding `AsyncAzureOpenAI(azure_ad_token_provider=...)`), and
`AZURE_OPENAI_API_KEY` is now an explicit, optional fallback rather than a
requirement — see `app/ai/provider.py`, docs/ai-architecture.md, and
docs/security.md for the application-side detail this document doesn't
duplicate. Per Phase 5C-3A's own audit findings and ordered implementation
plan.

### Terraform state implications

State for the account and deployment holds: resource IDs, the account name,
its endpoint (a hostname — configuration, not a secret), deployment name and
model/version/SKU configuration, and the `local_auth_enabled`/
`public_network_access_enabled` booleans. **None of that is a credential.**
`azurerm_cognitive_account` does expose `primary_access_key`/
`secondary_access_key` as resource attributes, but neither is referenced by
any variable, resource argument, or output in this module — there is nothing
of that shape for this phase's Terraform state to contain. The role
assignment's state holds its own ID, the `principal_id` it targets, the
scope, and the built-in role's GUID — the same non-secret category as every
other role assignment in this repo.

### Cost and quota considerations

- **Cognitive Services account**: no fixed cost for the account resource
  itself; Azure OpenAI billing is per-token, driven entirely by actual
  inference usage. With no Container App calling this account yet, usage —
  and therefore cost — is $0.
- **Deployment capacity** (`deployment_capacity = 1`, Azure's smallest unit)
  does reserve throughput quota against the subscription's regional Azure
  OpenAI quota allocation, independent of whether it's ever called — this is
  a real, non-zero quota consumption the moment the deployment is created,
  even at zero usage. Quota itself (how much a subscription is allowed to
  reserve in a given region) is a subscription-level Azure grant, entirely
  outside Terraform's control — if a target region/model combination's quota
  isn't yet approved for this subscription, `apply` will fail with a
  quota error, not a Terraform error.
- **Region/model choice affects both availability and quota** — the same
  dimension flagged in the Model and deployment decision section above; this
  is exactly why that decision was left to apply-time judgment rather than
  fixed now.

## Remote state

Each environment's state lives as a separate blob in one Azure Storage account
(`environments/dev` → `dev.terraform.tfstate`, etc.), inside a private container
with:
- **Locking**: native to the `azurerm` backend, via blob leases — no separate
  locking resource needed.
- **Recovery**: blob versioning + 30-day soft-delete retention on both blobs and
  the container, so an accidental overwrite or delete is recoverable, not final.
- **Access**: Azure AD (Entra ID) identity only — storage account *keys* are
  disabled entirely on that storage account, so there is no shared secret for
  state access to leak or rotate. Access is governed by RBAC role assignments on
  the storage account/container, scoped per-identity (a human's Azure AD account
  locally, a service principal or OIDC identity in CI).

### Bootstrap (the chicken-and-egg problem)

The storage account state lives in is itself an Azure resource — but it can't be
created by the same Terraform that then uses it as a backend (`terraform init`
needs the backend to exist before it can do anything). `infra/terraform/bootstrap/`
resolves this: a small, separate, deliberately-**local-state** root, run once,
manually, by a human with Azure Owner/Contributor — never by CI. Full instructions
in [`infra/terraform/bootstrap/README.md`](../../infra/terraform/bootstrap/README.md).

After bootstrapping, each environment's real backend config is supplied via
`backend.hcl` (copied from the committed `backend.hcl.example`, filled in from the
bootstrap's output, and **gitignored** — never committed, since it's
environment/deployment-specific):

```bash
cd infra/terraform/environments/dev
cp backend.hcl.example backend.hcl   # fill in from bootstrap's `terraform output backend_config`
terraform init -backend-config=backend.hcl
```

### Blob keys — one per environment, in one shared container

All three environments' state lives in the *same* `tfstate` blob container inside
the *same* bootstrap storage account — isolation between them is achieved purely
by each using a different blob **key**, never by separate storage accounts or
separate containers:

| Environment | Blob key | Status |
|---|---|---|
| dev | `dev.terraform.tfstate` | **Active** — `environments/dev/backend.tf` + a local, gitignored `backend.hcl` point at it; the blob exists in Azure (confirmed via `terraform init` + `terraform state list` against the real backend) |
| staging | `staging.terraform.tfstate` | Not yet activated — `environments/staging/backend.tf` is the same empty partial config, but no `backend.hcl` has been created and no `terraform init -backend-config=backend.hcl` has been run there yet |
| prod | `prod.terraform.tfstate` | Not yet activated — same as staging |

This is exactly why each environment's `backend.tf` is a deliberately empty
partial configuration (`backend "azurerm" {}`, see the comment at the top of that
file) rather than a fully-specified one: the *shape* of the backend (which
provider, which resource type) is identical and safe to commit across all three
environments, but the concrete `key` that separates one environment's state from
another's is supplied only at `terraform init` time, from each environment's own
gitignored `backend.hcl` — never hardcoded into a file that's the same across
environments.

### Why state is never committed to Git

A Terraform state file is not just a list of resource IDs — it's the actual
source of truth Terraform diffs against, and (per the Postgres and Key Vault
sections' "Terraform state implications" above) it can contain plaintext
sensitive values, such as the generated Postgres administrator password and the
Key Vault secret's own value once dev/staging/prod actually provision those
resources. `*.tfstate` / `*.tfstate.*` are excluded in the repository's root
`.gitignore`, alongside `backend.hcl` itself — committing either would put both
a live snapshot of real infrastructure *and*, in the resources this repo already
defines, real secret material into Git history, where it can never be fully
retracted even if deleted in a later commit. Remote state in a private,
Azure-AD-authenticated, access-controlled blob (above) is what makes state
durable and shareable across machines/CI *without* going anywhere near Git.

### Why environment states are separated

Beyond the blob-key mechanism itself: separate state per environment is what
makes `dev`'s `terraform apply` structurally incapable of reading, diffing
against, or overwriting `staging` or `prod`'s resources, independent of anyone
remembering to be careful. Each environment is its own root module with its own
`.terraform` working directory and its own backend key — there is no Terraform
syntax anywhere in this repository that lets one environment's configuration
reference another's state. A mistake in `dev` (a bad `apply`, a corrupted local
run) can therefore never propagate into `staging` or `prod`'s state file, because
the two are never the same object at any layer — not the same blob, not the same
lock, not the same lineage. This is the same reasoning the "Environment
separation" section above already applies to `.tf` files themselves, extended to
the state each root actually produces.

## How production state will be protected

- **Separate storage-account-key auth is disabled entirely** (above) — even a
  leaked storage account name grants nothing without an authorized Azure AD identity.
- **Blob versioning + soft delete** mean a bad `apply` or accidental deletion is
  recoverable from state history, not catastrophic.
- **RBAC on the state storage account/container is the actual access boundary**:
  scope write access to prod's blob key more tightly than dev's, in practice —
  fewer identities (ideally only the CI deploy identity plus a small number of
  humans) should hold write access to `prod.terraform.tfstate`.
- **A production `apply` requires a manual approval gate** in the deployment
  pipeline (added in a later CI/CD phase — GitHub Environments' built-in
  required-reviewer feature, no new tooling) — this repo's Terraform CI (below)
  never runs `plan` or `apply` against real Azure at all yet, so this is a
  forward-looking commitment, not yet enforced by code.
- Once real resources exist (Postgres, in particular), `lifecycle { prevent_destroy
  = true }` will guard against `terraform destroy` casually deleting production
  data — not implemented yet, since no resources exist yet to protect.

## Naming convention

One module (`modules/naming`), consumed by every future resource module, computes
every resource name from `application_name` (default `havbeat`) + `environment`:

| Resource type | Pattern | Globally unique? | Example (dev) |
|---|---|---|---|
| Resource group | `rg-<app>-<env>` | No (subscription-scoped) | `rg-havbeat-dev` |
| Container Registry | `cr<app><env><suffix>` (no hyphens — ACR requirement) | **Yes** | `crhavbeatdevab12cd` |
| Storage account | `<app><env><suffix>`, capped at 24 chars (no hyphens) | **Yes** | `havbeatdevab12cd` |
| Key Vault | `kv-<app>-<env><suffix>`, capped at 24 chars | **Yes** | `kv-havbeat-devab12cd` |
| Postgres Flexible Server | `psql-<app>-<env>` | Yes — **not suffixed yet, see below** | `psql-havbeat-dev` |
| Container Apps environment | `cae-<app>-<env>` | No | `cae-havbeat-dev` |
| Log Analytics workspace | `log-<app>-<env>` | No | `log-havbeat-dev` |
| Application Insights | `appi-<app>-<env>` | No | `appi-havbeat-dev` |
| Managed Identity | `id-<app>-<env>` | No | `id-havbeat-dev` |

(`ab12cd` above is illustrative — the real suffix is computed from your actual
subscription ID, see below, and will differ.)

## Deterministic uniqueness

Storage accounts, Container Registries, and Key Vaults are unique across **all**
of Azure, not just this subscription — `havbeat-dev` alone doesn't guarantee that,
and someone else's unrelated Azure subscription could already hold that exact name.

**What this is not**: a `random_id`/`random_string` resource. Those change (or can
be made to change) between applies unless painstakingly pinned with `keepers`, and
the brief was explicit — no randomness that varies run to run.

**What it is**: a hash of the subscription Terraform is already authenticated
against, truncated to 6 hex characters.

```hcl
data "azurerm_client_config" "current" {}

locals {
  unique_suffix = substr(sha1(data.azurerm_client_config.current.subscription_id), 0, 6)
}
```

Why this satisfies every constraint in the brief:
- **Stable & deterministic**: the same Azure subscription always produces the same
  6 hex characters, forever — no state to persist, no coordination needed across
  machines or CI runs, nothing to accidentally regenerate.
- **Short**: 6 characters is enough entropy (~16.7 million combinations) to make an
  accidental collision with an unrelated Azure customer's chosen name negligible,
  especially stacked on top of an already-distinctive `havbeat-dev` prefix — while
  costing almost nothing against the tightest limit in play (Key Vault's 24 chars).
- **Not a secret**: a subscription ID is an identifier, not a credential — knowing
  it grants no access to anything. (Contrast: a client secret or API key would be
  wrong to use here even hashed, because the *input itself* would need protecting.)
- **Doesn't expose the subscription ID directly**: the resource name is a SHA-1
  digest of the ID, not the ID itself — someone reading a storage account's public
  hostname (`havbeatdevab12cd.blob.core.windows.net`) cannot recover the original
  subscription ID from 6 truncated hash characters.

**Truncation order is deliberate.** The suffix is appended *after* the base name is
already truncated to `(limit - 6)`, never the other way around — so if a future
`application_name` change ever makes a name too long, it's the descriptive part
that gets cut, never the 6 characters actually preventing a global collision.

**Not yet applied to Postgres.** `postgres_server_name` is globally unique too (it
gets a public DNS label even with private network access enabled), but no Postgres
module exists until Phase 4 — apply the identical `unique_suffix` pattern to it
then, rather than adding an output now for a resource type this phase explicitly
doesn't touch.

**Verifying this doesn't require live Azure access to validate.** `terraform
validate` doesn't evaluate data source *reads* (only `plan`/`apply` do), so adding
`data "azurerm_client_config"` here doesn't require credentials for validation —
confirmed by actually running `terraform init -backend=false && terraform validate`
against this module with no Azure session active at all, not just assumed.

## Tagging

Every environment computes a standard tag set (`environments/*/main.tf`):

```hcl
application = "havbeat"
environment = "dev" | "staging" | "prod"
managed_by  = "terraform"
owner       = "havbeat"   # overridable via var.owner
```

Resource modules (starting Phase 2) merge their own `component = "api" | "web" |
"data" | "security" | "monitoring"` tag on top of this set when they create each
resource — not defined at the environment level, since a single environment's
tag set has no single "component" to name.

## Location strategy

Each environment has its own `location` variable (default `eastus` for all three
today), set independently in that environment's own `terraform.tfvars` — never
hardcoded inside a module. A module only ever receives location as a passed-in
value (`var.location` at the environment level, threaded through as a plain
argument to `modules/resource-group` and every later resource module) — no module
picks its own region. This means dev/staging/prod defaulting to the same region
right now is a *choice* recorded in three independently-overridable files, not a
constraint of the code: changing staging to a different region later is a one-line
`terraform.tfvars` edit in `environments/staging/`, touching nothing else.

## Provider & version pinning

```hcl
required_version = "~> 1.15.0"   # Terraform CLI — patch-level pin, matches CI exactly
azurerm ~> 4.0                    # major-version pin — minor/patch updates allowed,
                                   # a breaking major bump (5.0) requires an explicit change
random ~> 3.6                     # environments/{dev,staging,prod} only, since Phase 5C-1 —
                                   # generates the PostgreSQL admin password; no credentials
                                   # or network calls of its own, same major-version-pin policy
```

`.terraform.lock.hcl` (committed, one per root) additionally pins the *exact*
provider build and checksum `terraform init` resolved, so `terraform init` never
silently picks up a different patch version between machines or CI runs.

## Authentication — never hardcoded

No subscription ID, tenant ID, client ID/secret, or any credential appears in any
`.tf` file. The `azurerm` provider block is empty except `features {}`; Terraform
resolves credentials from the calling environment:

- **Locally**: an active `az login` session, or `ARM_*` environment variables.
- **In CI**: `ARM_*` environment variables backed by OIDC federated credentials
  (no long-lived service-principal secret stored in GitHub) — wired up in a later
  CI/CD phase, once real deployment (not just validation) is in scope.

## Plan vs. apply — what's actually been run so far

As of Phase 5C-3D:
- `terraform fmt -check` — passes, tree-wide.
- `terraform init -backend=false` + `terraform validate` — passes, for every root
  (`bootstrap`, `modules/naming`, `modules/resource-group`, `modules/acr`,
  `modules/network`, `modules/postgres`, `modules/key-vault`, `modules/identity`,
  `modules/azure-openai`, `environments/{dev,staging,prod}`).
- **No `terraform plan` or `terraform apply` has been run against real Azure by
  anyone (human or CI) as part of any phase so far.** This environment has zero
  Azure credentials configured (no `az login`, no `ARM_*` variables), and — as of
  this phase — no Azure subscription exists for havBeat at all yet. The resource
  group, registry, VNet, subnets, Postgres server, Key Vault, Managed Identity,
  role assignments, generated password, Key Vault secret, and Azure OpenAI
  account/deployment defined so far exist only as validated code — nothing
  exists in Azure yet.
- **This phase's first `plan`/`apply` cannot succeed with defaults alone**,
  unlike every prior phase: `azure_openai_model_name`, `azure_openai_model_version`,
  and `azure_openai_deployment_sku_name` are required variables with no default
  in any environment (deliberately — see the Azure OpenAI section's Model and
  deployment decision above). Whoever applies this for real must supply all
  three, verified against Azure OpenAI's then-current regional availability,
  before `plan` will even produce a diff.
- When real credentials (and a real subscription) exist, and the three values
  above are supplied: the bootstrap needs `apply` first (creates remote state),
  then each environment's first real `plan` should show *only* one resource
  group, one container registry, one VNet, two subnets, one Postgres server,
  one database, (staging/prod only) one private DNS zone + VNet link, one Key
  Vault, one Managed Identity, one generated password, one Key Vault secret,
  one Azure OpenAI account, one model deployment, and three role assignments
  being added — nothing else — and should be reviewed before its first
  `apply`. That first `apply` needs whoever runs it to already hold a
  data-plane secret-write role (e.g. `Key Vault Secrets Officer`) on each
  environment's vault, granted manually, out-of-band — see the PostgreSQL
  section's Secret handling above — and the target region/model combination's
  Azure OpenAI quota to already be approved for the subscription (a real,
  separate Azure-side approval this repo's Terraform cannot grant or check in
  advance).

### Update — bootstrap applied, dev remote state activated

The paragraphs above describe the state of things as of Phase 5C-3D, before any
real Azure subscription existed. Since then:

- **`infra/terraform/bootstrap` has been applied for real** against subscription
  `8d3acd6a-d21f-4a2b-b477-cf856ca03c4e` — `rg-havbeat-tfstate`, the
  `havbeattfstate` storage account (Shared Key auth disabled, Azure AD auth
  only), and the `tfstate` blob container all now exist in Azure. Its state is
  local, per the bootstrap's own design (above) — back it up per
  `bootstrap/README.md`.
- **`environments/dev`'s backend has been activated** — a local, gitignored
  `backend.hcl` (matching `backend.hcl.example`, `key = "dev.terraform.tfstate"`)
  now exists, and `terraform init -backend-config=backend.hcl` has been run
  successfully against the real storage account. `dev.terraform.tfstate` exists
  in the container (confirmed both by `terraform state list` succeeding — empty
  output — and independently via `az storage blob list`).
- **`environments/dev`'s state is empty.** Activating the backend is not the
  same as applying `main.tf` — no `terraform plan` or `terraform apply` has been
  run against `environments/dev`, so none of the resources that root defines
  (resource group, ACR, VNet, Postgres, Key Vault, Managed Identity, Azure
  OpenAI, role assignments) exist in Azure yet. The blob exists and is
  Terraform-readable/writable; it currently describes zero resources.
- **`staging` and `prod` are untouched** — still no `backend.hcl`, still no
  `terraform init` run against their backends, still no local or remote state
  of any kind. Activating their remote state is the same procedure as dev's,
  repeated independently with each one's own `key`, deliberately not done as
  part of the same change that activated dev's.

## Phase 6A — subscription preparation findings (read this before dev's first real apply)

A read-only audit (6A-0) and a follow-up subscription-preparation pass (6A-1)
against the real subscription (`8d3acd6a-d21f-4a2b-b477-cf856ca03c4e`) found
constraints specific to *this* subscription — not to the Terraform code, which
is unchanged and still defaults `location = "eastus"` in
`environments/dev/terraform.tfvars.example`. These are operator/environment
facts, verified live against Azure, that the code itself has no way to know or
assert — recorded here so the next person running `terraform apply` doesn't
have to rediscover them.

### Provider registration

Of the resource providers the existing modules actually use — `Microsoft.
Resources`, `Microsoft.ContainerRegistry` (acr), `Microsoft.Network` (network),
`Microsoft.DBforPostgreSQL` (postgres), `Microsoft.KeyVault` (key-vault),
`Microsoft.ManagedIdentity` (identity), `Microsoft.CognitiveServices`
(azure-openai) — **all were already `Registered`** on this subscription; no
registration action was needed for any of them.

**`Microsoft.App` (Container Apps) is `NotRegistered` and was deliberately left
that way.** No `modules/container-apps` (or equivalent) exists in this
repository yet — Container Apps is Phase 6+, not built — so nothing in the
*current* Terraform architecture requires it. Registering a provider ahead of
any code that uses it would be scope creep past what this phase's own
instructions allowed ("register only the providers required for the existing
architecture"). Register it when the Container Apps module is actually added,
not before. (`Microsoft.OperationalInsights` and `Microsoft.Insights` — the
usual Log Analytics/monitoring pairing for a Container Apps environment — are
already `Registered` independently, so that specific prerequisite is already
satisfied whenever that phase arrives.)

### PostgreSQL — `eastus` is subscription-restricted; verified alternatives exist

`az postgres flexible-server list-skus --location <region>` returns one
`FlexibleServerCapabilities` object per region with its own top-level `reason`
field — **this is the actual, authoritative live-entitlement signal**, distinct
from (and more authoritative than) the per-SKU `reason` fields nested inside
`supportedServerEditions[].supportedServerSkus[]`, which stayed `null` (i.e.
looked "available") for `Standard_B1ms` in every region tested, including
`eastus`. Trusting only the per-SKU field is what made this look ambiguous in
the 6A-0 audit; checking the top-level `reason` resolves it:

| Region | Top-level `reason` | Verdict |
|---|---|---|
| **eastus** (current default) | *"Provisioning is restricted in this region. Please choose a different region..."* | **Restricted for this subscription** — a real `apply` targeting eastus would fail |
| eastus2, westus2, southcentralus | Same "restricted" message | Also restricted |
| westus, westus3, centralus, **swedencentral**, canadacentral, northcentralus, uksouth | `null` | **Not restricted** — Postgres Flexible Server is provisionable |

This is a genuine, subscription-level regional restriction (new/low-tier
subscriptions are commonly capped to a subset of regions by Microsoft), not a
transient error or a Terraform/code problem — the fix is picking a region the
subscription is actually entitled to, not retrying or changing code. No
Postgres server was created to test this; every finding above came from the
read-only `list-skus` capability endpoint.

### Azure OpenAI — `eastus` has zero usable quota; `swedencentral` doesn't

`az cognitiveservices usage list --location <region>` (read-only, no account
created) against the models `environments/dev/variables.tf` would realistically
target:

| Region | `gpt-4o` Standard (TPM, thousands) | `gpt-4o-mini` Standard (TPM, thousands) | `gpt-35-turbo` Standard | GlobalStandard (any model) | Postgres restricted? |
|---|---|---|---|---|---|
| **eastus** (current default) | 0 | 0 | 0 | 0 | **Yes** |
| eastus2 | 50 | 200 | 200 | 0 | **Yes** |
| **swedencentral** | 50 | 200 | 200 | 0 | **No** |
| westus3 / centralus | 0 | 0 | 0 | 0 | No |

**`GlobalStandard` is 0 for every model in every region checked on this
subscription** — only the `Standard` deployment type currently has any granted
quota at all. `OpenAI.S0.AccountCount` (max Cognitive Services OpenAI accounts
per region) is `1` everywhere checked — enough for one dev account, but a
forward constraint once staging/prod each want their own account in whichever
region they land on.

**`eastus` currently cannot host `environments/dev`'s Azure OpenAI module at
all** — Postgres is restricted there *and* every chat-model quota is zero, so
even overriding `azure_openai_location` away from Postgres's region wouldn't
help unless it also moved to a region with real quota. **`swedencentral` is
the one region verified to satisfy both constraints at once**: Postgres
unrestricted, and `gpt-4o-mini`/`Standard` (200k TPM) plus `gpt-4o`/`Standard`
(50k TPM) both have real, nonzero granted quota already — no manual quota
request needed to start. `gpt-4o-mini`/`Standard` in `swedencentral` is the
practical low-cost dev choice: cheaper per-token than `gpt-4o`, and its quota
here (200k TPM) is the largest of any model/region combination this
subscription currently has.

### Compute quota — doesn't block Postgres/Container Apps the way it looks

`az vm list-usage --location eastus` shows `Total Regional vCPUs` and
`Standard BS Family vCPUs` both capped at **4** (0 currently used) — a low
ceiling typical of a new/free-tier subscription. **This quota pool is
`Microsoft.Compute` (plain Virtual Machines) — it does not gate PostgreSQL
Flexible Server capacity (governed by the region-specific capability check
above) or a Container Apps Consumption-plan environment (serverless, not
VM-quota-metered).** It would only become a real constraint for a Container
Apps *Dedicated*/workload-profile plan or any directly-provisioned VM — neither
of which this codebase creates today. `Dedicated vCPUs` (a separate
subscription-wide category some VM SKU families draw from) is `0` — worth
re-checking if a future phase ever needs a dedicated-tier resource, but again
not something `modules/postgres` or a Consumption-plan Container Apps
environment consumes.

### Cost management — use `az costmanagement`, not `az consumption`

Confirmed again in 6A-1: `az consumption usage list`/`budget list` fail on this
`MicrosoftCustomerAgreement` subscription (`Billing Period is not supported ...
for Subscription Scope With Web Direct Offer`) — that's the legacy API, wrong
tool for this subscription type. The working paths:
- **CLI**: the `costmanagement` extension (`az extension add --name
  costmanagement`, not installed by default — not installed as part of this
  read-only phase) provides `az costmanagement query` for Cost Analysis-
  equivalent data.
- **Portal**: *Cost Management + Billing → Cost analysis* for spend, *→
  Budgets* and *→ Alerts* to configure them — `Microsoft.CostManagement` is
  already `Registered`, so nothing blocks using either path when needed. No
  budget or alert was created in this phase, per its own instructions.

### Recommended region for dev's first real apply

**`swedencentral`**, not `eastus` — override `location` (and leave
`azure_openai_location` at its `null` default, which now correctly falls back
to the same region) in a local, gitignored `environments/dev/terraform.tfvars`
copied from `terraform.tfvars.example`. This is a `.tfvars` value change only;
nothing in `.tf` source needs to change, since `location` has always been a
plain variable, never hardcoded. Re-verify both the Postgres capability check
and the OpenAI quota for whatever `azure_openai_model_name`/`_version` is
actually chosen at apply time — the table above covers `gpt-4o`/`gpt-4o-mini`/
`gpt-35-turbo` only, the models checked as of this phase.

## How to validate this yourself

```bash
cd infra/terraform
terraform fmt -recursive -check          # formatting

cd bootstrap                              # or environments/dev, staging, prod,
                                           # modules/naming, modules/resource-group,
                                           # modules/acr, modules/network,
                                           # modules/postgres, modules/key-vault,
                                           # modules/identity, modules/azure-openai
terraform init -backend=false             # resolves providers, no real backend needed
terraform validate                        # syntax + type checking
```

CI (`.github/workflows/terraform-ci.yml`) runs exactly this — `fmt` once,
`validate` matrixed across every root — on every change under `infra/terraform/**`.
It does not, and currently cannot, run `plan` (no Azure credentials are configured
anywhere in CI yet).
