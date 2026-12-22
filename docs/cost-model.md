# Cost model and cleanup review

Run examples from the repository root after the [quick start](../README.md#quick-start).
No live price, billing, resource inventory or spend enforcement is connected.
The raw local declarations and synthetic evidence are caller-controlled assertions.

## Cost review and cleanup dry runs

`budgets.tf` calculates **declared full-lifetime estimates**, using ceiling division
of profile hourly rate times TTL minutes by 60. Amounts use integer micro-USD
(1,000,000 units = USD 1). The default example rates are 10,000 for small and 20,000
for medium per hour; per-preview cap is 500,000 and fleet cap is 2,000,000. These are
fictional example policy values, not cloud prices, quotes, billing data or enforced
spend limits. All configured requests count, including expired declarations.
`budget_plan` reports raw policy, estimates and at-or-above-cap flags, while
`costs_observed` and execution remain false.

`reaper.tf` exports raw `reaper_plan` bindings for the local evaluator. Review caps
and hourly rates are integer 1..1,000,000,000 micro-USD. `cost_policy` is a complete
object with `hourly_rate_microusd` (`small`, `medium`), `per_preview_cap_microusd`
and `fleet_cap_microusd`. The evaluator recomputes estimates rather than accepting
an edited estimate/cap flag. Fleet equality requires review; a fleet breach alone
does not select arbitrary cleanup targets.

`reaper_grace_seconds` is integer 0..3600 (default 300). Expiry-triggered cleanup
becomes a dry-run candidate at **expires_at + grace**. A projected per-preview cap
breach uses **created_at + grace**, because the full-lifetime projection is already
known from the request; this is not an observed-spend breach timer. Changing a
rate or cap later does not start a new grace period; the deadline remains anchored
to creation. Equality at
both cap and grace thresholds is included. Before the deadline, the decision is
`wait_grace`; an active request with no trigger is `keep_active`.

Synthetic inventory has exactly version 1, `classification = "synthetic"`,
`snapshot_at` and a list of at most ten records. Each record has exactly preview_id,
namespace, full revision, original created_at, observed_at, resource_alias and a
boolean protected flag. Resource aliases must begin `synthetic-` and use canonical
aliases of at most 32 characters. IDs must be configured and unique, and resource
aliases cannot belong to two previews. No real resource identifier belongs here.
Observation time must be between the record's creation and snapshot; a future
snapshot is invalid. `inventory_max_age_seconds` is integer 30..900 (default 300):
both snapshot and observation expire at equality. Rebuilding a snapshot cannot
refresh an old observation.

The planner requires exact namespace, revision and creation bindings. Missing,
stale or mismatched evidence blocks all cleanup proposals. Protected resources
are always `keep_protected`; a due protected request requires review. The source
classification and tags are caller assertions, not authenticated inventory. There
is no cloud discovery, billing lookup, scheduler, Lambda deployment, role, SDK or
executor. The Lambda-shaped adapter accepts only the same explicit local inputs.

Run the synthetic example at its exact expiry-plus-grace deadline:

```sh
mkdir -p reports
terraform plan -input=false -refresh=false \
  -var-file=examples/preview.tfvars.json -out=reports/reaper.tfplan
terraform show -json reports/reaper.tfplan > reports/reaper-terraform.json
python3 -c 'import json; from pathlib import Path; p=json.loads(Path("reports/reaper-terraform.json").read_text()); print(json.dumps(p["planned_values"]["outputs"]["reaper_plan"]["value"]))' > reports/reaper-plan.json
python3 -m reaper.lambda --plan reports/reaper-plan.json \
  --inventory examples/reaper-inventory.json --namespace preview \
  --as-of 2026-01-02T11:05:00Z
```

Expect `would_reap_ids` to contain the example
preview, with `decision_status = "planned"`, `deletions_performed = 0`,
`inventory_authenticated = false` and `execution_enabled = false`. This is a
proposal report, not evidence of deletion. Decisions and lists are deterministic.

CLI exit 0 means a valid complete dry run (keep, wait or proposed cleanup); 1 means
blocked evidence or required fleet/protection review; 2 means invalid input with
generic stderr and no JSON. The adapter `lambda_handler` is also pure and performs
no side effects. It is not configured as a deployed handler. Changing caller-owned
policy/timestamps can change conclusions: there is no immutable first-seen breach,
trusted inventory, spend enforcement, approval verification or cleanup journal.

## Model limits and interpretation

For an estimate E, hourly rate R and integer TTL T minutes:
`E = ceil(R * T / 60)`. The Python dry run uses `(R * T + 59) // 60` and native
Terraform uses `ceil`; tests compare both at tiny and large amounts. The default
small one-hour request estimates 10,000 micro-USD (USD 0.01), solely because of
the example input rate. It is not a price quotation or a bill.

A fleet-review report can retain independently eligible expiry/per-preview-cap
proposals, but fleet breach alone does not create proposals. Missing/stale/context-
mismatched inventory suppresses every proposal. A protected due target requires
review even if other inventory is complete. Report status is not operational
approval, and no decision changes a resource, balance or account.

The full requested lifetime is counted for every declared request, including
expired ones. This is not elapsed usage, actual fleet inventory, a monthly budget,
a regional price model, a savings estimate or a guarantee about cost after expiry.
An external implementation would need trusted inventory/prices, approved scope,
first-seen event records, operation-level authorization and verified outcomes.
Those systems are absent here; no cloud credentials are required.

See [the lifecycle reference](lifecycle.md) for input, time, seed and DNS contracts,
and [the validation strategy](../tests/README.md) for exact tested boundaries.
