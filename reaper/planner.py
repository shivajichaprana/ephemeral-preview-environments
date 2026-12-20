"""Evaluate synthetic inventory against raw preview, expiry, grace and cost declarations."""

from __future__ import annotations

from datetime import datetime, timedelta

from seed.anonymize import Data, alias, fields, integer
from seed.loader import revision, timestamp


def declaration(source: object) -> tuple[datetime | None, str, Data, dict[str, Data]]:
    root = fields(
        source,
        {"version", "mode", "namespace", "as_of", "execution_enabled", "policy", "environments"},
    )
    integer(root["version"], 1, 1)
    scope = alias(root["namespace"])
    if len(scope) > 12 or scope in {"prod", "production", "live"}:
        raise ValueError("Invalid nonproduction namespace.")
    if root["mode"] != "declaration_only" or root["execution_enabled"] is not False:
        raise ValueError("Only disabled declarations are accepted.")
    policy = fields(root["policy"], {"cost_policy", "grace_seconds", "inventory_max_age_seconds"})
    integer(policy["grace_seconds"], 0, 3600)
    integer(policy["inventory_max_age_seconds"], 30, 900)
    costs = fields(
        policy["cost_policy"],
        {"hourly_rate_microusd", "per_preview_cap_microusd", "fleet_cap_microusd"},
    )
    rates = fields(costs["hourly_rate_microusd"], {"small", "medium"})
    for value in [*rates.values(), costs["per_preview_cap_microusd"], costs["fleet_cap_microusd"]]:
        integer(value, 1, 1000000000)
    policy["cost_policy"] = {**costs, "hourly_rate_microusd": rates}
    rows = root["environments"]
    if not isinstance(rows, dict) or len(rows) > 10:
        raise ValueError("Invalid declared environment set.")
    snapshot = None if root["as_of"] is None else timestamp(root["as_of"])
    if rows and snapshot is None:
        raise ValueError("A declaration time is required.")
    targets: dict[str, Data] = {}
    for key, source_row in rows.items():
        row = fields(
            source_row,
            {
                "preview_id",
                "namespace",
                "project",
                "change_id",
                "revision",
                "created_at",
                "ttl_minutes",
                "expires_at",
                "size",
            },
        )
        project = alias(row["project"])
        change = integer(row["change_id"], 1, 999999)
        expected = f"{scope}-{project}-pr-{change}"
        if (
            len(project) > 20
            or row["namespace"] != scope
            or key != expected
            or row["preview_id"] != expected
        ):
            raise ValueError("Declared identity and namespace must match.")
        revision(row["revision"])
        created, expires = (
            timestamp(row["created_at"]),
            timestamp(row["expires_at"], bounded_year=False),
        )
        ttl = integer(row["ttl_minutes"], 5, 4320)
        if snapshot is None or created > snapshot or expires != created + timedelta(minutes=ttl):
            raise ValueError("Creation and expiry binding is invalid.")
        if not isinstance(row["size"], str) or row["size"] not in rates:
            raise ValueError("Unknown capacity profile.")
        targets[expected] = row
    return snapshot, scope, policy, targets


def inventory(
    source: object, targets: dict[str, Data], current: datetime
) -> tuple[datetime, dict[str, Data]]:
    root = fields(source, {"version", "classification", "snapshot_at", "records"})
    integer(root["version"], 1, 1)
    if (
        root["classification"] != "synthetic"
        or not isinstance(root["records"], list)
        or len(root["records"]) > 10
    ):
        raise ValueError("Only bounded synthetic inventory is accepted.")
    snapshot = timestamp(root["snapshot_at"])
    if snapshot > current:
        raise ValueError("Inventory cannot come from the future.")
    result: dict[str, Data] = {}
    resources: set[str] = set()
    for item in root["records"]:
        row = fields(
            item,
            {
                "preview_id",
                "namespace",
                "revision",
                "created_at",
                "observed_at",
                "resource_alias",
                "protected",
            },
        )
        identifier = row["preview_id"]
        if not isinstance(identifier, str) or identifier not in targets or identifier in result:
            raise ValueError("Inventory targets must be configured and unique.")
        alias(row["namespace"])
        revision(row["revision"])
        resource = alias(row["resource_alias"])
        if not resource.startswith("synthetic-") or resource in resources:
            raise ValueError("Synthetic resource aliases must have unique ownership.")
        if type(row["protected"]) is not bool:
            raise ValueError("Protection flag must be boolean.")
        created, observed = timestamp(row["created_at"]), timestamp(row["observed_at"])
        if not created <= observed <= snapshot:
            raise ValueError("Invalid inventory observation window.")
        result[identifier] = row
        resources.add(resource)
    return snapshot, result


