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
│   └── postgres/                Phase 4B: one Flexible Server, one database, and
│                                 (staging/prod only) the private DNS zone + VNet
│                                 link its private access mode needs
└── environments/
    ├── dev/
    ├── staging/
    └── prod/
        Each creates its own resource group, container registry, VNet, AND
        PostgreSQL server by calling all five modules above.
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

**There is nowhere safe to default the administrator password to, so there
isn't one.** `postgres_administrator_password` has no default anywhere, in any
environment. It must be supplied as `TF_VAR_postgres_administrator_password`
(an environment variable) at `plan`/`apply` time — never written into any
`.tfvars` file, committed or not.

**`sensitive = true` does not mean this value is absent from Terraform
state.** It only redacts the value from Terraform's own CLI output (`plan`,
`apply`, error messages) and from `terraform output` without `-json`. The
*raw resource attribute* — the actual password, in plaintext — is still written
into the state file, because `administrator_password` is an ordinary,
non-encrypted argument on `azurerm_postgresql_flexible_server` as far as
Terraform's core and the azurerm provider are concerned. This is a real,
documented Terraform limitation, not an oversight of this module — no
`sensitive = true` flag anywhere in any Terraform codebase changes what's
physically written to a state file.

**What actually protects this value, then, is the state file's own protection**
— exactly the mechanisms Phase 1 already built: the state storage account has
storage-account-key auth disabled entirely (Azure AD/RBAC only), blob versioning
and 30-day soft-delete retention, and is a separate resource group from every
application resource. Protecting the admin password *is* protecting remote
state — there is no separate password-specific safeguard layered on top in this
phase, because Key Vault (which would let this stop being a Terraform-variable
concern at all) doesn't exist until Phase 5.

**The forward path, once Key Vault exists (Phase 5)**: generate the password
with Terraform's `random_password` resource instead of a human-supplied
variable, immediately write it into Key Vault via `azurerm_key_vault_secret`,
and never require a human to know or type it again — the application's Managed
Identity would read it from Key Vault directly at runtime. That's a Phase 5
change, deliberately not implemented here, because implementing it without Key
Vault existing would mean a generated secret nobody has any way to retrieve to
configure the application with.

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

As of Phase 4B:
- `terraform fmt -check` — passes, tree-wide.
- `terraform init -backend=false` + `terraform validate` — passes, for every root
  (`bootstrap`, `modules/naming`, `modules/resource-group`, `modules/acr`,
  `modules/network`, `modules/postgres`, `environments/{dev,staging,prod}`).
- **No `terraform plan` or `terraform apply` has been run against real Azure by
  anyone (human or CI) as part of any phase so far.** This environment has zero
  Azure credentials configured (no `az login`, no `ARM_*` variables) — per the
  brief's own instruction, that means `plan` was not attempted at all, rather than
  attempted and failing. `apply` additionally needs an explicit, deliberate
  decision to actually provision something, which hasn't happened either. The
  resource group, registry, VNet, subnets, and Postgres server defined so far
  exist only as validated code — nothing exists in Azure yet.
- When real credentials are configured (yours to provide, whenever you're ready):
  the bootstrap needs `apply` first (creates remote state), then each
  environment's first real `plan` should show *only* one resource group, one
  container registry, one VNet, two subnets, one Postgres server, one database,
  and (staging/prod only) one private DNS zone + VNet link being added — nothing
  else — and should be reviewed before its first `apply`. That first `apply`
  additionally needs `TF_VAR_postgres_administrator_password` set in the
  environment running it — there is no default, by design (see the PostgreSQL
  section's Secret handling above).

## How to validate this yourself

```bash
cd infra/terraform
terraform fmt -recursive -check          # formatting

cd bootstrap                              # or environments/dev, staging, prod,
                                           # modules/naming, modules/resource-group,
                                           # modules/acr, modules/network,
                                           # modules/postgres
terraform init -backend=false             # resolves providers, no real backend needed
terraform validate                        # syntax + type checking
```

CI (`.github/workflows/terraform-ci.yml`) runs exactly this — `fmt` once,
`validate` matrixed across every root — on every change under `infra/terraform/**`.
It does not, and currently cannot, run `plan` (no Azure credentials are configured
anywhere in CI yet).
