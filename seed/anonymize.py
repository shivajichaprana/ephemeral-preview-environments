"""Replace direct fields in declared synthetic fixtures; no anonymity guarantee."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

Data = dict[str, Any]
SLUG = re.compile(r"[a-z]([a-z0-9-]{0,30}[a-z0-9])?")
EMAIL = re.compile(r"[a-z][a-z0-9-]{0,31}@example\.invalid")


def fields(source: object, expected: set[str]) -> Data:
    if not isinstance(source, dict) or set(source) != expected:
        raise ValueError("Unexpected object fields.")
    return dict(source)


def alias(source: object) -> str:
    if not isinstance(source, str) or SLUG.fullmatch(source) is None:
        raise ValueError("Use canonical aliases of at most 32 characters.")
    return source


def integer(source: object, minimum: int, maximum: int) -> int:
    if type(source) is not int or not minimum <= source <= maximum:
        raise ValueError("Integer is outside the declared limits.")
    return source


def read_json(path: Path) -> object:
    def unique(pairs: list[tuple[str, object]]) -> Data:
        result: Data = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key.")
            result[key] = value
        return result

    def constant(_: str) -> object:
        raise ValueError("Nonfinite JSON is invalid.")

    def number(value: str) -> float:
        parsed = float(value)
        if not math.isfinite(parsed):
            raise ValueError("Nonfinite JSON is invalid.")
        return parsed

    with path.open("rb") as stream:
        raw = stream.read(1048577)
    if len(raw) > 1048576:
        raise ValueError("Local input exceeds one MiB.")
    return json.loads(
        raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=constant, parse_float=number
    )


def transform(source: object) -> Data:
    envelope = fields(source, {"version", "classification", "fixture_id", "records"})
    integer(envelope["version"], 1, 1)
    if envelope["classification"] != "synthetic":
        raise ValueError("Only declared synthetic fixtures are accepted.")
    identifier = alias(envelope["fixture_id"])
    rows = envelope["records"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValueError("Supply one to 100 fixture records.")
    validated: dict[str, str] = {}
    emails: set[str] = set()
    for item in rows:
        row = fields(item, {"id", "display_name", "email", "role"})
        source_id = alias(row["id"])
        name, email, role = row["display_name"], row["email"], row["role"]
        if (
            not isinstance(name, str)
            or not name.isprintable()
            or not name.strip()
            or not 1 <= len(name) <= 80
        ):
            raise ValueError("Invalid fixture display name.")
        if not isinstance(email, str) or EMAIL.fullmatch(email) is None:
            raise ValueError("Fixture emails must use the reserved example.invalid domain.")
        if not isinstance(role, str) or role not in {"viewer", "editor"}:
            raise ValueError("Fixture roles must be viewer or editor.")
        if source_id in validated or email in emails:
            raise ValueError("Fixture IDs and emails must be unique.")
        validated[source_id] = role
        emails.add(email)
    records = []
    for index, source_id in enumerate(sorted(validated), 1):
        new_id = f"fixture-user-{index:04d}"
        records.append(
            {
                "id": new_id,
                "display_name": f"Example User {index:04d}",
                "email": new_id + "@example.invalid",
                "role": validated[source_id],
            }
        )
    return {
        "version": 1,
        "classification": "synthetic",
        "fixture_id": identifier,
        "transformation": "replace_direct_fields",
        "privacy_guaranteed": False,
        "records": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    args = parser.parse_args()
    try:
        report = transform(read_json(args.fixture))
    except (OSError, ValueError, UnicodeError, RecursionError):
        print("Cannot transform fixture: invalid local synthetic input.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
