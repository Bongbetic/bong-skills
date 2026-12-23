"""Plan scaffolding (`plan new`), fast linting (`plan lint`), and L2/L3 safety-floor checks."""
from __future__ import annotations

import json
import re
import shutil
import shlex
from pathlib import Path
from typing import Any

import bong_contract
import bong_design
import bong_readiness as readiness
import bong_tracker
from bong_build_checks import check_problem, clean_checkout, run_check

_PROTECTED_RULE_RE = re.compile(
    r"^\s*-\s*R\d+\s+\[must\]\s+.*?(?:protected|auth|secret|migration|money|billing|ledger|permission)"
    r".*?\|\s*applies:\s*(.+?)\s*$",
    re.I,
)


def detect_stack(root: Path) -> dict[str, str]:
    """Detect project stack from standard manifest files to prefill Setup/Tests/Checks/Verification."""
    if (root / "go.mod").is_file():
        return {"lang": "go", "setup": "", "tests": "", "method": "check",
                "checks": "go vet ./...", "verification": "go test ./..."}
    if (root / "Cargo.toml").is_file():
        return {"lang": "rust", "setup": "", "tests": "", "method": "check",
                "checks": "cargo clippy --all-targets", "verification": "cargo test"}
    if (root / "package.json").is_file():
        try:
            pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pkg = {}
        deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
        scripts = pkg.get("scripts") or {}
        if "vitest" in deps:
            tests = "npx vitest run --reporter=junit --outputFile={report} {files}"
            ver = "npx vitest run"
            method = "tdd"
        elif "jest" in deps:
            tests = "npx jest --reporters=jest-junit --outputFile={report} {files}"
            ver = "npx jest"
            method = "tdd"
        else:
            tests = "node --test --test-reporter=junit --test-reporter-destination={report} {files}"
            ver = "npm test" if "test" in scripts else "node --test"
            method = "tdd"
        checks = "npm run lint" if "lint" in scripts else ""
        setup = "npm ci --prefer-offline" if (root / "package-lock.json").is_file() else ""
        return {"lang": "node", "setup": setup, "tests": tests, "method": method,
                "checks": checks, "verification": ver}
    if (root / "pom.xml").is_file():
        return {"lang": "java", "setup": "", "tests": "", "method": "check", "checks": "", "verification": "mvn test"}
    if (root / "build.gradle").is_file() or (root / "build.gradle.kts").is_file():
        return {"lang": "java", "setup": "", "tests": "", "method": "check", "checks": "", "verification": "./gradlew test"}
    if (root / "pyproject.toml").is_file():
        try:
            text = (root / "pyproject.toml").read_text(encoding="utf-8")
        except OSError:
            text = ""
        if "pytest" in text:
            return {
                "lang": "python",
                "setup": "",
                "tests": "python3 -m pytest --junitxml={report} {files}",
                "method": "tdd",
                "checks": "ruff check ." if shutil.which("ruff") else "",
                "verification": "python3 -m pytest",
            }
    return {
        "lang": "python",
        "setup": "",
        "tests": "",
        "method": "tdd",
        "checks": "ruff check ." if shutil.which("ruff") else "",
        "verification": "python3 -m unittest",
    }


