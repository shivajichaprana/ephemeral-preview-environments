# Ephemeral preview environments

A provider-free Terraform model for bounded per-change preview provisioning
requests. It declares deterministic environment identities, owners, revisions,
capacity and creation-based expiry, plus per-preview DNS and certificate intent.
Real Terraform plans evaluate the model and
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

## DNS and certificate declarations

`dns.tf` derives one CNAME per preview. The default example declares:

- Name: `preview-sample-app-pr-42.previews.example.invalid`
- Target: `preview-sample-app-pr-42.ingress.example.invalid`
- TTL: 60 seconds

`certificate_plan` binds a single exact subject alternative name (SAN) to that
CNAME name, the same preview ID, namespace, revision and expiry context. It declares
DNS validation intent; it does not generate a key, contact a CA, invent challenge
records or report verified ownership. No wildcard or unrelated SAN is added.
The default certificate validation review budget is 120 seconds.

| Input | Contract |
| --- | --- |
| `dns` | Complete object with `zone`, `target_zone`, `ttl_seconds`; defaults shown below |
| `dns.zone` | `previews.example.invalid` by default |
| `dns.target_zone` | `ingress.example.invalid` by default; must differ from the record zone |
| Both DNS zones | Canonical lowercase ASCII, labels 1..63 characters, at most 209 characters total, ending in `.invalid` |
| `dns.ttl_seconds` | Integer 30..300 inclusive; default 60 |
| `certificate_validation_seconds` | Integer 30..600 inclusive; default 120 |

