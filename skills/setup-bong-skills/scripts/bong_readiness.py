"""v10.2 plan checks, candidate evidence and operator-reported release steps."""
from __future__ import annotations

from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import posixpath
import re
import secrets
import shlex
import statistics
import subprocess
import sys
import tempfile

import bong_contract
import bong_tracker
from bong_build_checks import blob, check_problem, clean_checkout, git, quiet, run_check, sha, CHECK_TIMEOUT_S

SUITES = {"integration", "e2e", "regression", "security"}
FULL_TESTS = "full-tests"  # regression only: the plan's Full tests: line is the gate, so it needs no JSON adapter.
_INTERPRETERS = {"python", "python3", "node", "sh", "bash", "ruby", "perl"}
_SCRIPT_SUFFIXES = (".py", ".js", ".mjs", ".cjs", ".ts", ".sh", ".rb", ".pl")
_INSTALLED_DIRS = ("node_modules/", ".venv/", "venv/")  # Made by a Setup command, so they are not expected in HEAD.
_FENCE_RE = re.compile(r"(?m)^[ \t]*```[ \t]*(?:json)?[ \t]*$\n(.*?)^[ \t]*```[ \t]*$", re.S)
VERIFICATION_GATES = SUITES | {"performance"}
GATES = VERIFICATION_GATES | {"release"}
_EVIDENCE_SECRET_RE = re.compile(
    r"(?:-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,}|"
    r"AKIA[0-9A-Z]{16}|\bsk-[A-Za-z0-9_-]{20,}|(?:postgres(?:ql)?|mysql|redis|mongodb)://[^/\s:@]+:[^/\s@]+@|"
    r"\b(?:Bearer\s+\S+|(?:token|password|secret|api[_-]?key)\s*=\s*\S+))",
    re.I,
)
STEPS = ("staging", "rehearse", "canary", "promote", "verify", "monitor", "rollback")
OPS = {"owner", "previous", "configuration", "migration", "recovery", "rollback_trigger", "alerts",
       "privacy", "maintenance", "backups", "incident", "dependencies", "slo"}
PROOFS = {
    "staging": {"configuration", "migration", "health", "smoke"},
    "rehearse": {"restore", "data_integrity", "redeploy", "health"},
    "canary": {"backup", "health", "smoke"},
    "promote": {"health", "smoke"},
    "verify": {"health", "alerts", "logs", "traces", "business"},
    "monitor": {"health", "alerts", "maintenance"},
    "rollback": {"restore", "data_integrity", "health", "smoke"},
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def decode(text):
    def unique(pairs):
        out = dict(pairs)
        require(len(out) == len(pairs), "duplicate JSON key")
        return out
    try:
        obj = json.loads(text, object_pairs_hook=unique)
        json.dumps(obj, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except RecursionError:
        raise ValueError("JSON nesting limit exceeded") from None
    require(isinstance(obj, dict), "expected a JSON object")
    return obj


def words(value):
    return isinstance(value, str) and value.strip().lower() not in {
        "", "todo", "tbd", "none", "n/a", "...", "pending", "unknown"} and not re.search(r"<[^>]+>", value)


def number(value):
    return type(value) in (float, int) and abs(value) < 1e100 and math.isfinite(value)


def fields(obj, names, label):
    require(isinstance(obj, dict) and set(obj) == names, f"{label} requires exactly {', '.join(sorted(names))}")


def limits(budgets, perf=False):
    require(isinstance(budgets, dict) and budgets, "provide measurable budgets")
    for name, spec in budgets.items():
        require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", name), "invalid metric name")
        fields(spec, {"unit", "direction", "limit"} | ({"regression_pct"} if perf else set()), name)
        require(words(spec["unit"]) and spec["direction"] in ("min", "max") and number(spec["limit"]),
                f"invalid limit for {name}")
        if perf:
            require(number(spec["regression_pct"]) and spec["regression_pct"] >= 0, "invalid regression budget")


def readiness_json(raw):
    """The configuration of a Readiness section: its one ```json block. HTML comments, blank lines and other text
    around the block are ignored. Two blocks are refused, because only one can be the configuration."""
    text = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    blocks = _FENCE_RE.findall(text + "\n")
    require(len(blocks) <= 1, "use exactly one ```json block in ## Readiness")
    return blocks[0].strip() if blocks else text.strip()


def _git_ignored(root: Path, path: str) -> bool:
    """True when git ignores the path, as it does for build output."""
    proc = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "--", path], capture_output=True, check=False)
    return proc.returncode == 0


