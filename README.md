# Ephemeral preview environments

A provider-free Terraform model for bounded per-change preview provisioning
requests. It declares deterministic environment identities, owners, revisions,
capacity and creation-based expiry. Real Terraform plans evaluate the model and
reject invalid requests; no infrastructure provider, backend, provisioner or
execution client is configured. All outputs keep `execution_enabled = false`.

## Try a local preview plan

Use Terraform 1.5 or newer (below 2.0). From the repository root:

```sh
terraform init -backend=false -input=false
terraform fmt -check -recursive
terraform validate
terraform plan -input=false -refresh=false -var-file=examples/preview.tfvars.json
```

The synthetic request produces `preview-sample-app-pr-42`, one active review
candidate and zero expired previews at `2026-01-02T10:30:00Z`. Its expiry is fixed
at `2026-01-02T11:00:00Z`. No resource changes are planned. An empty default root
(`terraform plan -input=false -refresh=false`) reports zero requests without an
implicit clock.

Evaluate the same request exactly at its deadline:

```sh
terraform plan -input=false -refresh=false \
  -var-file=examples/preview.tfvars.json -var='as_of=2026-01-02T11:00:00Z'
```

It remains in `environments` as `expired`, moves to `expired_ids`, and is absent
from `review_candidates`. Equality is expired. An expired declaration is a valid
plan with exit 0, not an environment that has been torn down. Invalid inputs or
failed preconditions return nonzero. TTL classification schedules no cleanup and
contacts no service. Do not apply this example as a deployment mechanism.

## Inputs and bounds

| Input | Contract |
| --- | --- |
| `namespace` | Canonical lowercase alias, 1..12 characters; default `preview`; `prod`, `production` and `live` rejected |
| `as_of` | Explicit caller-supplied decision time; required for nonempty requests |
| `previews` | Map of at most ten request objects; default empty |
| Map alias, `owner` | Canonical aliases, 1..32 characters |
| `project` | Canonical alias, 1..20 characters |
| `change_id` | Integer 1..999999; project/change pairs must be unique |
| `revision` | Full lowercase 40-character hexadecimal revision |
| `size` | `small` or `medium` only |
| `created_at` | Original declared creation time, no later than `as_of` |
| `ttl_minutes` | Integer 5..4320 inclusive (five minutes to 72 hours) |

Canonical aliases begin with a lowercase letter, contain lowercase letters,
numbers or hyphens, and end with a letter or number. Times must be real canonical
UTC timestamps with seconds, `YYYY-MM-DDTHH:MM:SSZ`, year 2000..2099. Offsets,
fractional seconds, impossible dates and future creation times are rejected.
All request fields are required. Terraform applies its normal typed-input
conversions; this module is not a strict JSON API validator.

| Size | CPU (millicores) | Memory (MiB) | Replicas |
| --- | --- | --- | --- |
| `small` | 250 | 512 | 1 |
| `medium` | 500 | 1024 | 1 |

These are declared capacity profiles, not running workloads or measured spend.
There are no arbitrary capacity overrides. Each stable identity is
`<namespace>-<project>-pr-<change_id>` (at most 43 characters). Map alias and code
revision are excluded from identity, so renaming an alias or changing revision
does not rename the preview. Duplicate project/change pairs cannot be hidden by
using different map aliases. The namespace is a declaration boundary, not a
verified cloud account or production isolation control.

## TTL and provisioning boundary

`ttl.tf` calculates `expires_at = created_at + ttl_minutes` and classifies the
whole request set using explicit `as_of`. Neither wall-clock time nor revision
is used as a creation time. Replanning at a later time or changing a revision
does not renew TTL. Output lists are sorted, and expired records remain visible.
Nonempty input without a decision time and future creation are fatal output
[preconditions](https://developer.hashicorp.com/terraform/language/expressions/custom-conditions).

A caller can explicitly change `created_at`, TTL or evaluation time; this stateless
model cannot authenticate those values or enforce first-seen immutable creation.
Treat `eligible_for_review` and `review_candidates` as declarations for review,
not deployment approval. `preview_plan` reports requested/active/expired counts,
all environment declarations and execution disabled. `preview_metadata` identifies
format version 1 and `declaration_only` mode.

No live environment is provisioned, resolved in DNS, seeded, cost-controlled or
deleted. There is no scheduler, expiry event, durable lifecycle journal, approval
verification or admission controller. These declarations are a local foundation
for a separately reviewed integration; no real credentials, endpoints or accounts
belong in shared examples or plan artifacts.

## Development

Use Python 3.10 or newer and install the pinned tools in a virtual environment:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q --strict-config --strict-markers
python -m ruff check .
python -m ruff format --check .
python -m mypy --strict tests
```

Tests copy the root into temporary directories, initialize without a backend and
inspect real saved Terraform plans. They verify no external providers or resource
changes, fixed expiry/identity, exact TTL boundaries, scope and request bounds,
and whole-plan rejection of invalid requests. They never apply changes or use
cloud credentials. CI covers Python 3.10/3.13 and Terraform 1.5.7; `ci-complete`
requires the matrix to succeed. There are no external provider packages to lock.

[MIT licence](LICENSE).