DNS labels start and end with a letter or number and allow internal hyphens.
Uppercase, trailing dots, empty labels, underscores, wildcards, URLs, ports and
Unicode are rejected. The zones are deliberately restricted to reserved
[`.invalid` names](https://www.rfc-editor.org/rfc/rfc2606.html#section-2) for this
offline model. The model never submits them to a DNS or certificate service.
The 209-character zone budget leaves room for the longest 43-character
preview identity plus a dot: a generated name is at most 253 ASCII characters
without a trailing dot, fitting the [DNS wire-name and label limits](https://www.rfc-editor.org/rfc/rfc1035.html#section-2.3.4).
Record and target names cannot be identical.

Both outputs retain declarations for every preview. Review candidates require:

| Plan | Minimum remaining declared lifetime |
| --- | --- |
| DNS | One full `dns.ttl_seconds` interval |
| Certificate | One DNS TTL plus `certificate_validation_seconds` |

The lifetime comparison is inclusive at the budget boundary; one second less is
`insufficient_lifetime`. At or after preview expiry, the status is `expired`.
These statuses affect review-candidate lists without deleting audit declarations,
renewing the preview or creating resources. With the default 60+120 second budget,
10:57:00Z is the last certificate-review instant for the example; DNS remains a
candidate until 10:59:00Z. Evaluate just after the certificate boundary:

```sh
terraform plan -input=false -refresh=false \
  -var-file=examples/preview.tfvars.json -var='as_of=2026-01-02T10:57:01Z'
```

Expect the DNS candidate to remain and the certificate candidate list to be empty.
An expired or insufficient-lifetime declaration is a valid plan, not a Terraform
error. Invalid DNS/budget configuration fails even with an empty preview set.

These are caller-declared review budgets, not measured propagation or issuance
times. `preview_expires_at` binds the request context; it is not a certificate
`notAfter` value. All DNS records report `record_created = false` and
`resolution_verified = false`. All certificate declarations report
`validation_status = "not_requested"`, `issuance_status = "not_requested"`,
`challenge_records = []`, `certificate_issued = false` and `tls_ready = false`.
Every result keeps execution disabled. The flags describe what this model has
produced or verified, not an observation that remote records/certificates are absent.
There is no DNS lookup, provider, certificate API, renewal, revocation or TLS probe.

## Offline synthetic fixture loading

`seed.tf` declares per-preview targets using `seed_fixture_id` (default
`example-users`, canonical alias 1..32 characters) and `seed_row_limit` (integer
1..100, default 100). Each target binds namespace, project/change identity, full
revision, original creation time, TTL and expiry. The destination is always
`local_report_only` and execution stays disabled.

Create and extract the raw seed declaration, then plan local loading:

```sh
mkdir -p reports
terraform plan -input=false -refresh=false \
  -var-file=examples/preview.tfvars.json -out=reports/seed.tfplan
terraform show -json reports/seed.tfplan > reports/terraform-plan.json
python -c 'import json; from pathlib import Path; p=json.loads(Path("reports/terraform-plan.json").read_text()); print(json.dumps(p["planned_values"]["outputs"]["seed_plan"]["value"]))' > reports/seed-plan.json
python -m seed.anonymize --fixture examples/users.json
python -m seed.loader --plan reports/seed-plan.json --fixture examples/users.json \
  --preview-id preview-sample-app-pr-42 --namespace preview \
  --revision aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --as-of 2026-01-02T10:30:00Z
```

Expect `load_status = "planned"`, two replacement records, `loaded = false` and
`execution_enabled = false`. No database is opened and no destination file is
written by the Python tools; reports above are explicit shell redirections.
The loader consumes the raw `seed_plan` value, not a whole Terraform plan or a
previous loader report, and applies the transformation itself to the source fixture.
The standalone anonymizer prints the same transformed records for inspection.

The source fixture has exactly `version` (integer 1), `classification` (`synthetic`),
`fixture_id` and `records`. Supply 1..100 records with exactly `id`, `display_name`,
`email` and `role`. IDs are unique canonical aliases; display names are printable,
nonblank strings of at most 80 characters; unique emails use a lowercase alias at
`example.invalid`; roles are only `viewer` or `editor`. Unknown fields, duplicate
IDs/emails/JSON keys, nonfinite values and files over one MiB are rejected. Only
fictional examples belong here. The classification field is a caller assertion,
not a detector proving that data is synthetic.

Transformation sorts source IDs, replaces IDs/names/emails with numbered fixture
placeholders and retains only the allowed role. Source direct fields and their
mapping are absent from the output. Numbering is deterministic within one batch;
adding/removing source IDs can change assignments. This is replacement of direct
fields in synthetic data, not proven anonymity or an authorization to process real
personal data. `privacy_guaranteed` stays false; roles and row counts remain visible.

The loader validates every target, including unselected ones, and requires the
explicit requested preview, namespace, revision and fixture ID to match. It checks
identity construction, creation-based expiry, disabled execution and row limits;
it recomputes lifecycle from raw timestamps rather than trusting an edited status.
The requested evaluation time cannot precede the declaration snapshot. At expiry
equality or later, the valid report is blocked and contains no rows:

```sh
python -m seed.loader --plan reports/seed-plan.json --fixture examples/users.json \
  --preview-id preview-sample-app-pr-42 --namespace preview \
  --revision aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --as-of 2026-01-02T11:00:00Z
```

This intentionally exits **1**, with `load_status = "blocked_expired"`, zero planned
rows and an empty records list. A valid active local loading plan exits 0; invalid
local declarations/fixtures return 2 with generic stderr and no JSON report.
The anonymizer returns 0 for a valid transformation or 2 for invalid input. No
arbitrary failure is converted to success. Caller-edited, internally consistent
snapshots can still change declared context: consistency checks do not authenticate
provenance, immutable creation or approval. There is no remote loader, production
copy, credentials, network client, database transaction or persistent loading journal.

## Cost review and cleanup dry runs

`budgets.tf` calculates **declared full-lifetime estimates**, using ceiling division
of profile hourly rate times TTL minutes by 60. Amounts use integer micro-USD
(1,000,000 units = USD 1). The default example rates are 10,000 for small and 20,000
for medium per hour; per-preview cap is 500,000 and fleet cap is 2,000,000. These are
fictional example policy values, not cloud prices, quotes, billing data or enforced
spend limits. All configured requests count, including expired declarations.
`budget_plan` reports raw policy, estimates and at-or-above-cap flags, while
`costs_observed` and execution remain false.

`reaper.tf` exports raw `reaper_plan` bindings for the local evaluator. Review caps
and hourly rates are integer 1..1,000,000,000 micro-USD. `cost_policy` is a complete
object with `hourly_rate_microusd` (`small`, `medium`), `per_preview_cap_microusd`
and `fleet_cap_microusd`. The evaluator recomputes estimates rather than accepting
an edited estimate/cap flag. Fleet equality requires review; a fleet breach alone
does not select arbitrary cleanup targets.

`reaper_grace_seconds` is integer 0..3600 (default 300). Expiry-triggered cleanup
becomes a dry-run candidate at **expires_at + grace**. A projected per-preview cap
breach uses **created_at + grace**, because the full-lifetime projection is already
known from the request; this is not an observed-spend breach timer. Changing a
rate or cap later does not start a new grace period; the deadline remains anchored
to creation. Equality at
both cap and grace thresholds is included. Before the deadline, the decision is
`wait_grace`; an active request with no trigger is `keep_active`.

Synthetic inventory has exactly version 1, `classification = "synthetic"`,
`snapshot_at` and a list of at most ten records. Each record has exactly preview_id,
namespace, full revision, original created_at, observed_at, resource_alias and a
boolean protected flag. Resource aliases must begin `synthetic-` and use canonical
aliases of at most 32 characters. IDs must be configured and unique, and resource
aliases cannot belong to two previews. No real resource identifier belongs here.
Observation time must be between the record's creation and snapshot; a future
snapshot is invalid. `inventory_max_age_seconds` is integer 30..900 (default 300):
both snapshot and observation expire at equality. Rebuilding a snapshot cannot
refresh an old observation.

The planner requires exact namespace, revision and creation bindings. Missing,
stale or mismatched evidence blocks all cleanup proposals. Protected resources
are always `keep_protected`; a due protected request requires review. The source
classification and tags are caller assertions, not authenticated inventory. There
is no cloud discovery, billing lookup, scheduler, Lambda deployment, role, SDK or
executor. The Lambda-shaped adapter accepts only the same explicit local inputs.

Run the synthetic example at its exact expiry-plus-grace deadline:

```sh
mkdir -p reports
terraform plan -input=false -refresh=false \
  -var-file=examples/preview.tfvars.json -out=reports/reaper.tfplan
terraform show -json reports/reaper.tfplan > reports/reaper-terraform.json
python -c 'import json; from pathlib import Path; p=json.loads(Path("reports/reaper-terraform.json").read_text()); print(json.dumps(p["planned_values"]["outputs"]["reaper_plan"]["value"]))' > reports/reaper-plan.json
python -m reaper.lambda --plan reports/reaper-plan.json \
  --inventory examples/reaper-inventory.json --namespace preview \
  --as-of 2026-01-02T11:05:00Z
```

Expect `would_reap_ids` to contain the example
preview, with `decision_status = "planned"`, `deletions_performed = 0`,
`inventory_authenticated = false` and `execution_enabled = false`. This is a
proposal report, not evidence of deletion. Decisions and lists are deterministic.

CLI exit 0 means a valid complete dry run (keep, wait or proposed cleanup); 1 means
blocked evidence or required fleet/protection review; 2 means invalid input with
generic stderr and no JSON. The adapter `lambda_handler` is also pure and performs
no side effects. It is not configured as a deployed handler. Changing caller-owned
policy/timestamps can change conclusions: there is no immutable first-seen breach,
trusted inventory, spend enforcement, approval verification or cleanup journal.

## Development

Use Python 3.10 or newer and install the pinned tools in a virtual environment:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q --strict-config --strict-markers
python -m ruff check .
python -m ruff format --check .
python -m mypy --strict reaper seed tests
```

Tests copy the root into temporary directories, initialize without a backend and
inspect real saved Terraform plans. They verify no external providers or resource
changes, fixed expiry/identity, exact TTL boundaries, scope and request bounds,
DNS/SAN bindings and remaining-lifetime boundaries, and whole-plan rejection of
invalid requests. They never apply changes or use
cloud credentials. CI covers Python 3.10/3.13 and Terraform 1.5.7; `ci-complete`
requires the matrix to succeed. There are no external provider packages to lock.

[MIT licence](LICENSE).
