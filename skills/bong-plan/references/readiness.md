# Candidate readiness

Place one JSON object under `## Readiness` before `## Tickets`. Show risk, checks, omissions, release-pipeline choice, and criteria mapping before approval. Keep obligations on existing plans unchanged unless the user approves a revision. Never put secrets, live deploys, or infra mutations in checks.

- **`small`**: isolated low-impact work (L2). Supports `"checks": {}, "omit": "auto"` (blocked if touching protected paths in `docs/rules.md` or using deep lenses).
- **`standard`**: ordinary features. Requires `regression`; other gates may be omitted with a concrete reason.
- **`critical`**: auth, money, migrations, irreversible data, or major outage risk. **Requires all 5 verification gates** (`regression`, `integration`, `e2e`, `security`, `performance`). Only **`release`** may be omitted with an explicit user reason when choosing branch/PR delivery without the `bong-release` pipeline.

Example (`standard`, omitting `bong-release`):

```json
{
  "risk": "standard",
  "reason": "Public library API delivered via PR without Bong rollout pipeline",
  "checks": {
    "regression": {"command": "python3 tools/report.py regression", "cases": {"arithmetic": ["AC-1"]}},
    "integration": {"command": "python3 tools/report.py integration", "cases": {"consumer": ["AC-1"]}}
  },
  "omit": {
    "e2e": "No application journey",
    "security": "No sensitive input or permission changes",
    "performance": "No latency-sensitive path",
    "release": "User chose branch/PR delivery after verification (no Bong release pipeline)"
  }
}
```

Each of the 6 gates appears once in `checks` or `omit` (unless `small` uses `"omit": "auto"`). Security review lenses require the `security` suite. Enabling `checks.release` also requires `regression`, `security`, and `e2e`. Inspection alone cannot qualify `critical` work. A missing test environment is a blocker, never an omission rationale.

## Executable suites (`integration`, `e2e`, `security`, `regression`)

Supply one plain local command and `cases` mapping case IDs to criterion IDs (covering every criterion across suites). Commands exit 0 and print **only** JSON to stdout: `{"complete":true,"cases":{"consumer":"pass"}}`. Failed, skipped, empty, or incomplete reports block delivery. An existing `End-to-End Verification` section must match `checks.e2e.command`. `integration` runs before moving the last affected ticket and again on the assembled commit.

Playwright (or other non-JSON test runners) are detected only as smoke hints — never wired raw into `checks.e2e`. Wrap them with a small stdlib adapter:

```python
import json, subprocess, sys
r = subprocess.run(["./node_modules/.bin/playwright", "test", "--reporter=json"], capture_output=True, text=True)
data = json.loads(r.stdout or "{}")
cases = {s["title"]: ("pass" if s["ok"] else "fail") for f in data.get("suites", []) for s in f.get("specs", [])}
ok = r.returncode == 0 and bool(cases) and all(v == "pass" for v in cases.values())
print(json.dumps({"complete": ok, "cases": cases}))
sys.exit(0 if ok else 1)
```

## Performance

Supply a reproducible local command runnable on base and candidate:
`{"command":"python3 tools/benchmark.py","budgets":{"p95":{"direction":"max","limit":200,"unit":"ms","regression_pct":5}}}`
Stdout JSON: `{"environment":"runner-2","workload":"search-v1","metrics":{"p95":[110,115,112]}}` (≥ 3 equal samples, matched environment and workload; `min` for throughput, `max` for latency/memory).

## Release pipeline (opt-in)

To opt into staged rollout handoffs, include `checks.release` per sibling `bong-release` (`bong-release/references/schema.md`); otherwise set `omit.release` with the user's explicit choice so delivery completes at `REVIEWED`.
