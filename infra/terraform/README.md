# havBeat — Terraform

Infrastructure as Code for havBeat's Azure deployment. See
[`docs/infrastructure/terraform.md`](../../docs/infrastructure/terraform.md) for the
full guide (what Terraform manages vs. Docker vs. GitHub Actions, remote state,
bootstrap, plan vs. apply, production-state protection). This file is the map of
the directory itself.

## Structure

```
infra/terraform/
├── bootstrap/            One-time, manually-applied, LOCAL state. Creates the
│                          storage account every other root's remote state lives in.
│                          Never run by CI. See bootstrap/README.md.
├── modules/
│   └── naming/            Pure string computation, zero Azure resources, zero
│                          provider requirement. Every future module (acr/,
│                          postgres/, key-vault/, container-apps/, monitoring/,
│                          identity/ — added starting Phase 2) will consume this
│                          instead of re-deriving names independently.
└── environments/
    ├── dev/
    ├── staging/
    └── prod/
        Each is a COMPLETE, INDEPENDENT root module: its own versions.tf,
        providers.tf, backend.tf, variables.tf, outputs.tf, main.tf. Independent
        root modules are what actually guarantees independent state — see
        "Deviation from the requested layout" below for why they can't share files
        the way a single flat directory would suggest.
```

## Deviation from the requested layout, and why

The originally proposed structure put `versions.tf` / `providers.tf` / `backend.tf`
/ `variables.tf` / `outputs.tf` directly under `infra/terraform/`, as siblings of
`environments/`. That doesn't work as *shared* configuration the way the file
layout implies: Terraform has no directory-inheritance mechanism. Every directory
you run `terraform init` in is its own independent root module with its own state,
and files in a parent directory are simply invisible to the child directories'
Terraform runs — they'd be inert, unused files if left there. Since dev/staging/prod
independent state is an explicit, non-negotiable requirement here, each environment
needs its own real copy of those five files. This is the standard, accepted level of
duplication for this pattern (Terraform itself has no built-in way to reduce it
without introducing another tool, such as Terragrunt, which is new tooling
complexity not otherwise justified by this project's scale).

One thing was added that wasn't in the original list: `bootstrap/`. It exists to
resolve a dependency the spec itself called out — remote state needs a storage
account, but that storage account can't be created by the Terraform that then uses
it as a backend. `bootstrap/` is the standard resolution: a small, separate,
rarely-touched, deliberately-local-state root that creates just that one thing.

## What's real right now vs. what Phase 2+ adds

As of Phase 1, `environments/*/main.tf` contains **no `azurerm_*` resources** —
only the naming module call and tag computation. Nothing here has been applied;
nothing exists in Azure yet. Phase 2 onward adds real resource modules
(`modules/resource-group/`, `modules/acr/`, ...), each environment's `main.tf`
growing to call them with that environment's own variable values.

## Commands (once real Azure credentials and the bootstrap's backend are in place)

```bash
cd environments/dev            # or staging / prod
cp backend.hcl.example backend.hcl        # fill in from bootstrap's output, gitignored
cp terraform.tfvars.example terraform.tfvars   # gitignored
terraform init -backend-config=backend.hcl
terraform validate
terraform plan
```

No `terraform apply` has been run against any environment as part of this phase.
