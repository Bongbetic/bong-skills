# Stdlib adapter for non-JSON runners

Load this file only when wiring a Playwright or other non-JSON runner into `checks.e2e`, as `references/readiness.md` says. The adapter prints the JSON report that `checks.e2e` must produce.

```python
import json, subprocess
r = subprocess.run(["./node_modules/.bin/playwright", "test", "--reporter=json"], capture_output=True, text=True)
d = json.loads(r.stdout or "{}")
c = {s["title"]: "pass" if s["ok"] else "fail" for f in d.get("suites", []) for s in f.get("specs", [])}
print(json.dumps({"complete": r.returncode == 0 and bool(c) and all(v == "pass" for v in c.values()), "cases": c}))
```
