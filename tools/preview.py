"""Build isolated preview reports. Create/extend/destroy never operate on infrastructure."""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from reaper.planner import evaluate
from seed.anonymize import Data, alias, integer, read_json

ROOT = Path(__file__).resolve().parents[1]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def integer_json(source: object) -> None:
    if isinstance(source, float):
        raise ValueError("Build inputs require JSON integers for numeric values.")
    if isinstance(source, dict):
        for value in source.values():
            integer_json(value)
    elif isinstance(source, list):
        for value in source:
            integer_json(value)


def native_plan(source: Data, terraform: str) -> Data:
    executable = shutil.which(terraform)
    require(executable is not None, "Terraform executable is unavailable.")
    environment = {key: value for key, value in os.environ.items() if not key.startswith("TF_")}
    environment.update(TF_IN_AUTOMATION="1", CHECKPOINT_DISABLE="1")
    with TemporaryDirectory(prefix="preview-build-") as temporary:
        directory = Path(temporary)
        for path in ROOT.glob("*.tf"):
            shutil.copy2(path, directory / path.name)
        (directory / "input.tfvars.json").write_text(
            json.dumps(source, allow_nan=False), encoding="utf-8"
        )

        def run(arguments: list[str]) -> str:
            result = subprocess.run(
                [str(executable), *arguments],
                cwd=directory,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            require(
                result.returncode == 0,
                "Local Terraform command failed; validate the input directly for diagnostics.",
            )
            return result.stdout

        run(["init", "-backend=false", "-input=false", "-no-color"])
        run(["validate", "-no-color"])
        run(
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
        report = json.loads(run(["show", "-json", "result.tfplan"]))
        require(
            not report.get("resource_changes")
            and not report["configuration"].get("provider_config"),
            "Only provider-free output plans are supported.",
        )
        values: Data = {
            name: row["value"] for name, row in report["planned_values"]["outputs"].items()
        }
        return values


def build(
    action: str,
    source: object,
    *,
    terraform: str = "terraform",
    preview_alias: str | None = None,
    total_ttl_minutes: object = None,
    inventory: object = None,
    namespace: object = None,
    as_of: object = None,
) -> Data:
    require(action in {"create", "extend", "destroy"}, "Unknown local build action.")
    if not isinstance(source, dict):
        raise ValueError("Build input must be a JSON object.")
    integer_json(source)
    variables: Data = copy.deepcopy(source)
    original = native_plan(variables, terraform)
    if action == "destroy":
        return evaluate(original["reaper_plan"], inventory, namespace=namespace, as_of=as_of)
    if action == "extend":
        selected = alias(preview_alias)
        previews = variables.get("previews")
        if not isinstance(previews, dict) or selected not in previews:
            raise ValueError("Select one configured preview alias.")
        row = previews[selected]
        old_ttl = integer(row["ttl_minutes"], 5, 4320)
        new_ttl = integer(total_ttl_minutes, 5, 4320)
        require(
            new_ttl > old_ttl,
            "Extension must explicitly increase total TTL from original creation.",
        )
        change = integer(row["change_id"], 1, 999999)
        identifier = f"{original['reaper_plan']['namespace']}-{alias(row['project'])}-pr-{change}"
        previous = original["preview_plan"]["environments"][identifier]
        require(
            previous["expired"] is False,
            "Cannot extend a declaration already expired at its input decision time.",
        )
        row["ttl_minutes"] = new_ttl
        outputs = native_plan(variables, terraform)
        extended = outputs["preview_plan"]["environments"][identifier]
        require(
            extended["created_at"] == previous["created_at"]
            and extended["revision"] == previous["revision"],
            "Extension must preserve creation and revision.",
        )
    else:
        outputs = original
    return {
        "action": action,
        "mode": "declaration_only",
        "execution_enabled": False,
        "outputs": outputs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("create", "extend", "destroy"):
        command = actions.add_parser(name)
        command.add_argument("--input", type=Path, default=ROOT / "examples/preview.tfvars.json")
        command.add_argument("--terraform", default="terraform")
        if name == "extend":
            command.add_argument("--preview-alias", required=True)
            command.add_argument("--total-ttl-minutes", required=True, type=int)
        if name == "destroy":
            command.add_argument("--inventory", required=True, type=Path)
            command.add_argument("--namespace", required=True)
            command.add_argument("--as-of", required=True)
    args = parser.parse_args()
    try:
        report = build(
            args.action,
            read_json(args.input),
            terraform=args.terraform,
            preview_alias=getattr(args, "preview_alias", None),
            total_ttl_minutes=getattr(args, "total_ttl_minutes", None),
            inventory=read_json(args.inventory) if args.action == "destroy" else None,
            namespace=getattr(args, "namespace", None),
            as_of=getattr(args, "as_of", None),
        )
    except (
        OSError,
        ValueError,
        UnicodeError,
        RecursionError,
        OverflowError,
        KeyError,
        TypeError,
        subprocess.TimeoutExpired,
    ):
        print(
            "Cannot build local preview report: invalid input or failed Terraform command.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 1 if args.action == "destroy" and report["decision_status"] != "planned" else 0


if __name__ == "__main__":
    raise SystemExit(main())
