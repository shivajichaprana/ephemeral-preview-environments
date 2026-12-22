# Ephemeral preview environments

A provider-free Terraform model for reviewing bounded per-change preview requests.
It declares identities, capacity, creation-based expiry, DNS/certificate intent,
synthetic seed loading and cost/grace cleanup proposals. Every result keeps
execution disabled. The examples use fictional data and reserved names.

## Quick start

Use Python 3.10+ and Terraform 1.5+ (below 2.0). From the repository root:

```sh
terraform init -backend=false -input=false
terraform validate
terraform plan -input=false -refresh=false -var-file=examples/preview.tfvars.json
python3 tests/check_examples.py
```

The native plan declares one synthetic preview, `preview-sample-app-pr-42`, with
creation at 2026-01-02T10:00:00Z and expiry at 11:00:00Z. No resource changes are
planned. The final command exercises real local Terraform/seed/reaper CLIs and
checks exact success, blocked/review and invalid-input outcomes. It requires only
Python's standard library and Terraform; no development-package install is needed.
Temporary plan artifacts are removed automatically.

## What the reports mean

- Preview/DNS/certificate candidates are declarations for review. No environment,
  DNS record, ownership challenge, certificate or TLS readiness is produced.
- Seed reports replace direct fields in declared synthetic fixtures. They do not
  load a database or establish anonymity; expired targets return no rows.
- Costs are fictional full-lifetime estimates using exact integer units. They do
  not measure billing or enforce spend limits.
- Cleanup reports require bound, fresh, unprotected inventory and elapsed grace.
  They never delete anything; missing evidence suppresses proposals.

Explicit local timestamps and JSON bindings provide consistent model decisions,
not authenticated observations, immutable creation, approval or real teardown.
No cloud SDK, provider, backend, scheduler, executor or account access is connected.

## References

- [Environment lifecycle](docs/lifecycle.md): input contracts, time boundaries,
  DNS/SAN scope, synthetic data, review sequence, local guarantees and limitations.
- [Cost model](docs/cost-model.md): estimates, caps, grace, inventory and dry-run cleanup.
- [Validation strategy](tests/README.md): native plan, unit, integration and CLI coverage.

## Development

Install the pinned tools in a virtual environment, then run the checks:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q --strict-config --strict-markers
python -m ruff check .
python -m ruff format --check .
python -m mypy --strict reaper seed tests
terraform fmt -check -recursive
```

CI requires Python 3.10/3.13 with Terraform 1.5.7, a separate standard-library CLI
pipeline, and final ci-complete success. Tests use disposable provider-free roots
and strip inherited Terraform overrides/log/data paths. Missing tools fail instead
of skipping. No external provider package or provider lockfile is required.
Keep contributions synthetic, preserve execution-disabled outcomes and add focused
regression coverage for behavior changes.

[MIT licence](LICENSE).
