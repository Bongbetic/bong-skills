# Release gate schema

Local delivery never authorizes a deployment. The operator uses the project's existing release tools. The controller records a proposal, reported approval and a matching external receipt for each step. It does not contact infrastructure, authenticate an operator or provide continuous monitoring.

## Release gate in the parent plan

Supply a local build command, new relative artifact file, operating instructions, step instructions and signal limits. Adapt this example to the project. Use named environments, real runbook sections, approved thresholds and a specific known-good release. Include feature flags, configuration differences and stop conditions. For irreversible migrations, obtain separate explicit approval for a tested recovery strategy before proceeding.

```json
{
  "command": "python3 tools/package.py",
  "artifact": "dist/service.tar",
  "operations": {
    "owner": "Service on-call",
    "previous": "service-41",
    "configuration": "Compare staging and production settings using RUNBOOK.md section 2",
    "dependencies": "Check queue and database compatibility",
    "migration": "Expand schema before rollout and defer column removal",
    "recovery": "Restore the verified backup following ROLLBACK.md",
    "rollback_trigger": "Halt on error threshold breach or failed health check",
    "alerts": "Page service on-call, escalate to incident lead",
    "privacy": "Exclude credentials and personal data from logs and traces",
    "maintenance": "Service owner reviews dependencies monthly",
    "backups": "Daily backup, quarterly restore drill",
    "incident": "Follow INCIDENTS.md and record recovery evidence",
    "slo": "Successful checkouts above 99 percent"
  },
  "steps": {
    "staging": "Deploy frozen artifact to staging and smoke test",
    "rehearse": "Restore service-41 in staging, check integrity and redeploy candidate",
    "canary": "After backup deploy to five percent of production",
    "promote": "Expand to remaining production instances after a healthy observation window",
    "verify": "Check production journeys, traces and alert routing",
    "monitor": "Check production signals and maintenance calendar",
    "rollback": "Restore service-41 in production and verify recovery"
  },
  "signals": {
    "error_pct": {"unit": "percent", "direction": "max", "limit": 1}
  }
}
```

The controller compares two local builds, retains the matching artifact outside the checkout and binds its digest to the reviewed commit. A branch or draft pull request is not evidence that a deployment occurred.

## Required receipt checks by step

- `staging`: `configuration`, `migration`, `health`, `smoke`
- `rehearse`: `restore`, `data_integrity`, `redeploy`, `health`
- `canary`: `backup`, `health`, `smoke`
- `promote`: `health`, `smoke`
- `verify`: `health`, `alerts`, `logs`, `traces`, `business`
- `monitor`: `health`, `alerts`, `maintenance`
- `rollback`: `restore`, `data_integrity`, `health`, `smoke`

Every receipt copies `request`, `step`, `commit`, and `artifact` from the pending request, sets boolean `passed`, a short non-secret `evidence` reference, `checks` mapping every required name to a boolean, and `metrics` mapping every approved signal name to a finite number in approved units.

## Monitoring & follow-up

Connect monitoring to existing dashboards, logs, metrics, traces and paging. Review user journeys, error rates and latency over the approved window. Record maintenance owners, deadlines, restore drills and incident follow-up. A monitoring receipt is a point-in-time report.
