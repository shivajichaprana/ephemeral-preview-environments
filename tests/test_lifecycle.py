"""Native Terraform, seed and reaper contracts preserve separate lifecycle decisions."""

import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import Plan

from reaper.planner import evaluate
from seed.loader import plan_load

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = "preview-sample-app-pr-42"
COMMIT = "a" * 40
Data = dict[str, Any]


def variables() -> Data:
    source: Data = json.loads((ROOT / "examples/preview.tfvars.json").read_text())
    return source


def outputs(plan: Plan, values: Data) -> dict[str, Data]:
    report = plan(values, True)
    return {name: row["value"] for name, row in report["planned_values"]["outputs"].items()}


def inventory(result: dict[str, Data], instant: str) -> Data:
    return {
        "version": 1,
        "classification": "synthetic",
        "snapshot_at": instant,
        "records": [
            {
                "preview_id": identifier,
                "namespace": row["namespace"],
                "revision": row["revision"],
                "created_at": row["created_at"],
                "observed_at": instant,
                "resource_alias": f"synthetic-preview-{row['change_id']}",
                "protected": False,
            }
            for identifier, row in result["reaper_plan"]["environments"].items()
        ],
    }


def seed(
    result: dict[str, Data], instant: str, identifier: str = IDENTITY, commit: str = COMMIT
) -> Data:
    return plan_load(
        result["seed_plan"],
        json.loads((ROOT / "examples/users.json").read_text()),
        preview_id=identifier,
        namespace="preview",
        commit=commit,
        as_of=instant,
    )


@pytest.mark.parametrize(
    "instant,dns,certificate,rows,cleanup",
    [
        ("2026-01-02T10:56:59Z", True, True, 2, "keep_active"),
        ("2026-01-02T10:57:00Z", True, True, 2, "keep_active"),
        ("2026-01-02T10:57:01Z", True, False, 2, "keep_active"),
        ("2026-01-02T10:59:00Z", True, False, 2, "keep_active"),
        ("2026-01-02T10:59:01Z", False, False, 2, "keep_active"),
        ("2026-01-02T11:00:00Z", False, False, 0, "wait_grace"),
        ("2026-01-02T11:04:59Z", False, False, 0, "wait_grace"),
        ("2026-01-02T11:05:00Z", False, False, 0, "would_reap"),
    ],
)
def test_one_native_timeline_keeps_stage_decisions_separate(
    plan: Plan, instant: str, dns: bool, certificate: bool, rows: int, cleanup: str
) -> None:
    values = variables()
    values["as_of"] = instant
    result = outputs(plan, values)
    assert result["dns_plan"]["review_candidates"] == ([IDENTITY] if dns else [])
    assert result["certificate_plan"]["review_candidates"] == ([IDENTITY] if certificate else [])
    loaded = seed(result, instant)
    reaped = evaluate(
        result["reaper_plan"], inventory(result, instant), namespace="preview", as_of=instant
    )
    assert loaded["planned_row_count"] == rows and loaded["loaded"] is False
    assert reaped["decisions"][0]["decision"] == cleanup
    for report in (result["dns_plan"], result["certificate_plan"], loaded, reaped):
        assert report["execution_enabled"] is False
    assert reaped["deletions_performed"] == 0


@pytest.mark.parametrize(
    "rate,minutes,size",
    [(1, 5, "small"), (7, 7, "small"), (59, 61, "medium"), (999999999, 4320, "medium")],
)
def test_native_and_python_estimates_agree_without_float_rounding(
    plan: Plan, rate: int, minutes: int, size: str
) -> None:
    values = variables()
    values["as_of"] = "2026-01-02T10:00:00Z"
    values["previews"]["sample-change"].update(ttl_minutes=minutes, size=size)
    values["cost_policy"] = {
        "hourly_rate_microusd": {"small": rate, "medium": rate},
        "per_preview_cap_microusd": 1000000000,
        "fleet_cap_microusd": 1000000000,
    }
    result = outputs(plan, values)
    expected = (rate * minutes + 59) // 60
    decision = evaluate(
        result["reaper_plan"],
        inventory(result, values["as_of"]),
        namespace="preview",
        as_of=values["as_of"],
    )
    assert result["budget_plan"]["lifetime_estimates"][IDENTITY] == expected
    assert (
        result["budget_plan"]["fleet_estimate_microusd"]
        == decision["fleet_estimate_microusd"]
        == expected
    )
    assert decision["decisions"][0]["estimated_lifetime_microusd"] == expected


