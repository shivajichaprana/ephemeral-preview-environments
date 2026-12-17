# Ephemeral preview environments

A provider-free Terraform scaffold for reviewing per-change preview declarations.
The current root reports its format and execution boundary. No infrastructure
provider, remote backend, provisioner or cloud client is configured. Output always
marks `execution_enabled = false`.

## Local validation

Use Terraform 1.5 or newer (below 2.0) and Python 3.10 or newer:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
terraform init -backend=false -input=false
terraform fmt -check -recursive
terraform validate
terraform plan -input=false -refresh=false
python -m pytest -q --strict-config --strict-markers
python -m ruff check .
python -m ruff format --check .
python -m mypy --strict tests
```

Tests copy the root into temporary directories and inspect real Terraform plans.
They do not apply changes or use cloud credentials. Development tools are pinned.
CI validates Python 3.10/3.13 and Terraform 1.5.7; `ci-complete` requires the full
matrix to succeed. The root has no external providers, so there are no provider
packages to download or lock.

[MIT licence](LICENSE).