def local_script(line):
    """The relative path of the local script a command runs: './path', or an interpreter then a path. None when the
    command does not clearly name a file (for example `npm test`, `python3 -m pytest` or `node --test`)."""
    try:
        words = shlex.split(line)
    except ValueError:
        return None
    if not words:
        return None
    if words[0].startswith("./"):
        candidate = words[0]
    elif words[0].rsplit("/", 1)[-1] in _INTERPRETERS and len(words) > 1:
        candidate = words[1]
    else:
        return None
    if candidate.startswith("-") or candidate.startswith("/") or ".." in candidate.split("/"):
        return None
    if words[0].startswith("./") or "/" in candidate or candidate.endswith(_SCRIPT_SUFFIXES):
        return posixpath.normpath(candidate.removeprefix("./"))
    return None


def _touch_allows(selector, path):
    try:
        return bong_contract.selector_matches(selector if ":" in selector else "literal:" + selector, path)
    except ValueError:
        return False


def case_problem(reported, expected):
    """Why reported cases differ from the expected ones: the unexpected and the missing names, capped and made printable."""
    def safe(name):
        return re.sub(r"[^\w .:/\[\]()-]", "?", str(name))[:80]

    def listed(names):
        shown = ", ".join(safe(n) for n in names[:8]) or "none"
        return shown + (f" and {len(names) - 8} more" if len(names) > 8 else "")
    unexpected, missing = sorted(set(reported) - expected), sorted(expected - set(reported))
    return f"reported cases differ from the expected cases. Unexpected: {listed(unexpected)}. Missing: {listed(missing)}."


def parse(text, tickets, root, head):
    visible = bong_tracker._masked_lines(text.splitlines())
    setup_declared = bool(re.search(r"(?m)^Setup:\s*\S", text))
    headings = [i for i, line in enumerate(visible)
                if re.match(r"^\s*(?:#{2,}\s*|\*\*)readiness(?:\*\*)?\s*:?\s*$", line, re.I)]
    e2e_headers = [x for x in visible if re.match(r"^\s*(?:#+\s+|\*\*)End-to-End Verification\b", x, re.I)]
    if not headings:
        require(not e2e_headers, "map End-to-End Verification to an e2e suite in ## Readiness")
        return None
    require(len(headings) == 1 and visible[headings[0]].rstrip() == "## Readiness"
            and not any(bong_tracker.TICKET_HEADING_RE.match(x) for x in visible[:headings[0]]),
            "use one ## Readiness section before tickets")
    require(not any(re.match(r"^\s*#+\s+Tickets\s*$", line, re.I) for line in visible[:headings[0]]),
            "place ## Readiness before ## Tickets")
    raw = bong_tracker._section(text, "Readiness")
    config = decode(readiness_json(raw))
    fields(config, {"risk", "reason", "checks", "omit"}, "Readiness")
    risk, checks, omit = config["risk"], config["checks"], config["omit"]
    require(risk in ("small", "standard", "critical") and words(config["reason"]), "give a risk and rationale")
    if omit == "auto":
        require(risk == "small", "omit: 'auto' is only allowed for risk: small")
        omit = {g: "Auto-omitted for isolated low-risk change" for g in sorted(GATES - set(checks))}
        config["omit"] = omit
    require(isinstance(checks, dict) and isinstance(omit, dict) and not set(checks).intersection(omit)
            and set(checks) | set(omit) == GATES and all(words(v) for v in omit.values()),
            "cover each gate once with a check or explicit omission rationale")
    if risk == "critical":
        require(VERIFICATION_GATES <= set(checks),
                "critical plans require all verification gates (regression, integration, e2e, security, performance); "
                "only release may be omitted with an explicit reason")
    if risk != "small":
        require("regression" in checks, "standard and critical plans require regression")
    if any("security" in t.get("review_depth", "").lower() for t in tickets):
        require("security" in checks, "security review requires a security check")
    if "release" in checks:
        require({"regression", "security", "e2e"} <= checks.keys(), "release needs regression, security and e2e")
    if risk == "critical":
        require(any(t.get("method", "tdd") != "inspection" for t in tickets),
                "critical changes need executable ticket checks")
    e2e = bong_tracker.plan_e2e_command(text)
    if e2e_headers:
        require(len(e2e_headers) == 1 and e2e and "e2e" in checks and isinstance(checks["e2e"], dict)
                and checks["e2e"].get("command") == e2e, "End-to-End Verification must match the e2e command")
    ids = {c["id"] for t in tickets for c in t["criteria"]}
    covered = set()
    for name, gate in checks.items():
        if gate == FULL_TESTS:
            require(name == "regression", "only the regression check may be \"full-tests\"")
            require(len(bong_tracker.plan_full_tests(text)) == 1,
                    "regression \"full-tests\" needs exactly one Full tests: line in the plan header")
            covered.update(ids)
            continue
        keys = ({"command", "cases"} if name in SUITES else {"command", "budgets"} if name == "performance"
                else {"command", "artifact", "operations", "steps", "signals"})
        fields(gate, keys, name)
        line = gate["command"]
        require(words(line) and "\x00" not in line and "\n" not in line and not check_problem(root, head, line, installed=False),
                f"{name} needs one plain local command")
        script = local_script(line)
        if script and not script.startswith(_INSTALLED_DIRS):
            tracked = bool(head and blob(root, head, script))
            listed = any(_touch_allows(sel, script) for t in tickets for sel in t.get("touches", []))
            # A script the plan's Setup command builds is absent until setup runs, or git ignores it as build output.
            built = setup_declared and (not (root / script).exists() or _git_ignored(root, script))
            require(tracked or listed or built, f"{name} runs {script}, which is neither tracked in HEAD nor listed in any "
                    "ticket's Touches, nor built by the plan's Setup command. Commit the script, or list it in a ticket's "
                    "Touches.")
        if name in SUITES:
            cases = gate["cases"]
            require(isinstance(cases, dict) and cases, f"{name} needs expected cases")
            for case, links in cases.items():
                require(words(case) and isinstance(links, list) and links and all(
                    isinstance(cid, str) and cid in ids for cid in links), f"{name} needs valid criterion IDs")
                covered.update(links)
        elif name == "performance":
            limits(gate["budgets"], True)
        else:
            limits(gate["signals"])
            fields(gate["operations"], OPS, "operations")
            fields(gate["steps"], set(STEPS), "steps")
            require(all(words(x) for x in [*gate["operations"].values(), *gate["steps"].values()]),
                    "complete every operational and deployment instruction")
            artifact = gate["artifact"]
            require(words(artifact) and not Path(artifact).is_absolute() and ".." not in Path(artifact).parts,
                    "artifact must be relative to the build checkout")
    if checks.keys() & SUITES:
        require(ids <= covered, "unmapped criteria: " + ", ".join(sorted(ids - covered)))
    return config


