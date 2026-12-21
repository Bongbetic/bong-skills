"""Plan scaffolding (`plan new`), fast linting (`plan lint`), and L2/L3 safety-floor checks."""
from __future__ import annotations

import json
import re
import shutil
import shlex
from pathlib import Path
from typing import Any

import bong_contract
import bong_tracker
from bong_build_checks import check_problem, run_check

_PROTECTED_RULE_RE = re.compile(
    r"^\s*-\s*R\d+\s+\[must\]\s+.*?(?:protected|auth|secret|migration|money|billing|ledger|permission)"
    r".*?\|\s*applies:\s*(.+?)\s*$",
    re.I,
)


def detect_stack(root: Path) -> dict[str, str]:
    """Detect project stack from standard manifest files to prefill Setup/Tests/Checks/Verification."""
    if (root / "go.mod").is_file():
        return {"lang": "go", "setup": "", "tests": "", "checks": "go vet ./...", "verification": "go test ./..."}
    if (root / "Cargo.toml").is_file():
        return {"lang": "rust", "setup": "", "tests": "", "checks": "cargo clippy --all-targets", "verification": "cargo test"}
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
        elif "jest" in deps:
            tests = "npx jest --reporters=default --reporters=jest-junit {files}"
            ver = "npx jest"
        else:
            tests = "node --test --test-reporter=junit --test-reporter-destination={report} {files}"
            ver = "npm test" if "test" in scripts else "node --test"
        checks = "npm run lint" if "lint" in scripts else ""
        setup = "npm ci --prefer-offline" if (root / "package-lock.json").is_file() else ""
        return {"lang": "node", "setup": setup, "tests": tests, "checks": checks, "verification": ver}
    if (root / "pom.xml").is_file():
        return {"lang": "java", "setup": "", "tests": "", "checks": "", "verification": "mvn test"}
    if (root / "build.gradle").is_file() or (root / "build.gradle.kts").is_file():
        return {"lang": "java", "setup": "", "tests": "", "checks": "", "verification": "./gradlew test"}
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
                "checks": "ruff check ." if shutil.which("ruff") else "",
                "verification": "python3 -m pytest",
            }
    return {
        "lang": "python",
        "setup": "",
        "tests": "",
        "checks": "ruff check ." if shutil.which("ruff") else "",
        "verification": "python3 -m unittest",
    }


def render_plan(stack: dict[str, str], title: str, lane: str = "L2", from_issue: str | None = None) -> str:
    """Render an L2 minimal or L3 full plan markdown scaffold."""
    header = [f"# {title}", ""]
    if stack.get("setup"):
        header.append(f"Setup: {stack['setup']}")
    if stack.get("tests"):
        header.append(f"Tests: {stack['tests']}")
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
        header += [
            "## Architecture Review",
            "- Reviewer: <model>",
            "",
            "## Readiness",
            "```json",
            json.dumps({
                "risk": "standard",
                "reason": "Describe risk rationale",
                "checks": {
                    "regression": {"command": stack["verification"], "cases": {"core": ["AC-1"]}},
                },
                "omit": {
                    "integration": "Explain if N/A",
                    "e2e": "Explain if N/A",
                    "security": "Explain if N/A",
                    "performance": "Explain if N/A",
                    "release": "Explain if N/A",
                },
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
    header += [
        "## Tickets",
        "### Ticket T1: Replace with ticket title",
        "- Labels: ticket, ready-for-agent",
        "- Blocked by: none",
        f"- Touches: {sample_src}",
        "- Method: tdd",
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


def scaffold_plan(root: Path, target: Path, lane: str = "L2", from_issue: str | None = None) -> dict[str, Any]:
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
    resolved.write_text(render_plan(stack, title, lane=lane, from_issue=from_issue), encoding="utf-8")
    return {"status": "ok", "plan": rel, "lane": lane, "stack": stack}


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
        paths = [t.removeprefix("literal:").removeprefix("glob:") for t in touches]
        for path in paths:
            for g in protected:
                try:
                    hit = bong_contract.selector_matches("glob:" + g, path)
                except ValueError:
                    hit = path == g
                if hit:
                    problems.append(f"protected path '{path}' (rule glob '{g}') cannot use risk: small; raise to standard or critical")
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
    if check_env and head:
        for line in text.splitlines():
            m = re.match(r"^(Setup|Checks|Verification):\s*(\S.+)$", line.strip())
            if m:
                prob = check_problem(root, head, m.group(2).strip(), installed=True)
                if prob:
                    errors.append({
                        "code": "ENV_CHECK_FAILED",
                        "ticket": None,
                        "line": None,
                        "message": f"{m.group(1)} command cannot run: {prob}",
                        "fix": f"Install missing tool or update `{m.group(1)}:` command.",
                    })
        setup_m = re.search(r"(?m)^Setup:\s*(\S.+)$", text)
        if setup_m:
            setup_cmd = setup_m.group(1).strip().strip("`")
            if shlex.split(setup_cmd):
                done = run_check(root, setup_cmd)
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
