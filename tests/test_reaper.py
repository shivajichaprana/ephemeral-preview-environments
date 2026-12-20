"""Cost estimates and cleanup proposals require bound fresh inventory and elapsed grace."""

import copy
import importlib
import json
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import Plan

from reaper.planner import evaluate

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = "preview-sample-app-pr-42"
Data = dict[str, Any]


@pytest.fixture
def declaration(plan: Plan) -> Data:
    variables = json.loads((ROOT / "examples/preview.tfvars.json").read_text())
    variables["as_of"] = "2026-01-02T10:00:00Z"
    result: Data = plan(variables, True)["planned_values"]["outputs"]["reaper_plan"]["value"]
    return result


@pytest.fixture
def observed() -> Data:
    result: Data = json.loads((ROOT / "examples/reaper-inventory.json").read_text())
    return result


def fresh(observed: Data, instant: str) -> Data:
    result = copy.deepcopy(observed)
    result["snapshot_at"] = instant
    for row in result["records"]:
        row["observed_at"] = instant
    return result


def run(declaration: Data, observed: Data, instant: str = "2026-01-02T11:05:00Z") -> Data:
    return evaluate(declaration, observed, namespace="preview", as_of=instant)


def test_expiry_and_grace_propose_only_a_dry_run(declaration: Data, observed: Data) -> None:
    before = copy.deepcopy((declaration, observed))
    report = run(declaration, observed)
    assert report["decision_status"] == "planned" and report["would_reap_ids"] == [IDENTITY]
    assert report["decisions"][0]["ready_reasons"] == ["expiry"]
    assert report["deletions_performed"] == 0
    assert (
        report["execution_enabled"]
        is report["inventory_authenticated"]
        is report["costs_observed"]
        is False
    )
    assert (declaration, observed) == before


@pytest.mark.parametrize(
    "instant,decision",
    [
        ("2026-01-02T10:59:59Z", "keep_active"),
        ("2026-01-02T11:00:00Z", "wait_grace"),
        ("2026-01-02T11:04:59Z", "wait_grace"),
        ("2026-01-02T11:05:00Z", "would_reap"),
        ("2026-01-02T11:05:01Z", "would_reap"),
    ],
)
def test_expiry_grace_equality_boundaries(
    declaration: Data, observed: Data, instant: str, decision: str
) -> None:
    assert (
        run(declaration, fresh(observed, instant), instant)["decisions"][0]["decision"] == decision
    )


@pytest.mark.parametrize(
    "instant,decision",
    [("2026-01-02T10:04:59Z", "wait_grace"), ("2026-01-02T10:05:00Z", "would_reap")],
)
def test_projected_cap_grace_is_anchored_to_creation(
    declaration: Data, observed: Data, instant: str, decision: str
) -> None:
    declaration["policy"]["cost_policy"]["per_preview_cap_microusd"] = 10000
    report = run(declaration, fresh(observed, instant), instant)
    assert report["decisions"][0]["decision"] == decision
    assert report["decisions"][0]["triggered_reasons"] == ["projected_cap"]
    assert report["fleet_estimate_microusd"] == 10000


@pytest.mark.parametrize("cap,expected", [(9999, True), (10000, True), (10001, False)])
def test_projection_threshold_uses_exact_integer_amounts(
    declaration: Data, observed: Data, cap: int, expected: bool
) -> None:
    declaration["policy"]["cost_policy"]["per_preview_cap_microusd"] = cap
    instant = "2026-01-02T10:30:00Z"
    report = run(declaration, fresh(observed, instant), instant)
    assert bool(report["would_reap_ids"]) is expected


def test_fleet_cap_requests_review_without_selecting_victims(
    declaration: Data, observed: Data
) -> None:
    declaration["policy"]["cost_policy"]["fleet_cap_microusd"] = 10000
    instant = "2026-01-02T10:30:00Z"
    report = run(declaration, fresh(observed, instant), instant)
    assert (
        report["fleet_at_or_above_cap"] is True and report["decision_status"] == "review_required"
    )
    assert report["would_reap_ids"] == [] and report["decisions"][0]["decision"] == "keep_active"


def test_protected_inventory_is_never_proposed_for_cleanup(
    declaration: Data, observed: Data
) -> None:
    observed["records"][0]["protected"] = True
    report = run(declaration, observed)
    assert report["decision_status"] == "review_required" and report["would_reap_ids"] == []
    assert report["decisions"][0]["decision"] == "keep_protected"


