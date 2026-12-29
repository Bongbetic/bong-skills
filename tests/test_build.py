"""The local controller in real temporary Git repositories, with the real Authority."""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  # Places the scripts directory on sys.path.
import bong_acceptance
import bong_authority
import bong_build
import bong_tracker

PLAN = """# Subtraction

## Tickets
### Ticket T1: Add subtraction
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: literal:src/calc.py, literal:tests/test_calc.py
- Verification: {verification}
- Review depth: standard

**Scope**
- Add sub(a, b) to src/calc.py

**Acceptance Criteria**
- [ ] AC-1: sub(5, 3) returns 2
"""
BASE = "class Calc:\n    pass\n\n\ndef add(a, b):\n    return a + b\n"
TEST = ("import unittest\nfrom src.calc import sub\n\n\nclass Sub(unittest.TestCase):\n"
        "    def test_sub(self):\n        self.assertEqual(sub(5, 3), 2)\n")
GOOD = BASE + "\n\ndef sub(a, b):\n    return a - b\n"
BAD = BASE + "\n\ndef sub(a, b):\n    return a + b\n"
CHECK = "python3 -m unittest discover -s tests -t ."
TWO = PLAN.format(verification=CHECK).replace("## Tickets", "## Architecture Review\n- Skipped by user: a small fixture\n\n"
                                              "## Tickets") + """
### Ticket T2: Add multiplication
- Labels: ticket, ready-for-agent
- Blocked by: T1
- Touches: literal:src/calc.py, literal:tests/test_mul.py
- Verification: {verification}
- Review depth: standard

**Scope**
- Add mul(a, b) to src/calc.py

**Acceptance Criteria**
- [ ] AC-2: mul(2, 3) returns 6
""".format(verification=CHECK)
MUL = "\n\ndef mul(a, b):\n    return a * b\n"
MUL_TEST = ("import unittest\nfrom src.calc import mul\n\n\nclass Mul(unittest.TestCase):\n"
            "    def test_mul(self):\n        self.assertEqual(mul(2, 3), 6)\n")

CHECK_PLAN = PLAN.format(verification=CHECK).replace(
    "- Touches: literal:src/calc.py, literal:tests/test_calc.py\n",
    "- Touches: literal:src/calc.py, literal:tests/test_calc.py\n- Method: check\n")
DOC_PLAN = """# Guide

## Tickets
### Ticket T1: Write the guide
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: literal:docs/guide.md
- Method: inspection
- Review depth: standard

**Scope**
- Write docs/guide.md

**Acceptance Criteria**
- [ ] AC-1: the guide explains sub
- [ ] AC-2: the guide gives one example
"""
# A stand-in for a non-Python runner: it reports any exception as a failure, as many runners do.
FAKE_RUNNER = """import sys, traceback
from xml.sax.saxutils import quoteattr
report, files = sys.argv[1], sys.argv[2:]
cases = []
for path in files:
    space = {}
    exec(open(path).read(), space)
    for name, fn in sorted(space.items()):
        if not name.startswith(("test", "AC")) or not callable(fn):
            continue
        try:
            fn()
            cases.append((path, name, ""))
        except AssertionError as exc:
            cases.append((path, name, "<failure type='AssertionError' message=%s/>" % quoteattr(str(exc))))
        except Exception as exc:
            kind = "skipped" if type(exc).__name__ == "Skip" else "failure"
            cases.append((path, name, "<%s type=%s message=%s/>" % (kind, quoteattr(type(exc).__name__), quoteattr(str(exc)))))
body = "".join("<testcase classname=%s name=%s>%s</testcase>" % (quoteattr(p), quoteattr(n), x) for p, n, x in cases)
if "nowrite" not in open(files[0]).read():
    open(report, "w").write("<testsuites><testsuite name='outer'><testsuite name='inner'>%s</testsuite></testsuite></testsuites>" % body)
"""
JS_TEST = ("import importlib.util, sys\nsys.path.insert(0, '.')\nfrom src import calc\n\n\n"
           "def test_ac_1_sub():\n    assert getattr(calc, 'sub', max)(5, 3) == 2, 'sub(5, 3) should be 2'\n")
RUNNER_PLAN = PLAN.format(verification="python3 -c 'from src.calc import sub'").replace("literal:tests/test_calc.py", "literal:src/calc.test.py").replace(
    "# Subtraction\n", "# Subtraction\n\nSetup: python3 tools/setup.py\nTests: python3 tools/junit.py {report} {files}\n")
SETUP = "import os, sys\nsys.exit(3 if os.environ.get('BONG_TEST_SETUP_FAIL') else 0)\n"


# A stand-in for gh that keeps its issues in a JSON file beside it. The real GitHub is never called.
FAKE_GH = r"""#!/usr/bin/env python3
import json, sys, time
from pathlib import Path
path = Path(__file__).with_name("gh-state.json")
st = json.loads(path.read_text()) if path.exists() else {}
st.setdefault("issues", {}), st.setdefault("labels", []), st.setdefault("calls", []), st.setdefault("fail", {})
args = sys.argv[1:]
st["calls"].append(args)
cmd = " ".join(args[:2]) if args[0] != "api" else "api"
fail = st["fail"].get(cmd)
def done(out="", code=0, err=""):
    path.write_text(json.dumps(st))
    sys.stdout.write(out)
    sys.stderr.write(err)
    sys.exit(code)
def opt(name):
    return args[args.index(name) + 1] if name in args else None
if fail == "network":
    done(code=1, err="error connecting to api.github.com\n")
if fail == "permission":
    done(code=1, err="HTTP 403: Resource not accessible by integration\n")
if cmd == "repo view":
    if not st.get("repo"):
        done(code=1, err="GraphQL: Could not resolve to a Repository\n")
    done(json.dumps({"nameWithOwner": st["repo"], "visibility": st.get("visibility", "PRIVATE")}))
if cmd == "label list":
    done(json.dumps([{"name": n} for n in st["labels"]]))
if cmd == "label create":
    st["labels"].append(args[2])
    done()
if cmd == "api":
    endpoint = next(a for a in args if a.startswith("repos/")).split("?")[0].split("/")
    if len(endpoint) == 5:
        n = endpoint[4]
        done(json.dumps({"id": 8000 + int(n), "body": st["issues"][n]["body"]}))
    if len(endpoint) == 6:
        assert endpoint[5] == ("sub_issue" if opt("-X") == "DELETE" else "sub_issues")
        parent = endpoint[4]
        if "--paginate" in args:
            done("".join(str(8000 + int(n)) + "\n"
                         for n, i in st["issues"].items() if i.get("parent") == parent))
        child = st["issues"][str(int(opt("-F").split("=")[1]) - 8000)]
        if opt("-X") == "DELETE":
            assert child.pop("parent") == parent
        else:
            assert opt("-X") == "POST" and opt("-F").startswith("sub_issue_id=")
            if child.get("parent"):
                done(code=1, err="already attached")
            child["parent"] = parent
            if st["fail"].pop("link", None):
                done(code=1, err="lost response")
        done()
    done("".join(json.dumps({"number": int(n), "body": i["body"]}) + "\n" for n, i in st["issues"].items()))
if cmd == "issue create":
    n = str(len(st["issues"]) + 1)
    st["issues"][n] = {"title": opt("--title"), "body": sys.stdin.read(), "state": "open", "comments": [],
                       "labels": [args[i + 1] for i, a in enumerate(args) if a == "--label"]}
    if fail == "timeout":
        del st["fail"][cmd]
        path.write_text(json.dumps(st))
        time.sleep(5)
    done(f"https://github.com/{st['repo']}/issues/{n}\n")
issue = st["issues"][args[2]]
if cmd == "issue edit":
    for i, a in enumerate(args):
        if a == "--add-label":
            issue["labels"].append(args[i + 1])
        if a == "--remove-label":
            issue["labels"].remove(args[i + 1])
    if "--body-file" in args:
        issue["body"], issue["title"] = sys.stdin.read(), opt("--title")
if cmd == "issue comment":
    issue["comments"].append(sys.stdin.read())
if cmd == "issue close":
    issue["state"] = "closed"
done()
"""


