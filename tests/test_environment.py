"""Real Terraform plans verify per-change identity, bounded requests and fixed TTL."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import Plan

ROOT = Path(__file__).resolve().parents[1]
Data = dict[str, Any]


@pytest.fixture
def bundle() -> Data:
    source: Data = json.loads((ROOT / "examples/preview.tfvars.json").read_text())
    return source


def preview(report: Data) -> Data:
    value: Data = report["planned_values"]["outputs"]["preview_plan"]["value"]
    return value


def test_empty_catalog_has_no_implicit_clock_or_candidate(plan: Plan) -> None:
    result = preview(plan({}, True))
    assert result["as_of"] is None and result["environments"] == {}
    assert result["requested_count"] == result["active_count"] == result["expired_count"] == 0
    assert result["review_candidates"] == result["expired_ids"] == []
    assert result["execution_enabled"] is False


def test_bounded_preview_declaration_has_fixed_expiry(plan: Plan, bundle: Data) -> None:
    result = preview(plan(bundle, True))
    assert result["review_candidates"] == ["preview-sample-app-pr-42"]
    assert result["requested_count"] == result["active_count"] == 1
    assert result["expired_count"] == 0 and result["execution_enabled"] is False
    row = result["environments"]["preview-sample-app-pr-42"]
    assert row["expires_at"] == "2026-01-02T11:00:00Z"
    assert row["capacity"] == {"cpu_millicores": 250, "memory_mib": 512, "replicas": 1}
    assert row["environment_kind"] == "preview" and row["execution_enabled"] is False
    assert row["revision"] == "a" * 40 and row["owner"] == "example-team"


@pytest.mark.parametrize(
    "instant,expired",
    [
        ("2026-01-02T10:59:59Z", False),
        ("2026-01-02T11:00:00Z", True),
        ("2026-01-03T10:00:00Z", True),
    ],
)
def test_expiry_equality_is_expired_and_keeps_auditable_declaration(
    plan: Plan, bundle: Data, instant: str, expired: bool
) -> None:
    bundle["as_of"] = instant
    result = preview(plan(bundle, True))
    row = result["environments"]["preview-sample-app-pr-42"]
    assert row["expired"] is expired
    assert row["expires_at"] == "2026-01-02T11:00:00Z"
    assert result["expired_count"] == int(expired)
    assert result["active_count"] == int(not expired)
    assert row["lifecycle_status"] == ("expired" if expired else "eligible_for_review")
    assert row["execution_enabled"] is False


def test_revision_and_input_alias_changes_do_not_renew_or_rename(plan: Plan, bundle: Data) -> None:
    original = preview(plan(bundle, True))
    row = bundle["previews"].pop("sample-change")
    row["revision"] = "b" * 40
    bundle["previews"]["renamed-bundle"] = row
    bundle["as_of"] = "2026-01-02T11:00:00Z"
    changed = preview(plan(bundle, True))
    assert set(original["environments"]) == set(changed["environments"])
    before = original["environments"]["preview-sample-app-pr-42"]
    after = changed["environments"]["preview-sample-app-pr-42"]
    assert before["expires_at"] == after["expires_at"]
    assert after["expired"] is True and after["revision"] == "b" * 40
    assert changed["review_candidates"] == []


def test_distinct_changes_and_projects_are_isolated_and_sorted(plan: Plan, bundle: Data) -> None:
    second = copy.deepcopy(bundle["previews"]["sample-change"])
    second.update(change_id=43, size="medium", ttl_minutes=5)
    bundle["previews"]["second"] = second
    third = copy.deepcopy(second)
    third.update(project="another-app", change_id=42, ttl_minutes=60)
    bundle["previews"]["third"] = third
    result = preview(plan(bundle, True))
    assert result["requested_count"] == 3 and result["active_count"] == 2
    assert result["expired_ids"] == ["preview-sample-app-pr-43"]
    assert result["review_candidates"] == ["preview-another-app-pr-42", "preview-sample-app-pr-42"]
    assert result["environments"]["preview-sample-app-pr-43"]["capacity"]["cpu_millicores"] == 500


@pytest.mark.parametrize(
    "ttl,expires", [(5, "2026-01-02T10:05:00Z"), (4320, "2026-01-05T10:00:00Z")]
)
def test_ttl_limits_are_inclusive(plan: Plan, bundle: Data, ttl: int, expires: str) -> None:
    bundle["previews"]["sample-change"]["ttl_minutes"] = ttl
    row = preview(plan(bundle, True))["environments"]["preview-sample-app-pr-42"]
    assert row["expires_at"] == expires


@pytest.mark.parametrize(
    "field,value",
    [
        ("ttl_minutes", 0),
        ("ttl_minutes", 4),
        ("ttl_minutes", 4321),
        ("ttl_minutes", 5.5),
        ("ttl_minutes", None),
        ("change_id", 0),
        ("change_id", 1000000),
        ("change_id", 1.5),
        ("project", "Sample"),
        ("project", "a" * 21),
        ("project", "bad_thing"),
        ("project", "trailing-"),
        ("owner", ""),
        ("owner", "a" * 33),
        ("owner", "contact@example.invalid"),
        ("revision", "A" * 40),
        ("revision", "a" * 39),
        ("revision", "main"),
        ("size", "large"),
        ("size", None),
    ],
)
def test_invalid_request_fields_block_the_entire_plan(
    plan: Plan, bundle: Data, field: str, value: object
) -> None:
    bundle["previews"]["sample-change"][field] = value
    result = plan(bundle, False)
    assert "Supply at most ten previews" in result["diagnostics"]


@pytest.mark.parametrize(
    "namespace", ["prod", "production", "live", "Preview", "a" * 13, "bad-", ""]
)
def test_invalid_or_production_namespaces_are_rejected(
    plan: Plan, bundle: Data, namespace: str
) -> None:
    bundle["namespace"] = namespace
    assert "Namespace must be" in plan(bundle, False)["diagnostics"]


@pytest.mark.parametrize(
    "instant",
    [
        "2026-02-30T10:00:00Z",
        "2026-01-02",
        "2026-01-02T10:00:00",
        "2026-01-02T10:00:00+00:00",
        "2026-01-02T10:00:00.1Z",
        "2100-01-02T10:00:00Z",
    ],
)
def test_noncanonical_or_impossible_creation_times_fail(
    plan: Plan, bundle: Data, instant: str
) -> None:
    bundle["previews"]["sample-change"]["created_at"] = instant
    assert "Each created_at" in plan(bundle, False)["diagnostics"]


@pytest.mark.parametrize("instant", ["bad", "2026-02-30T10:00:00Z", "2026-01-02T10:00:00-00:00"])
def test_invalid_decision_time_rejects_even_empty_catalog(plan: Plan, instant: str) -> None:
    assert "as_of must be" in plan({"as_of": instant}, False)["diagnostics"]


def test_missing_decision_time_cannot_create_an_implicit_clock(plan: Plan, bundle: Data) -> None:
    bundle.pop("as_of")
    assert "require an explicit as_of" in plan(bundle, False)["diagnostics"]


def test_future_creation_rejected_and_creation_equality_allowed(plan: Plan, bundle: Data) -> None:
    bundle["as_of"] = "2026-01-02T09:59:59Z"
    assert "creation cannot be later" in plan(bundle, False)["diagnostics"]
    bundle["as_of"] = "2026-01-02T10:00:00Z"
    assert preview(plan(bundle, True))["active_count"] == 1


def test_duplicate_project_change_cannot_hide_under_other_alias(plan: Plan, bundle: Data) -> None:
    bundle["previews"]["duplicate"] = copy.deepcopy(bundle["previews"]["sample-change"])
    assert "Only one preview" in plan(bundle, False)["diagnostics"]


def test_alias_and_null_entry_validation(plan: Plan, bundle: Data) -> None:
    bundle["previews"]["BadAlias"] = bundle["previews"].pop("sample-change")
    assert "Supply at most ten previews" in plan(bundle, False)["diagnostics"]
    bundle["previews"] = {"null-entry": None}
    assert "Supply at most ten previews" in plan(bundle, False)["diagnostics"]


def test_total_preview_limit_is_enforced_without_dropping_requests(
    plan: Plan, bundle: Data
) -> None:
    template = bundle["previews"]["sample-change"]
    bundle["previews"] = {
        f"change-{index}": {**template, "change_id": index} for index in range(1, 11)
    }
    assert preview(plan(bundle, True))["requested_count"] == 10
    bundle["previews"]["change-11"] = {**template, "change_id": 11}
    assert "Supply at most ten previews" in plan(bundle, False)["diagnostics"]


def test_longest_canonical_identity_stays_within_dns_label_budget(plan: Plan, bundle: Data) -> None:
    bundle["namespace"] = "a" * 12
    bundle["previews"]["sample-change"].update(project="b" * 20, change_id=999999)
    identity = preview(plan(bundle, True))["review_candidates"][0]
    assert identity == "a" * 12 + "-" + "b" * 20 + "-pr-999999"
    assert len(identity) == 43
