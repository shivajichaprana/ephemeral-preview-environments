# Local validation strategy

Use the pinned development tools and run:

```sh
python -m pytest -q --strict-config --strict-markers
python -m ruff check .
python -m ruff format --check .
python -m mypy --strict reaper seed tools tests
terraform fmt -check -recursive
terraform init -backend=false -input=false
terraform validate
```

Tests inspect real Terraform plans in disposable local roots, using fictional
fixtures. They require Terraform on PATH; missing tools fail rather than skip.
No test applies resources or contacts a cloud account.

| Suite | Contract |
| --- | --- |
| `test_scaffold.py` | Disabled execution; no providers or resource operations |
| `test_environment.py` | Identity, request bounds, creation and exact expiry |
| `test_dns.py` | Exact DNS/SAN scope and remaining-lifetime budgets |
| `test_seed.py` | Direct-field replacement, strict source/target bindings and blocked replay |
| `test_reaper.py` | Integer estimates, caps, grace, protected/fresh inventory and suppression |
| `test_build.py` | Isolated Make adapter, bounded explicit extension, source preservation, paths and failure propagation |
| `test_lifecycle.py` | Native cross-layer timeline, exact shared arithmetic, revision/cap changes and mixed batches |

Run `python tests/check_examples.py` for the standalone CLI chain. It requires only
Python's standard library and Terraform, without pytest. It creates a temporary
provider-free plan, extracts raw seed/reaper declarations and checks real CLIs for
success (0), valid blocked/review outcomes (1) and invalid input (2). Temporary
files are removed automatically. Invalid input must produce stderr and no JSON.
The check fails on an unexpected exit code or report; it does not mask errors.

Keep stage meanings separate: certificate review can stop while local seeding is
still eligible; expiry blocks seeding before cleanup grace ends; cost review is
not observed spend; no candidate, score or CLI exit authorizes live execution.
