"""Synthetic transformations and raw preview/TTL bindings are checked offline."""

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import Plan

from seed.anonymize import read_json, transform
from seed.loader import plan_load

ROOT = Path(__file__).resolve().parents[1]
Data = dict[str, Any]
IDENTITY = "preview-sample-app-pr-42"
COMMIT = "a" * 40


@pytest.fixture
def fixture() -> Data:
    source: Data = json.loads((ROOT / "examples/users.json").read_text())
    return source


@pytest.fixture
def declaration(plan: Plan) -> Data:
    variables = json.loads((ROOT / "examples/preview.tfvars.json").read_text())
    result: Data = plan(variables, True)["planned_values"]["outputs"]["seed_plan"]["value"]
    return result


def load(declaration: Data, fixture: Data, **overrides: str) -> Data:
    return plan_load(
        declaration,
        fixture,
        **{
            "preview_id": IDENTITY,
            "namespace": "preview",
            "commit": COMMIT,
            "as_of": "2026-01-02T10:30:00Z",
            **overrides,
        },
    )


def test_transformation_replaces_direct_fields_without_mutation(fixture: Data) -> None:
    original = copy.deepcopy(fixture)
    transformed = transform(fixture)
    assert fixture == original and transformed["privacy_guaranteed"] is False
    assert len(transformed["records"]) == 2
    serialized = json.dumps(transformed)
    for row in fixture["records"]:
        assert row["id"] not in serialized and row["display_name"] not in serialized
        assert row["email"] not in serialized
    assert [row["role"] for row in transformed["records"]] == ["viewer", "editor"]
    assert transformed["records"][0]["email"] == "fixture-user-0001@example.invalid"
    fixture["records"].reverse()
    assert transform(fixture) == transformed


def test_loading_plan_has_scope_bindings_and_no_loaded_side_effect(
    declaration: Data, fixture: Data
) -> None:
    result = load(declaration, fixture)
    assert result["load_status"] == "planned" and result["planned_row_count"] == 2
    assert result["preview_id"] == IDENTITY and result["revision"] == COMMIT
    assert result["records"] == transform(fixture)["records"]
    assert result["loaded"] is result["execution_enabled"] is result["privacy_guaranteed"] is False
    assert result["destination"] == "local_report_only"


@pytest.mark.parametrize(
    "instant,count",
    [("2026-01-02T10:59:59Z", 2), ("2026-01-02T11:00:00Z", 0), ("2026-01-03T11:00:00Z", 0)],
)
def test_replay_recomputes_expiry_and_never_leaks_rows_when_expired(
    declaration: Data, fixture: Data, instant: str, count: int
) -> None:
    result = load(declaration, fixture, as_of=instant)
    assert result["planned_row_count"] == count and len(result["records"]) == count
    assert result["load_status"] == ("planned" if count else "blocked_expired")
    assert result["loaded"] is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"namespace": "other"},
        {"preview_id": "preview-other-pr-42"},
        {"commit": "b" * 40},
        {"as_of": "2026-01-02T10:29:59Z"},
    ],
)
def test_wrong_scope_revision_and_past_replay_are_rejected(
    declaration: Data, fixture: Data, overrides: dict[str, str]
) -> None:
    with pytest.raises(ValueError):
        load(declaration, fixture, **overrides)


@pytest.mark.parametrize(
    "field,value",
    [
        ("expires_at", "2026-01-02T12:00:00Z"),
        ("revision", "main"),
        ("namespace", "prod"),
        ("preview_id", "other"),
        ("ttl_minutes", True),
        ("ttl_minutes", 4321),
        ("lifecycle_status", "passed"),
        ("execution_enabled", True),
        ("destination", "database"),
        ("row_limit", 101),
        ("created_at", "2026-01-02T10:31:00Z"),
    ],
)
def test_edited_target_bindings_cannot_be_trusted(
    declaration: Data, fixture: Data, field: str, value: object
) -> None:
    declaration["environments"][IDENTITY][field] = value
    with pytest.raises(ValueError):
        load(declaration, fixture)


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", True),
        ("version", 2),
        ("classification", "production"),
        ("fixture_id", "wrong"),
        ("records", []),
        ("extra", "unused"),
    ],
)
def test_fixture_envelope_is_strict(
    declaration: Data, fixture: Data, field: str, value: object
) -> None:
    fixture[field] = value
    with pytest.raises(ValueError):
        load(declaration, fixture)