def render_plan(stack: dict[str, str], title: str, lane: str = "L2", from_issue: str | None = None,
                release_pipeline: bool = False) -> str:
    """Render an L2 minimal or L3 full plan markdown scaffold."""
    header = [f"# {title}", ""]
    if stack.get("setup"):
        header.append(f"Setup: {stack['setup']}")
    if stack.get("tests"):
        header.append(f"Tests: {stack['tests']}")
    elif stack.get("method") == "check":
        header.append("<!-- Add a JUnit `Tests: <cmd> {report} {files}` line if you want Method: tdd for this stack -->")
    if stack.get("checks"):
        header.append(f"Checks: {stack['checks']}")
    if header[-1] != "":
        header.append("")
    issue_note = f" (from issue #{from_issue.lstrip('#')})" if from_issue else ""
    header += [
        "## Goal",
        f"Describe the observable outcome{issue_note}.",
        "",
        "## Sources",
        "- docs/context.md | current",
        "",
    ]
    if lane == "L3":
        checks_cfg: dict[str, Any] = {
            "regression": {"command": "python3 tools/readiness_report.py regression", "cases": {"core": ["AC-1"]}},
        }
        omit_cfg: dict[str, str] = {
            "integration": "Explain if N/A",
            "e2e": "Explain if N/A",
            "security": "Explain if N/A",
            "performance": "Explain if N/A",
        }
        if release_pipeline:
            checks_cfg["e2e"] = {"command": "python3 tools/readiness_report.py e2e", "cases": {"journey": ["AC-1"]}}
            checks_cfg["security"] = {"command": "python3 tools/readiness_report.py security", "cases": {"controls": ["AC-1"]}}
            checks_cfg["release"] = {
                "command": "python3 tools/package.py",
                "artifact": "dist/artifact.tar",
                "operations": {k: f"Replace with project {k} instructions" for k in sorted(readiness.OPS)},
                "steps": {k: f"Replace with {k} runbook step" for k in readiness.STEPS},
                "signals": {"error_pct": {"unit": "percent", "direction": "max", "limit": 1}},
            }
            omit_cfg.pop("e2e", None)
            omit_cfg.pop("security", None)
        else:
            omit_cfg["release"] = "User chose branch/PR delivery after verification (no Bong release pipeline)"
        header += [
            "## Architecture Review",
            "- Reviewer: <model>",
            "",
            "## Readiness",
            "<!-- Suite commands must print JSON {\"complete\":true,\"cases\":{...}}; see references/readiness.md -->",
            "```json",
            json.dumps({
                "risk": "standard",
                "reason": "Describe risk rationale",
                "checks": checks_cfg,
                "omit": omit_cfg,
            }, indent=2),
            "```",
            "",
        ]
    else:
        header += [
            "## Readiness",
            "```json",
            json.dumps({
                "risk": "small",
                "reason": "Isolated single-ticket change",
                "checks": {},
                "omit": "auto",
            }, indent=2),
            "```",
            "",
        ]
    sample_src = {
        "go": "literal:pkg/example.go, literal:pkg/example_test.go",
        "rust": "literal:src/lib.rs, literal:tests/basic.rs",
        "node": "literal:src/example.mjs, literal:test/example.test.mjs",
        "java": "literal:src/main/java/App.java, literal:src/test/java/AppTest.java",
    }.get(stack["lang"], "literal:src/example.py, literal:tests/test_example.py")
    method = stack.get("method", "tdd")
    header += [
        "## Tickets",
        "### Ticket T1: Replace with ticket title",
        "- Labels: ticket, ready-for-agent",
        "- Blocked by: none",
        f"- Touches: {sample_src}",
        f"- Method: {method}",
        f"- Verification: {stack['verification']}",
        f"- Review depth: {'light' if lane == 'L2' else 'standard'}",
        "",
        "**Scope**",
        "- Replace with concrete change",
        "",
        "**Acceptance Criteria**",
        "- [ ] AC-1: Replace with observable behavior",
        "",
    ]
    return "\n".join(header)


def scaffold_plan(root: Path, target: Path, lane: str = "L2", from_issue: str | None = None,
                  release_pipeline: bool = False) -> dict[str, Any]:
    """Create a new plan skeleton file without overwriting an existing file."""
    resolved = target.resolve() if target.is_absolute() else (root / target).resolve()
    try:
        rel = resolved.relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise ValueError(f"Plan path must be inside project: {exc}") from exc
    if resolved.exists():
        raise ValueError(f"Plan file already exists: {rel}")
    stack = detect_stack(root)
    title = resolved.stem.replace("-", " ").replace("_", " ").capitalize()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(render_plan(stack, title, lane=lane, from_issue=from_issue,
                                    release_pipeline=release_pipeline), encoding="utf-8")
    return {"status": "ok", "plan": rel, "lane": lane, "stack": stack, "release_pipeline": release_pipeline}


