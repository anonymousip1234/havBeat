# Bootstrap — Terraform remote-state storage

This is the one Terraform root in the whole `infra/terraform/` tree that is **not**
run by CI, **not** applied automatically, and intentionally uses **local** state.

## Why this exists (the circular-dependency problem)

Every environment (`environments/dev`, `staging`, `prod`) stores its state in an
Azure Storage blob container. That storage account is itself an Azure resource —
but it can't be created by the same Terraform configuration that then uses it as a
backend, because `terraform init` needs the backend to already exist before it can
do anything, including create the backend. This root breaks that circle: it's a
tiny, separate, rarely-touched configuration whose only job is to create the
storage account everything else's remote state lives in.

## What it creates

- A dedicated resource group (`rg-havbeat-tfstate`) — deliberately separate from
  every application resource group, so access to it can be restricted independently
  of who has access to dev/staging/prod application resources.
- One storage account, versioned and soft-delete-protected (30-day retention on
  both blobs and containers), with storage-account-key auth disabled entirely —
  access is Azure-AD-identity-scoped only (RBAC), so there is no shared secret to
  leak or rotate for state access itself.
- One blob container (`tfstate`), holding all three environments' state files as
  separate blobs (`dev.terraform.tfstate`, `staging.terraform.tfstate`,
  `prod.terraform.tfstate`) — one storage account, environment isolation via blob
  key, not via separate accounts. (State *locking* is native to the azurerm backend
  via blob leases — no separate locking resource is needed.)

## How to run it (once, manually, by a human with Azure Owner/Contributor on the
subscription — never by CI)

```bash
cd infra/terraform/bootstrap
cp terraform.tfvars.example terraform.tfvars   # defaults are fine for a first run
terraform init
terraform plan     # review what will be created
terraform apply    # creates the resource group + storage account + container
terraform output backend_config
```

Take the values from `terraform output backend_config` and put them into each
environment's `backend.hcl` (copy from `backend.hcl.example`, never commit the
real file — see `.gitignore`), setting `key` to that environment's own name.

## Why local state is correct here, not a shortcut

This configuration changes so rarely (in most projects: once, ever) that the
downsides of local state — no locking, no remote durability — matter far less than
the alternative of a circular dependency. In exchange:

- **Back up `terraform.tfstate` after every apply here** (it's small; copy it
  somewhere durable outside the repo — it is *not* committed, per `.gitignore`).
  Losing it doesn't destroy the storage account, but it does mean a future change
  to this bootstrap config (e.g. adding a second region) would need `terraform
  import` to reconcile against a fresh, empty state.
- Only ever run this from one person's machine at a time — there's no lock to
  prevent two concurrent applies from racing.
- Changes here should be rare and reviewed carefully; this is infrastructure that
  everything else depends on existing.
