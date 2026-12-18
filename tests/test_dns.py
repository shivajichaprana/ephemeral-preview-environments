"""Per-preview DNS/certificate intent is scoped, time-qualified and never issued."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import Plan

ROOT = Path(__file__).resolve().parents[1]
Data = dict[str, Any]
IDENTITY = "preview-sample-app-pr-42"


@pytest.fixture
def bundle() -> Data:
    source: Data = json.loads((ROOT / "examples/preview.tfvars.json").read_text())
    return source


def output(report: Data, name: str) -> Data:
    result: Data = report["planned_values"]["outputs"][name]["value"]
    return result


def dns_config(**overrides: object) -> Data:
    return {
        "zone": "previews.example.invalid",
        "target_zone": "ingress.example.invalid",
        "ttl_seconds": 60,
        **overrides,
    }


def test_empty_root_has_no_dns_or_certificate_candidate(plan: Plan) -> None:
    report = plan({}, True)
    for name in ("dns_plan", "certificate_plan"):
        result = output(report, name)
        assert result["environments"] == {} and result["review_candidates"] == []
        assert result["as_of"] is None and result["execution_enabled"] is False


def test_exact_dns_and_san_bind_identity_revision_and_expiry(plan: Plan, bundle: Data) -> None:
    report = plan(bundle, True)
    dns, certificates = output(report, "dns_plan"), output(report, "certificate_plan")
    assert dns["review_candidates"] == certificates["review_candidates"] == [IDENTITY]
    record, certificate = dns["environments"][IDENTITY], certificates["environments"][IDENTITY]
    assert record["name"] == IDENTITY + ".previews.example.invalid"
    assert record["type"] == "CNAME" and record["target"] == IDENTITY + ".ingress.example.invalid"
    assert certificate["subject_alternative_names"] == [record["name"]]
    assert certificate["dns_target"] == record["target"]
    assert certificate["dns_ttl_seconds"] == record["ttl_seconds"] == 60
    assert certificate["validation_budget_seconds"] == 120
    assert certificate["validation_method"] == "DNS"
    for row in (record, certificate):
        assert row["preview_id"] == IDENTITY and row["namespace"] == "preview"
        assert row["revision"] == "a" * 40 and row["execution_enabled"] is False
    assert record["expires_at"] == certificate["preview_expires_at"] == "2026-01-02T11:00:00Z"
    assert record["record_created"] is record["resolution_verified"] is False
    assert certificate["challenge_records"] == []
    assert certificate["issuance_status"] == certificate["validation_status"] == "not_requested"
    assert certificate["certificate_issued"] is certificate["tls_ready"] is False


@pytest.mark.parametrize(
    "instant,dns_eligible,cert_eligible,status",
    [
        ("2026-01-02T10:57:00Z", True, True, "eligible_for_review"),
        ("2026-01-02T10:57:01Z", True, False, "eligible_for_review"),
        ("2026-01-02T10:59:00Z", True, False, "eligible_for_review"),
        ("2026-01-02T10:59:01Z", False, False, "insufficient_lifetime"),
        ("2026-01-02T11:00:00Z", False, False, "expired"),
        ("2026-01-02T11:00:01Z", False, False, "expired"),
    ],
)
def test_dns_ttl_and_validation_window_boundaries(
    plan: Plan, bundle: Data, instant: str, dns_eligible: bool, cert_eligible: bool, status: str
) -> None:
    bundle["as_of"] = instant
    report = plan(bundle, True)
    dns, certificates = output(report, "dns_plan"), output(report, "certificate_plan")
    assert dns["review_candidates"] == ([IDENTITY] if dns_eligible else [])
    assert certificates["review_candidates"] == ([IDENTITY] if cert_eligible else [])
    assert dns["environments"][IDENTITY]["lifecycle_status"] == status
    expected_certificate_status = (
        "expired"
        if status == "expired"
        else ("eligible_for_review" if cert_eligible else "insufficient_lifetime")
    )
    assert certificates["environments"][IDENTITY]["lifecycle_status"] == expected_certificate_status
    # Retaining an expired declaration never implies cleanup or issuance.
    for result in (dns, certificates):
        assert IDENTITY in result["environments"] and result["execution_enabled"] is False
    certificate = certificates["environments"][IDENTITY]
    assert certificate["certificate_issued"] is certificate["tls_ready"] is False


def test_multiple_previews_are_isolated_and_expired_entries_retained(
    plan: Plan, bundle: Data
) -> None:
    second = copy.deepcopy(bundle["previews"]["sample-change"])
    second.update(change_id=43, ttl_minutes=5)
    bundle["previews"]["expired-change"] = second
    third = copy.deepcopy(second)
    third.update(project="other-app", ttl_minutes=60)
    bundle["previews"]["another-project"] = third
    report = plan(bundle, True)
    dns, certificates = output(report, "dns_plan"), output(report, "certificate_plan")
    assert len({row["name"] for row in dns["environments"].values()}) == 3
    assert dns["review_candidates"] == ["preview-other-app-pr-43", IDENTITY]
    assert dns["review_candidates"] == certificates["review_candidates"]
    assert dns["environments"]["preview-sample-app-pr-43"]["lifecycle_status"] == "expired"
    for identifier, row in certificates["environments"].items():
        assert row["subject_alternative_names"] == [dns["environments"][identifier]["name"]]


def test_revision_and_alias_changes_do_not_renew_dns_or_expand_certificate_scope(
    plan: Plan, bundle: Data
) -> None:
    original = plan(bundle, True)
    entry = bundle["previews"].pop("sample-change")
    entry["revision"] = "b" * 40
    bundle["previews"]["renamed-alias"] = entry
    bundle["as_of"] = "2026-01-02T11:00:00Z"
    changed = plan(bundle, True)
    before = output(original, "dns_plan")["environments"][IDENTITY]
    after = output(changed, "dns_plan")["environments"][IDENTITY]
    assert before["name"] == after["name"] and before["expires_at"] == after["expires_at"]
    assert after["revision"] == "b" * 40
    assert output(changed, "certificate_plan")["environments"][IDENTITY]["revision"] == "b" * 40
    assert output(changed, "certificate_plan")["review_candidates"] == []


def test_custom_namespace_zones_and_windows_bind_to_exact_request(plan: Plan, bundle: Data) -> None:
    bundle.update(
        namespace="review",
        dns=dns_config(zone="reviews.invalid", target_zone="targets.invalid", ttl_seconds=30),
        certificate_validation_seconds=30,
    )
    bundle["as_of"] = "2026-01-02T10:59:00Z"
    report = plan(bundle, True)
    identifier = "review-sample-app-pr-42"
    row = output(report, "certificate_plan")["environments"][identifier]
    assert row["subject_alternative_names"] == [identifier + ".reviews.invalid"]
    assert row["dns_target"] == identifier + ".targets.invalid"
    assert output(report, "certificate_plan")["review_candidates"] == [identifier]


@pytest.mark.parametrize("field", ["zone", "target_zone"])
@pytest.mark.parametrize(
    "value",
    [
        "example.com",
        "invalid",
        "x.invalid.evil",
        "UPPER.invalid",
        "under_score.invalid",
        "-bad.invalid",
        "bad-.invalid",
        "x..invalid",
        "x.invalid.",
        "*.invalid",
        "https://x.invalid",
        "x.invalid:443",
        "tést.invalid",
        "a" * 64 + ".invalid",
        "",
        ".invalid",
        None,
    ],
)
def test_invalid_dns_configuration_fails_even_without_requests(
    plan: Plan, field: str, value: object
) -> None:
    assert "DNS zones must be" in plan({"dns": dns_config(**{field: value})}, False)["diagnostics"]


def test_self_referential_cname_configuration_is_rejected(plan: Plan) -> None:
    config = dns_config(target_zone="previews.example.invalid")
    assert "zones must differ" in plan({"dns": config}, False)["diagnostics"]


@pytest.mark.parametrize("ttl", [0, 29, 301, 60.5, None])
def test_invalid_dns_ttl_is_rejected(plan: Plan, ttl: object) -> None:
    assert "DNS TTL must be" in plan({"dns": dns_config(ttl_seconds=ttl)}, False)["diagnostics"]


@pytest.mark.parametrize("window", [0, 29, 601, 30.5])
def test_invalid_certificate_budget_is_rejected(plan: Plan, window: object) -> None:
    assert (
        "validation budget must be"
        in plan({"certificate_validation_seconds": window}, False)["diagnostics"]
    )


@pytest.mark.parametrize("ttl,window", [(30, 30), (300, 600)])
def test_dns_and_validation_budget_limits_are_inclusive(
    plan: Plan, bundle: Data, ttl: int, window: int
) -> None:
    bundle.update(dns=dns_config(ttl_seconds=ttl), certificate_validation_seconds=window)
    report = plan(bundle, True)
    assert output(report, "certificate_plan")["review_candidates"] == [IDENTITY]


def test_maximum_identity_and_zone_stay_within_dns_wire_budget(plan: Plan, bundle: Data) -> None:
    zone = ".".join(["a" * 63, "b" * 63, "c" * 63, "d" * 9, "invalid"])
    target = ".".join(["e" * 63, "b" * 63, "c" * 63, "d" * 9, "invalid"])
    assert len(zone) == len(target) == 209
    bundle.update(namespace="n" * 12, dns=dns_config(zone=zone, target_zone=target))
    bundle["previews"]["sample-change"].update(project="p" * 20, change_id=999999)
    report = plan(bundle, True)
    record = next(iter(output(report, "dns_plan")["environments"].values()))
    assert len(record["name"]) == len(record["target"]) == 253
    certificate = next(iter(output(report, "certificate_plan")["environments"].values()))
    assert certificate["subject_alternative_names"] == [record["name"]]
    bundle["dns"]["zone"] = zone.replace("d" * 9, "d" * 10)
    assert "DNS zones must be" in plan(bundle, False)["diagnostics"]