def compare(budgets, values, baseline=None):
    fields(values, set(budgets), "metrics")
    if baseline is not None:
        fields(baseline, set(budgets), "baseline")
    result = {}
    for key, spec in budgets.items():
        sign = 1 if spec["direction"] == "max" else -1
        if baseline is None:
            actual = values[key]
            require(number(actual), f"{key} needs a finite measurement")
            result[key] = actual
        else:
            a, b = baseline[key], values[key]
            require(isinstance(a, list) and isinstance(b, list) and len(a) == len(b) >= 3
                    and all(number(x) and x >= 0 for x in a + b), f"{key} needs equal samples, at least three each")
            # Compare decimal inputs exactly at inclusive limits, including even-sized samples.
            base, actual = (statistics.median(Fraction(str(x)) for x in samples) for samples in (a, b))
            require(sign * (actual - base) * 100 <= base * Fraction(str(spec["regression_pct"])),
                    f"{key} regression exceeds budget")
            result[key] = {"baseline": float(base), "candidate": float(actual), "n": len(b),
                           "baseline_sd": statistics.pstdev(a), "candidate_sd": statistics.pstdev(b)}
        require(sign * (Fraction(str(actual)) - Fraction(str(spec["limit"]))) <= 0, f"{key} outside approved limit")
    return result


def digest_file(path, copy=None):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            if copy is not None:
                copy.write(chunk)
    return digest.hexdigest()


def artifact_matches(path, digest):
    return not path.is_symlink() and path.is_file() and digest_file(path) == digest