def protected_paths(root: Path) -> list[str]:
    """Read protected glob patterns from docs/rules.md must-rules mentioning sensitive domains."""
    rules_path = root / "docs" / "rules.md"
    if not rules_path.is_file():
        return []
    try:
        text = rules_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    globs: list[str] = []
    for line in text.splitlines():
        m = _PROTECTED_RULE_RE.match(line)
        if not m:
            continue
        for item in m.group(1).split(","):
            g = item.strip().removeprefix("glob:")
            if g:
                globs.append(g)
    return globs


def selector_pair_overlaps(sel_a: str, sel_b: str) -> bool:
    """Conservatively return True when two literal:/glob: selectors may match any common repository path."""
    ka, pa = sel_a.split(":", 1) if ":" in sel_a else ("literal", sel_a)
    kb, pb = sel_b.split(":", 1) if ":" in sel_b else ("literal", sel_b)
    if ka == "literal" and kb == "literal":
        return pa == pb
    if ka == "literal":
        try:
            return bong_contract.selector_matches("glob:" + pb, pa)
        except ValueError:
            return pa == pb
    if kb == "literal":
        try:
            return bong_contract.selector_matches("glob:" + pa, pb)
        except ValueError:
            return pa == pb
    # Two globs overlap unless their leading literal path prefixes diverge before any wildcard segment.
    parts_a, parts_b = pa.split("/"), pb.split("/")
    for seg_a, seg_b in zip(parts_a, parts_b):
        if any(ch in seg_a for ch in "*?[") or any(ch in seg_b for ch in "*?["):
            return True
        if seg_a != seg_b:
            return False
    return True


def enforce_lane_floor(root: Path, touches: list[str], lenses: list[str], readiness_cfg: dict | None) -> list[str]:
    """Return floor violations when an L2 small/light shortcut touches protected paths or deep lenses."""
    is_small = bool(readiness_cfg and readiness_cfg.get("risk") == "small")
    if not is_small:
        return []
    problems: list[str] = []
    if lenses:
        problems.append(f"deep review lens ({', '.join(lenses)}) cannot use risk: small; raise to standard or critical")
    protected = protected_paths(root)
    if protected:
        for sel in touches:
            clean = sel if ":" in sel else ("glob:" + sel if any(ch in sel for ch in "*?[") else "literal:" + sel)
            for g in protected:
                if selector_pair_overlaps(clean, "glob:" + g):
                    problems.append(
                        f"protected path '{sel}' (rule glob '{g}') cannot use risk: small; raise to standard or critical"
                    )
                    break
    return problems


