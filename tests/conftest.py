"""Plan copied local Terraform roots in temporary directories; never apply."""

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
Plan = Callable[[dict[str, Any], bool], dict[str, Any]]


@pytest.fixture
def plan(tmp_path: Path) -> Plan:
    executable = shutil.which("terraform")
    if executable is None:
        pytest.fail("Terraform must be installed to run the plan contracts.")
    for path in ROOT.glob("*.tf"):
        shutil.copy2(path, tmp_path / path.name)
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("TF_VAR_", "TF_CLI_ARGS", "TF_WORKSPACE"))
    }
    environment.update(TF_IN_AUTOMATION="1", CHECKPOINT_DISABLE="1")

    def run(arguments: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [executable, *arguments],
            cwd=tmp_path,
            env=environment,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )

    initialized = run(["init", "-backend=false", "-input=false", "-no-color"])
    assert initialized.returncode == 0, initialized.stderr

    def evaluate(variables: dict[str, Any], valid: bool = True) -> dict[str, Any]:
        (tmp_path / "input.tfvars.json").write_text(json.dumps(variables), encoding="utf-8")
        result = run(
            [
                "plan",
                "-input=false",
                "-refresh=false",
                "-lock=false",
                "-no-color",
                "-var-file=input.tfvars.json",
                "-out=result.tfplan",
            ]
        )
        if not valid:
            assert result.returncode != 0, result.stdout
            return {"diagnostics": result.stdout + result.stderr}
        assert result.returncode == 0, result.stderr
        shown = run(["show", "-json", "result.tfplan"])
        assert shown.returncode == 0, shown.stderr
        report: dict[str, Any] = json.loads(shown.stdout)
        assert not report.get("resource_changes"), (
            "Only provider-free output declarations are allowed."
        )
        return report

    return evaluate