@pytest.mark.parametrize("age,stale", [(299, False), (300, True), (301, True)])
def test_inventory_freshness_expires_at_equality(
    declaration: Data, observed: Data, age: int, stale: bool
) -> None:
    from datetime import timedelta

    from seed.loader import timestamp

    current = timestamp("2026-01-02T11:05:00Z")
    observed["records"][0]["observed_at"] = (current - timedelta(seconds=age)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    report = run(declaration, observed)
    assert (report["decision_status"] == "blocked") is stale
    assert bool(report["would_reap_ids"]) is (not stale)


def test_rebuilding_snapshot_cannot_refresh_old_observation(
    declaration: Data, observed: Data
) -> None:
    observed["records"][0]["observed_at"] = "2026-01-02T10:30:00Z"
    report = run(declaration, observed)
    assert report["decisions"][0]["decision"] == "blocked_inventory_stale"
    assert report["would_reap_ids"] == []


@pytest.mark.parametrize(
    "field,value",
    [("namespace", "other"), ("revision", "b" * 40), ("created_at", "2026-01-02T10:01:00Z")],
)
def test_valid_but_mismatched_context_blocks_cleanup(
    declaration: Data, observed: Data, field: str, value: object
) -> None:
    observed["records"][0][field] = value
    report = run(declaration, observed)
    assert report["decisions"][0]["decision"] == "blocked_inventory_context"
    assert report["would_reap_ids"] == []


def test_any_missing_inventory_suppresses_all_cleanup_proposals(
    declaration: Data, observed: Data
) -> None:
    other = copy.deepcopy(declaration["environments"][IDENTITY])
    second = "preview-sample-app-pr-43"
    other.update(preview_id=second, change_id=43)
    declaration["environments"][second] = other
    report = run(declaration, observed)
    assert report["decision_status"] == "blocked" and report["would_reap_ids"] == []
    assert report["decisions"][0]["decision"] == "blocked_incomplete_inventory"
    record = copy.deepcopy(observed["records"][0])
    record.update(preview_id=second, resource_alias="synthetic-preview-43")
    observed["records"].append(record)
    complete = run(declaration, observed)
    assert complete["would_reap_ids"] == [IDENTITY, second]
    observed["records"].reverse()
    assert run(declaration, observed) == complete


@pytest.mark.parametrize(
    "field,value",
    [
        ("protected", "false"),
        ("protected", 0),
        ("resource_alias", "live-resource"),
        ("preview_id", "unknown"),
        ("observed_at", "2026-01-02T11:05:01Z"),
        ("revision", "main"),
        ("extra", True),
    ],
)
def test_malformed_inventory_is_not_ignored(
    declaration: Data, observed: Data, field: str, value: object
) -> None:
    observed["records"][0][field] = value
    with pytest.raises(ValueError):
        run(declaration, observed)


def test_duplicate_targets_and_resource_ownership_fail(declaration: Data, observed: Data) -> None:
    observed["records"].append(copy.deepcopy(observed["records"][0]))
    with pytest.raises(ValueError):
        run(declaration, observed)
    observed["records"].pop()
    second = "preview-sample-app-pr-43"
    declaration["environments"][second] = {
        **declaration["environments"][IDENTITY],
        "preview_id": second,
        "change_id": 43,
    }
    observed["records"].append({**observed["records"][0], "preview_id": second})
    with pytest.raises(ValueError):
        run(declaration, observed)


@pytest.mark.parametrize(
    "field,value",
    [
        ("expires_at", "2026-01-02T12:00:00Z"),
        ("revision", "main"),
        ("change_id", True),
        ("ttl_minutes", 0),
        ("namespace", "prod"),
        ("size", "large"),
        ("extra", "unused"),
    ],
)
def test_edited_declarations_fail_before_any_proposal(
    declaration: Data, observed: Data, field: str, value: object
) -> None:
    declaration["environments"][IDENTITY][field] = value
    with pytest.raises(ValueError):
        run(declaration, observed)


@pytest.mark.parametrize(
    "field,value",
    [
        ("grace_seconds", -1),
        ("grace_seconds", 3601),
        ("grace_seconds", True),
        ("inventory_max_age_seconds", 0),
        ("inventory_max_age_seconds", 901),
    ],
)
def test_bad_reaper_policy_is_invalid(
    declaration: Data, observed: Data, field: str, value: object
) -> None:
    declaration["policy"][field] = value
    with pytest.raises(ValueError):
        run(declaration, observed)


@pytest.mark.parametrize(
    "field,value",
    [("per_preview_cap_microusd", 0), ("fleet_cap_microusd", -1), ("fleet_cap_microusd", 1.5)],
)
def test_bad_cost_policy_is_invalid(
    declaration: Data, observed: Data, field: str, value: object
) -> None:
    declaration["policy"]["cost_policy"][field] = value
    with pytest.raises(ValueError):
        run(declaration, observed)


def test_scope_and_future_snapshot_reject(declaration: Data, observed: Data) -> None:
    with pytest.raises(ValueError):
        evaluate(declaration, observed, namespace="other", as_of="2026-01-02T11:05:00Z")
    observed["snapshot_at"] = "2026-01-02T11:05:01Z"
    with pytest.raises(ValueError):
        run(declaration, observed)


def test_no_network_process_or_write_effects(
    declaration: Data, observed: Data, monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        raise AssertionError("Dry-run planning cannot perform side effects.")

    monkeypatch.setattr(socket, "socket", denied)
    monkeypatch.setattr(subprocess, "run", denied)
    monkeypatch.setattr(Path, "write_text", denied)
    assert run(declaration, observed)["deletions_performed"] == 0


def test_terraform_estimates_use_ceil_and_count_expired_requests(plan: Plan) -> None:
    variables = json.loads((ROOT / "examples/preview.tfvars.json").read_text())
    variables["previews"]["sample-change"]["ttl_minutes"] = 5
    variables["cost_policy"] = {
        "hourly_rate_microusd": {"small": 1, "medium": 2},
        "per_preview_cap_microusd": 1,
        "fleet_cap_microusd": 1,
    }
    report = plan(variables, True)
    budget = report["planned_values"]["outputs"]["budget_plan"]["value"]
    assert budget["lifetime_estimates"] == {IDENTITY: 1} and budget["fleet_estimate_microusd"] == 1
    assert budget["fleet_at_or_above_cap"] is True
    assert budget["previews_at_or_above_cap"] == [IDENTITY]
    assert budget["costs_observed"] is budget["execution_enabled"] is False


@pytest.mark.parametrize(
    "variables",
    [
        {"reaper_grace_seconds": -1},
        {"reaper_grace_seconds": 3601},
        {"inventory_max_age_seconds": 29},
        {"inventory_max_age_seconds": 901},
        {"inventory_max_age_seconds": 30.5},
    ],
)
def test_terraform_reaper_guards(plan: Plan, variables: Data) -> None:
    assert plan(variables, False)["diagnostics"]


def test_lambda_adapter_and_cli_exit_contracts(
    declaration: Data, observed: Data, tmp_path: Path
) -> None:
    module = importlib.import_module("reaper.lambda")
    event = {
        "plan": declaration,
        "inventory": observed,
        "namespace": "preview",
        "as_of": "2026-01-02T11:05:00Z",
    }
    assert module.lambda_handler(event)["would_reap_ids"] == [IDENTITY]
    plan_path, inventory_path = tmp_path / "reaper.json", tmp_path / "inventory.json"
    plan_path.write_text(json.dumps(declaration))
    base = [
        sys.executable,
        "-m",
        "reaper.lambda",
        "--plan",
        str(plan_path),
        "--inventory",
        str(inventory_path),
        "--namespace",
        "preview",
        "--as-of",
        "2026-01-02T11:05:00Z",
    ]
    for mode, expected in [("complete", 0), ("missing", 1), ("invalid", 2)]:
        source = copy.deepcopy(observed)
        if mode == "missing":
            source["records"] = []
        if mode == "invalid":
            source["classification"] = "live"
        inventory_path.write_text(json.dumps(source))
        result = subprocess.run(
            base, cwd=ROOT, capture_output=True, text=True, timeout=20, check=False
        )
        assert result.returncode == expected
        if expected == 2:
            assert not result.stdout and "invalid local" in result.stderr
        else:
            assert not result.stderr and json.loads(result.stdout)["deletions_performed"] == 0


def test_zero_grace_and_new_revision_do_not_extend_expiry(
    declaration: Data, observed: Data
) -> None:
    declaration["policy"]["grace_seconds"] = 0
    declaration["environments"][IDENTITY]["revision"] = "b" * 40
    observed = fresh(observed, "2026-01-02T11:00:00Z")
    observed["records"][0]["revision"] = "b" * 40
    report = run(declaration, observed, "2026-01-02T11:00:00Z")
    assert report["would_reap_ids"] == [IDENTITY]
    assert report["decisions"][0]["expires_at"] == "2026-01-02T11:00:00Z"


def test_empty_plan_has_no_cost_or_cleanup_target(plan: Plan) -> None:
    source = plan({}, True)["planned_values"]["outputs"]["reaper_plan"]["value"]
    inventory = {
        "version": 1,
        "classification": "synthetic",
        "snapshot_at": "2026-01-02T10:00:00Z",
        "records": [],
    }
    report = evaluate(source, inventory, namespace="preview", as_of="2026-01-02T10:00:00Z")
    assert report["decision_status"] == "planned" and report["would_reap_ids"] == []
    assert report["fleet_estimate_microusd"] == 0


@pytest.mark.parametrize(
    "field,value",
    [
        ("per_preview_cap_microusd", 0),
        ("fleet_cap_microusd", 1000000001),
        ("fleet_cap_microusd", 1.5),
    ],
)
def test_terraform_cost_policy_rejects_invalid_caps(plan: Plan, field: str, value: object) -> None:
    policy = {
        "hourly_rate_microusd": {"small": 10000, "medium": 20000},
        "per_preview_cap_microusd": 500000,
        "fleet_cap_microusd": 2000000,
    }
    policy[field] = value
    assert "must be integers" in plan({"cost_policy": policy}, False)["diagnostics"]