def execute(root, revision, setup, gate, build=False, copy=None):
    """No raw command output is copied to status, errors or the evidence store."""
    with clean_checkout(root, revision) as (_, checkout):
        if setup:
            require(run_check(checkout, setup)["passed"], "setup failed")
        if build:
            artifact = checkout / gate["artifact"]
            require(not artifact.exists() and not artifact.is_symlink(), "build output must be new")
        try:
            proc = quiet(shlex.split(gate["command"]), checkout, timeout=CHECK_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError("check unavailable or timed out") from None
        require(proc.returncode == 0, f"check exited {proc.returncode}")
        require(git(checkout, "rev-parse", "HEAD") == revision and not git(checkout, "diff", "--name-only", "HEAD"),
                "check changed the candidate")
        if build:
            require(artifact.is_file() and not artifact.is_symlink() and artifact.resolve().is_relative_to(checkout)
                    and artifact.stat().st_size, "missing or unsafe build output")
            return digest_file(artifact, copy)
        try:
            return decode(proc.stdout)
        except (ValueError, RecursionError):
            raise ValueError("missing or invalid JSON report") from None


def suite(root, revision, setup, gate):
    report = execute(root, revision, setup, gate)
    fields(report, {"cases", "complete"}, "suite")
    require(isinstance(report["cases"], dict), "cases must be a JSON object")
    require(set(report["cases"]) == set(gate["cases"]), case_problem(report["cases"], set(gate["cases"])))
    require(report["complete"] is True and all(v == "pass" for v in report["cases"].values()),
            "failed, skipped or incomplete suite")
    return {"passed": len(report["cases"]), "digest": sha(report), "commit": revision, "label": "observed"}


def verify(root, plan, head, home, reused=None):
    checks = plan["readiness"]["checks"]
    results = {}
    for name in sorted(checks, key=lambda k: (k == "release", k)):
        gate = checks[name]
        try:
            if gate == FULL_TESTS:  # Passed by Bong's own full-suite run on this commit; no second run.
                record = (reused or {}).get("full_tests") or {}
                require(record.get("commit") == head and record.get("passed") is True,
                        "the full test suite has not passed on this commit")
                results[name] = {"command": record["command"], "passed": True, "commit": head, "label": "observed"}
                continue
            if name == "integration" and reused and reused.get("integration", {}).get("commit") == head:
                results[name] = reused["integration"]
                continue
            if name == "release":
                digest = execute(root, head, plan["setup"], gate, True)
                with tempfile.TemporaryDirectory(dir=home) as tmp:
                    path = Path(tmp) / "product"
                    with path.open("wb") as stream:
                        require(digest == execute(root, head, plan["setup"], gate, True, stream), "builds differ")
                    path.chmod(0o400)
                    path.replace(home / f"artifact-{digest}")
                results[name] = {"sha256": digest}
                continue
            if name in SUITES:
                results[name] = suite(root, head, plan["setup"], gate)
            else:
                report = execute(root, head, plan["setup"], gate)
                before = execute(root, plan["base"], plan["setup"], gate)
                for record in (before, report):
                    fields(record, {"environment", "workload", "metrics"}, "performance")
                require(all(words(report[k]) and before[k] == report[k] for k in ("environment", "workload")),
                        "benchmark environment or workload changed")
                results[name] = {"metrics": compare(gate["budgets"], report["metrics"], before["metrics"]),
                                 "baseline": plan["base"], "digest": sha([before, report])}
        except (ValueError, OSError, RuntimeError) as exc:
            raise ValueError(f"{name}: {exc}") from None
    return {"commit": head, "revision": plan["revision"], "label": "observed", "checks": results}


def state(plan, merged):
    if not plan.get("readiness"):
        return "legacy"
    if plan.get("replaced_by"):
        return "REPLACED"
    if not merged:
        return "PLANNED"
    if not plan.get("verification"):
        return "IMPLEMENTED"
    if plan.get("finish", {}).get("stage") not in ("passed", "delivered"):
        return "VERIFIED"
    if "release" not in plan["readiness"]["checks"]:
        return "REVIEWED"
    return plan.get("rollout", {}).get("state", "RELEASE_READY")


def runbook(plan, folder):
    """Materialize the approved operations handoff outside the target checkout."""
    gate = plan["readiness"]["checks"]["release"]
    proof = plan["verification"]
    path = folder / f"release-{plan['number']}-{proof['commit']}.md"
    lines = [f"# Release {proof['commit']}", "", f"Plan revision {plan['revision']}",
             f"Artifact SHA-256 {proof['checks']['release']['sha256']}", "", "## Operations"]
    lines += [f"- {key} — {value}" for key, value in sorted(gate["operations"].items())]
    lines += ["", "## Procedure"] + [f"- {step} — {gate['steps'][step]}" for step in STEPS]
    lines += ["", "## Signals"] + [f"- {key} — {b['direction']} {b['limit']} {b['unit']}"
                                   for key, b in gate["signals"].items()]
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as stream:
        stream.write("\n".join(lines) + "\n")
    Path(stream.name).replace(path)
    return str(path)


def action(plan, step):
    gate = plan["readiness"]["checks"]["release"]
    rollout = plan.get("rollout", {})
    last = rollout.get("last")
    if step == "rollback":
        require(last in ("canary", "promote", "verify", "monitor") or rollout.get("failed") in
                ("canary", "promote", "verify", "monitor", "rollback"), "no production exposure recorded")
    elif rollout.get("failed") in ("staging", "rehearse"):
        require(step == rollout["failed"], "repeat only the failed staging step after remediation")
    else:
        require(not rollout.get("failed"), "resolve the failed rollout before advancing")
        expected = {None: "staging", "staging": "rehearse", "rehearse": "canary", "canary": "promote",
                    "promote": "verify", "verify": "monitor", "monitor": "monitor"}.get(last)
        require(step == expected, f"next step is {expected or 'a new release'}")
    proof = plan["verification"]
    return {"spec": plan["number"], "commit": proof["commit"], "revision": plan["revision"],
            "artifact": proof["checks"]["release"]["sha256"], "previous": gate["operations"]["previous"],
            "step": step, "instruction": gate["steps"][step], "required": sorted(PROOFS[step]),
            "sequence": len(rollout.get("history", [])) + 1}


def receipt(plan, data, timestamp):
    rollout = plan["rollout"]
    request = rollout["pending"]
    step = request["step"]
    fields(data, {"request", "commit", "artifact", "step", "passed", "checks", "metrics", "evidence"}, "receipt")
    require(all(data[k] == request[k] for k in ("request", "commit", "artifact", "step")),
            "receipt does not match the pending request")
    require(type(data["passed"]) is bool and words(data["evidence"]), "give a verdict and an evidence reference")
    require(
        re.fullmatch(r"[\w./:?&=#%+@ -]{1,240}", data["evidence"]) and not _EVIDENCE_SECRET_RE.search(data["evidence"]),
        "use a short non-secret evidence reference",
    )
    entry = {**request, "at": timestamp, "evidence": data["evidence"], "digest": sha(data), "label": "reported"}
    try:
        require(data["passed"], "operator reported failure")
        fields(data["checks"], PROOFS[step], "checks")
        require(all(v is True for v in data["checks"].values()), "incomplete checks")
        entry["metrics"] = compare(plan["readiness"]["checks"]["release"]["signals"], data["metrics"])
    except ValueError as exc:
        entry["failure"] = str(exc)
        # Retain only the approved metric names and valid readings for incident follow-up.
        if isinstance(data["metrics"], dict):
            entry["metrics"] = {k: v for k, v in data["metrics"].items()
                                if k in plan["readiness"]["checks"]["release"]["signals"] and number(v)}
        rollout["state"] = "HALTED"
        rollout["failed"] = step
    else:
        rollout.pop("failed", None)
        rollout["last"] = step
        rollout["state"] = {"staging": "STAGED", "rehearse": "REHEARSED", "canary": "CANARY",
                            "promote": "DEPLOYED", "verify": "PRODUCTION_VERIFIED", "monitor": "PRODUCTION_VERIFIED",
                            "rollback": "ROLLED_BACK"}[step]
    rollout.setdefault("history", []).append(entry)
    del rollout["pending"]
    return entry


def release(plan, step, approval, result, timestamp):
    """An approval records a request for the operator. No infrastructure credentials or live calls."""
    rollout = plan.setdefault("rollout", {"state": "RELEASE_READY"})
    if result is not None:
        require(step is None and approval is None and rollout.get("pending"), "submit a result only for a pending request")
        raw_receipt = sys.stdin.buffer.read() if result == "-" else Path(result).read_bytes()
        entry = receipt(plan, decode(raw_receipt), timestamp)
        return {"status": "blocked" if "failure" in entry else "ok", "state": rollout["state"],
                "label": "reported", "step": entry["step"], "failure": entry.get("failure")}
    if rollout.get("pending"):
        require(approval is None and step is None, "reconcile the pending request first")
        return {"status": "ok", "pending": rollout["pending"], "state": rollout["state"]}
    if not step:
        require(approval is None, "name the step before reporting approval")
        return {"status": "ok", "state": rollout["state"], "label": "reported", "last": rollout.get("last"),
                "failed": rollout.get("failed")}
    proposal = action(plan, step)
    if approval is None:
        token = secrets.token_hex(16)
        rollout["preview"] = {"token": token, "digest": sha(proposal)}
        return {"status": "ok", "proposal": proposal, "token": token, "state": rollout["state"]}
    require(rollout.get("preview") == {"token": approval, "digest": sha(proposal)},
            "stale or mismatched action approval")
    del rollout["preview"]
    rollout["pending"] = {**proposal, "approval": "reported", "requested": timestamp,
                          "request": secrets.token_hex(16)}
    return {"status": "ok", "pending": rollout["pending"], "state": rollout["state"]}
