# Release gate schema

The release pipeline is opt-in: plans with `omit.release` complete at `REVIEWED` and never use `bong-release`. Local delivery never authorizes a deployment. The operator uses existing release tools; Bong records proposals, reported approvals, and matching receipts without contacting infrastructure or authenticating operators.

## Release gate in the parent plan

Supply a local build command, new relative artifact path, `operations`, `steps`, and `signals` limits (named environments, real runbook refs, approved thresholds, known-good release). Irreversible migrations need separate approval for a tested recovery strategy.

```json
{
  "command": "python3 tools/package.py",
  "artifact": "dist/service.tar",
  "operations": {
    "owner": "Service on-call",
    "previous": "service-41",
    "configuration": "Compare staging/prod per RUNBOOK.md section 2",
    "dependencies": "Check queue and database compatibility",
    "migration": "Expand schema first; defer column removal",
    "recovery": "Restore verified backup per ROLLBACK.md",
    "rollback_trigger": "Halt on signal breach or failed health check",
    "alerts": "Page service on-call; escalate to incident lead",
    "privacy": "Exclude credentials and PII from logs and traces",
    "maintenance": "Owner reviews dependencies monthly",
    "backups": "Daily backup, quarterly restore drill",
    "incident": "Follow INCIDENTS.md and record recovery evidence",
    "slo": "Successful checkouts above 99 percent"
  },
  "steps": {
    "staging": "Deploy frozen artifact to staging and smoke test",
    "rehearse": "Restore service-41 in staging, verify integrity, redeploy candidate",
    "canary": "After backup deploy to 5% of production",
    "promote": "Expand to remaining production instances after healthy window",
    "verify": "Check production journeys, traces, and alert routing",
    "monitor": "Check production signals and maintenance calendar",
    "rollback": "Restore service-41 in production and verify recovery"
  },
  "signals": {
    "error_pct": {"unit": "percent", "direction": "max", "limit": 1}
  }
}
```

The controller runs two clean builds, retains the matching artifact outside the checkout, and binds its SHA-256 to the reviewed commit. If the plan branch is deleted after a human merges the PR/MR, `bong_build.py release` still verifies the pinned commit and frozen artifact integrity (while rejecting if the branch exists and moved).

## Required receipt checks by step

- `staging`: `configuration`, `migration`, `health`, `smoke`
- `rehearse`: `restore`, `data_integrity`, `redeploy`, `health`
- `canary`: `backup`, `health`, `smoke`
- `promote`: `health`, `smoke`
- `verify`: `health`, `alerts`, `logs`, `traces`, `business`
- `monitor`: `health`, `alerts`, `maintenance`
- `rollback`: `restore`, `data_integrity`, `health`, `smoke`

Receipts (via `--result <file>` or `--result -`) copy `request`, `step`, `commit`, and `artifact` from the pending request, set boolean `passed`, a short non-secret `evidence` reference/URL (≤ 240 chars, no credentials or newlines), `checks` mapping every required check to a boolean, and `metrics` mapping every approved signal to a finite number in approved units. A monitoring receipt is a point-in-time report.
