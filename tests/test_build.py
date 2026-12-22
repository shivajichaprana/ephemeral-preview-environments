"""The Make adapter plans in temporary roots and never mutates source input or resources."""

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tools.preview import build

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = "preview-sample-app-pr-42"
Data = dict[str, Any]


@pytest.fixture
def source() -> Data:
    data: Data = json.loads((ROOT / "examples/preview.tfvars.json").read_text())
    return data


def test_create_and_extend_preserve_source_creation_revision_and_identity(source: Data) -> None:
    before = copy.deepcopy(source)
    created = build("create", source)
    extended = build("extend", source, preview_alias="sample-change", total_ttl_minutes=120)
    assert source == before
    original = created["outputs"]["preview_plan"]["environments"][IDENTITY]
    changed = extended["outputs"]["preview_plan"]["environments"][IDENTITY]
    assert original["created_at"] == changed["created_at"] == "2026-01-02T10:00:00Z"
    assert original["revision"] == changed["revision"] == "a" * 40
    assert changed["expires_at"] == "2026-01-02T12:00:00Z"
    assert extended["outputs"]["budget_plan"]["fleet_estimate_microusd"] == 20000
    assert created["execution_enabled"] is extended["execution_enabled"] is False


@pytest.mark.parametrize("ttl", [5, 60, 4321, 120.0, True])
def test_extension_requires_an_explicit_bounded_increase(source: Data, ttl: object) -> None:
    with pytest.raises(ValueError):
        build("extend", source, preview_alias="sample-change", total_ttl_minutes=ttl)


def test_extension_cannot_heal_an_invalid_or_expired_original(source: Data) -> None:
    invalid = copy.deepcopy(source)
    invalid["previews"]["sample-change"]["ttl_minutes"] = 1
    with pytest.raises(ValueError):
        build("extend", invalid, preview_alias="sample-change", total_ttl_minutes=120)
    source["as_of"] = "2026-01-02T11:00:00Z"
    with pytest.raises(ValueError):
        build("extend", source, preview_alias="sample-change", total_ttl_minutes=120)


def test_destroy_only_returns_a_reaper_proposal(source: Data) -> None:
    evidence = json.loads((ROOT / "examples/reaper-inventory.json").read_text())
    report = build(
        "destroy", source, inventory=evidence, namespace="preview", as_of="2026-01-02T11:05:00Z"
    )
    assert report["would_reap_ids"] == [IDENTITY]
    assert report["deletions_performed"] == 0 and report["execution_enabled"] is False
    evidence["records"] = []
    blocked = build(
        "destroy", source, inventory=evidence, namespace="preview", as_of="2026-01-02T11:05:00Z"
    )
    assert blocked["decision_status"] == "blocked" and blocked["would_reap_ids"] == []


def test_adapter_ignores_inherited_terraform_paths_and_logs(
    source: Data, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unexpected, log = tmp_path / "unexpected", tmp_path / "unexpected.log"
    for key, value in {
        "TF_VAR_namespace": "prod",
        "TF_CLI_ARGS": "not-a-flag",
        "TF_DATA_DIR": str(unexpected),
        "TF_LOG": "TRACE",
        "TF_LOG_PATH": str(log),
    }.items():
        monkeypatch.setenv(key, value)
    assert build("create", source)["outputs"]["preview_plan"]["active_count"] == 1
    assert not unexpected.exists() and not log.exists()


def test_make_default_paths_and_failure_propagation(tmp_path: Path) -> None:
    path = tmp_path / "input with spaces.json"
    path.write_bytes((ROOT / "examples/preview.tfvars.json").read_bytes())
    before = path.read_bytes()
    python = sys.executable
    base = ["make", "--no-print-directory", f"PYTHON={python}", f"INPUT={path}"]
    help_result = subprocess.run(
        [*base], cwd=ROOT, capture_output=True, text=True, timeout=20, check=False
    )
    assert help_result.returncode == 0 and "local plans/dry runs" in help_result.stdout
    created = subprocess.run(
        [*base, "create"], cwd=ROOT, capture_output=True, text=True, timeout=60, check=False
    )
    assert created.returncode == 0 and json.loads(created.stdout)["action"] == "create"
    extended = subprocess.run(
        [*base, "extend", "PREVIEW_ALIAS=sample-change", "TOTAL_TTL_MINUTES=120"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert extended.returncode == 0 and json.loads(extended.stdout)["action"] == "extend"
    assert path.read_bytes() == before
    failed = subprocess.run(
        [*base, "create", "TERRAFORM=/usr/bin/false"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert failed.returncode != 0 and not failed.stdout and "Cannot build local" in failed.stderr


def test_terraform_executable_path_with_spaces(source: Data, tmp_path: Path) -> None:
    import shlex

    executable = shutil.which("terraform")
    assert executable is not None
    wrapper = tmp_path / "terraform wrapper"
    wrapper.write_text("#!/bin/sh\nexec " + shlex.quote(executable) + ' "$@"\n')
    wrapper.chmod(0o700)
    assert (
        build("create", source, terraform=str(wrapper))["outputs"]["preview_plan"]["active_count"]
        == 1
    )
