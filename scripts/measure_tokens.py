"""Compare isolated controller fixtures or paired session usage exports. Never starts a model."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("coordinator", "worker", "reviewer")


def paired_usage(lines):
    """Sum per-call counters, grouping only matching projects, tasks, models and outcomes."""
    groups = defaultdict(lambda: defaultdict(lambda: defaultdict(Counter)))
    for n, line in enumerate(lines, 1):
        row = json.loads(line)
        required = ("project", "task", "scenario", "model", "mode", "role")
        if (not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k].strip() for k in required)
                or type(row.get("pair")) not in (int, str) or not str(row["pair"]).strip()):
            raise ValueError(f"Invalid comparison identifiers at line {n}")
        key = tuple(row[k] for k in ("project", "task", "scenario", "pair"))
        mode, role = row["mode"], row["role"]
        if mode not in ("compact", "full") or role not in ROLES or not row["model"]:
            raise ValueError(f"Invalid mode, role or model at line {n}")
        values = {k: row.get(k) for k in ("input", "cached", "output", "file_read", "retries")}
        if (any(type(x) is not int or x < 0 for x in values.values())
                or max(values["cached"], values["file_read"]) > values["input"]):
            raise ValueError(f"Invalid token or retry count at line {n}")
        counts = groups[key][mode][role, row["model"]]
        counts.update(values)
        counts.update(calls=1, total=values["input"] + values["output"],
                      uncached_input=values["input"] - values["cached"])
    result = []
    for key, modes in groups.items():
        if not modes["full"] or modes["full"].keys() != modes["compact"].keys():
            raise ValueError(f"Unpaired role or model for {key}")
        totals = {mode: sum(c["total"] for c in roles.values()) for mode, roles in modes.items()}
        result.append({"pair": key, "tokens": totals, "saved": totals["full"] - totals["compact"],
                       "calls_by_role": {mode: [{"role": role, "model": model, **c}
                                                for (role, model), c in roles.items()]
                                         for mode, roles in modes.items()}})
    if not result:
        raise ValueError("No usage records")
    return result


def static_pack_sizes():
    """Measure UTF-8 byte sizes of SKILL.md bodies, descriptions, references, and templates."""
    skills = sorted((ROOT / "skills").glob("*/SKILL.md"))
    references = sorted((ROOT / "skills").glob("*/references/*.md"))
    templates = sorted((ROOT / "skills" / "setup-bong-skills" / "templates").glob("*.md"))
    descs = 0
    for path in skills:
        text = path.read_text(encoding="utf-8")
        if text.startswith("---\n"):
            end = text.find("\n---", 4)
            if end != -1:
                for line in text[4:end].splitlines():
                    if line.startswith("description:"):
                        descs += len(line.split(":", 1)[1].strip().strip("\"'"))
                        break
    return {
        "skills_count": len(skills),
        "skills_bytes": sum(p.stat().st_size for p in skills),
        "references_bytes": sum(p.stat().st_size for p in references),
        "descriptions_chars": descs,
        "templates_bytes": sum(p.stat().st_size for p in templates),
        "skill_activation_bytes": {
            "l2_bong_plan": (ROOT / "skills/bong-plan/SKILL.md").stat().st_size
            + (ROOT / "skills/bong-plan/references/plan-format.md").stat().st_size,
            "l3_bong_plan": (ROOT / "skills/bong-plan/SKILL.md").stat().st_size
            + (ROOT / "skills/bong-plan/references/plan-format.md").stat().st_size
            + (ROOT / "skills/bong-plan/references/interview.md").stat().st_size
            + (ROOT / "skills/bong-plan/references/readiness.md").stat().st_size,
            "bong_orchestrate": (ROOT / "skills/bong-orchestrate/SKILL.md").stat().st_size
            + (ROOT / "skills/setup-bong-skills/references/protocol.md").stat().st_size,
            "setup_bong_skills": (ROOT / "skills/setup-bong-skills/SKILL.md").stat().st_size
            + (ROOT / "skills/setup-bong-skills/references/protocol.md").stat().st_size,
        },
    }


def fixture(scenario, compact, count):
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "tests"))
    try:
        from test_build import BuildTests, BAD, TEST, GOOD
        from test_readiness import DRIVER, config, plan
        from test_design import make_design_md, TOKENS_CSS, PROTO_V1, UI_PLAN, UI_TEST
    finally:
        sys.path.remove(str(ROOT / "tests"))
        sys.path.remove(str(ROOT))
    case = BuildTests()
    sizes = Counter()
    outcomes = []
    original = case.run_cmd
    seen = set()
    cumulative_coord = 0
    quadratic_coord = 0

    def measure(command, *args, **kwargs):
        nonlocal cumulative_coord, quadratic_coord
        out = original(command, *(("--compact",) if compact else ()), *args, **kwargs)
        tries = out.get("tries") if command != "status" else None
        outcomes.append((command, out["status"], tries, bool(out.get("warnings")), out.get("ready"),
                         out.get("readiness"), out.get("delivered"), out.get("findings"),
                         out.get("review", {}).get("findings"), out.get("labels")))
        options = {"separators": (",", ":")} if compact else {"indent": 1}
        turn_size = count(json.dumps(out, ensure_ascii=False, **options))
        sizes["coordinator"] += turn_size
        cumulative_coord += turn_size
        quadratic_coord += cumulative_coord
        path = out.get("brief_file")
        dpath = out.get("delta_file")
        if dpath and dpath not in seen and out.get("worker_resumable"):
            seen.add(dpath)
            sizes["worker_delta"] += count(Path(dpath).read_text(encoding="utf-8"))
        if path and path not in seen:
            seen.add(path)
            btext = Path(path).read_text(encoding="utf-8")
            role = "reviewer" if command in ("review", "finish") or (command == "green" and "review" in (out.get("advanced") or [])) else "worker"
            sizes[role] += count(btext)
            if role == "worker":
                sizes["worker_required_read_bytes"] += count(btext)
                for line in btext.splitlines():
                    if line.startswith("- ") and "/briefs/ctx-" in line:
                        sp_path = Path(line[2:].strip())
                        if sp_path.is_file() and str(sp_path) not in seen:
                            seen.add(str(sp_path))
                            sizes["worker_required_read_bytes"] += count(sp_path.read_text(encoding="utf-8"))
        return out

    try:
        case.setUp()
        case.run_cmd = measure
        if scenario == "success":
            case.test_github_issues_copy_the_plan_and_follow_each_ticket()
        elif scenario == "l2_single":
            case.accept()
            case.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
            review = case.ok("finish", "1")
            answer = Path(case.answer_file("pass", review["commit"]))
            case.ok("finish", "1", "--result", str(answer))
        elif scenario == "l2_advance":
            case.accept()
            case.ok("begin", "1-T1")
            case.write("tests/test_calc.py", TEST)
            case.ok("red", "1-T1")
            case.write("src/calc.py", GOOD)
            rev = case.ok("green", "1-T1", "--advance")
            answer = Path(case.answer_file("pass", rev["commit"]))
            case.ok("review", "1-T1", "--result", str(answer), "--advance")
        elif scenario == "readiness":
            case.commit_doc("driver.py", DRIVER)
            profile = config()
            case.assertEqual(case.accept(text=plan(profile))["readiness"], "PLANNED")
            case.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
            review = case.ok("finish", "1")
            answer = Path(case.answer_file("pass", review["commit"]))
            answer.write_text(json.dumps({**json.loads(answer.read_text()), "assurance":
                                          {k: "fixture evidence" for k in ["risk", *profile["checks"]]}}))
            case.assertEqual(case.ok("finish", "1", "--result", str(answer))["readiness"], "RELEASE_READY")
        elif scenario == "interrupted":
            case.accept()
            case.ok("begin", "1-T1")
            case.ok("status")
            case.write("tests/test_calc.py", TEST)
            case.ok("red", "1-T1")
            case.ok("status")
            case.write("src/calc.py", GOOD)
            case.ok("green", "1-T1")
            case.pass_review("1-T1")
            case.ok("merge", "1-T1")
        elif scenario == "ui_design":
            case.commit_doc("tests/test_loans.py", UI_TEST)
            case.commit_doc("docs/prototypes/tokens.css", TOKENS_CSS)
            case.commit_doc("docs/prototypes/loans-v1.html", PROTO_V1)
            case.commit_doc("docs/design.md", make_design_md())
            pf = case.write_plan(UI_PLAN, "ui.md")
            prev = case.ok("accept", str(pf))
            case.ok("accept", str(pf), "--revision", prev["revision"],
                    "--worker-model", "small", "--reviewer-model", "large", "--tracking", "local", "--delivery", "branch")
            case.ok("begin", "1-T1")
            case.write("src/loans.html", "<h1>Member Loans</h1>")
            case.ok("green", "1-T1")
            rev = case.ok("review", "1-T1")
            ans = Path(case.top) / "ui-pass.json"
            ans.write_text(json.dumps({"commit": rev["commit"], "verdict": "pass", "findings": [],
                                       "design": {"loans": "ok"}, "visual_verification": "not_performed"}))
            case.ok("review", "1-T1", "--result", str(ans))
            case.ok("merge", "1-T1")
        elif scenario == "stall_recovery":
            case.to_red()
            for impl in ("def sub(a, b): return a + b\n", "def sub(a, b): return a * b\n", "def sub(a, b): return a // b\n"):
                case.write("src/calc.py", impl)
                case.run_cmd("green", "1-T1")
            case.ok("resume")
            case.ok("continue", "1-T1", "--more-tries", "1", "--confirm")
            case.write("src/calc.py", GOOD)
            case.ok("green", "1-T1")
            case.pass_review("1-T1")
            case.ok("merge", "1-T1")
        else:
            case.to_red()
            for i, impl in enumerate(("def sub(a, b): return a + b\n", "def sub(a, b): return a * b\n", "def sub(a, b): return a // b\n")):
                case.write("src/calc.py", impl)
                case.assertEqual(case.run_cmd("green", "1-T1")["status"], "stopped" if i == 2 else "failed")
        return sizes, outcomes, quadratic_coord
    finally:
        case.doCleanups()


def benchmark(count):
    rows = []
    for scenario in ("success", "l2_single", "l2_advance", "interrupted", "failed", "readiness", "ui_design", "stall_recovery"):
        full, before, quad_full = fixture(scenario, False, count)
        compact, after, quad_compact = fixture(scenario, True, count)
        if scenario in ("success", "readiness") and compact["coordinator"] > 0.55 * full["coordinator"]:
            raise ValueError(f"Compact response budget exceeded for {scenario}")
        if before != after:
            raise ValueError(f"Different controller outcomes for {scenario}")
        completed = 1 if scenario != "failed" else 0
        tpct = {
            mode: (round(sum(s.values()) / completed, 1) if completed else None)
            for mode, s in (("full", full), ("compact", compact))
        }
        rows.append({"scenario": scenario, "commands": len(before), "turns": len(before),
                     "full": full, "compact": compact,
                     "tokens_per_completed_ticket": tpct,
                     "quadratic_coord_estimate": {"full": quad_full, "compact": quad_compact},
                     "coordinator_reduction_percent": round(100 * (1 - compact["coordinator"] / full["coordinator"]), 1)})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--usage", type=Path, help="JSONL per-call session counters")
    options.add_argument("--tokens", action="store_true", help="Use optional tiktoken with o200k_base")
    args = parser.parse_args()
    if args.usage:
        with args.usage.open(encoding="utf-8") as lines:
            return paired_usage(lines)
    if args.tokens:
        import tiktoken
        encode = tiktoken.get_encoding("o200k_base").encode_ordinary
    else:
        encode = str.encode
    return {"unit": "o200k_base" if args.tokens else "bytes", "static": static_pack_sizes(),
            "samples": benchmark(lambda text: len(encode(text)))}


if __name__ == "__main__":
    print(json.dumps(main(), indent=2))