def lint_plan_fast(
    root: Path,
    plan_path: Path,
    head: str | None,
    *,
    check_env: bool = False,
    bypassed: set[str] | None = None,
) -> dict[str, Any]:
    """Run structural plan lint without calling harness discovery or tracker APIs."""
    resolved = plan_path.resolve() if plan_path.is_absolute() else (root / plan_path).resolve()
    text = resolved.read_text(encoding="utf-8")
    lint = bong_tracker.lint_plan(text)
    skip = bypassed or set()
    errors = []
    for err in lint["errors"]:
        if err["code"] in skip:
            continue
        errors.append({
            "code": err["code"].upper().replace("-", "_"),
            "ticket": err.get("ticket"),
            "line": err.get("line"),
            "message": err["message"],
            "fix": f"Edit {resolved.name}" + (f" line {err['line']}" if err.get("line") else "") + " to resolve.",
        })
    warnings = list(lint.get("warnings", []))
    try:
        tickets = bong_tracker.parse_plan_markdown(text)["tickets"]
    except ValueError:
        tickets = []
    seen_ids: dict[str, str] = {}
    parsed_contents: list[dict[str, Any]] = []
    all_touches: list[str] = []
    all_lenses: list[str] = []
    for ticket in tickets:
        try:
            body = bong_contract.parse_body(ticket["raw_body"])
            content = bong_contract.canonical_intent(f"[{ticket['id']}] {ticket['title']}", ticket["raw_body"], ticket["blocked_by"])
            parsed_contents.append(content)
            all_touches.extend(content["touches"])
            all_lenses.extend(bong_tracker.parse_review_depth(ticket["raw_body"])[0])
            for c in body["criteria"]:
                if seen_ids.setdefault(c["id"], ticket["id"]) != ticket["id"]:
                    errors.append({
                        "code": "DUPLICATE_CRITERION_ID",
                        "ticket": ticket["id"],
                        "line": ticket["header_line"] + 1,
                        "message": f"Criterion {c['id']} is used in both {seen_ids[c['id']]} and {ticket['id']}.",
                        "fix": "Use unique criterion IDs across the plan.",
                    })
        except ValueError:
            pass
    if parsed_contents:
        try:
            policy = readiness.parse(text, parsed_contents, root, head)
        except ValueError as exc:
            policy = None
            errors.append({
                "code": "READINESS_INVALID",
                "ticket": None,
                "line": None,
                "message": f"Readiness: {exc}",
                "fix": "Fix the ## Readiness JSON block per references/readiness.md.",
            })
        if policy:
            for violation in enforce_lane_floor(root, all_touches, all_lenses, policy):
                errors.append({
                    "code": "READINESS_FLOOR",
                    "ticket": None,
                    "line": None,
                    "message": violation,
                    "fix": "Raise risk to standard or critical.",
                })
    # Validate design contracts and Design: bindings.
    sources_sec = bong_tracker._section(text, "Sources")
    current_sources = {
        m.group(1).strip("` "): root / m.group(1).strip("` ")
        for m in re.finditer(r"(?mi)^\s*-\s*(.+?)\s*\|\s*current\s*$", sources_sec)
    }
    intent_map = {t["id"]: {"content": c} for t, c in zip(tickets, parsed_contents)} if len(tickets) == len(parsed_contents) else {}
    if intent_map:
        _, _, d_problems = bong_design.validate_plan_designs(root, head, current_sources, intent_map)
        for prob, fix, _ in d_problems:
            errors.append({"code": "DESIGN_CONTRACT", "ticket": None, "line": None, "message": prob, "fix": fix})
    if check_env and head:
        setup_m = re.search(r"(?m)^Setup:\s*(\S.+)$", text)
        has_setup = bool(setup_m)
        for lineno, line in enumerate(text.splitlines(), 1):
            m = re.match(r"^(?:-\s*)?(Setup|Checks|Tests|Verification):\s*(\S.+)$", line.strip())
            if m:
                kind, raw_cmd = m.group(1), m.group(2).strip().strip("`")
                cmd = raw_cmd.replace("{report}", "r").replace("{files}", "f") if kind == "Tests" else raw_cmd
                prob = check_problem(root, head, cmd, installed=(not has_setup or kind == "Setup"))
                if kind == "Tests" and not prob and not {"{report}", "{files}"} <= set(re.findall(r"{\w+}", raw_cmd)):
                    prob = "Tests line needs both {report} and {files}"
                if prob:
                    errors.append({
                        "code": "ENV_CHECK_FAILED",
                        "ticket": None,
                        "line": lineno,
                        "message": f"{kind} command cannot run: {prob}",
                        "fix": f"Install missing tool or update `{kind}:` command.",
                    })
        if setup_m:
            setup_cmd = setup_m.group(1).strip().strip("`")
            if shlex.split(setup_cmd):
                with clean_checkout(root, head) as (_, checkout):
                    done = run_check(checkout, setup_cmd)
                if not done["passed"]:
                    errors.append({
                        "code": "SETUP_FAILED",
                        "ticket": None,
                        "line": None,
                        "message": f"Setup command failed: {done['tail'][-300:]}",
                        "fix": "Fix machine prerequisites or update `Setup:` command.",
                    })
    return {
        "status": "fail" if errors else "ok",
        "tickets": lint.get("tickets", 0),
        "revision": bong_tracker.plan_revision(text),
        "errors": errors,
        "warnings": warnings,
    }