@pytest.mark.parametrize(
    "field,value",
    [
        ("email", "person@example.com"),
        ("role", "admin"),
        ("display_name", "\nprivate"),
        ("id", "Bad_ID"),
        ("extra", "discard-me"),
    ],
)
def test_records_are_validated_before_transformation(
    fixture: Data, field: str, value: object
) -> None:
    fixture["records"][0][field] = value
    with pytest.raises(ValueError):
        transform(fixture)


def test_duplicate_ids_emails_and_row_limits_fail(declaration: Data, fixture: Data) -> None:
    for field in ("id", "email"):
        duplicate = copy.deepcopy(fixture)
        duplicate["records"][1][field] = duplicate["records"][0][field]
        with pytest.raises(ValueError):
            transform(duplicate)
    declaration["environments"][IDENTITY]["row_limit"] = 1
    with pytest.raises(ValueError):
        load(declaration, fixture)
    fixture["records"] *= 51
    with pytest.raises(ValueError):
        transform(fixture)


def test_all_targets_are_validated_even_when_unselected(declaration: Data, fixture: Data) -> None:
    declaration["environments"]["unused-target"] = {"unknown": True}
    with pytest.raises(ValueError):
        load(declaration, fixture)


@pytest.mark.parametrize(
    "text", ['{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}', '{"x":1e999}', "\ufeff{}"]
)
def test_strict_json_rejects_duplicate_and_nonfinite_inputs(tmp_path: Path, text: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(text)
    with pytest.raises(ValueError):
        read_json(path)


def test_oversized_local_input_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "large.json"
    path.write_bytes(b" " * 1048577)
    with pytest.raises(ValueError):
        read_json(path)


def test_terraform_seed_contract_and_invalid_limits(plan: Plan) -> None:
    empty = plan({}, True)["planned_values"]["outputs"]["seed_plan"]["value"]
    assert empty["environments"] == {} and empty["execution_enabled"] is False
    for variables in (
        {"seed_row_limit": 0},
        {"seed_row_limit": 101},
        {"seed_row_limit": 1.5},
        {"seed_fixture_id": "Bad_ID"},
    ):
        assert plan(variables, False)["diagnostics"]


def test_cli_planned_expired_and_invalid_exit_contracts(
    declaration: Data, fixture: Data, tmp_path: Path
) -> None:
    plan_path, fixture_path = tmp_path / "seed.json", tmp_path / "users.json"
    plan_path.write_text(json.dumps(declaration))
    fixture_path.write_text(json.dumps(fixture))
    base = [
        sys.executable,
        "-m",
        "seed.loader",
        "--plan",
        str(plan_path),
        "--fixture",
        str(fixture_path),
        "--preview-id",
        IDENTITY,
        "--namespace",
        "preview",
        "--revision",
        COMMIT,
        "--as-of",
    ]
    for instant, code in [("2026-01-02T10:30:00Z", 0), ("2026-01-02T11:00:00Z", 1), ("bad", 2)]:
        result = subprocess.run(
            [*base, instant], cwd=ROOT, text=True, capture_output=True, timeout=20, check=False
        )
        assert result.returncode == code
        if code == 2:
            assert not result.stdout and "invalid local" in result.stderr
        else:
            assert not result.stderr and json.loads(result.stdout)["execution_enabled"] is False


def test_planning_has_no_network_process_or_write_effects(
    declaration: Data, fixture: Data, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket

    def denied(*args: object, **kwargs: object) -> None:
        raise AssertionError("Loading plans cannot perform side effects.")

    monkeypatch.setattr(socket, "socket", denied)
    monkeypatch.setattr(subprocess, "run", denied)
    monkeypatch.setattr(Path, "write_text", denied)
    assert load(declaration, fixture)["load_status"] == "planned"


def test_creation_year_boundary_allows_computed_expiry_in_next_century(
    declaration: Data, fixture: Data
) -> None:
    declaration["as_of"] = "2099-12-31T23:30:00Z"
    row = declaration["environments"][IDENTITY]
    row.update(
        created_at="2099-12-31T23:00:00Z", ttl_minutes=120, expires_at="2100-01-01T01:00:00Z"
    )
    assert load(declaration, fixture, as_of="2099-12-31T23:30:00Z")["planned_row_count"] == 2