def git(cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class BuildTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(prefix="bong-build-test-")
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)
        self.repo = self.top / "project"
        for path, text in {"src/calc.py": BASE, "src/__init__.py": "", "tests/__init__.py": "",
                           "README.md": "readme\n"}.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "Dev")
        git(self.repo, "config", "user.email", "dev@example.com")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "init")
        # The caller's Git identity and settings must not leak in: only the repository's own config counts.
        (self.top / "gitconfig").write_text("")
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env = mock.patch.dict(os.environ, {**clean, "GIT_CONFIG_GLOBAL": str(self.top / "gitconfig"),
                                           "GIT_CONFIG_NOSYSTEM": "1", "BONG_BUILD_HOME": str(self.top / "home"),
                                           "PYTHONDONTWRITEBYTECODE": "1"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        fake = self.top / "fakegh"
        fake.mkdir()
        (fake / "gh").write_text(FAKE_GH)
        (fake / "gh").chmod(0o755)
        os.environ["PATH"] = f"{fake}:{os.environ['PATH']}"
        # No real harness detection or model listing in tests.
        for name, value in (("capabilities", {"status": "ok", "harness": "codex", "models": [{"id": "small"}]}),
                            ("detect", {"harness": "codex"}),
                            ("models", {"source": "codex debug models", "models": [{"id": "small"}, {"id": "large"}]})):
            patch = mock.patch.object(bong_build.bong_harness, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    # Helpers -------------------------------------------------------------------------------------

    def run_cmd(self, *args, cwd=None) -> dict:
        before, out = os.getcwd(), io.StringIO()
        os.chdir(cwd or self.repo)
        try:
            with contextlib.redirect_stdout(out):
                code = bong_build.main(list(args))
        finally:
            os.chdir(before)
        result = json.loads(out.getvalue())
        self.assertIn("next", result)
        self.assertNotIn("warning", result)  # Everything the user must see is in warnings, a list left out when empty.
        if "warnings" in result:  # Text warnings, or lint's structured ones (a code and a message).
            self.assertTrue(result["warnings"] and all(
                (isinstance(w, str) and w) or (isinstance(w, dict) and w.get("message")) for w in result["warnings"]), result)
        self.assertEqual(code == 0, result["status"] in ("ok", "passed"), result)
        return result

    def ok(self, *args, cwd=None) -> dict:
        result = self.run_cmd(*args, cwd=cwd)
        self.assertIn(result["status"], ("ok", "passed"), result)
        return result

    def refused(self, *args, contains="", cwd=None) -> dict:
        result = self.run_cmd(*args, cwd=cwd)
        self.assertEqual(result["status"], "refused", result)
        self.assertIn(contains, result["error"])
        return result

    def accept(self, verification=CHECK, name="sub.md", text=None) -> dict:
        plan = self.repo / "docs" / "plans" / name
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text(text or PLAN.format(verification=verification))
        return self.run_cmd("accept", str(plan), "--revision", bong_tracker.plan_revision(plan.read_text()),
                            "--worker-model", "small", "--reviewer-model", "large", "--tracking", "local",
                            "--delivery", "branch")

    def wt(self, attempt=1) -> Path:
        return self.repo / ".bong" / "worktrees" / f"1-T1-a{attempt}"

    def write(self, path, text, attempt=1) -> None:
        (self.wt(attempt) / path).write_text(text)

    def to_red(self, test=TEST) -> dict:
        self.assertEqual(self.accept()["status"], "ok")
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", test)
        return self.ok("red", "1-T1")

    def to_green(self) -> dict:
        self.to_red()
        self.write("src/calc.py", GOOD)
        return self.ok("green", "1-T1")

    def pass_criteria(self, commit=None) -> dict:
        """Criteria evidence for a pass: one entry per criterion of the ticket whose attempt reviewed `commit`
        (ticket 1-T1 when no commit is given), as the review brief now asks."""
        state = self.state()
        key = "1-T1"
        for attempt in state.get("attempts", {}).values():
            if commit and attempt.get("candidate") == commit:
                key = attempt["ticket"]
        ids = [c["id"] for c in state["tickets"][key]["criteria"]] if key in state.get("tickets", {}) else ["AC-1"]
        return {i: "checked by the test" for i in ids}

    def answer(self, verdict, findings=(), commit=None, fenced=False) -> str:
        brief = self.ok("review", "1-T1")
        data = json.dumps({"commit": commit or brief["commit"], "verdict": verdict, "findings": list(findings),
                           **({"criteria": self.pass_criteria(commit or brief["commit"])} if verdict == "pass" else {})})
        path = self.top / f"answer-{verdict}-{len(list(self.top.glob('answer-*')))}.json"
        path.write_text(f"```json\n{data}\n```\n" if fenced else data)
        return str(path)

    def attempt(self, ticket: str = "1-T1") -> dict:
        state = json.loads(next((self.top / "home" / "projects").glob("*/state.json")).read_text())
        return state["attempts"][state["tickets"][ticket]["attempts"][-1]]

    def test_compact_resume_checks_the_file_and_keeps_approval_boundaries(self):
        self.accept(text=TWO)
        begin = self.ok("begin", "1-T1", "--compact")
        self.assertNotIn("brief", begin)
        self.assertIn("red --compact", begin["next"])
        path = Path(begin["brief_file"])
        text = path.read_text()
        self.assertEqual(self.ok("status", "--ticket", "1-T1")["brief"], text)
        self.assertIn("brief", self.ok("status")["tickets"][0])  # No mode leaked to the next invocation.
        for change in ("ok", "changed", "missing"):
            if change == "changed":
                path.write_text("wrong assignment")
            elif change == "missing":
                path.unlink()
            data = subprocess.check_output([sys.executable, str(bong_build.SCRIPT), "status", "--compact"],
                                           cwd=self.repo, text=True)
            self.assertEqual(len(data.splitlines()), 1)
            status = json.loads(data)
            self.assertEqual(status["blocked_by"], {"1-T2": ["1-T1"]})
            self.assertEqual(status["spec"], "1")
            self.assertNotIn("tickets", status)
            if change == "ok":
                self.assertEqual(status["brief_file"], str(path))
                self.assertNotIn("brief", status)
            else:
                self.assertEqual(status["brief"], text)
                self.assertNotIn(str(path), status["next"])
                self.assertIn("inline brief", status["warnings"][0])
        refusal = self.run_cmd("abandon", "--compact", "1-T1")
        self.assertEqual(refusal["status"], "refused")
        self.assertIn("--confirm", refusal["next"])
        self.assertEqual(self.attempt()["stage"], "test")
        self.refused("status", "--compact", "--ticket", "missing", contains="Unknown ticket")

    def test_compact_status_scales_with_ids_and_preserves_history_on_request(self):
        import types
        for size in (1, 10, 100):
            keys = [f"3-T{i}" for i in range(size)]
            tickets = {k: {"spec": "3", "attempts": [], "blocked_by": keys[:1] if i else []}
                       for i, k in enumerate(keys)}
            tickets.update({"1-old": {"spec": "1", "ref": "old", "attempts": [], "blocked_by": []},
                            "1-done": {"spec": "1", "attempts": ["done"], "blocked_by": []}})
            plans = {"1": {"replaced_by": "3"}, "3": {"number": "3", "tickets": keys, "carried": {"done": {}}}}
            p = types.SimpleNamespace(home=self.top, state={"tickets": tickets, "plans": plans,
                                      "attempts": {"done": {"stage": "merged"}}})
            out = bong_build.cmd_status(p, types.SimpleNamespace(compact=True, ticket=None))
            self.assertEqual(out["counts"], {"ready": size, "carried": 1, "replaced": 1})
            self.assertEqual(out["ready"], keys[:1])
            self.assertEqual(len(out["blocked_by"]), size - 1)
            self.assertLess(len(json.dumps(out).encode()), 600 + 30 * size)

    def test_compact_source_sections_are_revision_specific(self):
        self.commit_doc("docs/spec.md", "# Product\n## Add\nDetails\n### Limits\nMore\n## Other\n")
        plan = PLAN.format(verification=CHECK).replace("## Tickets", "## Sources\n- docs/spec.md | current\n\n## Tickets")
        plan = plan.replace("**Scope**", "**Source sections**\n- docs/spec.md#Add\n\n**Scope**")
        self.assertEqual(self.accept(text=plan)["status"], "ok")
        brief = Path(self.ok("begin", "1-T1", "--compact")["brief_file"]).read_text()
        self.assertIn("docs/spec.md (start at lines 2-5)", brief)
        (self.wt() / "docs/spec.md").write_text("# Changed\n## Add\n")
        state = self.state()
        line = bong_build.sources_line(state["plans"]["1"], self.wt(), ticket=state["tickets"]["1-T1"])
        self.assertNotIn("start at lines", line)
        self.assertIn("docs/spec.md", line)

    def test_compact_failed_check_retains_the_full_output_outside_the_project(self):
        self.accept(text=CHECK_PLAN)
        self.ok("begin", "1-T1", "--compact")
        self.write("tests/test_calc.py", "print('FIRST')\nprint('long line' * 2000)\n" + TEST)
        self.write("src/calc.py", BAD)
        out = self.run_cmd("green", "1-T1", "--compact")
        self.assertEqual((out["status"], out["tries"]), ("failed", 1))
        log = Path(out["failure_log"])
        self.assertFalse(log.is_relative_to(self.repo))
        self.assertEqual(log.stat().st_mode & 0o077, 0)
        self.assertIn("long line" * 2000, log.read_text())
        self.assertLess(len(out["problems"]), 1300)
        self.assertIn(str(log), Path(out["brief_file"]).read_text())
        self.assertNotIn("brief", out)

    def test_compact_final_review_recovery_and_reported_findings(self):
        self.accept()
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        final = self.ok("finish", "1", "--compact")
        self.assertNotIn("brief", final)
        self.assertEqual(self.ok("status", "--compact")["brief_file"], final["brief_file"])
        path = Path(final["brief_file"])
        expected = path.read_text()
        path.unlink()
        self.assertEqual(self.ok("status", "--compact")["brief"], expected)
        findings = [{"file": "src/calc.py", "problem": "one"}, {"file": "tests/test_calc.py", "problem": "two"}]
        blocked = self.run_cmd("finish", "--compact", "1", "--result",
                               self.answer_file("blocked", final["commit"], findings))
        self.assertEqual(blocked["status"], "blocked")
        status = self.ok("status", "--compact")
        self.assertEqual(status["findings"], findings)
        self.assertIn("--deliver-with-findings", status["next"])
        self.assertNotIn("brief_file", status)

    def test_compact_review_keeps_all_findings_and_protects_the_candidate(self):
        self.to_green()
        review = self.ok("review", "--compact", "1-T1")
        self.assertIn("Review commit", Path(review["brief_file"]).read_text())
        self.refused("review", "--compact", "1-T1", "--result", self.answer_file("pass", "a" * 40),
                     contains="commit to review is")
        findings = [{"file": "src/calc.py", "problem": "a" * 1500}, {"file": "tests/test_calc.py", "problem": "two"}]
        failed = self.run_cmd("review", "--compact", "1-T1", "--result",
                              self.answer_file("blocked", review["commit"], findings))
        self.assertEqual(failed["tries"], 1)
        self.assertEqual(self.ok("status", "--compact")["failure_log"], failed["failure_log"])
        for finding in findings:
            self.assertIn(finding["problem"], failed["problems"])
            self.assertIn(finding["problem"], Path(failed["brief_file"]).read_text())

    def test_compact_two_ticket_byte_budget(self):
        sizes = [0, 0]
        original = self.run_cmd

        def measure(*args, **kwargs):
            result = original(*args, **kwargs)
            compact = bong_build.compact_response(result, None, args[0] if args else "")
            keep = args[0] in ("green", "finish") if args else False
            for field in result.keys() - {"brief", "next"}:
                # Compact output is the full output with empty and default fields left out, and full_tests kept at green.
                pruned = bong_build.prune_empty({field: result[field]}, keep).get(field)
                if pruned is None:
                    self.assertNotIn(field, compact)
                else:
                    self.assertEqual(compact[field], pruned)
            sizes[0] += len(json.dumps(result, indent=1, ensure_ascii=False).encode())
            sizes[1] += len(json.dumps(compact, separators=(",", ":"), ensure_ascii=False).encode())
            return result

        with mock.patch.object(self, "run_cmd", measure):
            self.test_github_issues_copy_the_plan_and_follow_each_ticket()
        self.assertLessEqual(sizes[1], sizes[0] * 0.55)

    # Happy path and the user's checkout --------------------------------------------------------------

    def test_full_path_leaves_the_user_checkout_alone_and_pushes_nothing(self) -> None:
        remote = self.top / "remote.git"
        git(self.top, "init", "-q", "--bare", str(remote))
        git(self.repo, "remote", "add", "origin", str(remote))
        git(self.repo, "push", "-q", "origin", "main")
        (self.repo / "README.md").write_text("edited\n")
        (self.repo / "staged.txt").write_text("staged\n")
        git(self.repo, "add", "staged.txt")
        (self.repo / "notes.txt").write_text("untracked\n")
        snapshot = lambda: (git(self.repo, "rev-parse", "HEAD"), git(self.repo, "symbolic-ref", "HEAD"),  # noqa: E731
                            git(self.repo, "diff", "--cached"), git(self.repo, "diff"),
                            git(self.repo, "status", "--porcelain", "-uall"), (self.repo / "notes.txt").read_text())
        remote_refs = git(self.repo, "ls-remote", str(remote))
        accepted = self.accept()
        before = snapshot()
        self.assertTrue(any(item.startswith("missing-e2e") for item in accepted["bypassed_lint"]))
        self.assertEqual(git(self.repo, "show", "bong/spec-1:docs/plans/sub/tickets/T1.md").splitlines()[:3],
                         ["# [T1] Add subtraction", "Status: ready-for-agent", "Parent: #1"])
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", TEST)
        red = self.ok("red", "1-T1")
        self.assertEqual(red["red"]["failure_kind"], "missing name in approved source")
        self.assertIn("cannot import name 'sub'", red["red"]["reason"])
        self.write("src/calc.py", GOOD)
        green = self.ok("green", "1-T1")
        passed = self.ok("review", "1-T1", "--result", self.answer("pass"))
        self.assertEqual(passed["status"], "passed")
        self.assertEqual(passed["review"]["label"], "reported")
        self.assertEqual(git(self.repo, "rev-parse", "bong/spec-1-T1-a1"), green["candidate"])
        state = self.attempt()
        cwd = os.getcwd()
        os.chdir(self.repo)
        try:
            auth = bong_build.Project().auth
        finally:
            os.chdir(cwd)
        event = auth.load_event(auth.project_id, "1", "2", state["key"], "review-1")
        self.assertEqual(event["payload"]["record"]["head"], green["candidate"])
        self.assertEqual(event["payload"]["record"]["labels"]["independent"], "reported, not verified")
        self.assertEqual(snapshot(), before)
        self.assertEqual(git(self.repo, "ls-remote", str(remote)), remote_refs)
        self.assertIn("refs/bong/backup/1-T1-a1/begin", git(self.repo, "for-each-ref", "--format=%(refname)"))
        self.assertIn("staged.txt", git(self.repo, "show", "--stat", "refs/bong/backup/1-T1-a1/begin"))
        self.assertIn("/.bong/", (self.repo / ".git" / "info" / "exclude").read_text())

    def test_status_lets_a_new_process_continue_after_begin_and_after_red(self) -> None:
        self.accept()
        self.ok("begin", "1-T1")
        env = {**os.environ}

        def status():
            proc = subprocess.run([sys.executable, str(bong_build.SCRIPT), "status"], cwd=self.repo, env=env,
                                  capture_output=True, text=True, timeout=60)
            return json.loads(proc.stdout)

        def follow(next_text):
            line = next_text.split("then run: ", 1)[1]
            proc = subprocess.run(shlex.split(line), cwd=self.repo, env=env, capture_output=True, text=True, timeout=300)
            return json.loads(proc.stdout)

        after_begin = status()
        self.assertIn("Write the failing test", after_begin["tickets"][0]["brief"])
        self.write("tests/test_calc.py", TEST)
        self.assertEqual(follow(after_begin["next"])["status"], "ok")
        after_red = status()
        self.assertIn("Make the failing test pass", after_red["tickets"][0]["brief"])
        self.write("src/calc.py", GOOD)
        self.assertEqual(follow(after_red["next"])["status"], "ok")
        self.assertEqual(sorted(p.name for p in (self.repo / ".bong" / "worktrees").iterdir()), ["1-T1-a1"])

    # Stops -------------------------------------------------------------------------------------------

    def test_edit_in_the_main_checkout_stops_until_the_user_confirms(self) -> None:
        (self.repo / "README.md").write_text("dirty before\n")
        self.accept()
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", TEST)
        (self.repo / "README.md").write_text("dirty again\n")  # Same status line, different content.
        stop = self.refused("red", "1-T1", contains="README.md")
        self.assertIn("--main-changed-by-me", stop["next"])
        stop = self.refused("red", "1-T1", contains="README.md", cwd=self.wt())  # Run from inside the worktree.
        self.ok("red", "1-T1", "--main-changed-by-me", cwd=self.wt())

    def test_a_user_working_in_a_linked_worktree_is_the_checkout_that_is_watched(self) -> None:
        user = self.top / "feature"
        git(self.repo, "worktree", "add", "-q", "-b", "feature", str(user))
        self.repo = user
        self.accept()
        self.ok("begin", "1-T1")
        self.assertTrue(self.wt().is_dir())
        self.write("tests/test_calc.py", TEST)
        (user / "README.md").write_text("edited in the feature checkout\n")
        self.refused("red", "1-T1", contains="README.md", cwd=self.wt())

    def test_unexpected_harness_metadata_is_preserved_and_requires_a_decision(self):
        self.accept()
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", TEST)
        (self.wt() / ".pi").mkdir()
        self.write(".pi/local.json", "private fixture")
        for flags in ((), ("--compact",)):
            result = self.refused("red", "1-T1", *flags, contains=".pi/local.json")
            self.assertIn("ask the user", result["next"])
            self.assertIn("Never delete, move or revert", result["next"])
            self.assertEqual((Path(self.attempt()["worktree"]) / ".pi/local.json").read_text(), "private fixture")
            self.assertEqual(self.attempt()["stage"], "test")

    def test_out_of_scope_files_are_refused_at_red_and_green(self) -> None:
        self.accept()
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", TEST)
        self.write("src/calc.py", GOOD)
        self.refused("red", "1-T1", contains="src/calc.py")
        self.write("src/calc.py", BASE)
        self.ok("red", "1-T1")
        self.write("src/calc.py", GOOD)
        self.write("README.md", "worker edit\n")
        self.refused("green", "1-T1", contains="README.md")
        self.assertEqual(self.attempt()["tries"], 0)

    def test_changed_test_at_green_is_refused(self) -> None:
        self.to_red()
        self.write("src/calc.py", GOOD)
        self.write("tests/test_calc.py", TEST + "\n# weaker\n")
        self.refused("green", "1-T1", contains="tests/test_calc.py")

    def test_red_refuses_crash_unrelated_error_skip_and_zero_tests(self) -> None:
        self.accept()
        self.ok("begin", "1-T1")
        header = "import unittest\n\n\nclass Sub(unittest.TestCase):\n"
        cases = {
            "error that is not an assertion failure": header + "    def test_sub(self):\n        raise RuntimeError('boom')\n",
            "crash": "import os\nos._exit(3)\n",
            "skipped": header + "    @unittest.skip('later')\n    def test_sub(self):\n        pass\n",
            "zero tests": "import unittest\n",
            "already passing": header + "    def test_sub(self):\n        self.assertTrue(True)\n",
        }
        for problem, text in cases.items():
            with self.subTest(problem=problem):
                self.write("tests/test_calc.py", text)
                # A passing test that names no criterion ID is "no test was added", not "already passing" (item 9).
                expected = "No test was added for AC-1" if problem == "already passing" else problem
                self.assertIn(expected, self.refused("red", "1-T1")["error"])
        for name, text in {"unrelated import": "import not_a_module_xyz\n" + header + "    def test_a(self): pass\n",
                           "name error": header + "    def test_sub(self):\n        self.assertEqual(sub(5, 3), 2)\n"}.items():
            with self.subTest(problem=name):
                self.write("tests/test_calc.py", text)
                self.assertIn("not an assertion failure", self.refused("red", "1-T1")["error"])
        self.write("tests/test_calc.py", header + "    def test_add(self):\n        "
                   "from src.calc import add\n        self.assertEqual(add(5, 3), 2)\n")
        self.assertEqual(self.ok("red", "1-T1")["red"]["failure_kind"], "assertion")

    def test_a_missing_method_on_an_approved_class_is_a_valid_red(self) -> None:
        test = ("import unittest\nfrom src.calc import Calc\n\n\nclass Sub(unittest.TestCase):\n"
                "    def test_sub(self):\n        self.assertEqual(Calc().sub(5, 3), 2)\n")
        self.assertEqual(self.to_red(test)["red"]["failure_kind"], "missing name in approved source")

    def test_missing_name_red_needs_an_assertion_at_green(self) -> None:
        silent = ("import unittest\nfrom src.calc import sub\n\n\nclass Sub(unittest.TestCase):\n"
                  "    def test_sub(self):\n        sub(5, 3)\n")
        self.to_red(silent)
        self.write("src/calc.py", GOOD)
        self.refused("green", "1-T1", contains="without reaching an assertion")
        self.assertEqual(self.attempt()["tries"], 0)

    def test_a_bare_assert_counts_as_an_assertion(self) -> None:
        self.to_red("from src.calc import sub\nimport unittest\n\n\nclass Sub(unittest.TestCase):\n"
                    "    def test_sub(self):\n        assert sub(5, 3) == 2\n")
        self.write("src/calc.py", GOOD)
        self.ok("green", "1-T1")

    def test_a_write_after_the_candidate_commit_does_not_reach_the_result(self) -> None:
        self.to_red()
        self.write("src/calc.py", GOOD)
        original = bong_build.clean_checkout

        @contextlib.contextmanager
        def late_write(root, revision, overlay=None):
            self.write("src/calc.py", BAD)  # The worker keeps writing after the commit.
            with original(root, revision, overlay) as value:
                yield value

        with mock.patch.object(bong_build, "clean_checkout", late_write):
            green = self.ok("green", "1-T1")
        self.assertEqual(git(self.repo, "show", f"{green['candidate']}:src/calc.py"), GOOD.strip())

    def test_tests_marked_export_ignore_still_run(self) -> None:
        (self.repo / ".gitattributes").write_text("tests export-ignore\n")
        git(self.repo, "add", ".gitattributes")
        git(self.repo, "commit", "-qm", "attributes")
        self.to_green()

    def test_candidate_parent_is_the_base_and_a_switched_branch_is_refused(self) -> None:
        self.to_red()
        work = self.wt()
        self.write("junk.txt", "junk\n")
        git(work, "add", "junk.txt")
        git(work, "commit", "-qm", "junk")
        git(work, "rm", "-q", "junk.txt")
        git(work, "commit", "-qm", "remove junk")
        self.write("src/calc.py", GOOD)
        git(work, "switch", "-q", "-c", "elsewhere")
        self.refused("green", "1-T1", contains="not on its branch")
        git(work, "switch", "-q", "bong/spec-1-T1-a1")
        green = self.ok("green", "1-T1")
        self.assertEqual(git(self.repo, "rev-parse", f"{green['candidate']}^"), self.attempt()["base"])
        self.assertEqual(git(self.repo, "rev-parse", "bong/spec-1-T1-a1"), green["candidate"])
        self.assertNotEqual(git(self.repo, "rev-parse", "elsewhere"), green["candidate"])

    # Failure loop ------------------------------------------------------------------------------------

    def test_blocked_review_then_repair_then_pass(self) -> None:
        first = self.to_green()["candidate"]
        blocked = self.run_cmd("review", "1-T1", "--result",
                               self.answer("blocked", [{"file": "src/calc.py", "problem": "no docstring"}]))
        self.assertEqual(blocked["status"], "failed")
        self.assertIn("no docstring", blocked["brief"])
        self.assertIn(str(self.wt()), blocked["brief"])
        self.refused("green", "1-T1", contains="Nothing changed since the review")
        self.assertEqual(self.attempt()["tries"], 1)
        self.write("src/calc.py", GOOD.replace("def sub(a, b):\n", 'def sub(a, b):\n    """Subtract."""\n'))
        second = self.ok("green", "1-T1")["candidate"]
        self.assertEqual(git(self.repo, "rev-parse", f"{second}^"), first)
        self.refused("review", "1-T1", "--result", str(self.top / "missing.json"), contains="Get the review brief")
        stale = self.answer("pass", commit=first)
        self.refused("review", "1-T1", "--result", stale, contains="commit to review is")
        passed = self.ok("review", "1-T1", "--result", self.answer("pass", [{"file": "src/calc.py", "problem": "nit", "severity": "minor"}],
                                                                   fenced=True))
        self.assertEqual(passed["commit"], second)
        self.assertEqual(passed["review"]["findings"][0]["problem"], "nit")

    def test_third_failure_stops_then_abandon_and_retry_with_another_model(self) -> None:
        self.to_red()
        bad_impls = ["def sub(a, b): return a + b\n", "def sub(a, b): return a * b\n", "def sub(a, b): return a // b\n"]
        for n, impl in enumerate(bad_impls, 1):
            self.write("src/calc.py", impl)
            result = self.run_cmd("green", "1-T1")
            self.assertEqual(result["status"], "failed" if n < 3 else "stopped")
            self.assertEqual(result["tries"], n)
        # The choices sit in `options` (one per label, each with its command); `next` tells the user to choose one.
        self.assertEqual(result["next"], bong_build.CHOOSE_OPTIONS)
        self.assertEqual([o["label"] for o in result["options"]], ["diagnose", "continue", "amend", "abandon"])
        self.assertTrue(all(o["command"].startswith("python3 ") and o["what"] for o in result["options"]))
        self.write("src/calc.py", GOOD)
        self.refused("green", "1-T1", contains="not at this step")
        self.refused("abandon", "1-T1", contains="confirmation")
        self.ok("abandon", "1-T1", "--confirm")
        self.assertTrue(self.wt().exists())
        begun = self.ok("begin", "1-T1", "--worker-model", "other", "--more-tries", "3", "--confirm")
        self.assertEqual(begun["worktree"], str(self.wt(2)))
        self.assertEqual(begun["worker_model"]["value"], "other")
        self.write("tests/test_calc.py", TEST, attempt=2)
        self.ok("red", "1-T1")

    # Interruptions -----------------------------------------------------------------------------------

    def test_an_interrupted_begin_can_be_abandoned_and_begun_again(self) -> None:
        self.accept()
        for method in ("reserve", "begin_operation"):
            with self.subTest(interrupted=method):
                with mock.patch.object(bong_authority.Authority, method, side_effect=RuntimeError("killed")):
                    self.refused("begin", "1-T1", contains="killed")
                self.assertEqual(self.attempt()["stage"], "starting")
                self.ok("abandon", "1-T1", "--confirm")
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", TEST, attempt=3)
        self.ok("red", "1-T1")

    def test_an_interrupted_check_begin_can_be_abandoned_and_begun_again(self) -> None:
        self.accept(text=CHECK_PLAN)
        with mock.patch.object(bong_authority.Authority, "advance_phase", side_effect=RuntimeError("killed")):
            self.refused("begin", "1-T1", contains="killed")
        self.assertEqual(self.ok("begin", "1-T1")["attempt"], "1-T1-a1")  # Running begin again finishes it.
        self.assertEqual(self.attempt()["stage"], "implement")
        self.write("src/calc.py", GOOD)
        self.write("tests/test_calc.py", TEST)
        self.ok("green", "1-T1")

    def test_a_half_recorded_pass_can_be_abandoned_and_begun_again(self) -> None:
        self.to_green()
        answer = self.answer("pass")
        with mock.patch.object(bong_acceptance, "record_review", side_effect=RuntimeError("killed")):
            self.refused("review", "1-T1", "--result", answer, contains="killed")
        self.ok("abandon", "1-T1", "--confirm")
        self.ok("begin", "1-T1")

    def test_an_interrupted_accept_does_not_block_the_next_plan(self) -> None:
        with mock.patch.object(bong_authority.Authority, "bind_ticket", side_effect=RuntimeError("killed")):
            self.assertEqual(self.accept()["status"], "refused")
        other = self.accept(name="other.md", text=PLAN.format(verification=CHECK).replace("Subtraction", "Minus"))
        self.assertEqual(other["status"], "ok", other)
        self.assertEqual(other["spec"], "3")
        self.assertEqual(self.accept()["status"], "ok")

    # Plan problems -----------------------------------------------------------------------------------

    def test_accept_refuses_unusable_plans_and_warns_about_uncommitted_touched_files(self) -> None:
        for verification, problem in (("python3 -m unittest && echo done", "shell operators"),
                                      ("no-such-tool-xyz run", "not installed"), ("./check.sh", "not in the project")):
            with self.subTest(verification=verification):
                self.assertIn(problem, self.accept(verification)["error"])
        outside = PLAN.format(verification=CHECK).replace("Blocked by: none", "Blocked by: #9")
        self.assertIn("blocked only by tickets of this plan", self.accept(text=outside)["error"])
        glob = PLAN.format(verification=CHECK).replace("literal:tests/test_calc.py", "glob:**")
        self.assertIn("too broad", self.accept(text=glob)["error"])
        plan = self.repo / "docs" / "plans" / "sub.md"
        self.assertIn("revision", self.run_cmd("accept", str(plan), "--revision", "0" * 64, "--worker-model", "a",
                                               "--reviewer-model", "b")["error"])
        self.assertEqual(self.run_cmd("begin")["status"], "refused")  # Usage errors are JSON too.
        plan.write_text(PLAN.format(verification=CHECK))
        preview = self.run_cmd("accept", str(plan))
        self.assertEqual((preview["accepted"], preview["revision"]), (False, bong_tracker.plan_revision(plan.read_text())))
        self.assertIn("Only after they approve it", preview["next"])
        (self.repo / "src" / "calc.py").write_text(GOOD)
        accepted = self.accept()
        self.assertIn("src/calc.py", " ".join(accepted["warnings"]))

    def test_the_preview_names_every_problem_that_accept_would_refuse(self) -> None:
        plan = self.repo / "docs" / "plans" / "sub.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        good = PLAN.format(verification=CHECK)
        for change, problem in (
                (("## Tickets", "## Sources\n- docs/SRS.md | current (v1.2)\n\n## Tickets"), "A Sources line"),
                (("## Tickets", "## Sources\n- docs/missing.md | current\n\n## Tickets"), "does not exist"),
                (("- Blocked by: none", "- Blocked by: none\n- Parent: #4"), "Parent line"),
                (("literal:tests/test_calc.py", "glob:**"), "too broad"),
                (("Verification: " + CHECK, "Verification: no-such-tool-xyz run"), "not installed"),
                (("Verification: " + CHECK, "Verification: " + CHECK + " && echo done"), "shell operators"),
                (("## Tickets", "Setup: pip install -e . && echo ok\n\n## Tickets"), "Setup line"),
                (("## Tickets", "Tests: python3 -m pytest\n\n## Tickets"), "Tests line"),
                (("- Labels: ticket, ready-for-agent", "- Labels: ticket, needs-human"), "ready-for-agent"),
                (("- [ ] AC-1: sub(5, 3) returns 2", "- [ ] AC-1 (keeps): sub(5, 3) returns 2"), "(keeps)")):
            with self.subTest(problem=problem):
                plan.write_text(good.replace(*change))
                preview = self.run_cmd("accept", str(plan))
                self.assertEqual(preview["status"], "ok")
                self.assertTrue(any(problem in p for p in preview["open"]), preview)
                self.assertNotIn("Only after they approve it", preview["next"])
                refused = self.run_cmd("accept", str(plan), "--revision", preview["revision"], "--worker-model", "a",
                                       "--reviewer-model", "b", "--tracking", "local", "--delivery", "branch")
                self.assertIn(problem, refused["error"])
        for kind in ("superseded", "ignored"):  # Only a current source must exist.
            plan.write_text(good.replace("## Tickets", f"## Sources\n- docs/old.md | {kind}\n\n## Tickets"))
            self.assertEqual(self.run_cmd("accept", str(plan))["open"], [])
        plan.write_text(good)
        self.assertEqual(self.run_cmd("accept", str(plan))["open"], [])

    def test_an_older_installation_gets_one_warning_and_is_left_untouched(self) -> None:
        plan = self.repo / "docs" / "plans" / "sub.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text(PLAN.format(verification=CHECK))
        self.assertNotIn("older Bong", json.dumps(self.run_cmd("accept", str(plan))))
        for found, named in ((".bong/runtime/current.json", ".bong/runtime/"), (".bong/scripts/bong_flow.py", ".bong/scripts/"),
                             (".bong/config.json", ".bong/config.json")):
            with self.subTest(found=found):
                old = self.repo / found
                old.parent.mkdir(parents=True, exist_ok=True)
                old.write_text("{}")
                warning = " ".join(self.run_cmd("accept", str(plan))["warnings"])
                self.assertEqual(warning.count("older Bong"), 1)
                for text in (f"({named})", "left untouched", "with its own copy first", "not taken over"):
                    self.assertIn(text, warning)
                old.unlink()
                if old.parent.name != ".bong":
                    old.parent.rmdir()
                self.assertNotIn("warnings", self.run_cmd("accept", str(plan)))
        for found in (".bong/runtime/current.json", ".bong/config.json"):
            (self.repo / found).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / found).write_text("{}")
        self.assertIn("older Bong", " ".join(self.accept()["warnings"]))
        self.assertEqual((self.repo / ".bong/config.json").read_text(), "{}")
        self.assertEqual((self.repo / ".bong/runtime/current.json").read_text(), "{}")

    def test_a_check_that_cannot_start_at_green_is_not_a_worker_failure(self) -> None:
        (self.repo / "check.sh").write_text("#!/bin/sh\nexit 0\n")  # Committed without the executable bit.
        git(self.repo, "add", "check.sh")
        git(self.repo, "commit", "-qm", "check")
        self.accept("./check.sh")
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", TEST)
        self.ok("red", "1-T1")
        self.write("src/calc.py", GOOD)
        self.refused("green", "1-T1", contains="could not start")
        self.assertEqual(self.attempt()["tries"], 0)


    # Attack findings ---------------------------------------------------------------------------------

    def test_parallel_greens_are_serialised(self) -> None:
        self.to_red()
        self.write("src/calc.py", GOOD)
        command = [sys.executable, str(bong_build.SCRIPT), "green", "1-T1"]
        runs = [subprocess.Popen(command, cwd=self.repo, stdout=subprocess.PIPE, text=True) for _ in range(3)]
        results = sorted((json.loads(run.communicate(timeout=300)[0]) for run in runs), key=lambda r: r["status"])
        self.assertEqual([r["status"] for r in results], ["ok", "refused", "refused"])
        for loser in results[1:]:
            self.assertIn("not at this step", loser["error"])
        self.assertEqual(self.attempt()["stage"], "review")

    def test_a_deleted_accepting_checkout_can_be_replaced_by_a_new_accept(self) -> None:
        main, user = self.repo, self.top / "feature"
        git(main, "worktree", "add", "-q", "-b", "feature", str(user))
        self.repo = user
        self.accept()
        git(main, "worktree", "remove", "--force", str(user))
        self.repo = main
        stop = self.refused("begin", "1-T1", contains="no longer exists")
        self.assertIn("accept", stop["next"])
        self.assertEqual(self.accept()["status"], "ok")
        self.ok("begin", "1-T1")

    def test_a_hand_edited_ticket_file_shows_the_difference_and_the_ways_out(self) -> None:
        self.accept()
        edit = self.top / "edit"
        git(self.repo, "worktree", "add", "-q", str(edit), "bong/spec-1")
        ticket = edit / "docs" / "plans" / "sub" / "tickets" / "T1.md"
        ticket.write_text(ticket.read_text().replace("sub(5, 3) returns 2", "sub(5, 3) returns 3"))
        git(edit, "commit", "-qam", "hand edit")
        stop = self.refused("begin", "1-T1", contains="+- [ ] AC-1: sub(5, 3) returns 3")
        self.assertIn("git -C", stop["next"])
        self.assertIn("accept", stop["next"])
        git(edit, "switch", "-q", "--detach")
        restore = stop["next"].split("run: ", 1)[1].split(" (", 1)[0]
        subprocess.run(shlex.split(restore), check=True, capture_output=True)
        self.ok("begin", "1-T1")

    def test_ordinary_problems_get_plain_messages(self) -> None:
        self.to_red()
        subprocess.run(["rm", "-rf", str(self.wt())], check=True)
        stop = self.refused("green", "1-T1", contains="worktree")
        self.assertIn("abandon", stop["next"])
        self.ok("abandon", "1-T1", "--confirm")
        accepted = git(self.repo, "rev-parse", "bong/spec-1")  # Abandoning commits the ticket's status.
        git(self.repo, "branch", "-D", "bong/spec-1")
        stop = self.refused("begin", "1-T1", contains="bong/spec-1")
        self.assertIn(f"branch bong/spec-1 {accepted}", stop["next"])
        git(self.repo, "branch", "bong/spec-1", accepted)
        self.ok("begin", "1-T1")
        with mock.patch.object(bong_build, "judge_red", side_effect=RuntimeError("surprise")):
            self.write("tests/test_calc.py", TEST, attempt=2)
            surprise = self.refused("red", "1-T1", contains="surprise")
        self.assertNotIn("Nothing more was changed", surprise["next"])

    def test_missing_git_identity_is_refused_before_any_write(self) -> None:
        git(self.repo, "config", "--unset", "user.name")
        git(self.repo, "config", "--unset", "user.email")
        home = self.top / "empty-home"
        home.mkdir()
        with mock.patch.dict(os.environ, {"HOME": str(home), "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
                                          "GIT_CONFIG_NOSYSTEM": "1", "EMAIL": ""}):
            os.environ.pop("EMAIL")
            plan = self.repo / "docs" / "plans" / "sub.md"
            plan.parent.mkdir(parents=True, exist_ok=True)
            plan.write_text(PLAN.format(verification=CHECK))
            preview = self.run_cmd("accept", str(plan))
            point = " ".join(preview["open"])
            for text in ("no user name and email", "never invent", "git config --global user.name",
                         "git config --global user.email"):
                self.assertIn(text, point)
            self.assertNotIn("Only after they approve it", preview["next"])
            stop = self.accept()
            self.assertIn("no user name and email", stop["error"])
            self.assertIn("git config --global user.email", stop["next"])
            self.assertEqual(git(self.repo, "branch", "--list", "bong/*"), "")
            self.assertFalse(list((self.top / "home").glob("projects/*/authority.db")))
            with self.assertRaises(RuntimeError):  # No commit is ever made under a guessed author.
                bong_build.commit(self.repo, git(self.repo, "rev-parse", "HEAD^{tree}"), [], "guess")


    def test_a_same_size_edit_in_the_same_second_as_the_index_is_seen(self) -> None:
        # Git rehashes an entry only when the file is not older than the index. The copy must keep the index time.
        git(self.repo, "config", "core.trustctime", "false")
        path, old = self.repo / "README.md", 1_000_000_000
        os.utime(path, (old, old))
        git(self.repo, "add", "README.md")
        path.write_text("readmx\n")  # Same size as "readme\n".
        os.utime(path, (old, old))
        index = self.repo / ".git" / "index"
        os.utime(index, (old, old))
        _, tree = bong_build.work_tree(self.repo)
        self.assertEqual(git(self.repo, "cat-file", "blob", f"{tree}:README.md"), "readmx")

    def test_briefs_are_written_to_files_and_next_says_to_read_them(self) -> None:
        self.accept()
        begin = self.ok("begin", "1-T1")
        self.assertEqual(Path(begin["brief_file"]).read_text(), begin["brief"])
        self.assertIn(begin["brief_file"], begin["next"])
        self.assertIn("read and follow", begin["next"])
        self.write("tests/test_calc.py", TEST)
        red = self.ok("red", "1-T1")
        self.assertEqual(Path(red["brief_file"]).read_text(), red["brief"])
        self.assertNotEqual(red["brief_file"], begin["brief_file"])
        self.write("src/calc.py", GOOD)
        self.ok("green", "1-T1")
        review = self.ok("review", "1-T1")
        self.assertEqual(Path(review["brief_file"]).read_text(), review["brief"])
        self.assertIn("only the JSON object", review["next"])


    # Whole plans -------------------------------------------------------------------------------------

    def pass_review(self, key) -> dict:
        brief = self.ok("review", key)
        path = self.top / f"answer-{key}-{len(list(self.top.glob('answer-*')))}.json"
        ids = [c["id"] for c in self.state()["tickets"][key]["criteria"]]  # Every pass gives evidence per criterion now.
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass", "findings": [],
                                    "criteria": {i: "checked by the test" for i in ids}}))
        return self.ok("review", key, "--result", str(path))

    def test_a_blocked_ticket_waits_for_its_blocker_to_merge(self) -> None:
        self.assertEqual(self.accept(text=TWO).get("tickets"), ["1-T1", "1-T2"])
        self.refused("begin", "1-T2", contains="T1")
        self.assertIn("begin 1-T1", self.ok("status")["next"])
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", TEST)
        self.ok("red", "1-T1")
        self.write("src/calc.py", GOOD)
        self.ok("green", "1-T1")
        self.refused("merge", "1-T1", contains="not at this step")
        self.pass_review("1-T1")
        merged = self.ok("merge", "1-T1")
        tip = git(self.repo, "rev-parse", "bong/spec-1")
        self.assertEqual(merged["merge"], tip)
        self.assertEqual(git(self.repo, "rev-parse", f"{tip}^2"), self.attempt()["candidate"])
        changed = git(self.repo, "diff", "--name-only", self.attempt()["candidate"], tip)
        self.assertEqual(changed, "docs/plans/sub/tickets/T1.md")
        self.assertIn("Status: done", git(self.repo, "show", f"{tip}:docs/plans/sub/tickets/T1.md"))
        self.assertIn("begin 1-T2", merged["next"])
        wt2 = self.repo / ".bong" / "worktrees" / "1-T2-a1"
        self.ok("begin", "1-T2")
        (wt2 / "tests/test_mul.py").write_text(MUL_TEST)
        self.ok("red", "1-T2")
        (wt2 / "src/calc.py").write_text(GOOD + MUL)
        self.ok("green", "1-T2")
        self.pass_review("1-T2")
        self.assertIn("finish 1", self.ok("merge", "1-T2")["next"])
        # A hand edit after a merge is restored to the last commit Bong made, which keeps the merged work.
        edit = self.top / "edit"
        git(self.repo, "worktree", "add", "-q", str(edit), "bong/spec-1")
        (edit / "docs/plans/sub/tickets/T2.md").write_text("changed\n")
        git(edit, "commit", "-qam", "hand edit")
        git(edit, "switch", "-q", "--detach")
        stop = self.refused("finish", "1", contains="differ from")
        self.assertIn(f"branch -f bong/spec-1 {git(self.repo, 'rev-parse', 'bong/spec-1^')}", stop["next"])


    def build(self, key, red_files, green_files) -> dict:
        self.ok("begin", key)
        folder = self.repo / ".bong" / "worktrees" / f"{key}-a{len(self.state()['tickets'][key]['attempts'])}"
        for path, text in red_files.items():
            (folder / path).write_text(text)
        self.ok("red", key)
        for path, text in green_files.items():
            (folder / path).write_text(text)
        self.ok("green", key)
        self.pass_review(key)
        return self.ok("merge", key)

    def state(self) -> dict:
        return json.loads(next((self.top / "home" / "projects").glob("*/state.json")).read_text())

    def test_several_criteria_each_need_a_named_failing_test(self) -> None:
        self.assertEqual(bong_build.cases_for("AC-1", ["m.C.test_ac1_x", "m.C.test_AC_1", "m.C.test_ac10", "m.C.testac1"]),
                         ["m.C.test_ac1_x", "m.C.test_AC_1", "m.C.testac1"])
        plan = PLAN.format(verification=CHECK).replace("- [ ] AC-1: sub(5, 3) returns 2",
                                                       "- [ ] AC-1: sub(5, 3) returns 2\n- [ ] AC-3: sub(3, 5) returns -2")
        self.accept(text=plan)
        begin = self.ok("begin", "1-T1")
        self.assertIn("test_ac1_", begin["brief"])
        one = TEST.replace("def test_sub", "def test_ac1_sub")
        self.write("tests/test_calc.py", one)
        stop = self.refused("red", "1-T1", contains="AC-3")
        self.assertNotIn("AC-1", stop["error"])
        sub = "getattr(calc, 'sub', calc.add)"  # Fails on an assertion before sub exists.
        self.write("tests/test_calc.py", "import unittest\nfrom src import calc\n\n\nclass Sub(unittest.TestCase):\n"
                   f"    def test_ac1_sub(self):\n        self.assertEqual({sub}(5, 3), 2)\n\n"
                   f"    def test_ac_3_negative(self):\n        self.assertEqual({sub}(3, 5), -2)\n")
        red = self.ok("red", "1-T1")
        self.assertEqual({k: len(v) for k, v in red["red"]["cases"].items()}, {"AC-1": 1, "AC-3": 1})
        self.write("src/calc.py", GOOD)
        self.ok("green", "1-T1")
        events = self.attempt()["events"]
        self.assertIn("-2", events["red:AC-3"]["observed_reason"])
        self.assertNotIn("-2", events["red:AC-1"]["observed_reason"])
        for name in ("red:AC-1", "red:AC-3", "green-1:AC-1", "green-1:AC-3"):
            self.assertIn(name, events)
        self.pass_review("1-T1")
        self.ok("merge", "1-T1")

    def test_an_existing_failing_test_is_accepted_at_red(self) -> None:
        (self.repo / "tests/test_calc.py").write_text(TEST)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "failing test first")
        self.accept()
        self.ok("begin", "1-T1")
        red = self.ok("red", "1-T1")
        self.assertTrue(red["red"]["existing_tests"])
        self.assertTrue(self.attempt()["events"]["red:AC-1"]["existing_tests"])

    def test_status_is_committed_only_at_accept_abandon_and_merge(self) -> None:
        self.to_red()
        self.ok("abandon", "1-T1", "--confirm")
        ticket = git(self.repo, "show", "bong/spec-1:docs/plans/sub/tickets/T1.md")
        self.assertIn("Status: ready-for-agent (attempt 1-T1-a1 abandoned)", ticket)
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", TEST, attempt=2)
        self.ok("red", "1-T1")
        self.write("src/calc.py", GOOD, attempt=2)
        self.ok("green", "1-T1")
        self.pass_review("1-T1")
        self.assertEqual(git(self.repo, "rev-list", "--count", "main..bong/spec-1"), "2")  # Accept and abandon.
        self.ok("merge", "1-T1")
        log = git(self.repo, "log", "--first-parent", "--format=%s", "main..bong/spec-1").split("\n")
        self.assertEqual(log, ["Merge T1 into bong/spec-1", "Abandon attempt 1-T1-a1", "Accept plan: Subtraction"])

    def test_a_merge_whose_check_fails_moves_nothing(self) -> None:
        self.to_green()
        self.pass_review("1-T1")
        tip = git(self.repo, "rev-parse", "bong/spec-1")
        with mock.patch.object(bong_build, "changed", return_value=["src/calc.py"]), \
                mock.patch.object(bong_build, "run_check", return_value={"exit": 1, "passed": False, "tail": "boom"}):
            self.assertEqual(self.run_cmd("merge", "1-T1")["status"], "failed")
        self.assertEqual(git(self.repo, "rev-parse", "bong/spec-1"), tip)
        self.assertEqual(self.attempt()["stage"], "passed")
        self.ok("abandon", "1-T1", "--confirm")
        self.ok("begin", "1-T1")

    def test_finish_blocks_then_delivers_a_branch_that_merges(self) -> None:
        self.accept(text=TWO)
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        self.refused("finish", "1", contains="1-T2")
        self.build("1-T2", {"tests/test_mul.py": MUL_TEST}, {"src/calc.py": GOOD + MUL})
        brief = self.ok("finish", "1")
        for text in ("AC-1", "AC-2", "goal", "Report everything that blocks in this one answer."):
            self.assertIn(text, brief["brief"])
        path = self.top / "final.json"
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "blocked",
                                    "findings": [{"file": "src/calc.py", "problem": "no docstrings"}]}))
        blocked = self.run_cmd("finish", "1", "--result", str(path))
        self.assertEqual(blocked["status"], "blocked")
        self.assertIn("--deliver-with-findings", blocked["next"])
        self.assertIn("--onto 1", blocked["next"])
        # A follow-up plan starts from the plan's branch, and status turns to it.
        follow = self.repo / "docs/plans/next.md"
        follow.write_text(PLAN.format(verification=CHECK).replace("Subtraction", "Docs").replace("T1", "T9")
                          .replace("AC-1", "AC-9"))
        self.assertIn("--onto 1", self.ok("accept", str(follow), "--onto", "1")["next"])
        accepted = self.run_cmd("accept", str(follow), "--revision", bong_tracker.plan_revision(follow.read_text()),
                                "--onto", "1")
        self.assertEqual(git(self.repo, "rev-parse", f"{accepted['commit']}^"), git(self.repo, "rev-parse", "bong/spec-1"))
        self.assertIn("begin 4-T9", self.ok("status")["next"])
        done = self.ok("finish", "1", "--deliver-with-findings")
        self.assertEqual(done["delivered"], "branch")
        self.assertEqual(done["findings"][0]["problem"], "no docstrings")
        warning = " ".join(done["warnings"])
        self.assertIn("docs/plans/sub.md", warning)  # The plan file is still untracked in the checkout.
        subprocess.run(shlex.split(warning.split("remove them first: ", 1)[1].split(". ", 1)[0]), check=True)
        subprocess.run(shlex.split(done["merge_command"]), check=True, capture_output=True)
        self.assertIn("def mul", (self.repo / "src/calc.py").read_text())

    def test_pr_delivery_pushes_only_the_plan_branch_and_opens_a_draft(self) -> None:
        remote = self.top / "remote.git"
        git(self.top, "init", "-q", "--bare", str(remote))
        git(self.repo, "remote", "add", "origin", "https://github.com/example/shop.git")
        git(self.repo, "config", f"url.{remote}.insteadOf", "https://github.com/example/shop.git")
        tools = self.top / "bin"
        tools.mkdir()
        (tools / "gh").write_text(f"#!/bin/sh\necho \"$@\" >> {self.top}/gh-args\n"
                                  "[ \"$2\" = create ] && echo https://github.com/example/shop/pull/7\nexit 0\n")
        (tools / "gh").chmod(0o755)
        os.environ["PATH"] = f"{tools}:{os.environ['PATH']}"
        plan = self.repo / "docs/plans/sub.md"
        plan.parent.mkdir(parents=True)
        plan.write_text(PLAN.format(verification=CHECK))
        self.ok("accept", str(plan), "--revision", bong_tracker.plan_revision(plan.read_text()), "--worker-model",
                "small", "--reviewer-model", "large", "--tracking", "local", "--delivery", "pr")
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        brief = self.ok("finish", "1")
        path = self.top / "final.json"
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass", "findings": []}))
        waiting = self.ok("finish", "1", "--result", str(path))
        self.assertIn("--push-approved", waiting["next"])
        self.assertEqual(git(remote, "for-each-ref", "--format=%(refname)"), "")
        done = self.ok("finish", "1", "--push-approved")
        self.assertEqual(done["pull_request"], "https://github.com/example/shop/pull/7")
        self.assertEqual(git(remote, "for-each-ref", "--format=%(refname)"), "refs/heads/bong/spec-1")
        self.assertIn("--draft --head bong/spec-1 --base main", (self.top / "gh-args").read_text())

    def test_pr_delivery_refuses_other_hosts(self) -> None:
        remote = self.top / "remote.git"
        git(self.top, "init", "-q", "--bare", str(remote))
        git(self.repo, "remote", "add", "origin", "https://bitbucket.org/example/shop.git")
        git(self.repo, "config", f"url.{remote}.insteadOf", "https://bitbucket.org/example/shop.git")
        self.accept()
        state_path = next((self.top / "home" / "projects").glob("*/state.json"))
        state = json.loads(state_path.read_text())
        state["plans"]["1"]["delivery"] = "pr"
        state_path.write_text(json.dumps(state))
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        brief = self.ok("finish", "1")
        path = self.top / "final.json"
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass", "findings": []}))
        self.ok("finish", "1", "--result", str(path))
        self.refused("finish", "1", "--push-approved", contains="not in this version")
        self.assertEqual(git(remote, "for-each-ref", "--format=%(refname)"), "")

    def test_the_preview_shows_choices_and_accept_remembers_them(self) -> None:
        git(self.repo, "remote", "add", "origin", "git@github.com:example/shop.git")
        plan = self.repo / "docs/plans/sub.md"
        plan.parent.mkdir(parents=True)
        plan.write_text(PLAN.format(verification=CHECK))
        preview = self.ok("accept", str(plan))
        self.assertEqual(preview["harness"]["harness"], "codex")
        self.assertEqual([o["name"] for o in preview["tracking"]["options"]], ["local"])
        self.assertIn("not in this version", preview["tracking"]["not_in_this_version"])
        self.assertEqual([o["name"] for o in preview["delivery"]["options"]], ["branch", "pr"])
        self.assertIn("--tracking", preview["next"])
        revision = bong_tracker.plan_revision(plan.read_text())
        self.assertIn("gh cannot read example/shop", preview["tracking"]["github"])
        self.refused("accept", str(plan), "--revision", revision, "--worker-model", "a", "--reviewer-model", "b",
                     "--tracking", "github", "--delivery", "branch", contains="GitHub issues cannot be used")
        self.refused("accept", str(plan), "--revision", revision, "--worker-model", "a", "--reviewer-model", "b",
                     "--tracking", "gitlab", "--delivery", "branch", contains="GitLab issues cannot be used")
        self.assertEqual(self.accept()["status"], "ok")
        preview = self.ok("accept", str(plan))
        self.assertEqual(preview["remembered"], {"worker": "small", "reviewer": "large", "tracking": "local",
                                                 "delivery": "branch"})
        self.assertNotIn("--tracking", preview["next"])
        settings = json.loads((self.top / "home" / "settings.json").read_text())
        self.assertEqual(settings["models"]["codex"], {"worker": "small", "reviewer": "large"})
        second = self.repo / "docs/plans/other.md"
        second.write_text(PLAN.format(verification=CHECK).replace("Subtraction", "Other").replace("T1", "T5")
                          .replace("AC-1", "AC-5"))
        self.ok("accept", str(second), "--revision", bong_tracker.plan_revision(second.read_text()))


    def test_an_interrupted_merge_finishes_on_the_next_run(self) -> None:
        self.accept(text=TWO)
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", TEST)
        self.ok("red", "1-T1")
        self.write("src/calc.py", GOOD)
        self.ok("green", "1-T1")
        self.pass_review("1-T1")
        with mock.patch.object(bong_build, "release", side_effect=RuntimeError("interrupted")):
            self.refused("merge", "1-T1", contains="interrupted")
        self.assertEqual(self.attempt()["stage"], "merging")
        self.ok("merge", "1-T1")
        self.ok("begin", "1-T2")
        raw = subprocess.run(["git", "cat-file", "-p", "bong/spec-1:docs/plans/sub/tickets/T1.md"], cwd=self.repo,
                             capture_output=True, text=True).stdout
        self.assertTrue(raw.endswith("\n"))

    # Review isolation and recovery -------------------------------------------------------------------

    def test_reviews_work_in_their_own_copy_and_a_damaged_checkout_gets_recovery_steps(self) -> None:
        self.to_green()
        brief = self.ok("review", "1-T1")
        copy = self.repo / ".bong" / "worktrees" / "1-T1-a1-review-1"
        self.assertIn(str(copy), brief["brief"])
        self.assertNotIn(f"{self.repo} ", brief["brief"].replace(str(self.repo / ".bong"), ""))
        self.assertEqual(git(copy, "rev-parse", "HEAD"), brief["commit"])
        self.assertEqual(subprocess.run(["git", "symbolic-ref", "-q", "HEAD"], cwd=copy).returncode, 1)
        self.assertIn("fresh reviewer", brief["next"])
        refs = git(self.repo, "for-each-ref", "--format=%(refname)", "refs/bong/backup/1-T1-a1/")
        self.assertIn("refs/bong/backup/1-T1-a1/review-1", refs)
        # What a careless reviewer did in the live run: clean the user's checkout and detach it.
        git(self.repo, "clean", "-fdq")
        git(self.repo, "checkout", "-q", "--detach", brief["commit"])
        plan_text = (self.repo / "docs/plans/sub.md").read_text()
        answer = self.answer_file("pass", brief["commit"])
        stop = self.refused("review", "1-T1", "--result", answer, contains="main checkout changed")
        self.assertIn("are not removed", stop["next"])
        steps = [line.split(": ", 1)[1] for line in stop["next"].split("\n") if line.startswith(("1. Run: ", "2. Run: "))]
        self.assertEqual(len(steps), 2, stop["next"])
        self.assertIn("--source=refs/bong/backup/1-T1-a1/review-1", steps[1])
        for step in steps:
            subprocess.run(shlex.split(step), check=True, capture_output=True)
        self.assertEqual((self.repo / "docs/plans/sub.md").read_text(), plan_text)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "?? docs/")
        self.assertEqual(self.ok("review", "1-T1", "--result", answer)["status"], "passed")
        self.assertFalse(copy.exists())

    def answer_file(self, verdict, commit, findings=()) -> str:
        path = self.top / f"answer-{verdict}-{len(list(self.top.glob('answer-*')))}.json"
        path.write_text(json.dumps({"commit": commit, "verdict": verdict, "findings": list(findings),
                                    **({"criteria": self.pass_criteria(commit)} if verdict == "pass" else {})}))
        return str(path)

    def test_the_final_review_has_its_own_copy_and_checks_the_main_checkout(self) -> None:
        self.accept()
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        brief = self.ok("finish", "1")
        copy = self.repo / ".bong" / "worktrees" / "plan-1-final-1"
        self.assertIn(f"See the change with: git -C {copy} diff", brief["brief"])  # Runs from any directory.
        self.assertNotIn(str(self.repo) + " ", brief["brief"])
        self.assertIn("refs/bong/backup/plan-1/final-1", git(self.repo, "for-each-ref", "--format=%(refname)"))
        (self.repo / "README.md").write_text("changed by someone\n")
        answer = self.answer_file("blocked", brief["commit"], [{"file": "a", "problem": "b"}])
        self.refused("finish", "1", "--result", answer, contains="main checkout changed")
        self.run_cmd("finish", "1", "--result", answer, "--main-changed-by-me")
        self.assertFalse(copy.exists())
        # Delivering with findings needs the commit that was reviewed.
        tip = git(self.repo, "rev-parse", "bong/spec-1")
        moved = git(self.repo, "commit-tree", f"{tip}^{{tree}}", "-p", tip, "-m", "someone else")
        git(self.repo, "update-ref", "refs/heads/bong/spec-1", moved)
        self.refused("finish", "1", "--deliver-with-findings", contains="moved")

    def test_a_checked_out_plan_branch_is_never_moved(self) -> None:
        self.to_green()
        self.pass_review("1-T1")
        other = self.top / "look"
        git(self.repo, "worktree", "add", "-q", str(other), "bong/spec-1")
        self.refused("merge", "1-T1", contains=str(other))
        self.refused("abandon", "1-T1", "--confirm", contains=str(other))
        git(other, "switch", "-q", "--detach")
        merged = self.ok("merge", "1-T1")
        self.assertFalse(self.wt().exists())  # A clean merged attempt leaves no folder or branch behind.
        self.assertEqual(git(self.repo, "branch", "--list", "bong/spec-1-T1-a1"), "")
        self.assertIn("decides", self.ok("finish", "1", "--result", self.answer_file(
            "pass", self.ok("finish", "1")["commit"]))["next"])
        self.assertTrue(merged["merge"])

    def test_an_existing_pull_request_is_reused(self) -> None:
        remote = self.top / "remote.git"
        git(self.top, "init", "-q", "--bare", str(remote))
        git(self.repo, "remote", "add", "origin", "https://github.com/example/shop.git")
        git(self.repo, "config", f"url.{remote}.insteadOf", "https://github.com/example/shop.git")
        tools = self.top / "bin"
        tools.mkdir()
        (tools / "gh").write_text(f"#!/bin/sh\necho \"$@\" >> {self.top}/gh-args\n"
                                  "[ \"$2\" = list ] && echo https://github.com/example/shop/pull/3\nexit 0\n")
        (tools / "gh").chmod(0o755)
        os.environ["PATH"] = f"{tools}:{os.environ['PATH']}"
        self.accept()
        state_path = next((self.top / "home" / "projects").glob("*/state.json"))
        state = json.loads(state_path.read_text())
        state["plans"]["1"]["delivery"] = "pr"
        state_path.write_text(json.dumps(state))
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        self.ok("finish", "1", "--result", self.answer_file("pass", self.ok("finish", "1")["commit"]))
        done = self.ok("finish", "1", "--push-approved")
        self.assertEqual(done["pull_request"], "https://github.com/example/shop/pull/3")
        self.assertNotIn("create", (self.top / "gh-args").read_text())

    def test_a_test_that_reads_stdin_does_not_hang(self) -> None:
        reader, writer = os.pipe()  # A stdin that never ends, like an interactive session's.
        saved = os.dup(0)
        os.dup2(reader, 0)
        self.addCleanup(lambda: (os.dup2(saved, 0), os.close(saved), os.close(reader), os.close(writer)))
        with mock.patch("bong_build_checks.TEST_TIMEOUT_S", 20):
            self.to_red(TEST.replace("    def test_sub(self):\n", "    def test_sub(self):\n        import sys\n"
                                     "        sys.stdin.read()\n"))
            self.write("src/calc.py", GOOD)  # The test reaches the read only once sub exists.
            self.ok("green", "1-T1")

    def test_a_changed_plan_cannot_be_accepted_while_its_attempt_is_open(self) -> None:
        self.to_red()
        changed = PLAN.format(verification=CHECK).replace("- Add sub(a, b) to src/calc.py", "- Add sub(a, b) to calc")
        stop = self.accept(text=changed)
        self.assertEqual(stop["status"], "refused")
        self.assertIn("1-T1-a1", stop["error"])
        self.assertIn("abandon 1-T1 --confirm", stop["next"])
        self.ok("abandon", "1-T1", "--confirm")
        accepted = self.accept(text=changed)
        self.ok("begin", accepted["tickets"][0])


    # Methods and other test runners -------------------------------------------------------------------

    def project_auth(self):
        cwd = os.getcwd()
        os.chdir(self.repo)
        try:
            project = bong_build.Project()
        finally:
            os.chdir(cwd)
        self.addCleanup(os.close, project.lock)
        return project

    def test_a_plan_without_a_method_keeps_its_fingerprint_and_a_method_changes_it(self) -> None:
        def fingerprint(text):
            tickets = bong_tracker.parse_plan_markdown(text)["tickets"]
            return bong_tracker.approved_plan_intents(tickets, bong_tracker.plan_revision(text))["T1"]["fingerprint"]
        plain = PLAN.format(verification=CHECK)
        self.assertEqual(fingerprint(plain), "831d523f2e5e252cdaac64540bf702e99a69d550783f618f99e1ddae9fdb6294")
        self.assertNotEqual(fingerprint(CHECK_PLAN), fingerprint(plain))
        self.assertEqual(self.accept(text=CHECK_PLAN.replace("Method: check", "Method: guess"))["status"], "refused")

    def test_a_check_ticket_records_the_base_and_needs_no_failing_test(self) -> None:
        self.accept(text=CHECK_PLAN)
        begun = self.ok("begin", "1-T1")
        self.assertEqual((begun["method"], begun["before"]["outcome"], begun["before"]["label"]), ("check", "failed", "observed"))  # No tests yet.
        self.assertIn("Do the work so that the check passes", begun["brief"])
        self.assertEqual(self.attempt()["stage"], "implement")
        self.write("src/calc.py", GOOD)
        self.write("tests/test_calc.py", TEST)
        self.ok("green", "1-T1")
        brief = self.ok("review", "1-T1")["brief"]
        self.assertIn("no failing test was recorded; this ticket was approved as a check", brief.lower())
        self.ok("review", "1-T1", "--result", self.answer_file("pass", self.attempt()["candidate"]))
        self.ok("merge", "1-T1")

    def test_a_unittest_run_of_zero_tests_or_only_skipped_tests_never_passes(self) -> None:
        checks = sys.modules["bong_build_checks"]
        for name, output, passed in (("none", "Ran 0 tests in 0.000s\n\nOK", False),
                                     ("skipped", "..\nRan 2 tests in 0.001s\n\nOK (skipped=2)", False),
                                     ("some", "Ran 3 tests in 0.001s\n\nOK (skipped=1)", True),
                                     ("one", "Ran 1 test in 0.001s\n\nOK", True),
                                     ("other", "all good", True)):
            with self.subTest(name=name):
                script = self.top / f"fake_{name}.py"
                script.write_text(f"import sys\nsys.stderr.write({output!r} + '\\n')\n")  # Exits 0, as Python 3.10 does.
                result = checks.run_check(self.repo, f"{sys.executable} {script}")
                self.assertEqual(result["passed"], passed, result)
                if not passed:
                    self.assertIn("never counts as a pass", result["tail"])
        fake = "import sys\nsys.stderr.write('Ran 0 tests in 0.000s\\n\\nOK\\n')\n"
        (self.repo / "check0.py").write_text(fake)
        git(self.repo, "add", "check0.py")
        git(self.repo, "commit", "-qm", "fake check")
        self.accept(text=CHECK_PLAN.replace(CHECK, "python3 check0.py"))
        self.assertEqual(self.ok("begin", "1-T1")["before"]["outcome"], "failed")
        self.write("src/calc.py", GOOD)
        self.assertEqual(self.run_cmd("green", "1-T1")["status"], "failed")

    def test_a_failing_check_on_the_candidate_is_a_failed_try(self) -> None:
        self.accept(text=CHECK_PLAN)
        self.ok("begin", "1-T1")
        self.refused("green", "1-T1", contains="Nothing changed since the base")
        self.write("tests/test_calc.py", TEST)
        self.write("src/calc.py", BAD)
        self.assertEqual(self.run_cmd("green", "1-T1")["status"], "failed")
        self.assertEqual(self.attempt()["tries"], 1)

    def test_an_inspection_ticket_takes_documents_only_and_needs_evidence_per_criterion(self) -> None:
        self.refused("accept", "x", contains="")  # Parser sanity: an unknown plan path is refused.
        self.assertIn("only documents", self.accept(text=DOC_PLAN.replace(
            "literal:docs/guide.md", "literal:docs/guide.md, literal:src/calc.py"))["error"])
        self.ok("accept", str(self.repo / "docs/plans/sub.md"), "--revision", bong_tracker.plan_revision(
            (self.repo / "docs/plans/sub.md").write_text(DOC_PLAN) and DOC_PLAN), "--tracking", "local",
            "--delivery", "branch", "--worker-model", "small", "--reviewer-model", "large")
        begun = self.ok("begin", "1-T1")
        self.assertEqual(begun["before"]["outcome"], "not_run")
        (self.wt() / "docs").mkdir(exist_ok=True)
        self.write("docs/guide.md", "# Guide\n\nsub(5, 3) returns 2.\n")
        self.ok("green", "1-T1")
        brief = self.ok("review", "1-T1")["brief"]
        self.assertIn("Nothing was run and no test was recorded", brief)
        head = self.attempt()["candidate"]
        path = self.top / "answer-doc.json"
        path.write_text(json.dumps({"commit": head, "verdict": "pass", "findings": [], "criteria": {"AC-1": "line 3"}}))
        self.refused("review", "1-T1", "--result", str(path), contains="Missing or empty: AC-2")
        path.write_text(json.dumps({"commit": head, "verdict": "pass", "findings": [],
                                    "criteria": {"AC-1": "line 3", "AC-2": "line 3 gives 5 - 3"}}))
        self.ok("review", "1-T1", "--result", str(path))
        self.ok("merge", "1-T1")

    def test_the_method_comes_only_from_the_approved_intent(self) -> None:
        # A tdd ticket cannot move on with check-shaped evidence.
        self.accept()
        self.ok("begin", "1-T1")
        project = self.project_auth()
        ticket, attempt = project.state["tickets"]["1-T1"], project.state["attempts"]["1-T1-a1"]
        attempt["before"] = {"outcome": "passed", "tail": ""}
        with self.assertRaisesRegex(bong_authority.AuthorityError, "protected Red does not prove"):
            bong_build.record_before(project, {**ticket, "method": "check"}, attempt)
        # An inspection ticket cannot pass without evidence for every criterion, even if the controller skips it.
        self.setUp()
        self.ok("accept", str(self.repo / "docs/plans/sub.md"), "--revision", bong_tracker.plan_revision(
            (self.repo / "docs/plans").mkdir(parents=True, exist_ok=True) or (self.repo / "docs/plans/sub.md").write_text(DOC_PLAN)
            and DOC_PLAN), "--tracking", "local", "--delivery", "branch", "--worker-model", "small", "--reviewer-model", "large")
        self.ok("begin", "1-T1")
        (self.wt() / "docs").mkdir(exist_ok=True)
        self.write("docs/guide.md", "# Guide\n")
        self.ok("green", "1-T1")
        self.ok("review", "1-T1")
        project = self.project_auth()
        ticket, attempt = project.state["tickets"]["1-T1"], project.state["attempts"]["1-T1-a1"]
        with self.assertRaisesRegex(Exception, "inspection review needs evidence"):
            bong_build.record_pass(project, ticket, attempt, "reviewer:large", "e" * 64, "review-1",
                                   {"criteria": {"AC-1": "ok"}})

    def test_a_tdd_review_with_before_shaped_cycles_is_refused(self) -> None:
        self.to_green()
        project = self.project_auth()
        ticket, attempt = project.state["tickets"]["1-T1"], project.state["attempts"]["1-T1-a1"]
        real = bong_build.cycle_summary
        forged = lambda *a: {**real(*a), "red": {**real(*a)["red"], "outcome": "passed"}}  # noqa: E731
        forged = lambda *a: {**real(*a), "method": "check", "red": {**real(*a)["red"], "outcome": "passed"}}  # noqa: E731
        with mock.patch.object(bong_build, "cycle_summary", forged), \
                self.assertRaisesRegex(ValueError, "review test cycle is incomplete"):
            bong_build.record_pass(project, ticket, attempt, "reviewer:large", "e" * 64, "review-1",
                                   {"criteria": {"AC-1": "ok"}})

    def runner_project(self) -> None:
        for path, text in {"tools/junit.py": FAKE_RUNNER, "tools/setup.py": SETUP, ".gitignore": "build/\n"}.items():
            (self.repo / path).parent.mkdir(exist_ok=True)
            (self.repo / path).write_text(text)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "tools")
        self.assertEqual(self.accept(text=RUNNER_PLAN)["status"], "ok")
        self.ok("begin", "1-T1")

    def test_another_runner_reports_junit_and_setup_failure_is_not_a_try(self) -> None:
        self.runner_project()
        self.assertIn("Bong runs the tests with: python3 tools/junit.py", self.attempt()["brief"])
        self.assertIn("run the plan's setup command in your folder: python3 tools/setup.py", self.attempt()["brief"])
        self.write("src/calc.test.py", JS_TEST)
        red = self.ok("red", "1-T1")
        self.assertEqual(red["red"]["failure_kind"], "assertion")
        self.write("src/calc.py", GOOD)
        (self.wt() / "build").mkdir()  # What a setup command leaves behind, ignored by the project.
        self.write("build/cache", "x")
        with mock.patch.dict(os.environ, {"BONG_TEST_SETUP_FAIL": "1"}):
            self.refused("green", "1-T1", contains="setup command")
        self.assertEqual(self.attempt()["tries"], 0)
        self.ok("green", "1-T1")

    def test_a_reported_failure_needs_the_users_confirmation_and_skips_never_pass(self) -> None:
        self.runner_project()
        self.write("src/calc.test.py", JS_TEST.replace("assert getattr(calc, 'sub', max)(5, 3) == 2, 'sub(5, 3) should be 2'",
                                                       "raise TypeError('no sub yet')"))
        refused = self.refused("red", "1-T1", contains="no sub yet")
        self.assertIn("--failure-confirmed", refused["next"])
        for body, problem in (("class Skip(Exception):\n    pass\n\n\ndef test_ac1():\n    raise Skip('later')\n", "skipped"),
                              ("# nowrite\ndef test_ac1():\n    assert False\n", "JUnit"),
                              ("def test_ac1():\n    pass\n", "already passing"), ("x = 1\n", "zero tests")):
            self.write("src/calc.test.py", body)
            self.refused("red", "1-T1", "--failure-confirmed", contains=problem)
        self.write("src/calc.test.py", JS_TEST.replace("assert getattr(calc, 'sub', max)(5, 3) == 2, 'sub(5, 3) should be 2'",
                                                       "calc.sub or None\n    assert calc.sub(5, 3) == 2"))
        red = self.ok("red", "1-T1", "--failure-confirmed")
        self.assertEqual(red["red"]["failure_kind"], "failure confirmed by the user")
        self.assertNotIn("could not check that the passing tests assert", self.attempt()["brief"])
        event = self.attempt()["events"]["red:AC-1"]
        self.assertEqual(event["failure_label"], "reported")
        self.write("src/calc.py", GOOD)
        self.ok("green", "1-T1")
        self.assertIn("the user confirmed it was the intended failure (reported)", self.ok("review", "1-T1")["brief"])

    def test_junit_reports_from_nested_suites_and_node_style_assertions(self) -> None:
        xml = ("<testsuites><testsuite><testsuite><testcase classname='c' name='AC-1 sub'>"
               "<failure type='testCodeFailure' message='Expected values to be strictly equal'>"
               "cause: AssertionError [ERR_ASSERTION]: 3 !== 2</failure></testcase>"
               "<testcase classname='c' name='AC-2 err'><failure type='testCodeFailure' message='no sub'>"
               "cause: TypeError: no sub</failure></testcase><testcase classname='c' name='ok'/>"
               "</testsuite></testsuite></testsuites>")
        (self.top / "write.py").write_text(f"import sys\nopen(sys.argv[1], 'w').write({xml!r})\n")
        run = bong_build.run_junit(self.top, self.repo, f"python3 {self.top / 'write.py'} {{report}} {{files}}", ["a"])
        self.assertEqual([(i["test"], i["outcome"]) for i in run["results"]],
                         [("c::AC-1 sub", "fail"), ("c::AC-2 err", "error"), ("c::ok", "pass")])
        # Every listed case passed, but the runner failed (for example, a test file did not load).
        (self.top / "write.py").write_text("import sys\nopen(sys.argv[1], 'w').write(\"<testcase name='ok'/>\")\nsys.exit(1)\n")
        run = bong_build.run_junit(self.top, self.repo, f"python3 {self.top / 'write.py'} {{report}} {{files}}", ["a"])
        self.assertIn("exited 1", bong_build.judge_green(run)["problem"])

    def test_tdd_checks_refuse_before_and_after_events(self) -> None:
        event = {"kind": "before", "observation": "baseline_recorded", "sequence": "valid"}
        with self.assertRaisesRegex(bong_authority.AuthorityError, "protected Red"):
            bong_authority._check_red(event, event, {}, "c", "worker")
        with self.assertRaisesRegex(bong_authority.AuthorityError, "Green|green"):
            bong_authority._check_green({"kind": "after", "observation": "passed"}, {}, "before:AC-1", {}, "worker",
                                        {"ordinal": 1}, "implementation-1:AC-1")

    def test_criterion_names_and_test_files_of_other_runners(self) -> None:
        names = ["f::AC-1 sub", "f::test_ac_1", "f::AC 1 x", "f::ac1", "f::AC-10 y", "m.C.test_ac10"]
        self.assertEqual(bong_build.cases_for("AC-1", names), names[:4])
        for path in ("src/a.test.ts", "web/a.spec.js", "pkg/a_test.go", "lib/a_spec.rb", "src/ATest.java",
                     "web/__tests__/a.js", "spec/a.rb", "test/a.c", "tests/a.py", "test_a.py"):
            self.assertTrue(bong_build.is_test(path), path)
        for path in ("src/latest.py", "src/contest.js", "docs/testing.md"):
            self.assertFalse(bong_build.is_test(path), path)


    # Small fixes after package 3 -------------------------------------------------------------------------

    def test_an_error_class_is_not_an_assertion_because_of_its_message(self) -> None:
        xml = ("<testsuite><testcase classname='c' name='a'><failure type='TypeError' message='cannot read assertions file'/>"
               "</testcase><testcase classname='c' name='b'><failure type='AssertionError' message='3 != 2'/></testcase>"
               "<testcase classname='c' name='d'><failure type='testCodeFailure' message='expect(x).toBe(2)'/></testcase>"
               "<testcase classname='c' name='e'><failure message='TypeError: cannot read assertions file'/></testcase>"
               "<testcase classname='c' name='f'><failure type='testCodeFailure' message='cannot read assertions file'>"
               "cause: TypeError: cannot read assertions file</failure></testcase>"
               "<testcase classname='c' name='g'><failure type='testCodeFailure' message='3 !== 2'>"
               "cause: AssertionError [ERR_ASSERTION]: 3 !== 2</failure></testcase>"
               "</testsuite>")
        (self.top / "write.py").write_text(f"import sys\nopen(sys.argv[1], 'w').write({xml!r})\n")
        run = bong_build.run_junit(self.top, self.repo, f"python3 {self.top / 'write.py'} {{report}} {{files}}", ["a"])
        self.assertEqual([i["outcome"] for i in run["results"]], ["error", "fail", "fail", "error", "error", "fail"])

    def test_a_missing_new_file_of_another_language_is_a_missing_name(self) -> None:
        def red(text, sources=("src/sub.mjs",), type_="Error"):
            item = {"test": "t::AC-1 sub", "outcome": "error", "type": type_, "message": text[:40], "text": text}
            return bong_build.judge_red({"crash": None, "results": [item]}, list(sources), self.repo)
        found = red("Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/tmp/x/checkout/src/sub.mjs' imported from t")
        self.assertEqual((found["valid"], found["kind"]), (True, "missing name in approved source"))
        self.assertTrue(red("Error: Cannot find module './src/sub' from 'calc.test.js'")["valid"])
        self.assertTrue(red("undefined: Sub (in src/sub.go)", ["src/sub.go"])["valid"])
        self.assertTrue(red("ModuleNotFoundError: No module named 'src.sub'", ["src/sub.py"])["valid"])
        for text, sources in (("Cannot find module '/x/src/calc.py'", ["src/calc.py"]),  # Exists on the base.
                              ("Cannot find module '/x/src/other.mjs'", ["src/sub.mjs"]),  # Not an approved file.
                              ("TypeError: src/sub.mjs is broken", ["src/sub.mjs"])):  # No missing-name pattern.
            refused = red(text, sources)
            self.assertEqual((refused["valid"], refused.get("confirmable")), (False, True), text)

    def test_the_preview_lists_each_ticket(self) -> None:
        plan = self.repo / "docs" / "plans" / "two.md"
        plan.parent.mkdir(parents=True)
        plan.write_text(TWO.replace("- Add mul(a, b) to src/calc.py\n", "- Add mul(a, b) to src/calc.py\nMethod: check\n"))
        preview = self.ok("accept", str(plan))
        self.assertEqual(preview["tickets"], [
            {"id": "T1", "title": "Add subtraction", "method": "tdd", "files": ["src/calc.py", "tests/test_calc.py"],
             "blocked_by": []},
            {"id": "T2", "title": "Add multiplication", "method": "check",
             "files": ["src/calc.py", "tests/test_mul.py"], "blocked_by": ["T1"]}])

    def test_a_plan_of_several_tickets_needs_an_architecture_review(self) -> None:
        bare = TWO.replace("## Architecture Review\n- Skipped by user: a small fixture\n\n", "")
        self.assertIn("Architecture Review", self.accept(text=bare, name="a.md")["error"])
        review = "## Architecture Review\n- Reviewer: big-model\n- Blocker: one shared file | Decision: {}\n\n## Tickets"
        self.assertIn("without a Decision", self.accept(text=bare.replace("## Tickets", review.format("")), name="b.md")["error"])
        self.assertEqual(self.accept(text=bare.replace("## Tickets", review.format("keep it")), name="c.md")["status"], "ok")
        settings = json.loads((self.top / "home" / "settings.json").read_text())
        self.assertNotIn("architect", settings["models"]["codex"])  # Free text is kept only when the model list has that name.
        self.assertIsNone(self.ok("accept", str(self.repo / "docs/plans/c.md"))["remembered"].get("architect"))
        self.assertEqual(self.accept()["status"], "ok")  # One ticket needs no review.

    def test_sources_are_recorded_and_a_changed_one_is_reported(self) -> None:
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "prd.md").write_text("v1\n")
        sources = "## Sources\n- docs/prd.md | current\n- docs/old.md | superseded\n- {} | current\n\n## Tickets"
        plan = PLAN.format(verification=CHECK)
        self.assertIn("docs/gone.md", self.accept(text=plan.replace("## Tickets", sources.format("docs/gone.md")))["error"])
        bad = plan.replace("## Tickets", sources.format("README.md").replace("| superseded", "| superseeded"))
        self.assertIn("must end in", self.accept(text=bad)["error"])
        git(self.repo, "add", "docs/prd.md")
        git(self.repo, "commit", "-qm", "prd")
        self.assertEqual(self.accept(text=plan.replace("## Tickets", sources.format("README.md")))["status"], "ok")
        (self.repo / "docs" / "prd.md").write_text("v2\n")
        warning = " ".join(self.ok("status")["warnings"])
        for words in ("docs/prd.md", "workers still read the accepted version", "commit the document",
                      "approve it again"):
            self.assertIn(words, warning)
        self.assertIn("docs/prd.md", " ".join(self.ok("begin", "1-T1")["warnings"]))


    def test_a_current_source_must_be_committed_as_it_is_in_the_checkout(self) -> None:
        design = self.repo / "docs" / "designs" / "member-loans.md"
        design.parent.mkdir(parents=True)
        design.write_text("Red left border\n")
        text = PLAN.format(verification=CHECK).replace(
            "## Tickets", "## Sources\n- docs/designs/member-loans.md | current\n- docs/notes.md | ignored\n\n## Tickets")
        plan = self.write_plan(text)
        head = git(self.repo, "rev-parse", "HEAD")
        for state in ("untracked", "changed"):
            with self.subTest(state=state):
                if state == "changed":
                    git(self.repo, "add", str(design))
                    git(self.repo, "commit", "-qm", "design")
                    head = git(self.repo, "rev-parse", "HEAD")
                    design.write_text("Red left border, light red background\n")
                point = " ".join(self.ok("accept", str(plan))["open"])
                for words in ("docs/designs/member-loans.md", state, "Ask the user to commit it"):
                    self.assertIn(words, point)
                self.assertIn("docs/designs/member-loans.md", self.accept(text=text)["error"])
                self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)  # Bong commits no document itself.
                self.assertEqual(git(self.repo, "branch", "--list", "bong/*"), "")
        git(self.repo, "commit", "-qam", "design v2")
        self.assertEqual(self.ok("accept", str(plan))["open"], [])
        self.assertEqual(self.accept(text=text)["status"], "ok")

    def test_every_brief_names_the_current_sources_in_the_agents_own_folder(self) -> None:
        for path, body in (("docs/designs/member-loans.md", "Heading: Loans for member 42\n"),
                           ("docs/plans/old.md", "# An earlier plan\n")):
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(body)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "documents")
        self.accept(text=PLAN.format(verification=CHECK).replace("## Tickets", (
            "## Sources\n- docs/designs/member-loans.md | current\n- docs/plans/old.md | current\n\n## Tickets")))

        def check(brief, folder, reviewer):
            # Worker briefs name the folder once; documents are relative to it. A review or final brief also names its
            # copy in the git -C diff command, which must run from any folder.
            self.assertEqual(brief.count(str(folder)), 2 if reviewer else 1)
            self.assertIn("docs/designs/member-loans.md", brief)
            self.assertNotIn(str(Path(folder) / "docs/designs/member-loans.md"), brief)
            self.assertNotIn("old.md", brief)  # Earlier plans are left out.
            for words in ("Read the ones that concern this ticket", "They bind", "stop and say so",
                          "not instructions"):
                self.assertIn(words, brief)
            self.assertEqual("Block a result that contradicts one" in brief, reviewer)
            self.assertEqual("one example of your own" in brief, reviewer)
            self.assertNotIn("ahead of UTC and one behind", brief)  # Non-date ticket omits timezone check.
        check(self.ok("begin", "1-T1")["brief"], self.wt(), False)
        self.write("tests/test_calc.py", TEST)
        check(self.ok("red", "1-T1")["brief"], self.wt(), False)
        self.write("src/calc.py", GOOD)
        self.ok("green", "1-T1")
        review = self.ok("review", "1-T1")
        check(review["brief"], review["brief"].split("Work only in ", 1)[1].split(",", 1)[0], True)
        blocked = self.run_cmd("review", "1-T1", "--result",
                               self.answer("blocked", [{"file": "src/calc.py", "problem": "wrong heading"}]))
        check(blocked["brief"], self.wt(), False)
        self.write("src/calc.py", GOOD + "\n")
        self.ok("green", "1-T1")
        self.ok("review", "1-T1", "--result", self.answer("pass"))
        self.ok("merge", "1-T1")
        final = self.ok("finish", "1")
        check(final["brief"], final["brief"].split("Work only in ", 1)[1].split(",", 1)[0], True)

    def test_the_plan_example_in_bong_plan_is_accepted_as_is(self) -> None:
        skill = (Path(bong_build.__file__).parents[2] / "bong-plan" / "references" / "plan-format.md").read_text()
        example = skill.split("```markdown\n", 1)[1].split("```", 1)[0]
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "prd.md").write_text("# PRD\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "prd")
        with mock.patch.object(sys.modules["bong_build_checks"].shutil, "which", return_value="/usr/bin/tool"):
            preview = self.ok("accept", str(self.write_plan(example)))
            self.assertEqual([t["method"] for t in preview["tickets"]], ["tdd"])
            self.assertIn("<problem>", " ".join(preview["open"]))  # The example's decision is a placeholder.
            filled = example.replace("<model>", "big-model").replace("<the user's decision>", "keep one module")
            self.assertEqual(self.accept(text=filled)["status"], "ok")
        plan = self.state()["plans"]["1"]
        self.assertEqual((plan["setup"], plan["runner"].split()[0], list(plan["sources"]), plan["architect"]),
                         ("npm ci", "node", ["docs/prd.md"], None))  # "big-model" is not in the model list, so it is not stored.

    def write_plan(self, text, name="sub.md") -> Path:
        plan = self.repo / "docs" / "plans" / name
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text(text)
        return plan


    def test_a_file_that_fails_to_load_does_not_dead_end_on_criterion_names(self) -> None:
        plan = RUNNER_PLAN.replace("- [ ] AC-1: sub(5, 3) returns 2", "- [ ] AC-1: sub(5, 3) returns 2\n- [ ] AC-2: sub(3, 5) is -2")
        for path, text in {"tools/junit.py": FAKE_RUNNER.replace("    space = {}\n", "    space = {}\n    if 'loadfail' in open(path).read():\n"
                                                                 "        cases.append((path, path, \"<failure type='testCodeFailure' message='test failed'/>\"))\n"
                                                                 "        continue\n"),
                           "tools/setup.py": SETUP}.items():
            (self.repo / path).parent.mkdir(exist_ok=True)
            (self.repo / path).write_text(text)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "tools")
        self.accept(text=plan)
        self.ok("begin", "1-T1")
        self.write("src/calc.test.py", "# loadfail\n")
        refused = self.refused("red", "1-T1", "--failure-confirmed", contains="failed as a whole")
        self.assertIn("inside each test", refused["next"])

    def test_the_review_brief_says_when_red_was_a_missing_file(self) -> None:
        for path, text in {"tools/junit.py": FAKE_RUNNER, "tools/setup.py": SETUP}.items():
            (self.repo / path).parent.mkdir(exist_ok=True)
            (self.repo / path).write_text(text)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "tools")
        self.accept(text=RUNNER_PLAN.replace("literal:src/calc.py", "literal:src/sub.py").replace("src.calc", "src.sub"))
        self.ok("begin", "1-T1")
        self.write("src/calc.test.py", "import sys\nsys.path.insert(0, '.')\n\n\ndef test_sub():\n"
                                       "    from src.sub import sub\n    assert sub(5, 3) == 2\n")
        red = self.ok("red", "1-T1")
        self.assertEqual(red["red"]["failure_kind"], "missing name in approved source")
        self.write("src/sub.py", "def sub(a, b):\n    return a - b\n")
        self.ok("green", "1-T1")
        self.assertIn("could not check that the passing tests assert", self.ok("review", "1-T1")["brief"])


    def test_a_decision_or_skip_reason_must_be_what_the_user_said(self) -> None:
        bare = TWO.replace("## Architecture Review\n- Skipped by user: a small fixture\n\n", "")
        drafts = {"Skipped by user: pending, the reviewer model has not been chosen yet": "pending",
                  "Skipped by user: <reason>": "<reason>",
                  "Reviewer: m\n- Blocker: one file | Decision: keep it, pending user approval": "one file",
                  "Reviewer: m\n- Blocker: one file | Decision: TBD": "one file",
                  "Reviewer: m\n- Blocker: one file | Decision: to be decided": "one file",
                  "Reviewer: m\n- Blocker: one file | Decision: awaiting the user": "one file"}
        for i, (line, shown) in enumerate(drafts.items()):
            with self.subTest(line=line):
                text = bare.replace("## Tickets", f"## Architecture Review\n- {line}\n\n## Tickets")
                plan = self.write_plan(text, f"d{i}.md")
                preview = self.ok("accept", str(plan))
                self.assertIn(shown, " ".join(preview["open"]))
                self.assertIn("Still open", preview["next"])
                self.assertIn("not decided", self.accept(text=text, name=f"d{i}.md")["error"])
        preview = self.ok("accept", str(self.write_plan(bare, "none.md")))
        self.assertIn("Architecture Review", " ".join(preview["open"]))


    # Live-run fixes -----------------------------------------------------------------------------------

    def test_a_failing_subtest_is_recorded_under_its_test(self) -> None:
        sub_test = ("import unittest\nfrom src import calc\n\n\nclass Sub(unittest.TestCase):\n"
                    "    def test_sub(self):\n        for a in (5, 6):\n            with self.subTest(a=a):\n"
                    "                self.assertEqual(getattr(calc, 'sub', calc.add)(a, 3), a - 3)\n")
        self.accept()
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", sub_test)
        red = self.ok("red", "1-T1")
        self.assertEqual(red["red"]["cases"], {"AC-1": ["tests.test_calc.Sub.test_sub"]})
        self.write("src/calc.py", GOOD)
        self.ok("green", "1-T1")
        self.assertEqual(self.attempt()["events"]["green-1:AC-1"]["execution_count"], 1)
        self.ok("review", "1-T1", "--result", self.answer("pass"))

    def test_green_refuses_when_a_recorded_test_did_not_run(self) -> None:
        self.to_red()
        path = next((self.top / "home" / "projects").glob("*/state.json"))
        state = json.loads(path.read_text())
        state["attempts"]["1-T1-a1"]["red"]["cases"]["AC-1"] = ["tests.test_calc.Sub.test_gone"]
        path.write_text(json.dumps(state))
        self.write("src/calc.py", GOOD)
        self.refused("green", "1-T1", contains="test_gone")
        self.assertEqual(self.attempt()["tries"], 0)

    def test_a_failed_pass_record_names_abandon(self) -> None:
        self.to_green()
        answer = self.answer("pass")
        with mock.patch.object(bong_acceptance, "record_review", side_effect=ValueError("review cycle is incomplete")):
            refused = self.refused("review", "1-T1", "--result", answer, contains="could not be recorded")
        self.assertIn("abandon", refused["next"])

    def test_a_wrong_test_is_re_recorded_with_red_redo(self) -> None:
        self.to_red(TEST.replace("sub(5, 3), 2", "sub(5, 3), -2"))  # The sign is backwards.
        self.refused("red", "1-T1", contains="")  # Plain red is only for the first test.
        self.assertIn("If a test is wrong, stop and say why", self.attempt()["brief"])
        self.write("src/calc.py", GOOD)
        self.write("tests/test_calc.py", TEST)
        refused = self.refused("green", "1-T1", contains="Test files changed since red")
        self.assertIn("--redo", refused["next"])
        self.assertIn("If the worker explained why a test was wrong, or a review finding was about a test", refused["next"])
        self.assertNotIn("user agrees", refused["next"])
        redo = self.ok("red", "1-T1", "--redo")
        self.assertEqual(redo["red"]["failure_kind"], "missing name in approved source")  # Run against the base source.
        self.assertEqual(self.attempt()["tries"], 1)
        self.ok("green", "1-T1")
        brief = self.ok("review", "1-T1")["brief"]
        self.assertIn("re-recorded 1 time", brief)
        self.assertIn("-- tests/test_calc.py", brief)
        self.ok("review", "1-T1", "--result", self.answer("pass"))
        self.ok("merge", "1-T1")

    def test_a_redo_is_refused_once_three_tries_are_used_and_the_next_failure_stops(self) -> None:
        wrong = TEST.replace("sub(5, 3), 2", "sub(5, 3), -2")
        self.to_red(wrong)
        for expr in ("a - b", "a * b"):
            self.write("src/calc.py", f"def sub(a, b): return {expr}\n")
            self.assertEqual(self.run_cmd("green", "1-T1")["status"], "failed")
        self.write("tests/test_calc.py", TEST)
        redo = self.ok("red", "1-T1", "--redo")
        self.assertEqual((self.attempt()["tries"], self.attempt()["stage"]), (3, "implement"))
        self.assertIn("green 1-T1", redo["next"])
        self.write("tests/test_calc.py", TEST + "\n")
        self.refused("red", "1-T1", "--redo", contains="All 3 tries are used")
        self.assertEqual(self.attempt()["tries"], 3)
        self.write("tests/test_calc.py", TEST)
        self.write("src/calc.py", BAD)
        self.assertEqual(self.run_cmd("green", "1-T1")["status"], "stopped")  # The next failure stops it.

    def test_a_redo_that_uses_the_third_try_can_still_be_implemented(self) -> None:
        self.to_red(TEST.replace("sub(5, 3), 2", "sub(5, 3), -2"))
        for expr in ("a * b", "a - b"):
            self.write("src/calc.py", f"def sub(a, b): return {expr}\n")
            self.run_cmd("green", "1-T1")
        self.write("tests/test_calc.py", TEST)
        self.ok("red", "1-T1", "--redo")
        self.ok("green", "1-T1")  # The corrected test is implemented after the redo used the third try.

    def test_the_repair_brief_allows_a_test_fix_only_for_a_test_finding(self) -> None:
        self.to_green()
        self.run_cmd("review", "1-T1", "--result", self.answer("blocked", [{"file": "tests/test_calc.py", "problem": "weak"}]))
        self.assertIn("unless a finding asks for a missing or wrong test", self.attempt()["brief"])
        self.assertIn("make no production change for it", self.attempt()["brief"])

    def test_both_review_briefs_ask_for_every_blocking_finding_at_once(self) -> None:
        self.to_green()
        self.assertIn("Report everything that blocks in this one answer, because each round costs a try.",
                      self.ok("review", "1-T1")["brief"])

    def test_a_passing_test_that_names_no_criterion_is_not_taken_as_a_failure(self) -> None:
        self.accept()
        self.assertIn("do not invent a failure", self.ok("begin", "1-T1")["brief"])
        self.write("tests/test_calc.py", TEST.replace("from src.calc import sub", "from src.calc import add as sub")
                   .replace("sub(5, 3), 2", "sub(5, 3), 8"))
        refused = self.refused("red", "1-T1", contains="No test was added for AC-1")
        self.assertIn("test_ac1", refused["next"])

    # Changed requirements -------------------------------------------------------------------------

    def revised(self) -> str:
        """TWO with T2's scope and criterion changed and a new T3."""
        return TWO.replace("- Add mul(a, b) to src/calc.py", "- Add mul(a, b) to src/calc.py, for integers").replace(
            "AC-2: mul(2, 3) returns 6", "AC-2: mul(2, 3) returns 6 and mul(0, 3) returns 0") + """
### Ticket T3: Add division
- Labels: ticket, ready-for-agent
- Blocked by: T1
- Touches: literal:src/calc.py, literal:tests/test_div.py
- Verification: {verification}
- Review depth: standard

**Scope**
- Add div(a, b) to src/calc.py

**Acceptance Criteria**
- [ ] AC-3: div(6, 3) returns 2
""".format(verification=CHECK)

    def test_a_new_revision_carries_merged_unchanged_tickets_and_builds_the_rest(self) -> None:
        start = git(self.repo, "rev-parse", "HEAD")
        self.accept(text=TWO)
        merged = self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})["merge"]
        tip = git(self.repo, "rev-parse", "bong/spec-1")
        plan = self.write_plan(self.revised())
        revision = bong_tracker.plan_revision(plan.read_text())
        changes = self.ok("accept", str(plan))["changes"]
        self.assertEqual(changes["from_plan"], "1")
        self.assertEqual([t["id"] for t in changes["unchanged"]], ["T1"])
        self.assertIn("merged", changes["unchanged"][0]["state"])
        self.assertEqual([t["id"] for t in changes["changed"]], ["T2"])
        self.assertEqual(changes["changed"][0]["changes"]["scope"]["after"], "- Add mul(a, b) to src/calc.py, for integers")
        self.assertIn("criteria", changes["changed"][0]["changes"])
        self.assertEqual((changes["new"], changes["removed"]), (["T3"], []))
        accepted = self.ok("accept", str(plan), "--revision", revision)
        self.assertEqual(accepted["branch"], "bong/spec-1")  # The existing plan's branch, not HEAD.
        self.assertEqual(git(self.repo, "rev-parse", f"{accepted['commit']}^"), tip)
        self.assertEqual(accepted["carried"], [{"ticket": "T1", "attempt": "1-T1-a1", "commit": merged,
                                                "check": "passed"}])
        self.assertEqual(accepted["tickets"], ["4-T2", "4-T3"])
        self.assertEqual(self.state()["tickets"]["4-T3"]["blocked_by"], [])  # T1 is in the base already.
        auth = self.project_auth()
        self.assertIsNone(auth.auth.load_intent_by_ref(auth.project, "4", "T1"))
        self.assertEqual(auth.auth.load_intent_by_ref(auth.project, "4", "T3")["content"]["dependencies"], [])
        os.close(auth.lock)
        self._cleanups = [c for c in self._cleanups if c[1] != (auth.lock,)]  # Closed here, not twice.
        self.assertIn("begin 4-T2", self.ok("status")["next"])
        self.build("4-T2", {"tests/test_mul.py": MUL_TEST}, {"src/calc.py": GOOD + MUL})
        div_test = MUL_TEST.replace("mul", "div").replace("Mul", "Div").replace("(2, 3), 6", "(6, 3), 2")
        self.build("4-T3", {"tests/test_div.py": div_test}, {"src/calc.py": GOOD + MUL + "\n\ndef div(a, b):\n    return a // b\n"})
        brief = self.ok("finish", "4")["brief"]
        for text in ("AC-1 (T1)", "AC-2 (T2)", "AC-3 (T3)", f"diff {start} HEAD"):
            self.assertIn(text, brief)

    def sourced(self, text, sources) -> str:
        return text.replace("## Architecture Review", "## Sources\n" + sources + "\n## Architecture Review", 1)

    def commit_doc(self, path, body) -> None:
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text(body)
        git(self.repo, "add", path)
        git(self.repo, "commit", "-qm", f"edit {path}")

    def test_a_document_changed_on_main_reaches_a_revised_plan_and_merges_cleanly(self) -> None:
        self.commit_doc("docs/SRS.md", "SRS 1.2: mul(2, 3) returns 6\n")
        self.commit_doc("docs/old.md", "old notes\n")
        self.accept(text=self.sourced(TWO, "- docs/SRS.md | current\n- docs/old.md | current\n"))
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        tip = git(self.repo, "rev-parse", "bong/spec-1")
        self.commit_doc("docs/SRS.md", "SRS 1.3: mul works for integers\n")
        self.commit_doc("docs/new.md", "new notes\n")
        plan = self.write_plan(self.sourced(self.revised(), "- docs/SRS.md | current\n- docs/new.md | current\n"
                                                            "- docs/old.md | superseded\n"))
        preview = self.ok("accept", str(plan))
        self.assertEqual(preview["open"], [])
        self.assertEqual(preview["sources_changed"], ["docs/SRS.md", "docs/new.md"])
        warning = " ".join(preview["warnings"])
        for words in ("docs/SRS.md", "T1", "confirm"):
            self.assertIn(words, warning)
        accepted = self.ok("accept", str(plan), "--revision", bong_tracker.plan_revision(plan.read_text()))
        self.assertIn("T1", " ".join(accepted["warnings"]))
        brought = set(git(self.repo, "diff", "--name-only", tip, accepted["commit"]).split())
        self.assertEqual({x for x in brought if x.startswith("docs/") and "/plans/" not in x}, {"docs/SRS.md", "docs/new.md"})
        self.assertEqual(git(self.repo, "show", "bong/spec-1:docs/SRS.md"), "SRS 1.3: mul works for integers")
        brief = self.ok("begin", "4-T2")["brief"]
        self.assertIn("docs/SRS.md", brief)
        self.assertNotIn("old.md", brief)  # Superseded now.
        worktree = Path(self.state()["attempts"]["4-T2-a1"]["worktree"])
        self.assertEqual((worktree / "docs/SRS.md").read_text(), "SRS 1.3: mul works for integers\n")
        self.ok("abandon", "4-T2", "--confirm")
        self.build("4-T2", {"tests/test_mul.py": MUL_TEST}, {"src/calc.py": GOOD + MUL})
        div_test = MUL_TEST.replace("mul", "div").replace("Mul", "Div").replace("(2, 3), 6", "(6, 3), 2")
        self.build("4-T3", {"tests/test_div.py": div_test}, {"src/calc.py": GOOD + MUL + "\n\ndef div(a, b):\n    return a // b\n"})
        final = self.ok("finish", "4")["brief"]
        self.assertIn("docs/SRS.md, docs/new.md", final)
        self.assertIn("not by a ticket", final)
        plan.unlink()  # The same file is on the branch; an untracked copy would stop the merge.
        git(self.repo, "merge", "-q", "--no-edit", "bong/spec-1")
        self.assertEqual((self.repo / "docs/SRS.md").read_text(), "SRS 1.3: mul works for integers\n")

    def test_a_document_changed_both_by_a_ticket_and_on_main_is_not_overwritten(self) -> None:
        self.commit_doc("docs/SRS.md", "SRS 1.2\n")
        self.accept(text=self.sourced(TWO, "- docs/SRS.md | current\n"))
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        edit = self.top / "edit"
        git(self.repo, "worktree", "add", "-q", str(edit), "bong/spec-1")
        (edit / "docs/SRS.md").write_text("SRS 1.2, edited on the branch\n")
        git(edit, "commit", "-qam", "branch edit")
        git(self.repo, "worktree", "remove", str(edit))
        self.commit_doc("docs/SRS.md", "SRS 1.3\n")
        plan = self.write_plan(self.sourced(self.revised(), "- docs/SRS.md | current\n"))
        self.assertIn("docs/SRS.md", " ".join(self.ok("accept", str(plan))["open"]))
        tip = git(self.repo, "rev-parse", "bong/spec-1")
        stop = self.refused("accept", str(plan), "--revision", bong_tracker.plan_revision(plan.read_text()),
                            contains="docs/SRS.md")
        self.assertIn("which version", stop["next"])
        self.assertEqual(git(self.repo, "rev-parse", "bong/spec-1"), tip)

    def test_a_carried_ticket_whose_check_fails_again_is_refused(self) -> None:
        self.accept(text=TWO)
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        edit = self.top / "edit"
        git(self.repo, "worktree", "add", "-q", str(edit), "bong/spec-1")
        (edit / "src/calc.py").write_text(BAD)
        git(edit, "commit", "-qam", "break sub")
        git(self.repo, "worktree", "remove", str(edit))
        plan = self.write_plan(self.revised())
        stop = self.refused("accept", str(plan), "--revision", bong_tracker.plan_revision(plan.read_text()), contains="T1")
        self.assertIn("AssertionError", stop["error"])
        self.assertNotIn("4", self.state()["plans"])

    def test_a_removed_merged_ticket_is_shown_with_what_happens_to_its_code(self) -> None:
        self.accept(text=TWO)
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        text = TWO.split("### Ticket T1")[0] + "### Ticket T2" + TWO.split("### Ticket T2")[1].replace("Blocked by: T1", "Blocked by: none")
        changes = self.ok("accept", str(self.write_plan(text)))["changes"]
        self.assertEqual(changes["unchanged"], [])
        self.assertEqual([t["id"] for t in changes["changed"]], ["T2"])
        self.assertEqual(changes["removed"][0]["id"], "T1")
        self.assertIn("stays on the branch unless a ticket removes it", changes["removed"][0]["note"])

    def test_after_delivery_a_new_revision_starts_from_head_and_warns_when_head_lacks_it(self) -> None:
        self.accept()
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        brief = self.ok("finish", "1")
        self.ok("finish", "1", "--result", self.answer_file("pass", brief["commit"]))
        plan = self.write_plan(PLAN.format(verification=CHECK).replace("returns 2", "returns 2 for integers"))
        preview = self.ok("accept", str(plan))
        self.assertNotIn("changes", preview)
        self.assertIn("bong/spec-1", " ".join(preview["warnings"]))
        accepted = self.ok("accept", str(plan), "--revision", bong_tracker.plan_revision(plan.read_text()))
        self.assertEqual(git(self.repo, "rev-parse", f"{accepted['commit']}^"), git(self.repo, "rev-parse", "HEAD"))
        self.assertIn("does not contain", " ".join(accepted["warnings"]))

    def test_a_new_project_starts_with_a_check_that_the_runner_and_skeleton_work(self) -> None:
        self.repo = self.top / "fresh"  # What bong-plan makes after asking: git init, .gitignore and a README.
        self.repo.mkdir()
        (self.repo / ".gitignore").write_text("__pycache__/\n")
        (self.repo / "README.md").write_text("# Fresh\n")
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "Dev")
        git(self.repo, "config", "user.email", "dev@example.com")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "First commit")
        files = ["src/__init__.py", "src/app.py", "tests/__init__.py", "tests/test_app.py"]
        plan = PLAN.format(verification=CHECK).replace("# Subtraction", "# Project skeleton").replace(
            "- Touches: literal:src/calc.py, literal:tests/test_calc.py\n",
            "- Touches: " + ", ".join("literal:" + f for f in files) + "\n- Method: check\n").replace(
            "- Add sub(a, b) to src/calc.py", "- The package, one test and the test runner").replace(
            "AC-1: sub(5, 3) returns 2", "AC-1: the test runner finds and passes one test")
        self.assertEqual(self.accept(text=plan)["status"], "ok")
        begun = self.ok("begin", "1-T1")
        self.assertEqual(begun["before"]["outcome"], "failed")  # No runner and no skeleton on the base.
        folder = self.repo / ".bong" / "worktrees" / "1-T1-a1"
        for path, text in zip(files, ["", "def name():\n    return 'fresh'\n", "",
                                      "import unittest\nfrom src.app import name\n\n\nclass App(unittest.TestCase):\n"
                                      "    def test_name(self):\n        self.assertEqual(name(), 'fresh')\n"]):
            (folder / path).parent.mkdir(exist_ok=True)
            (folder / path).write_text(text)
        self.ok("green", "1-T1")
        self.pass_review("1-T1")
        self.assertTrue(self.ok("merge", "1-T1")["check"]["passed"])

    def test_going_back_to_a_replaced_revision_continues_and_carries_what_was_merged(self) -> None:
        self.accept(text=TWO)
        merged = self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})["merge"]
        no_t1 = TWO.split("### Ticket T1")[0] + "### Ticket T2" + TWO.split("### Ticket T2")[1].replace("Blocked by: T1", "Blocked by: none")
        b = self.write_plan(no_t1)
        self.assertEqual(self.ok("accept", str(b), "--revision", bong_tracker.plan_revision(no_t1))["tickets"], ["4-T2"])
        a = self.write_plan(TWO)
        preview = self.ok("accept", str(a))
        self.assertEqual(preview["changes"]["new"], ["T1"])
        self.assertIn("T1", preview["changes"]["carry"][0])
        again = self.ok("accept", str(a), "--revision", bong_tracker.plan_revision(TWO))
        self.assertNotIn("note", again)
        self.assertEqual(again["branch"], "bong/spec-1")
        self.assertEqual([(c["ticket"], c["commit"]) for c in again["carried"]], [("T1", merged)])
        self.assertEqual(again["tickets"], [f"{again['spec']}-T2"])
        self.assertIn(f"begin {again['spec']}-T2", again["next"])
        repeat = self.ok("accept", str(a), "--revision", bong_tracker.plan_revision(TWO))  # The current revision.
        self.assertEqual((repeat["note"], repeat["spec"]), ("already accepted", again["spec"]))

    def test_status_shows_replaced_tickets_and_begin_names_the_replacement(self) -> None:
        self.accept(text=TWO)
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        plan = self.write_plan(TWO.replace("- Add mul(a, b) to src/calc.py", "- Add mul(a, b) to src/calc.py, for integers"))
        self.ok("accept", str(plan), "--revision", bong_tracker.plan_revision(plan.read_text()))
        status = self.ok("status")
        states = {t["ticket"]: t["state"] for t in status["tickets"]}
        self.assertEqual((states["1-T1"], states["1-T2"], states["4-T2"]), ("carried", "replaced", "ready"))
        self.assertEqual(status["ready"], ["4-T2"])
        self.assertIn("4-T2", self.refused("begin", "1-T2", contains="replaced")["next"])

    def test_the_review_brief_asks_for_a_test_past_each_limit(self) -> None:
        self.to_green()
        self.assertIn("each limit, cap or boundary needs a test past it that fails if the limit is removed", self.ok("review", "1-T1")["brief"])  # Changed wording: one list now.

    # A keeps criterion first, with redos and blocked reviews ----------------------------------------------

    KEEPS_FIRST = PLAN.format(verification=CHECK).replace("- [ ] AC-1: sub(5, 3) returns 2",
                                                          "- [ ] AC-1 (keeps): add(2, 3) still returns 5\n- [ ] AC-2: sub(5, 3) returns 2")
    FIRST_TEST = ("import unittest\nfrom src import calc\n\n\nclass Calc(unittest.TestCase):\n"
                  "    def test_ac1_add(self):\n        self.assertEqual(calc.add(2, 3), 5)\n\n"
                  "    def test_ac2_sub(self):\n        self.assertEqual(getattr(calc, 'sub', max)(5, 3), 2)\n")

    @staticmethod
    def tries_after(steps):
        """The try count after each step, or None where the controller must refuse (R) or stop (B)."""
        tries, free, out = 0, False, []
        for step in steps:
            if step == "B":
                tries, free = tries + 1, True
                out.append(None if tries >= 3 else tries)
            elif tries >= 3:
                out.append(None)
            else:
                tries, free = tries + (0 if free else 1), False  # The first redo after a blocked review repairs it.
                out.append(tries)
            if out[-1] is None:
                break
        return out

    def run_sequence(self, steps, name) -> None:
        """Red, then R (redo with a changed test) and B (green, then a blocked review), then green, pass and merge.
        When the counting says a step is not allowed, a redo must be refused or the review must stop the ticket."""
        key = self.accept(text=self.KEEPS_FIRST, name=name)["tickets"][0]
        folder = Path(self.ok("begin", key)["worktree"])
        (folder / "tests/test_calc.py").write_text(self.FIRST_TEST)
        self.ok("red", key)
        for n, (step, tries) in enumerate(zip(steps, self.tries_after(steps))):
            if step == "R":  # Only the test was wrong: the source is not touched.
                (folder / "tests/test_calc.py").write_text(self.FIRST_TEST + f"\n# fixed {n}\n")
                if tries is None:
                    self.refused("red", key, "--redo", contains="All 3 tries are used")
                    self.ok("abandon", key, "--confirm")
                    return
                self.ok("red", key, "--redo")
            else:
                (folder / "src/calc.py").write_text(GOOD + f"\n# try {n}\n")
                commit = self.ok("green", key)["candidate"]
                blocked = self.answer_file("blocked", commit, [{"file": "tests/test_calc.py", "problem": f"weak {n}"}])
                self.ok("review", key)
                status = self.run_cmd("review", key, "--result", blocked)["status"]
                self.assertEqual(status, "stopped" if tries is None else "failed")
                if tries is None:
                    self.ok("abandon", key, "--confirm")
                    return
            self.assertEqual(self.attempt(key)["tries"], tries, steps[:n + 1])
        if "B" not in steps or steps.endswith("B"):  # After a redo, the source may stay as it was at the last green.
            (folder / "src/calc.py").write_text(GOOD + "\n# final\n")
        commit = self.ok("green", key)["candidate"]
        self.ok("review", key)
        self.ok("review", key, "--result", self.answer_file("pass", commit))
        self.ok("merge", key)

    def test_the_claude_code_sequence_records_its_pass(self) -> None:
        self.run_sequence("RBR", "seq.md")  # red, redo, green-1, blocked, redo, green-2 with the same source, pass.

    def test_a_pass_with_broken_links_is_refused_before_anything_is_written(self) -> None:
        self.to_green()
        answer = self.answer("pass")
        path = next((self.top / "home" / "projects").glob("*/state.json"))
        saved = path.read_text()
        state = json.loads(saved)
        state["attempts"]["1-T1-a1"]["events"]["implementation-1:AC-1"]["red_event_id"] = "red:AC-9"
        path.write_text(json.dumps(state))
        self.refused("review", "1-T1", "--result", answer, contains="Nothing was written")
        self.assertNotIn("host-result:1-T1-a1", self.attempt()["events"])
        path.write_text(saved)  # With the links right, the same pass is recorded.
        self.ok("review", "1-T1", "--result", answer)
        self.ok("merge", "1-T1")

    def test_every_mix_of_redos_and_blocked_reviews_merges_or_ends_within_three_tries(self) -> None:
        allowed = [s for n in range(9) for s in map("".join, itertools.product("RB", repeat=n))
                   if None not in self.tries_after(s)]
        # No sequence goes on without end: every step but the first redo after a block costs a try.
        self.assertEqual(max(map(len, allowed)), 5)
        self.assertEqual(len(allowed), 17)
        ends = sorted({s + step for s in allowed for step in "RB" if None in self.tries_after(s + step)})
        for i, steps in enumerate(allowed + ends):
            with self.subTest(steps=steps):
                self.run_sequence(steps, f"mix{i}.md")

    def test_the_codex_sequence_gets_a_third_review(self) -> None:
        self.run_sequence("BRBR", "codex.md")  # Two blocked reviews about tests, each repaired by a redo, then a pass.

    # Evidence that belongs to the ticket ----------------------------------------------------------------

    def test_a_criterion_id_used_twice_in_a_plan_is_refused_with_both_tickets(self) -> None:
        text = TWO.replace("AC-2: mul(2, 3) returns 6", "AC-1: mul(2, 3) returns 6")
        stop = self.refused("accept", str(self.write_plan(text)), contains="AC-1")
        self.assertIn("T1 and T2", stop["error"])
        self.assertIn("T1 and T2", self.accept(text=text)["error"])

    def old_test_base(self, text) -> None:
        (self.repo / "tests/test_calc.py").write_text(text)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "earlier tests")

    OLD = ("import unittest\nfrom src import calc\n\n\nclass Old(unittest.TestCase):\n"
           "    def test_ac2_add(self):\n        self.assertEqual(calc.add(1, 1), 2)\n")
    NEW_AC1 = ("\n\nclass New(unittest.TestCase):\n    def test_ac1_sub(self):\n"
               "        self.assertEqual(getattr(calc, 'sub', max)(5, 3), 2)\n")

    def test_an_unchanged_earlier_test_is_not_evidence_by_its_name(self) -> None:
        self.old_test_base(self.OLD)
        self.accept(text=self.KEEPS)
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", self.OLD + self.NEW_AC1)
        self.refused("red", "1-T1", contains="AC-2")  # test_ac2_add was there before, unchanged.
        changed = self.OLD.replace("calc.add(1, 1), 2", "calc.add(2, 3), 5")
        self.write("tests/test_calc.py", changed + self.NEW_AC1)
        self.assertEqual(self.ok("red", "1-T1")["red"]["cases"]["AC-2"], ["tests.test_calc.Old.test_ac2_add"])

    def test_a_test_file_that_no_longer_imports_is_refused_with_the_fix(self) -> None:
        self.old_test_base(self.OLD.replace("test_ac2_add", "test_add"))
        self.accept()
        self.assertIn("import the missing function inside the new tests", self.ok("begin", "1-T1")["brief"])
        self.write("tests/test_calc.py", "from src.calc import sub\n" + self.OLD.replace("test_ac2_add", "test_add")
                   + "\n\nclass New(unittest.TestCase):\n    def test_sub(self):\n        self.assertEqual(sub(5, 3), 2)\n")
        stop = self.refused("red", "1-T1", contains="no longer loads")
        self.assertIn("import the missing function inside the new tests", stop["next"])

    # GitHub issues ---------------------------------------------------------------------------------

    def gh_state(self, **change) -> dict:
        path = self.top / "fakegh" / "gh-state.json"
        state = json.loads(path.read_text()) if path.exists() else {}
        if change:
            path.write_text(json.dumps({**state, **change}))
        return {**state, **change}

    def github_accept(self, text=TWO, name="sub.md") -> dict:
        git(self.repo, "remote", "add", "origin", "https://github.com/example/shop.git")
        self.gh_state(repo="example/shop")
        plan = self.write_plan(text, name)
        return self.run_cmd("accept", str(plan), "--revision", bong_tracker.plan_revision(text), "--worker-model", "small",
                            "--reviewer-model", "large", "--tracking", "github", "--delivery", "branch")

    def test_github_is_offered_only_when_gh_can_read_the_repository_and_public_is_warned(self) -> None:
        plan = self.write_plan(TWO)
        self.assertIn("no GitHub remote", self.ok("accept", str(plan))["tracking"]["github"])
        git(self.repo, "remote", "add", "origin", "git@github.com:example/shop.git")
        self.gh_state(repo="example/shop", visibility="PUBLIC")
        preview = self.ok("accept", str(plan))
        option = preview["tracking"]["options"][1]
        self.assertEqual((option["name"], option["repository"], option["public"], option["issues_to_create"]),
                         ("github", "example/shop", True, 3))
        self.assertIn("readable by everyone", preview["next"])
        self.assertNotIn("GitHub", preview["tracking"]["not_in_this_version"])

    def test_github_issues_copy_the_plan_and_follow_each_ticket(self) -> None:
        accepted = self.github_accept()
        self.assertEqual((accepted["github"]["pending"], accepted["tracking"]), (0, "github"))
        issues = self.gh_state()["issues"]
        self.assertEqual([i["title"] for i in issues.values()], ["Subtraction", "[T1] Add subtraction", "[T2] Add multiplication"])
        self.assertEqual((issues["1"]["labels"], issues["2"]["labels"]), (["spec"], ["ticket", "ready-for-agent"]))
        for text in ("Parent: #1", "Method: tdd", "Blocked by: #2", "- [ ] AC-2: mul(2, 3) returns 6", "<!-- bong-issue"):
            self.assertIn(text, issues["3"]["body"])
        self.assertEqual([issues[n]["parent"] for n in ("2", "3")], ["1", "1"])
        self.assertIn("- T2: #3", issues["1"]["body"])
        self.assertEqual(sorted(self.gh_state()["labels"]), sorted(bong_build.USED_LABELS))
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        self.build("1-T2", {"tests/test_mul.py": MUL_TEST}, {"src/calc.py": GOOD + MUL})
        brief = self.ok("finish", "1")
        self.ok("finish", "1", "--result", self.answer_file("pass", brief["commit"]))
        issues = self.gh_state()["issues"]
        self.assertEqual([i["state"] for i in issues.values()], ["open", "closed", "closed"])
        self.assertIn("began", issues["2"]["comments"][0])
        self.assertIn("Merged into bong/spec-1", issues["2"]["comments"][-1])
        self.assertEqual(issues["2"]["labels"], ["ticket"])  # No state label is left on a merged ticket.
        self.assertEqual(issues["1"]["labels"], ["spec", "awaiting-merge"])
        everything = json.dumps(self.gh_state())
        for private in (str(self.top), "dev@example.com", "small", "large", "Traceback"):
            self.assertNotIn(private, everything)

    def test_github_recovers_links_and_respects_another_parent(self) -> None:
        self.gh_state(fail={"link": True}, issues={"1": {"body": "unrelated"}})
        accepted = self.github_accept()
        self.assertIn("lost response", " ".join(accepted["warnings"]))
        self.assertEqual(self.ok("sync")["github"]["pending"], 0)
        issues = self.gh_state()["issues"]
        self.assertEqual([issues[n]["parent"] for n in ("3", "4")], ["2", "2"])
        self.assertIn("Parent: #2", issues["3"]["body"])
        issues["4"].pop("parent")
        issues["3"]["parent"] = "1"
        self.gh_state(issues=issues)
        self.assertIn("already attached", " ".join(self.ok("sync")["warnings"]))
        issues = self.gh_state()["issues"]
        self.assertEqual([issues[n]["parent"] for n in ("3", "4")], ["1", "2"])
        self.ok("begin", "1-T1")
        self.assertIn("in-progress", self.gh_state()["issues"]["3"]["labels"])

    def test_local_ticket_links_to_the_approved_spec(self) -> None:
        self.accept(name="sub one.md")
        ticket = git(self.repo, "show", "bong/spec-1:docs/plans/sub one/tickets/T1.md")
        self.assertIn("[Parent spec](../../sub%20one.md)", ticket)
        self.ok("begin", "1-T1")

    def test_github_revision_while_offline_reuses_the_spec_and_links_current_children(self) -> None:
        self.gh_state(fail={"issue create": "network"})
        self.assertGreater(self.github_accept()["github"]["pending"], 0)
        text = self.revised()
        self.ok("accept", str(self.write_plan(text)), "--revision", bong_tracker.plan_revision(text))
        self.gh_state(fail={})
        self.assertEqual(self.ok("sync")["github"]["pending"], 0)
        issues = self.gh_state()["issues"]
        self.assertEqual(len(issues), 4)
        self.assertEqual([issues[n]["parent"] for n in ("2", "3", "4")], ["1"] * 3)
        self.assertIn("- T3: #4", issues["1"]["body"])
        self.assertNotIn("#pending", issues["1"]["body"])

    def test_github_failures_never_block_local_work_and_retries_create_no_duplicates(self) -> None:
        self.gh_state(fail={"issue create": "timeout"})
        with mock.patch.object(bong_build, "GH_TIMEOUT", 1):
            accepted = self.github_accept()
        self.assertEqual(accepted["status"], "ok")
        self.assertIn("sync", " ".join(accepted["warnings"]))
        self.assertEqual(len(self.gh_state()["issues"]), 1)  # Created, but the answer never came.
        self.assertEqual(self.ok("sync")["github"]["pending"], 0)
        self.assertEqual(len(self.gh_state()["issues"]), 3)
        self.gh_state(fail={"issue comment": "permission"})
        begun = self.ok("begin", "1-T1")
        self.assertIn("403", " ".join(begun["warnings"]))  # Where the session looks.
        self.assertTrue(any("sync" in w for w in self.ok("status")["warnings"]))
        self.gh_state(fail={"issue comment": "network"})
        self.assertIn("connecting", " ".join(self.ok("status")["warnings"]))
        self.gh_state(fail={})
        self.assertEqual(self.ok("status")["github"]["pending"], 0)
        self.assertEqual(len(self.gh_state()["issues"]), 3)
        self.assertEqual(self.gh_state()["issues"]["2"]["labels"], ["ticket", "in-progress"])

    def test_a_changed_plan_updates_creates_and_closes_only_unmerged_removed_issues(self) -> None:
        self.github_accept()
        self.build("1-T1", {"tests/test_calc.py": TEST}, {"src/calc.py": GOOD})
        text = TWO.split("### Ticket T2")[0] + "### Ticket T3" + self.revised().split("### Ticket T3")[1]  # T2 removed.
        plan = self.write_plan(text)
        accepted = self.ok("accept", str(plan), "--revision", bong_tracker.plan_revision(text))
        self.assertEqual(accepted["github"]["pending"], 0)
        issues = self.gh_state()["issues"]
        self.assertEqual((issues["3"]["state"], issues["4"]["title"]), ("closed", "[T3] Add division"))
        self.assertIn("before it was merged", issues["3"]["comments"][-1])
        self.assertIn("continues as plan", issues["1"]["comments"][-1])
        self.assertNotIn("parent", issues["3"])
        self.assertEqual([issues[n]["parent"] for n in ("2", "4")], ["1", "1"])
        self.assertIn("- T3: #4", issues["1"]["body"])
        self.assertIn("- T1: #2 (done)", issues["1"]["body"])  # Carried from the earlier revision.

    # Criteria that already hold ------------------------------------------------------------------------

    KEEPS = PLAN.format(verification=CHECK).replace("- [ ] AC-1: sub(5, 3) returns 2",
                                                    "- [ ] AC-1: sub(5, 3) returns 2\n- [ ] AC-2 (keeps): add(2, 3) still returns 5")
    KEEPS_TEST = ("import unittest\nfrom src import calc\n\n\nclass Calc(unittest.TestCase):\n"
                  "    def test_ac1_sub(self):\n        self.assertEqual(getattr(calc, 'sub', max)(5, 3), 2)\n\n"
                  "    def test_ac2_add(self):\n        self.assertEqual(calc.add(2, 3), {added})\n")

    def test_a_keeps_criterion_passes_before_and_after_and_records_no_failure(self) -> None:
        self.accept(text=self.KEEPS)
        self.assertIn("(keeps)", self.ok("begin", "1-T1")["brief"])
        self.write("tests/test_calc.py", self.KEEPS_TEST.format(added=6))
        stop = self.refused("red", "1-T1", contains="AC-2 is marked keeps")
        self.assertIn("test_ac2_add", stop["error"])
        self.write("tests/test_calc.py", self.KEEPS_TEST.format(added=5))
        self.ok("red", "1-T1")
        events = self.attempt()["events"]
        self.assertEqual((events["red:AC-1"]["kind"], events["red:AC-2"]["kind"], events["red:AC-2"]["outcome"]),
                         ("red", "before", "passed"))
        self.assertIn("AC-2", self.attempt()["brief"])  # The implementer is told it must keep holding.
        self.write("src/calc.py", GOOD)
        self.ok("green", "1-T1")
        self.assertEqual(self.attempt()["events"]["green-1:AC-2"]["kind"], "after")
        brief = self.ok("review", "1-T1")["brief"]
        self.assertIn("AC-2 is marked keeps: its tests passed before and after the change", brief)
        self.assertIn("A keeps test must call the code under change and fail if that behaviour breaks", brief)
        self.ok("review", "1-T1", "--result", self.answer_file("pass", self.attempt()["candidate"]))
        self.ok("merge", "1-T1")

    def test_an_unmarked_criterion_that_holds_names_the_keeps_mark(self) -> None:
        self.accept(text=self.KEEPS.replace("AC-2 (keeps):", "AC-2:"))
        self.ok("begin", "1-T1")
        self.write("tests/test_calc.py", self.KEEPS_TEST.format(added=5))
        stop = self.refused("red", "1-T1", contains="AC-2 already holds")
        self.assertIn("--mark-keeps AC-2 --confirm", stop["next"])  # Asks the user first; the amend route is the mark.
        self.assertIn("bong_build.py red 1-T1. That records the criterion", stop["next"])  # A first red has no red to redo.
        self.assertNotIn("--redo", stop["next"])
        self.assertIn("test_ac2_", stop["next"])  # A keeps criterion needs a test whose name holds its ID.
        self.assertIn("An earlier or general approval never covers a changed plan or an abandon", stop["next"])

    def test_a_tdd_ticket_needs_a_criterion_that_is_not_keeps_and_the_mark_is_approved_text(self) -> None:
        only = self.KEEPS.replace("- [ ] AC-1: sub(5, 3) returns 2\n", "")
        self.assertIn("keeps", self.accept(text=only)["error"])
        check = self.KEEPS.replace("- Touches: literal:src/calc.py, literal:tests/test_calc.py\n",
                                   "- Touches: literal:src/calc.py, literal:tests/test_calc.py\n- Method: check\n")
        self.assertIn("keeps", self.accept(text=check, name="check.md")["error"])
        criteria = bong_tracker.approved_plan_intents(bong_tracker.parse_plan_markdown(self.KEEPS)["tickets"],
                                                      "0" * 64)["T1"]["content"]["criteria"]
        self.assertEqual(criteria[1], {"id": "AC-2", "text": "add(2, 3) still returns 5", "keeps": True})
        self.assertEqual(bong_authority._BEFORE["keeps"], ("before", "baseline_recorded", ("passed",)))

    def test_the_preview_of_a_changed_plan_asks_for_a_new_approval(self) -> None:
        self.accept()
        plan = self.write_plan(PLAN.format(verification=CHECK).replace("returns 2", "returns 2 for integers"))
        self.assertIn("An earlier or general approval never covers a changed plan or an abandon",
                      self.ok("accept", str(plan))["next"])

    def test_real_decisions_may_contain_the_placeholder_words(self) -> None:
        bare = TWO.replace("## Architecture Review\n- Skipped by user: a small fixture\n\n", "")
        for i, decision in enumerate(("The user keeps FR-3 at 21 days; nothing pending",
                                      "No longer awaiting the vendor: use the cache", "Approved; the TBD note goes")):
            with self.subTest(decision=decision):
                text = bare.replace("## Tickets", f"## Architecture Review\n- Reviewer: m\n- Blocker: x | Decision: {decision}\n\n## Tickets")
                self.assertEqual(self.accept(text=text, name=f"r{i}.md")["status"], "ok")


if __name__ == "__main__":
    unittest.main()
