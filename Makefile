.DEFAULT_GOAL := help

PYTHON ?= python3
TERRAFORM ?= terraform
INPUT ?= examples/preview.tfvars.json
PREVIEW_ALIAS ?=
TOTAL_TTL_MINUTES ?=
INVENTORY ?= examples/reaper-inventory.json
NAMESPACE ?= preview
AS_OF ?= 2026-01-02T11:05:00Z

.PHONY: help create extend destroy test lint format types terraform-check examples check

help:
	@printf '%s\n' \
	  'Preview build commands are local plans/dry runs; execution stays disabled.' \
	  'create           Print a native declaration report in a temporary root' \
	  'extend           Require PREVIEW_ALIAS and larger TOTAL_TTL_MINUTES (max 4320)' \
	  'destroy          Print the inventory-bound reaper dry run; delete nothing' \
	  'check            Run tests, lint, format, types, Terraform and CLI examples' \
	  'test lint format types terraform-check examples   Individual checks' \
	  'PYTHON/TERRAFORM select single executable paths; INPUT is local JSON.' \
	  'INVENTORY/NAMESPACE/AS_OF select destroy inputs; defaults are synthetic.'

create:
	@"$(PYTHON)" -m tools.preview create --input "$(INPUT)" --terraform "$(TERRAFORM)"

extend:
	@"$(PYTHON)" -m tools.preview extend --input "$(INPUT)" --terraform "$(TERRAFORM)" \
	  --preview-alias "$(PREVIEW_ALIAS)" --total-ttl-minutes "$(TOTAL_TTL_MINUTES)"

destroy:
	@"$(PYTHON)" -m tools.preview destroy --input "$(INPUT)" --terraform "$(TERRAFORM)" \
	  --inventory "$(INVENTORY)" --namespace "$(NAMESPACE)" --as-of "$(AS_OF)"

test:
	@"$(PYTHON)" -m pytest -q --strict-config --strict-markers

lint:
	@"$(PYTHON)" -m ruff check .

format:
	@"$(PYTHON)" -m ruff format --check .

types:
	@"$(PYTHON)" -m mypy --strict reaper seed tools tests

terraform-check:
	@CHECKPOINT_DISABLE=1 "$(TERRAFORM)" fmt -check -recursive
	@CHECKPOINT_DISABLE=1 "$(TERRAFORM)" init -backend=false -input=false
	@CHECKPOINT_DISABLE=1 "$(TERRAFORM)" validate -no-color

examples:
	@"$(PYTHON)" tests/check_examples.py

check: test lint format types terraform-check examples