def evaluate(source: object, inventory_source: object, *, namespace: object, as_of: object) -> Data:
    snapshot, scope, policy, targets = declaration(source)
    current = timestamp(as_of)
    if alias(namespace) != scope or (snapshot is not None and current < snapshot):
        raise ValueError("Scope or decision time does not match the declaration.")
    inventory_time, observed = inventory(inventory_source, targets, current)
    costs = policy["cost_policy"]
    estimates = {
        identifier: (costs["hourly_rate_microusd"][row["size"]] * row["ttl_minutes"] + 59) // 60
        for identifier, row in targets.items()
    }
    fleet_estimate = sum(estimates.values())
    fleet_review = fleet_estimate >= costs["fleet_cap_microusd"]
    grace = timedelta(seconds=policy["grace_seconds"])
    freshness = timedelta(seconds=policy["inventory_max_age_seconds"])
    decisions = []
    incomplete = False
    protected_due = False
    for identifier, row in sorted(targets.items()):
        created = timestamp(row["created_at"])
        expires = timestamp(row["expires_at"], bounded_year=False)
        cap_reached = estimates[identifier] >= costs["per_preview_cap_microusd"]
        triggered = [
            reason
            for reason, condition in [
                ("expiry", current >= expires),
                ("projected_cap", cap_reached),
            ]
            if condition
        ]
        ready = [
            reason
            for reason, condition in [
                ("expiry", current >= expires + grace),
                ("projected_cap", cap_reached and current >= created + grace),
            ]
            if condition
        ]
        evidence = observed.get(identifier)
        resource = None
        if evidence is None:
            decision = "blocked_inventory_missing"
        elif any(
            evidence[field] != row[field] for field in ("namespace", "revision", "created_at")
        ):
            decision = "blocked_inventory_context"
        elif (
            current - inventory_time >= freshness
            or current - timestamp(evidence["observed_at"]) >= freshness
        ):
            decision = "blocked_inventory_stale"
        else:
            resource = evidence["resource_alias"]
            if evidence["protected"]:
                decision = "keep_protected"
                protected_due = protected_due or bool(triggered)
            elif ready:
                decision = "would_reap"
            elif triggered:
                decision = "wait_grace"
            else:
                decision = "keep_active"
        incomplete = incomplete or decision.startswith("blocked_")
        decisions.append(
            {
                "preview_id": identifier,
                "namespace": scope,
                "revision": row["revision"],
                "resource_alias": resource,
                "expires_at": row["expires_at"],
                "expiry_grace_deadline": (expires + grace).isoformat(),
                "projected_cap_grace_deadline": (created + grace).isoformat(),
                "estimated_lifetime_microusd": estimates[identifier],
                "triggered_reasons": triggered,
                "ready_reasons": ready,
                "decision": decision,
                "execution_enabled": False,
            }
        )
    if incomplete:
        for row in decisions:
            if row["decision"] == "would_reap":
                row["decision"] = "blocked_incomplete_inventory"
    proposals = [row["preview_id"] for row in decisions if row["decision"] == "would_reap"]
    status = (
        "blocked"
        if incomplete
        else ("review_required" if fleet_review or protected_due else "planned")
    )
    return {
        "version": 1,
        "mode": "dry_run_only",
        "namespace": scope,
        "as_of": current.isoformat(),
        "decision_status": status,
        "decisions": decisions,
        "would_reap_ids": proposals,
        "fleet_estimate_microusd": fleet_estimate,
        "fleet_at_or_above_cap": fleet_review,
        "currency_unit": "micro_usd",
        "costs_observed": False,
        "inventory_authenticated": False,
        "deletions_performed": 0,
        "execution_enabled": False,
    }
