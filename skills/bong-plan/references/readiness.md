# Candidate readiness

For a new plan put one JSON object under `## Readiness` before Tickets. Show the risk, every omission, local commands, criteria mapping and proposed rollout before approval. Keep obligations on existing plans unchanged unless the user approves a revision. Reuse tools and thresholds the project already has. Never put secrets, live deployment commands or infrastructure changes in checks.

Use `small` for isolated low-impact work. Use `standard` for ordinary features. Use `critical` for production-critical work, including sensitive permission changes, money, irreversible data changes or changes with substantial outage risk. A tiny patch can be critical. Ask about unresolved risk. Give a concrete reason for every inapplicable gate. A missing environment is a blocker, never an omission rationale.

Example for a local library with one criterion

```json
{
  "risk": "standard",
  "reason": "Public library API with no service to deploy",
  "checks": {
    "regression": {"command": "python3 tools/report.py regression", "cases": {"arithmetic": ["AC-1"]}},
    "integration": {"command": "python3 tools/report.py integration", "cases": {"consumer": ["AC-1"]}}
  },
  "omit": {
    "e2e": "No application journey",
    "security": "No sensitive input or permission changes",
    "performance": "No change to a latency-sensitive path",
    "release": "Local branch only"
  }
}
```

Each gate appears once in checks or omit. Standard and critical require regression. Critical requires all six. A security review requires the security suite. Release also requires security, regression and E2E. Unit tests and ticket verification still apply. Inspection alone cannot qualify critical work.

## Executable suites

For integration, e2e, security and regression supply one plain local command and expected case IDs mapped to criteria. Cover every criterion across suites. Add tickets to implement missing tests or local reporting adapters. Ensure adapters run the underlying checks, propagate failures, reject missing, incomplete or skipped tests and report actual results. Never synthesize a passing result. Include component boundaries, journeys, error recovery and existing behaviour. For security, include permissions, refusal paths, sensitive-data handling and existing dependency policy checks. Review the evidence independently.

A command exits zero and writes only JSON to stdout, for example `{"complete":true,"cases":{"consumer":"pass"}}`. Case IDs must match exactly. An existing End-to-End Verification section must agree with the e2e command. Integration runs when the last affected ticket merges and again on the assembled commit. All required suites run on that commit. Commands run after Setup in separate clean checkouts with the user's permissions.

## Performance

Use a reproducible local command available on the base and candidate. Example gate

```json
{"command":"python3 tools/benchmark.py","budgets":{"p95":{"direction":"max","limit":200,"unit":"ms","regression_pct":5}}}
```

Return `{"environment":"runner-2","workload":"search-v1","metrics":{"p95":[110,115,112]}}`. Use the approved units. Supply at least three independent samples per metric with equal counts, environment and workload. The controller compares medians against absolute and relative limits and records population standard deviations. Use min for throughput and max for latency or memory. Choose limits with the user. A reviewer checks comparability, units and variance.

## Release

For deployable artifacts also read the sibling `bong-release` skill (`bong-release/references/schema.md`). Resolve operations against existing documents, including migration, recovery, alerts, ownership and maintenance. Use tickets to create or update missing documentation with approval. The controller writes a separate runbook in its records.
