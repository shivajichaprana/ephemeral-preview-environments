"""The scaffold is a local declaration root, without external provider dependencies."""

from typing import Any

from conftest import Plan


def test_metadata_cannot_authorize_execution(plan: Plan) -> None:
    report = plan({}, True)
    metadata = report["planned_values"]["outputs"]["preview_metadata"]["value"]
    assert metadata == {"version": 1, "mode": "declaration_only", "execution_enabled": False}


def test_no_external_providers_are_declared(plan: Plan) -> None:
    report: dict[str, Any] = plan({}, True)
    assert not report["configuration"].get("provider_config")
    assert not report["planned_values"]["root_module"].get("resources")
