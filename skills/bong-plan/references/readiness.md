# Candidate readiness

Place one JSON object under `## Readiness` before `## Tickets`. Text and HTML comments may surround its one ```json block; two blocks are refused. Show risk, checks, omissions, release choice and criteria mapping before approval. Keep obligations on existing plans unless the user approves a change. Never put secrets, live deploys or infra mutations in checks.

- **`small`**: isolated low-impact work (L2). Supports `"checks": {}, "omit": "auto"` (blocked if touching protected paths in `docs/rules.md` or using deep lenses).
- **`standard`**: ordinary features. Requires `regression`; other gates may be omitted with a concrete reason.
- **`critical`**: auth, money, migrations, irreversible data, or major outage risk. **Requires all 5 verification gates** (`regression`, `integration`, `e2e`, `security`, `performance`). Only **`release`** may be omitted, with the user's explicit reason, for branch/PR delivery.

Example (`standard`):

```json
{
  "risk": "standard",
  "reason": "Public library API, delivered by PR",
  "checks": {
    "regression": {"command": "python3 tools/report.py regression", "cases": {"arithmetic": ["AC-1"]}},
    "integration": {"command": "python3 tools/report.py integration", "cases": {"consumer": ["AC-1"]}}
  },
  "omit": {
    "e2e": "No application journey",
    "security": "No sensitive input or permissions",
    "performance": "No latency-sensitive path",
    "release": "User chose branch/PR delivery (no release pipeline)"
  }
}
```

Each of the 6 gates appears once in `checks` or `omit` (`small` may use `"omit": "auto"`). Security lenses require the `security` suite. Enabling `checks.release` also requires `regression`, `security` and `e2e`. Inspection alone cannot qualify `critical` work. A missing test environment is a blocker, never an omission rationale.

## Executable suites (`integration`, `e2e`, `security`, `regression`)

Supply one plain local command and `cases` mapping case IDs to criterion IDs (covering every criterion across suites). Prefer `"regression": "full-tests"`: no adapter or cases; it needs a `Full tests:` command (not `none`) and a passing full-suite run on the delivered commit. A command naming a local script (`python3 tools/x.py`, `./x.sh`) must be tracked in HEAD or allowed by a ticket's Touches, or lint and accept refuse it, naming the file. A case mismatch lists unexpected and missing names. Commands exit 0 and print **only** JSON to stdout: `{"complete":true,"cases":{"consumer":"pass"}}`. Failed, skipped, empty or incomplete reports block delivery. An existing `End-to-End Verification` section must match `checks.e2e.command`. `integration` runs before moving the last affected ticket and again on the assembled commit.

Playwright and other non-JSON runners are smoke hints only, never wired raw into `checks.e2e`. Wrap them in a stdlib adapter:

```python
import json, subprocess
r = subprocess.run(["./node_modules/.bin/playwright", "test", "--reporter=json"], capture_output=True, text=True)
d = json.loads(r.stdout or "{}")
c = {s["title"]: "pass" if s["ok"] else "fail" for f in d.get("suites", []) for s in f.get("specs", [])}
print(json.dumps({"complete": r.returncode == 0 and bool(c) and all(v == "pass" for v in c.values()), "cases": c}))
```

## Performance

Supply a reproducible local command runnable on base and candidate:
`{"command":"python3 tools/benchmark.py","budgets":{"p95":{"direction":"max","limit":200,"unit":"ms","regression_pct":5}}}`
Stdout JSON: `{"environment":"runner-2","workload":"search-v1","metrics":{"p95":[110,115,112]}}` (≥ 3 equal samples, matched environment and workload; `min` for throughput, `max` for latency/memory).

## Release pipeline (opt-in)

To stage rollouts, include `checks.release` per `bong-release/references/schema.md`; otherwise set `omit.release` with the user's explicit choice so delivery completes at `REVIEWED`.
