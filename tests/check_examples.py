"""Run the local Terraform-to-seed/reaper CLI chain with exact report and exit contracts."""

import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
Data = dict[str, Any]
IDENTITY = "preview-sample-app-pr-42"
COMMIT = "a" * 40


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def cli(module: str, arguments: list[str], expected: int) -> Data:
    result = subprocess.run(
        [sys.executable, "-m", module, *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    require(result.returncode == expected, f"Unexpected exit code from {module}.")
    if expected == 2:
        require(
            not result.stdout and "invalid local" in result.stderr,
            "Invalid input must have no JSON report.",
        )
        return {}
    require(not result.stderr, f"Unexpected diagnostics from {module}.")
    report: Data = json.loads(result.stdout)
    require(isinstance(report, dict), "Expected an object report.")
    return report


def check(directory: Path) -> None:
    executable = shutil.which("terraform")
    require(executable is not None, "Terraform is required.")
    environment = {key: value for key, value in os.environ.items() if not key.startswith("TF_")}
    environment.update(TF_IN_AUTOMATION="1", CHECKPOINT_DISABLE="1")
    for path in ROOT.glob("*.tf"):
        shutil.copy2(path, directory / path.name)

    def terraform(arguments: list[str]) -> str:
        result = subprocess.run(
            [str(executable), *arguments],
            cwd=directory,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        require(result.returncode == 0, "Local Terraform contract command failed.")
        return result.stdout

    terraform(["init", "-backend=false", "-input=false", "-no-color"])
    terraform(["validate", "-no-color"])
    terraform(
        [
            "plan",
            "-input=false",
            "-refresh=false",
            "-lock=false",
            f"-var-file={ROOT / 'examples/preview.tfvars.json'}",
            "-out=example.tfplan",
        ]
    )
    report = json.loads(terraform(["show", "-json", "example.tfplan"]))
    require(
        not report.get("resource_changes") and not report["configuration"].get("provider_config"),
        "Examples cannot declare external resource operations.",
    )
    values = {name: row["value"] for name, row in report["planned_values"]["outputs"].items()}
    require(
        values["budget_plan"]["fleet_estimate_microusd"] == 10000, "Unexpected synthetic estimate."
    )
    seed_path, reaper_path, inventory_path = (
        directory / "seed.json",
        directory / "reaper.json",
        directory / "inventory.json",
    )
    seed_path.write_text(json.dumps(values["seed_plan"]))
    reaper_path.write_text(json.dumps(values["reaper_plan"]))
    fixture = str(ROOT / "examples/users.json")
    transformed = cli("seed.anonymize", ["--fixture", fixture], 0)
    require(transformed["privacy_guaranteed"] is False, "Replacement cannot guarantee anonymity.")
    seed_args = [
        "--plan",
        str(seed_path),
        "--fixture",
        fixture,
        "--preview-id",
        IDENTITY,
        "--namespace",
        "preview",
        "--revision",
        COMMIT,
        "--as-of",
    ]
    active = cli("seed.loader", [*seed_args, "2026-01-02T10:30:00Z"], 0)
    require(
        active["records"] == transformed["records"] and active["planned_row_count"] == 2,
        "Loader must use the same local transformation.",
    )
    expired = cli("seed.loader", [*seed_args, "2026-01-02T11:00:00Z"], 1)
    require(
        expired["records"] == [] and expired["planned_row_count"] == 0,
        "Expired targets cannot retain seed rows.",
    )
    cli("seed.loader", [*seed_args, "invalid"], 2)
    for result in (active, expired):
        require(
            result["loaded"] is result["execution_enabled"] is False,
            "No database loading is authorized.",
        )
    evidence = json.loads((ROOT / "examples/reaper-inventory.json").read_text())
    reaper_args = [
        "--plan",
        str(reaper_path),
        "--inventory",
        str(inventory_path),
        "--namespace",
        "preview",
        "--as-of",
        "2026-01-02T11:05:00Z",
    ]
    inventory_path.write_text(json.dumps(evidence))
    cleanup = cli("reaper.lambda", reaper_args, 0)
    require(
        cleanup["would_reap_ids"] == [IDENTITY], "Expiry plus grace should produce one proposal."
    )
    require(
        cleanup["deletions_performed"] == 0 and cleanup["execution_enabled"] is False,
        "Dry runs cannot delete.",
    )
    missing = copy.deepcopy(evidence)
    missing["records"] = []
    inventory_path.write_text(json.dumps(missing))
    blocked = cli("reaper.lambda", reaper_args, 1)
    require(blocked["would_reap_ids"] == [], "Incomplete inventory must suppress proposals.")
    protected = copy.deepcopy(evidence)
    protected["records"][0]["protected"] = True
    inventory_path.write_text(json.dumps(protected))
    held = cli("reaper.lambda", reaper_args, 1)
    require(
        held["decision_status"] == "review_required" and held["would_reap_ids"] == [],
        "Protected targets cannot be proposed.",
    )
    invalid = copy.deepcopy(evidence)
    invalid["classification"] = "live"
    inventory_path.write_text(json.dumps(invalid))
    cli("reaper.lambda", reaper_args, 2)
    print("CLI lifecycle contracts passed; seed and reaper remain execution-disabled.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="preview-cli-contracts-") as temporary:
        check(Path(temporary))
