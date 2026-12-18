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
DNS/SAN bindings and remaining-lifetime boundaries, and whole-plan rejection of
invalid requests. They never apply changes or use
cloud credentials. CI covers Python 3.10/3.13 and Terraform 1.5.7; `ci-complete`
requires the matrix to succeed. There are no external provider packages to lock.

[MIT licence](LICENSE).
