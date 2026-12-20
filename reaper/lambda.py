"""Local dry-run entry point with a Lambda-shaped adapter; no cloud SDK or executor."""

import argparse
import json
import sys
from pathlib import Path

from reaper.planner import evaluate
from seed.anonymize import Data, fields, read_json


def lambda_handler(event: object, context: object = None) -> Data:
    row = fields(event, {"plan", "inventory", "namespace", "as_of"})
    return evaluate(row["plan"], row["inventory"], namespace=row["namespace"], as_of=row["as_of"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--as-of", required=True)
    args = parser.parse_args()
    try:
        report = evaluate(
            read_json(args.plan),
            read_json(args.inventory),
            namespace=args.namespace,
            as_of=args.as_of,
        )
    except (OSError, ValueError, UnicodeError, RecursionError, OverflowError):
        print("Cannot plan cleanup: invalid local declaration or inventory.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 0 if report["decision_status"] == "planned" else 1


if __name__ == "__main__":
    raise SystemExit(main())