def test_tightened_cost_cap_does_not_renew_grace_or_change_other_stage_authority(
    plan: Plan,
) -> None:
    values = variables()
    instant = values["as_of"]
    original = outputs(plan, values)
    values["cost_policy"] = {
        "hourly_rate_microusd": {"small": 10000, "medium": 20000},
        "per_preview_cap_microusd": 10000,
        "fleet_cap_microusd": 2000000,
    }
    tightened = outputs(plan, values)
    before = evaluate(
        original["reaper_plan"], inventory(original, instant), namespace="preview", as_of=instant
    )
    after = evaluate(
        tightened["reaper_plan"], inventory(tightened, instant), namespace="preview", as_of=instant
    )
    assert before["would_reap_ids"] == [] and after["would_reap_ids"] == [IDENTITY]
    assert (
        before["decisions"][0]["projected_cap_grace_deadline"]
        == after["decisions"][0]["projected_cap_grace_deadline"]
    )
    assert tightened["dns_plan"] == original["dns_plan"]
    assert tightened["certificate_plan"] == original["certificate_plan"]
    assert seed(tightened, instant)["planned_row_count"] == 2
    assert after["execution_enabled"] is False


def test_revision_change_requires_new_bindings_without_extending_lifetime(plan: Plan) -> None:
    values = variables()
    original = outputs(plan, values)
    old_inventory = inventory(original, values["as_of"])
    values["previews"]["sample-change"]["revision"] = "b" * 40
    changed = outputs(plan, values)
    report = evaluate(
        changed["reaper_plan"], old_inventory, namespace="preview", as_of=values["as_of"]
    )
    assert report["decision_status"] == "blocked" and report["would_reap_ids"] == []
    with pytest.raises(ValueError):
        seed(changed, values["as_of"])
    assert seed(changed, values["as_of"], commit="b" * 40)["loaded"] is False
    assert (
        changed["preview_plan"]["environments"][IDENTITY]["expires_at"]
        == original["preview_plan"]["environments"][IDENTITY]["expires_at"]
    )


def test_protection_cannot_substitute_for_fresh_inventory(plan: Plan) -> None:
    values = variables()
    values["as_of"] = "2026-01-02T11:05:00Z"
    result = outputs(plan, values)
    evidence = inventory(result, values["as_of"])
    evidence["records"][0].update(protected=True, observed_at="2026-01-02T11:00:00Z")
    stale = evaluate(result["reaper_plan"], evidence, namespace="preview", as_of=values["as_of"])
    assert stale["decision_status"] == "blocked" and stale["would_reap_ids"] == []
    evidence["records"][0]["observed_at"] = values["as_of"]
    protected = evaluate(
        result["reaper_plan"], evidence, namespace="preview", as_of=values["as_of"]
    )
    assert protected["decision_status"] == "review_required" and protected["would_reap_ids"] == []
    assert seed(result, values["as_of"])["records"] == []


def test_mixed_batch_preserves_budget_denominator_and_independent_seed_eligibility(
    plan: Plan,
) -> None:
    values = variables()
    values["as_of"] = "2026-01-02T11:05:00Z"
    second = copy.deepcopy(values["previews"]["sample-change"])
    second.update(change_id=43, ttl_minutes=120)
    values["previews"]["second"] = second
    result = outputs(plan, values)
    evidence = inventory(result, values["as_of"])
    evidence["records"] = [row for row in evidence["records"] if row["preview_id"] == IDENTITY]
    reaped = evaluate(result["reaper_plan"], evidence, namespace="preview", as_of=values["as_of"])
    assert (
        result["budget_plan"]["fleet_estimate_microusd"]
        == reaped["fleet_estimate_microusd"]
        == 30000
    )
    assert reaped["decision_status"] == "blocked" and reaped["would_reap_ids"] == []
    assert seed(result, values["as_of"])["records"] == []
    assert seed(result, values["as_of"], "preview-sample-app-pr-43")["planned_row_count"] == 2


@pytest.mark.parametrize("poisoned", [False, True])
def test_offline_cli_pipeline_contract(tmp_path: Path, poisoned: bool) -> None:
    environment = dict(os.environ)
    unexpected = tmp_path / "unexpected-data"
    log = tmp_path / "unexpected.log"
    if poisoned:
        environment.update(
            TF_VAR_namespace="prod",
            TF_CLI_ARGS="not-a-flag",
            TF_WORKSPACE="untrusted",
            TF_DATA_DIR=str(unexpected),
            TF_LOG="TRACE",
            TF_LOG_PATH=str(log),
        )
    result = subprocess.run(
        [sys.executable, "tests/check_examples.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=environment,
    )
    assert result.returncode == 0, result.stderr
    assert "CLI lifecycle contracts passed" in result.stdout
    assert not unexpected.exists() and not log.exists()
