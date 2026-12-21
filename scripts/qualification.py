"""Check candidate identity and reported rehearsal evidence offline. Never runs a rehearsal."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess

if __package__:
    from .measure_tokens import paired_usage
else:
    from measure_tokens import paired_usage

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ("tests/evals/smoke.md", "tests/evals/qualification.md", "docs/plans/token-usage.md",
            "scripts/qualification.py", "scripts/measure_tokens.py")
INSTALL = {"Clean install", "Upgrade from v9", "Upgrade from v10.0.0", "Upgrade from v10.1", "Upgrade from v10.2"}
HARNESSES = {"Copilot delegation": {"copilot", "copilot cli", "github copilot", "github copilot cli"},
             "pi delegation": {"pi"}}
COMPACT = "Compact output and recovery"
SCENARIOS = ("success", "interrupted", "failed", "readiness")
QUALITY = {"decisions", "warnings", "findings", "evidence", "review_independence", "stop_conditions", "final_state"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(obj):
    return digest(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def unique_fields(pairs):
    record = dict(pairs)
    require(len(record) == len(pairs), "duplicate rehearsal field")
    return record


def invalid_number(value):
    raise ValueError("non-finite JSON number")


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique_fields, parse_constant=invalid_number)


def text(value):
    return isinstance(value, str) and not re.fullmatch(r"<.*>", value.strip()) and value.strip().lower() not in {
        "", "unknown", "tbd", "todo", "pending", "...", "n/a", "placeholder"}


def timestamp(value):
    require(text(value), "missing time")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(result.tzinfo is not None and result <= datetime.now(timezone.utc), "use a past time with timezone")
    return result


def git(root, *args):
    proc = subprocess.run(["git", "--no-optional-locks", "--no-replace-objects", *args],
                          cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(proc.returncode == 0, "cannot verify candidate Git checkout")
    return proc.stdout


def package_files(folder, names=None):
    require(folder.is_dir() and not folder.is_symlink(), "expected a regular skills folder")
    files = {}
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if names is not None and rel.parts[0] not in names:
            continue
        require(not path.is_symlink(), "freeze regular skill files only")
        if path.is_dir() or "__pycache__" in rel.parts or path.suffix == ".pyc":
            continue
        require(path.is_file(), "unexpected package entry")
        files[rel.as_posix()] = [digest(path.read_bytes()), bool(path.stat().st_mode & 0o111)]
    return files


def inventory(root=ROOT):
    revision = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    files = package_files(root / "skills")
    names = sorted(Path(k).parent.name for k in files if k.count("/") == 1 and k.endswith("/SKILL.md"))
    require(len(names) == 7, "expected all seven skills")
    docs = {name: (root / name).read_bytes() for name in PROTOCOL}
    cases = re.findall(r"^\*\*(.+?)\.\*\*", docs[PROTOCOL[0]].decode(), re.M)
    require(len(cases) == len(set(cases)) and INSTALL | set(HARNESSES) | {COMPACT} <= set(cases),
            "missing or ambiguous rehearsal names")
    # Compare actual bytes and modes to the commit, including ignored or untracked package files.
    tree = git(root, "ls-tree", "-rz", revision, "--", "skills", *PROTOCOL)
    paths = [*("skills/" + k for k in files), *PROTOCOL]
    ids = git(root, "hash-object", "--no-filters", "--", *paths).splitlines()
    current = {name: (b"100755" if (root / name).stat().st_mode & 0o111 else b"100644", oid)
               for name, oid in zip(paths, ids, strict=True)}
    committed = {}
    for entry in tree.split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            mode, _, oid = meta.split()
            committed[path.decode()] = mode, oid
    frozen = current == committed and all(not (root / k).is_symlink() for k in PROTOCOL)
    return {"revision": revision, "package": fingerprint(files), "skills": names, "cases": cases,
            "protocol": fingerprint({k: digest(v) for k, v in docs.items()}), "frozen": frozen}


def plan_for(manifest, minimum, approver, approved_at):
    require(manifest["frozen"], "package or qualification files differ from HEAD")
    require(type(minimum) is int and 0 < minimum < 100, "approve a whole percentage from 1 through 99")
    require(text(approver), "record who approved the target")
    timestamp(approved_at)
    plan = {**manifest, "min_saving_pct": minimum, "approved_by": approver, "approved_at": approved_at}
    return {**plan, "plan_id": fingerprint(plan)}


def validate_plan(manifest, plan):
    require(isinstance(plan, dict), "expected an approved plan")
    expected = plan_for(manifest, plan.get("min_saving_pct"), plan.get("approved_by"), plan.get("approved_at"))
    require(plan == expected, "plan differs from the approved candidate or threshold")


def usage(runs, plan, recorded):
    """Check three repeats for each scenario and compare total model tokens across all roles."""
    require(isinstance(runs, list) and len(runs) == 24, "expected 24 live runs")
    ids, seen, fixtures, quality, lines = set(), set(), {}, {}, []
    for run in runs:
        require(isinstance(run, dict) and all(text(run.get(k)) for k in ("id", "project", "task")),
                "incomplete usage run")
        require(timestamp(plan["approved_at"]) <= timestamp(run.get("started_at")) <= recorded,
                "measure after approval and before recording")
        scenario, pair, mode = (run.get(k) for k in ("scenario", "pair", "mode"))
        require(scenario in SCENARIOS and type(pair) is int and 1 <= pair <= 3 and mode in ("full", "compact"),
                "invalid scenario, repeat or mode")
        key = scenario, pair, mode
        require(key not in seen and run["id"] not in ids, "duplicate measurement")
        seen.add(key)
        ids.add(run["id"])
        checks = run.get("quality")
        require(isinstance(checks, dict) and set(checks) == QUALITY and all(text(v) for v in checks.values())
                and quality.setdefault((scenario, pair), checks) == checks, "missing or unequal quality evidence")
        calls = run.get("calls")
        require(isinstance(calls, list) and calls, "missing live counters")
        models = set()
        for call in calls:
            require(isinstance(call, dict) and set(call) == {"role", "model", "input", "cached", "file_read",
                    "output", "retries"} and text(call["role"]) and text(call["model"])
                    and type(call["input"]) is int and call["input"] > 0, "invalid live call")
            models.add((call["role"], call["model"]))
            lines.append(json.dumps({**call, **{k: run[k] for k in ("scenario", "pair", "mode", "project", "task")}}))
        roles = {"coordinator", "worker"} if scenario == "failed" else {"coordinator", "worker", "reviewer"}
        require(roles <= {role for role, _ in models}, "missing participating role")
        fixture = run["project"], run["task"], models
        require(fixtures.setdefault(scenario, fixture) == fixture, "fixture or role models changed between runs")
    totals = {scenario: {"full": 0, "compact": 0} for scenario in SCENARIOS}
    for record in paired_usage(lines):
        counts = totals[record["pair"][2]]
        for mode in counts:
            counts[mode] += record["tokens"][mode]
    for scenario, counts in totals.items():
        saved = counts["full"] - counts["compact"]
        require(saved * 100 >= plan["min_saving_pct"] * counts["full"], f"{scenario} misses approved savings")
    return totals


def assess(manifest, plan, rows, folder):
    validate_plan(manifest, plan)
    require(isinstance(rows, list), "expected an array of evidence references")
    passed, totals = set(), {}
    for row in rows:
        require(isinstance(row, dict) and set(row) == {"evidence", "sha256"} and text(row["evidence"])
                and re.fullmatch(r"[A-Za-z0-9_-]+\.json", row["evidence"]), "use a local JSON evidence filename")
        path = folder / row["evidence"]
        require(not path.is_symlink() and path.is_file(), "missing or linked evidence")
        raw = path.read_bytes()
        require(digest(raw) == row["sha256"], "evidence digest mismatch")
        note = decode(raw)
        require(isinstance(note, dict) and all(note.get(k) == plan[k] for k in
                ("revision", "package", "protocol", "plan_id")), "evidence belongs to another candidate or plan")
        case = note.get("case")
        require(case in manifest["cases"] and case not in passed, "unknown or duplicate case")
        require(note.get("outcome") == "pass" and note.get("discovery") == "automatic",
                f"{case} requires a pass with automatic discovery")
        require(all(text(note.get(k)) for k in ("harness", "version", "observations")), "incomplete evidence")
        recorded = timestamp(note.get("recorded_at"))
        require(recorded >= timestamp(plan["approved_at"]), "evidence predates plan")
        if case in HARNESSES:
            require(note["harness"].strip().lower() in HARNESSES[case], "incorrect delegation harness")
        if case in INSTALL:
            require(note.get("installed_package") == plan["package"], "installed package differs from candidate")
        if case == COMPACT:
            totals = usage(note.get("runs"), plan, recorded)
        passed.add(case)
    missing = sorted(set(manifest["cases"]) - passed)
    return {"revision": plan["revision"], "plan_id": plan["plan_id"], "missing": missing,
            "label": "reported", "complete": not missing, "tokens": totals}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min-saving-pct", type=int)
    parser.add_argument("--approved-by")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--results", type=Path)
    parser.add_argument("--installed-skills", type=Path)
    args = parser.parse_args()
    try:
        manifest = inventory()
        if args.plan:
            require(args.min_saving_pct is None and args.approved_by is None, "cannot change an approved target")
            plan = decode(args.plan.read_bytes())
            validate_plan(manifest, plan)
            require(bool(args.results) != bool(args.installed_skills), "choose results or installed skills")
            if args.results:
                result = assess(manifest, plan, decode(args.results.read_bytes()), args.results.parent)
            else:
                installed = fingerprint(package_files(args.installed_skills, manifest["skills"]))
                require(installed == plan["package"], "installation differs from frozen candidate")
                result = {"installed_package": installed, "revision": plan["revision"]}
        elif args.results or args.installed_skills:
            raise ValueError("supply the original --plan")
        elif args.min_saving_pct is not None or args.approved_by is not None:
            result = plan_for(manifest, args.min_saving_pct, args.approved_by, datetime.now(timezone.utc).isoformat())
        else:
            result = {**manifest, "complete": False}
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return 1 if args.results and not result["complete"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
