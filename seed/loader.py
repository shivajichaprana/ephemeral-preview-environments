"""Plan synthetic fixture loading from a raw seed declaration; never write a destination."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from seed.anonymize import Data, alias, fields, integer, read_json, transform


def timestamp(source: object, *, bounded_year: bool = True) -> datetime:
    pattern = r"20[0-9]{2}" if bounded_year else r"[0-9]{4}"
    if (
        not isinstance(source, str)
        or re.fullmatch(pattern + r"-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", source) is None
    ):
        raise ValueError("Canonical UTC seconds are required.")
    return datetime.strptime(source, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def revision(source: object) -> str:
    if not isinstance(source, str) or re.fullmatch(r"[a-f0-9]{40}", source) is None:
        raise ValueError("A full lowercase revision is required.")
    return source


def validate_plan(source: object) -> tuple[datetime | None, dict[str, Data]]:
    envelope = fields(source, {"version", "mode", "as_of", "execution_enabled", "environments"})
    integer(envelope["version"], 1, 1)
    if envelope["mode"] != "declaration_only" or envelope["execution_enabled"] is not False:
        raise ValueError("Only execution-disabled local declarations are accepted.")
    environments = envelope["environments"]
    if not isinstance(environments, dict) or len(environments) > 10:
        raise ValueError("Invalid environment declarations.")
    snapshot_time = None if envelope["as_of"] is None else timestamp(envelope["as_of"])
    if environments and snapshot_time is None:
        raise ValueError("Nonempty declarations require a decision time.")
    validated: dict[str, Data] = {}
    for key, item in environments.items():
        row = fields(
            item,
            {
                "preview_id",
                "namespace",
                "project",
                "change_id",
                "revision",
                "created_at",
                "ttl_minutes",
                "expires_at",
                "fixture_id",
                "row_limit",
                "lifecycle_status",
                "destination",
                "execution_enabled",
            },
        )
        namespace, project = alias(row["namespace"]), alias(row["project"])
        if len(namespace) > 12 or namespace in {"prod", "production", "live"} or len(project) > 20:
            raise ValueError("Invalid preview scope.")
        change = integer(row["change_id"], 1, 999999)
        expected_id = f"{namespace}-{project}-pr-{change}"
        if key != expected_id or row["preview_id"] != expected_id:
            raise ValueError("Preview identity does not match its scope.")
        revision(row["revision"])
        created, expires = (
            timestamp(row["created_at"]),
            timestamp(row["expires_at"], bounded_year=False),
        )
        ttl = integer(row["ttl_minutes"], 5, 4320)
        if (
            expires != created + timedelta(minutes=ttl)
            or snapshot_time is None
            or created > snapshot_time
        ):
            raise ValueError("Invalid creation/expiry binding.")
        expected_status = "expired" if snapshot_time >= expires else "eligible_for_review"
        if row["lifecycle_status"] != expected_status:
            raise ValueError("Edited lifecycle status does not match raw timestamps.")
        alias(row["fixture_id"])
        integer(row["row_limit"], 1, 100)
        if row["destination"] != "local_report_only" or row["execution_enabled"] is not False:
            raise ValueError("No execution destination is allowed.")
        validated[expected_id] = row
    return snapshot_time, validated


def plan_load(
    source: object,
    fixture: object,
    *,
    preview_id: str,
    namespace: str,
    commit: str,
    as_of: str,
) -> Data:
    snapshot_time, environments = validate_plan(source)
    current = timestamp(as_of)
    if snapshot_time is not None and current < snapshot_time:
        raise ValueError("Evaluation cannot precede the declaration snapshot.")
    row = environments.get(preview_id)
    if row is None or row["namespace"] != alias(namespace) or row["revision"] != revision(commit):
        raise ValueError("Requested target must match exact preview scope and revision.")
    converted = transform(fixture)
    if converted["fixture_id"] != row["fixture_id"] or len(converted["records"]) > row["row_limit"]:
        raise ValueError("Fixture identity or row count does not match the target contract.")
    eligible = current < timestamp(row["expires_at"], bounded_year=False)
    return {
        "version": 1,
        "preview_id": preview_id,
        "namespace": namespace,
        "revision": commit,
        "as_of": current.isoformat(),
        "preview_expires_at": row["expires_at"],
        "fixture_id": converted["fixture_id"],
        "load_status": "planned" if eligible else "blocked_expired",
        "planned_row_count": len(converted["records"]) if eligible else 0,
        "records": converted["records"] if eligible else [],
        "transformation": converted["transformation"],
        "privacy_guaranteed": False,
        "destination": "local_report_only",
        "loaded": False,
        "execution_enabled": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--preview-id", required=True)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--as-of", required=True)
    args = parser.parse_args()
    try:
        report = plan_load(
            read_json(args.plan),
            read_json(args.fixture),
            preview_id=args.preview_id,
            namespace=args.namespace,
            commit=args.revision,
            as_of=args.as_of,
        )
    except (OSError, ValueError, UnicodeError, RecursionError, OverflowError):
        print("Cannot plan seed loading: invalid local declaration or fixture.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 0 if report["load_status"] == "planned" else 1


if __name__ == "__main__":
    raise SystemExit(main())
