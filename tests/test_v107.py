"""Tests for bong-skills v10.7: a full-suite gate (Full tests:), refusal of passes with blockers, criteria evidence,
requirement IDs of any style, scaffolds that lint clean, readiness script checks, red re-records, architect defaults."""
from __future__ import annotations

import contextlib
import inspect
import json
import os
import re
import subprocess
import sysconfig
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  # Places the scripts directory on sys.path.
import bong_build
import bong_build_checks
import bong_contract
import bong_harness
import bong_plan_cmd
import bong_readiness
import bong_tracker
from tests import test_build as tb

BROKEN_ADD = tb.BASE.replace("return a + b", "return a") + "\n\ndef sub(a, b):\n    return a - b\n"
FULL_TESTS_HEADER = "# Subtraction\n"
READY = {"risk": "standard", "reason": "Fixture", "checks": {"regression": {"command": "python3 tools/report.py regression",
         "cases": {"core": ["AC-1"]}}},
         "omit": {"integration": "No consumer", "e2e": "No journey", "security": "No sensitive input",
                  "performance": "No latency path", "release": "Branch delivery"}}


def plan_text(verification=tb.CHECK, full=None, readiness=None) -> str:
    text = tb.PLAN.format(verification=verification)
    if full:
        text = text.replace(FULL_TESTS_HEADER, FULL_TESTS_HEADER + f"Full tests: {full}\n", 1)
    if readiness is not None:
        block = "## Readiness\n```json\n" + json.dumps(readiness) + "\n```\n\n"
        text = text.replace("## Tickets", block + "## Tickets", 1)
    return text


class CaseTests(unittest.TestCase):
    """A fresh project driven through the real commands, as in test_build."""

    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    @property
    def c(self) -> tb.BuildTests:
        return self.case

    def commit(self, path: str, text: str) -> None:
        (self.c.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.c.repo / path).write_text(text, encoding="utf-8")
        tb.git(self.c.repo, "add", ".")
        tb.git(self.c.repo, "commit", "-qm", f"add {path}")

    def accept_text(self, text: str, name: str = "sub.md") -> dict:
        return self.c.accept(text=text, name=name)

    def lint_text(self, text: str, name: str = "lint.md") -> dict:
        path = self.c.repo / "docs" / "plans" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return self.c.lint(path) if hasattr(self.c, "lint") else _lint(self.c.repo, path)


def _lint(repo: Path, path: Path) -> dict:
    import contextlib
    import io
    import os
    out, before = io.StringIO(), os.getcwd()
    os.chdir(repo)
    try:
        with contextlib.redirect_stdout(out):
            bong_build.main(["plan", "lint", str(path)])
    finally:
        os.chdir(before)
    return json.loads(out.getvalue())


class FullTestsTests(CaseTests):
    """A: the plan's Full tests: line is the whole suite, run at green, and at finish on the plan's head."""

    def test_the_full_tests_line_is_read_and_a_repeated_one_is_refused(self) -> None:
        parts = bong_build.plan_parts(plan_text(full=tb.CHECK))
        self.assertEqual(parts["full_tests"], tb.CHECK)
        doubled = plan_text(full=tb.CHECK).replace(FULL_TESTS_HEADER, FULL_TESTS_HEADER + "Full tests: other\n", 1)
        self.assertIsNone(bong_build.plan_parts(doubled)["full_tests"])
        res = self.accept_text(doubled)
        self.assertNotEqual(res["status"], "ok", res)
        self.assertIn("more than one Full tests", json.dumps(res))

    def test_green_runs_the_full_suite_and_a_broken_existing_test_fails_the_try(self) -> None:
        self.commit("tests/test_add.py", "import unittest\nfrom src.calc import add\n\n\nclass Add(unittest.TestCase):\n"
                    "    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n")
        self.assertEqual(self.accept_text(plan_text("python3 -m unittest tests/test_calc.py", full=tb.CHECK))["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", BROKEN_ADD)
        res = self.c.run_cmd("green", "1-T1")
        self.assertNotEqual(res["status"], "ok", res)
        self.assertIn("existing tests broke", json.dumps(res))

    def test_a_passing_green_reports_the_full_suite_result(self) -> None:
        self.assertEqual(self.accept_text(plan_text("python3 -m unittest tests/test_calc.py", full=tb.CHECK))["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        out = self.c.ok("green", "1-T1")
        self.assertEqual(out["green"]["full_tests"], {"result": "passed", "command": tb.CHECK})

    def test_begin_refuses_when_the_full_suite_already_fails_on_the_base(self) -> None:
        self.commit("tests/test_old.py", "import unittest\n\n\nclass Old(unittest.TestCase):\n"
                    "    def test_old(self):\n        self.assertTrue(False)\n")
        self.assertEqual(self.accept_text(plan_text(full=tb.CHECK))["status"], "ok")
        res = self.c.refused("begin", "1-T1", contains="already fails")
        self.assertEqual(res.get("code"), "FULL_TESTS_BASE_FAILED")

    def test_a_zero_test_run_is_not_run_and_never_a_pass(self) -> None:
        plan = {"full_tests": tb.CHECK}
        zero = "Ran 0 tests in 0.001s\n\nOK\n"  # run_check sets "empty" from the exit code and output, as here.
        empty = bong_build.full_run(plan, "abc", {"passed": True, "empty": bong_build_checks.empty_run(0, zero), "tail": zero})
        self.assertIsNone(empty["passed"])
        self.assertEqual(empty["label"], "not_run")
        ran = "Ran 3 tests in 0.1s\n\nOK\n"
        self.assertIs(bong_build.full_run(plan, "abc", {"passed": True, "empty": None, "tail": ran})["passed"], True)

    def test_lint_warns_full_tests_missing_once_and_not_as_narrow_verification(self) -> None:
        res = self.lint_text(plan_text("python3 -m unittest tests/test_calc.py"))
        codes = [w["code"] for w in res["warnings"]]
        self.assertIn("full-tests-missing", codes)
        self.assertNotIn("narrow-verification", codes)
        self.assertIn("Full tests: python3 -m unittest", next(w["message"] for w in res["warnings"]
                                                             if w["code"] == "full-tests-missing"))


class ReviewAnswerTests(CaseTests):
    """B: a pass never carries a blocker; a pass shows its non-blocking findings, capped."""

    def answer(self, data: dict) -> str:
        path = self.c.top / f"answer-{len(list(self.c.top.glob('answer-*')))}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return str(path)

    def test_a_pass_with_a_blocker_is_refused_including_the_default_severity(self) -> None:
        path = self.answer({"commit": "abc", "verdict": "pass", "findings": [{"file": "a.py", "problem": "broken"}]})
        with self.assertRaises(bong_build.Refusal) as caught:
            bong_build.read_answer(path, "abc", "review")
        self.assertEqual(caught.exception.code, "PASS_WITH_BLOCKER")

    def test_a_pass_keeps_its_non_blocking_findings(self) -> None:
        path = self.answer({"commit": "abc", "verdict": "pass", "findings": [{"file": "a.py", "problem": "nit", "severity": "minor"}]})
        answer, findings, _ = bong_build.read_answer(path, "abc", "review")
        self.assertEqual(answer["verdict"], "pass")
        self.assertEqual(findings[0]["problem"], "nit")

    def test_findings_shown_are_capped(self) -> None:
        found = [{"file": f"f{i}.py", "problem": "p", "severity": "note"} for i in range(12)]
        shown = bong_build.findings_view(found)
        self.assertEqual(len(shown), bong_build.FINDINGS_SHOWN + 1)
        self.assertEqual(shown[-1], {"omitted": 2})


class CriteriaEvidenceTests(CaseTests):
    """F: every ticket pass gives evidence per criterion once its review brief asked for it."""

    def test_a_pass_without_criteria_is_refused_once_the_brief_asked(self) -> None:
        self.assertEqual(self.c.accept()["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        brief = self.c.ok("review", "1-T1")
        self.assertIn('"criteria"', brief["brief"])
        path = self.c.top / "no-criteria.json"
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass", "findings": []}), encoding="utf-8")
        res = self.c.run_cmd("review", "1-T1", "--result", str(path))
        self.assertEqual(res.get("code"), "MISSING_CRITERIA_EVIDENCE", res)


class RedRecordTests(CaseTests):
    """I: a test re-recorded after red is kept with its tree, and the next review diffs first against last."""

    def test_a_redo_is_diffed_against_the_first_red_by_the_next_review(self) -> None:
        self.assertEqual(self.c.accept()["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.BAD)
        self.c.run_cmd("green", "1-T1")  # A failed try: the worker now repairs.
        self.c.write("tests/test_calc.py", tb.TEST + "\n# re-recorded\n")
        self.c.ok("red", "1-T1", "--redo")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        brief = self.c.ok("review", "1-T1")["brief"]
        attempt = self.c.attempt()
        first, last = attempt["first_test_tree"], attempt["last_red_tree"]
        self.assertNotEqual(first, last)
        self.assertIn(f"diff {first} {last}", brief)
        self.assertIn("Block if a check was weakened", brief)

    def test_an_attempt_begun_under_v106_diffs_its_first_red_against_head_not_against_itself(self) -> None:
        self.assertEqual(self.c.accept()["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.BAD)
        self.c.run_cmd("green", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST + "\n# re-recorded\n")
        self.c.ok("red", "1-T1", "--redo")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        # Reshape the state to what v10.6.0 wrote: a first_test_tree and re-records, but no last_red_tree.
        state_file = next((self.c.top / "home" / "projects").glob("*/state.json"))
        state = json.loads(state_file.read_text(encoding="utf-8"))
        attempt = state["attempts"][state["tickets"]["1-T1"]["attempts"][-1]]
        attempt.pop("last_red_tree", None)
        attempt.pop("red_trees", None)
        state_file.write_text(json.dumps(state), encoding="utf-8")
        first = attempt["first_test_tree"]
        brief = self.c.ok("review", "1-T1")["brief"]
        self.assertIn(f"diff {first} HEAD", brief)
        self.assertNotIn(f"diff {first} {first}", brief)

    def test_at_red_a_source_change_is_refused_with_the_test_only_rule(self) -> None:
        self.assertEqual(self.c.accept()["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        res = self.c.refused("red", "1-T1", contains="At red only test files may change")
        self.assertEqual(res.get("code"), "TOUCHES_OUTSIDE")


class TraceabilityTests(unittest.TestCase):
    """C: requirement IDs of any style are declared; criteria may link them; prose IDs are not requirements."""

    def test_requirement_rows_accept_any_id_style(self) -> None:
        visible = ("## Requirements\n- Requirement FR-12: a | Tickets: T1\n- Requirement NFR-2.1: b | Deferred: later\n"
                   "- Requirement REQ-FUN-001: c | Tickets: T1\n- Requirement US-3: d | Tickets: T1\n")
        rows = bong_tracker.requirement_table(visible, {"T1": [{"id": "AC-1", "text": "x"}]})
        self.assertEqual([r["id"] for r in rows], ["FR-12", "NFR-2.1", "REQ-FUN-001", "US-3"])
        self.assertEqual(rows[1]["deferred"], "later")

    def test_fr1_never_matches_fr12_or_fr1_2(self) -> None:
        mentions = bong_tracker._mentions("covers FR-12 and FR-1.2 only", {"FR-1"})
        self.assertNotIn("FR-1", mentions)
        self.assertEqual(bong_tracker._mentions("covers FR-1 now", {"FR-1"}), {"FR-1"})

    def test_prose_identifiers_are_not_requirements(self) -> None:
        self.assertEqual(bong_tracker._mentions("UTF-8, SHA-256 and ISO-8601 are formats", set()), set())

    def test_source_headings_bullets_and_table_cells_name_their_ids(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-src-") as folder:
            path = Path(folder) / "spec.md"
            path.write_text("# Spec\n## FR-1 Login\n- NFR-2.1 Fast\n| FR-3 | ok |\n```\nFR-9 in code\n```\n", encoding="utf-8")
            self.assertEqual(set(bong_tracker.source_ids({"docs/spec.md": path})), {"FR-1", "NFR-2.1", "FR-3"})

    def test_the_final_review_names_the_ids_the_user_approved_without_and_blocks_only_on_a_goal_claim(self) -> None:
        text = bong_build.final_requirement_notes({"unmapped_requirements": ["FR-3", "NFR-2.1"]}, "abc")
        self.assertIn("The user approved this plan without: FR-3, NFR-2.1. Block one only if the plan's Goal claims it; "
                      "otherwise report it as a note.", text)
        self.assertNotIn("Report as a blocker", text)

    def test_the_final_review_compares_current_sources_with_the_result_only_when_there_are_some(self) -> None:
        self.assertIn("Compare the current sources with the result: block on any requirement in the Goal that is neither "
                      "built nor deferred, and report every other unbuilt, undeferred requirement as a note.",
                      bong_build.final_requirement_notes({}, "abc", True))
        self.assertNotIn("Compare the current sources", bong_build.final_requirement_notes({}, "abc", False))

    def test_a_criterion_may_link_a_requirement_and_keep_the_keeps_flag(self) -> None:
        self.assertIsNotNone(bong_contract._CRITERION.match("- [ ] AC-1 (REQ-1): sub(5, 3) returns 2"))
        self.assertIsNotNone(bong_contract._CRITERION.match("- [ ] AC-2 (FR-12) (keeps): existing loans stay"))
        self.assertIsNone(bong_contract._CRITERION.match("- [ ] AC-1 (AC-2): sub returns 2"))


class ScaffoldTests(CaseTests):
    """D: every scaffold lints clean once its placeholders are filled, and a readiness script must exist."""

    def test_each_scaffold_variant_lints_clean_with_placeholders_filled(self) -> None:
        stack = bong_plan_cmd.detect_stack(self.c.repo)
        variants = {"l2": ("L2", {}), "l3": ("L3", {}), "greenfield": ("L3", {"greenfield": True}),
                    "release": ("L3", {"release_pipeline": True})}
        for name, (lane, kwargs) in variants.items():
            text = bong_plan_cmd.render_plan(stack, "Demo", lane=lane, **kwargs).replace("<model>", "model-x").replace(
                bong_plan_cmd.SOURCES_PLACEHOLDER, "- docs/spec.md | current")  # The placeholder is lint's error, not a scaffold's.
            self.commit_named_scripts(text)
            res = self.lint_text(text, name=f"{name}.md")
            self.assertEqual(res["status"], "ok", (name, res))
            self.assertEqual(res["errors"], [], name)

    def test_a_scaffold_script_that_is_neither_tracked_nor_touched_is_refused_by_name(self) -> None:
        stack = bong_plan_cmd.detect_stack(self.c.repo)
        text = bong_plan_cmd.render_plan(stack, "Demo", lane="L3", release_pipeline=True).replace("<model>", "model-x")
        res = self.lint_text(text, name="unfilled.md")
        self.assertEqual(res["status"], "fail")
        named = re.search(r"Readiness: \w+ runs (tools/[\w./-]+\.py)", json.dumps(res["errors"]))
        self.assertIsNotNone(named, res["errors"])
        self.assertIn(named.group(1), text)

    def commit_named_scripts(self, text: str) -> None:
        """Commit a stub for every .py path the plan names, as a real project would before its plan is accepted."""
        for rel in sorted(set(re.findall(r"tools/[\w./-]+\.py", text))):
            if not (self.c.repo / rel).exists():
                self.commit(rel, "# Stub: the readiness script the plan names.\n")


class ReadinessTests(CaseTests):
    """E and D for the readiness reader: local scripts, case names, and text around the one JSON block."""

    def test_a_readiness_script_must_be_tracked_or_touched(self) -> None:
        tickets = [{"criteria": [{"id": "AC-1", "text": "x"}], "touches": ["literal:src/calc.py"]}]
        text = "# Plan\n\n## Readiness\n```json\n" + json.dumps(READY) + "\n```\n\n## Tickets\n"
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        with self.assertRaisesRegex(ValueError, "tools/report.py"):
            bong_readiness.parse(text, tickets, self.c.repo, head)
        tickets[0]["touches"].append("literal:tools/report.py")
        self.assertIsNotNone(bong_readiness.parse(text, tickets, self.c.repo, head))

    def test_text_and_comments_may_surround_one_json_block_but_two_are_refused(self) -> None:
        block = json.dumps(READY)
        raw = f"Intro text.\n<!-- note -->\n```json\n{block}\n```\nAfter text.\n"
        self.assertEqual(json.loads(bong_readiness.readiness_json(raw)), READY)
        with self.assertRaises(ValueError):
            bong_readiness.readiness_json(f"```json\n{block}\n```\n```json\n{block}\n```\n")

    def test_a_case_mismatch_names_the_unexpected_and_missing_cases(self) -> None:
        message = bong_readiness.case_problem({"alpha": ["AC-1"]}, {"beta"})
        self.assertIn("Unexpected: alpha", message)
        self.assertIn("Missing: beta", message)

    def test_regression_full_tests_needs_the_full_tests_line(self) -> None:
        tickets = [{"criteria": [{"id": "AC-1", "text": "x"}], "touches": ["literal:src/calc.py"]}]
        ready = {**READY, "checks": {"regression": "full-tests"}}
        text = "# Plan\n\n## Readiness\n```json\n" + json.dumps(ready) + "\n```\n\n## Tickets\n"
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        with self.assertRaisesRegex(ValueError, "Full tests"):
            bong_readiness.parse(text, tickets, self.c.repo, head)
        with_line = text.replace("# Plan\n", "# Plan\nFull tests: python3 -m unittest\n", 1)
        self.assertIsNotNone(bong_readiness.parse(with_line, tickets, self.c.repo, head))


class ArchitectDefaultTests(unittest.TestCase):
    """J: a free-text architect name is stored only when the harness list has that exact model name."""

    LISTING = {"source": "cli", "models": [{"id": "gpt-x", "slug": "gpt-x"}]}

    def test_an_unlisted_architect_is_dropped_and_a_listed_one_is_kept(self) -> None:
        with mock.patch.object(bong_harness, "all_harnesses", return_value={"codex"}), \
                mock.patch.object(bong_harness, "models", return_value=self.LISTING):
            chosen, notes = bong_build.checked_models("codex", {"worker": "gpt-x", "architect": "big-model"},
                                                      optional=("architect",))
            self.assertEqual(chosen, {"worker": "gpt-x"})
            self.assertTrue(any("not saved" in note for note in notes), notes)
            kept, _ = bong_build.checked_models("codex", {"worker": "gpt-x", "architect": "gpt-x"}, optional=("architect",))
            self.assertEqual(kept["architect"], "gpt-x")


class LintNextTests(CaseTests):
    """H: the accept step named by lint asks for --require-readiness when the plan has a Readiness section."""

    def test_lint_names_require_readiness_for_a_plan_with_a_readiness_section(self) -> None:
        self.commit("tools/report.py", "# Stub: the regression script the readiness names.\n")
        res = self.lint_text(plan_text(full=tb.CHECK, readiness=READY), name="ready.md")
        self.assertEqual(res["status"], "ok", res)
        self.assertIn("--require-readiness", res["next"])
        plain = self.lint_text(plan_text(full=tb.CHECK), name="plain.md")
        self.assertNotIn("--require-readiness", plain["next"])


READY_FULL = {"risk": "standard", "reason": "Fixture", "checks": {"regression": "full-tests"},
              "omit": {"integration": "No consumer", "e2e": "No journey", "security": "No sensitive input",
                       "performance": "No latency path", "release": "Branch delivery"}}
FAILING_OLD = "import unittest\n\n\nclass Old(unittest.TestCase):\n    def test_old(self):\n        self.assertTrue(False)\n"
FLAKY = ("import os\nimport unittest\n\n\nclass Flaky(unittest.TestCase):\n    def test_environment_is_clean(self):\n"
         "        self.assertNotEqual(os.environ.get(\"BONG_E2E_BROKEN\"), \"1\")\n")
FLAKY_FIXED = ("import unittest\n\n\nclass Flaky(unittest.TestCase):\n    def test_module_imports(self):\n"
               "        self.assertTrue(True)\n")


@contextlib.contextmanager
def _checkout_of(repo: Path, *args, **kwargs):
    yield (None, repo)


class FinishFullSuiteTests(CaseTests):
    """A: finish reuses only a passed full-suite result for the plan's head. A failure runs again on the next finish,
    and the refusal offers advice that works for the kind of plan it is about."""

    def project(self) -> types.SimpleNamespace:
        return types.SimpleNamespace(root=self.c.repo, state={}, save=lambda: None)

    def run_suite(self, result: dict, plan: dict, head: str):
        with mock.patch.object(bong_build, "run_check", return_value=result) as run, \
                mock.patch.object(bong_build, "prepared_plan", lambda *a, **k: _checkout_of(self.c.repo)):
            try:
                return bong_build.ensure_full_tests_head(self.project(), plan, head), run
            except bong_build.Refusal as refusal:
                return refusal, run

    def test_a_recorded_failure_is_not_reused_and_a_passing_rerun_is_used(self) -> None:
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        plan = {"number": "1", "full_tests": tb.CHECK, "branch": "bong/spec-1", "readiness": {"risk": "standard"},
                "full_tests_run": {"commit": head, "command": tb.CHECK, "passed": False, "tail": "FAILED (failures=1)"}}
        record, run = self.run_suite({"exit": 0, "passed": True, "tail": "Ran 3 tests in 0.1s\n\nOK\n"}, plan, head)
        self.assertEqual(run.call_count, 1)
        self.assertIs(record["passed"], True)

    def test_a_recorded_pass_for_the_same_head_and_command_is_reused_without_a_run(self) -> None:
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        record = {"commit": head, "command": tb.CHECK, "passed": True, "tail": ""}
        plan = {"number": "1", "full_tests": tb.CHECK, "branch": "bong/spec-1", "readiness": None,
                "full_tests_run": record}
        reused, run = self.run_suite({"exit": 1, "passed": False, "tail": "unused"}, plan, head)
        run.assert_not_called()
        self.assertIs(reused["passed"], True)

    def test_a_not_run_record_runs_the_suite_again(self) -> None:
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        plan = {"number": "1", "full_tests": tb.CHECK, "branch": "bong/spec-1", "readiness": None,
                "full_tests_run": {"commit": head, "command": tb.CHECK, "passed": None, "tail": ""}}
        record, run = self.run_suite({"exit": 0, "passed": True, "tail": "OK"}, plan, head)
        self.assertEqual(run.call_count, 1)
        self.assertIs(record["passed"], True)

    def test_a_failing_suite_refuses_with_advice_that_works_for_the_kind_of_plan(self) -> None:
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        failing = {"exit": 1, "passed": False, "tail": "FAILED (failures=1)"}
        readiness = {"number": "1", "full_tests": tb.CHECK, "branch": "bong/spec-1", "readiness": {"risk": "standard"}}
        refusal, _ = self.run_suite(failing, readiness, head)
        self.assertEqual(refusal.code, "FULL_TESTS_FAILED")
        self.assertIn("revise this plan in place", refusal.next_step)  # --onto is refused until a readiness plan is delivered.
        self.assertIn("rerun finish", refusal.next_step)  # First, when the cause may be the environment.
        self.assertNotIn("--onto", refusal.next_step)
        self.assertNotIn("fix the tests on", refusal.next_step)  # A readiness plan's head is pinned: no hand fix.
        self.assertIn("Rerunning finish repeats the full suite", refusal.next_step)
        legacy = {**readiness, "readiness": None}
        refusal, _ = self.run_suite(failing, legacy, head)
        self.assertIn("fix the tests on bong/spec-1 yourself", refusal.next_step)
        self.assertIn("--onto 1", refusal.next_step)
        self.assertIn("Full tests now: failing", refusal.next_step)
        self.assertIn("Rerunning finish repeats the full suite", refusal.next_step)


class RepairRouteTests(CaseTests):
    """4: a readiness plan whose suite fails at finish is repaired in place: its revised plan adds a ticket that fixes the
    tests, is accepted again, is built, and finish then delivers. The suite fails at finish only while BONG_E2E_BROKEN
    is set, which stands in for an environment failure. (--onto is refused for an undelivered readiness plan.)"""

    FIX = ("### Ticket T2: Make the flaky check environment-free\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
           "- Method: check\n- Touches: literal:tests/test_flaky.py\n- Verification: python3 -m unittest tests.test_flaky\n"
           "- Review depth: standard\n\n**Scope**\n- Stop the flaky check reading the environment\n\n"
           "**Acceptance Criteria**\n- [ ] AC-2: the check no longer reads the environment\n")

    def accept_ready(self, text: str, name: str) -> dict:
        path = self.c.repo / "docs" / "plans" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return self.c.run_cmd("accept", str(path), "--revision", bong_tracker.plan_revision(text), "--worker-model",
                              "small", "--reviewer-model", "large", "--tracking", "local", "--delivery", "branch",
                              "--require-readiness")

    def test_a_suite_that_fails_at_finish_is_repaired_in_place_and_finish_delivers(self) -> None:
        self.c.commit_doc("tests/test_flaky.py", FLAKY)
        first = plan_text(full=tb.CHECK, readiness=READY_FULL)
        self.assertEqual(self.accept_ready(first, "calc.md")["status"], "ok")
        self.c.build("1-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        with mock.patch.dict(os.environ, {"BONG_E2E_BROKEN": "1"}):
            refused = self.c.refused("finish", "1", contains="fails on the plan's branch")
        self.assertIn("revise this plan in place", refused["next"])
        revised = first.replace("## Tickets", "## Architecture Review\n- Skipped by user: a small fixture\n\n## Tickets") + self.FIX
        accepted = self.accept_ready(revised, "calc.md")
        self.assertEqual(accepted["status"], "ok", accepted)
        spec = accepted["spec"]  # A revision continues the plan under its own number, and carries T1 over.
        key = f"{spec}-T2"
        self.c.ok("begin", key)
        folder = self.c.repo / ".bong" / "worktrees" / f"{key}-a1"
        (folder / "tests" / "test_flaky.py").write_text(FLAKY_FIXED, encoding="utf-8")
        self.c.ok("green", key)
        self.c.pass_review(key)
        self.c.ok("merge", key)
        brief = self.c.ok("finish", spec)
        path = self.c.top / "final.json"
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass", "findings": [],
                                    "assurance": {"risk": "standard: small fix", "regression": "full suite passed"}}))
        done = self.c.ok("finish", spec, "--result", str(path))
        self.assertEqual(done["delivered"], "branch")
        self.assertEqual(done["full_tests"]["result"], "passed")


MUL_TEST_SRC_MUL = ("import unittest\nfrom src.mul import mul\n\n\nclass Mul(unittest.TestCase):\n"
                    "    def test_mul(self):\n        self.assertEqual(mul(2, 3), 6)\n")


class FullTestsNowTests(CaseTests):
    """5: a plan may start on a failing suite that its header names, with `Full tests now: failing`. The base check is
    skipped, a failing suite is a warning at green and merge, the briefs say so, and finish still needs a pass."""

    def failing_plan(self) -> str:
        narrow = plan_text(verification="python3 -m unittest tests.test_calc", full=tb.CHECK)
        return narrow.replace(FULL_TESTS_HEADER, FULL_TESTS_HEADER + "Full tests now: failing\n", 1)

    def test_without_the_header_a_failing_base_refuses_begin_and_the_refusal_names_the_header(self) -> None:
        self.commit("tests/test_old.py", FAILING_OLD)
        self.assertEqual(self.accept_text(plan_text(full=tb.CHECK))["status"], "ok")
        refused = self.c.refused("begin", "1-T1", contains="already fails")
        self.assertIn("Full tests now: failing", refused["next"])

    def test_with_the_header_the_plan_warns_at_green_and_merge_and_finish_still_needs_a_pass(self) -> None:
        self.commit("tests/test_old.py", FAILING_OLD)
        self.assertEqual(self.accept_text(self.failing_plan())["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        green = self.c.ok("green", "1-T1")
        self.assertIn("still fails", " ".join(green["warnings"]))
        self.assertEqual(green["green"]["full_tests"]["result"], "still failing (the plan starts on it)")
        brief = self.c.ok("review", "1-T1")
        self.assertIn("already failing when this plan started", brief["brief"])
        self.c.pass_review("1-T1")
        self.c.ok("merge", "1-T1")
        refused = self.c.refused("finish", "1", contains="fails on the plan's branch")
        self.assertEqual(refused["code"], "FULL_TESTS_FAILED")

    def test_a_merge_onto_a_moved_branch_warns_and_still_moves_when_the_suite_fails(self) -> None:
        self.commit("tests/test_old.py", FAILING_OLD)
        self.commit("src/mul.py", "def mul(a, b):\n    return 0\n")  # A stub in the base, so the red run fails by assertion.
        two = (self.failing_plan().replace("## Tickets", "## Architecture Review\n- Skipped by user: a fixture\n\n## Tickets")
               + "\n### Ticket T2: Add multiplication\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
               "- Touches: literal:src/mul.py, literal:tests/test_mul.py\n- Verification: python3 -m unittest tests.test_mul\n"
               "- Review depth: standard\n\n**Scope**\n- Add mul(a, b)\n\n**Acceptance Criteria**\n"
               "- [ ] AC-2: mul(2, 3) returns 6\n")
        self.assertEqual(self.accept_text(two)["status"], "ok")
        self.c.ok("begin", "1-T1", "--parallel", "2")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        self.c.ok("begin", "1-T2", "--parallel", "2")
        folder = self.c.repo / ".bong" / "worktrees" / "1-T2-a1"
        (folder / "tests").mkdir(parents=True, exist_ok=True)
        (folder / "tests" / "test_mul.py").write_text(MUL_TEST_SRC_MUL, encoding="utf-8")
        self.c.ok("red", "1-T2")
        (folder / "src").mkdir(parents=True, exist_ok=True)
        (folder / "src" / "mul.py").write_text("def mul(a, b):\n    return a * b\n", encoding="utf-8")
        self.c.ok("green", "1-T2")
        self.c.pass_review("1-T1")
        self.c.pass_review("1-T2")
        self.c.ok("merge", "1-T1")
        merged = self.c.ok("merge", "1-T2")
        self.assertIn("still fails on the merge commit", " ".join(merged["warnings"]))

    def test_lint_refuses_the_header_without_a_full_tests_line_and_a_wrong_value(self) -> None:
        bare = plan_text(full=None).replace(FULL_TESTS_HEADER, FULL_TESTS_HEADER + "Full tests now: failing\n", 1)
        self.assertIn("FULL_TESTS_NOW", [e["code"] for e in self.lint_text(bare)["errors"]])
        wrong = self.failing_plan().replace("Full tests now: failing", "Full tests now: yes")
        self.assertIn("FULL_TESTS_NOW", [e["code"] for e in self.lint_text(wrong)["errors"]])
        self.assertEqual(self.lint_text(self.failing_plan())["errors"], [])


class CompactFailureTests(CaseTests):
    """6: compact output keeps the end of a failing full-suite log, where the suite's own summary is."""

    def test_compact_green_keeps_the_suite_summary_of_a_failed_try(self) -> None:
        self.commit("tests/test_add.py", "import unittest\nfrom src.calc import add\n\n\nclass Add(unittest.TestCase):\n"
                    "    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n")
        narrow = plan_text(verification="python3 -m unittest tests.test_calc", full=tb.CHECK)
        self.assertEqual(self.accept_text(narrow)["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", BROKEN_ADD)
        out = self.c.run_cmd("green", "1-T1", "--compact")
        self.assertEqual(out["status"], "failed", out)
        self.assertIn("These existing tests broke", out["problems"])
        self.assertIn("FAILED (failures=1)", out["problems"])


class DeliveryNoticeTests(CaseTests):
    """G: delivery names what it did not check: the full suite, a moved target branch and UI checks not performed."""

    def fake_project(self) -> types.SimpleNamespace:
        state = {"tickets": {"1-T1": {"ref": "T1", "attempts": ["a1"]}},
                 "attempts": {"a1": {"reviews": [{"verdict": "pass", "visual_verification": "not_performed",
                                                  "findings": [{"file": "x.py", "problem": "nit", "severity": "note"}]}]}}}
        return types.SimpleNamespace(root=self.c.repo, state=state)

    def test_delivery_warns_about_a_moved_target_no_full_suite_and_unchecked_ui(self) -> None:
        base = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        tb.git(self.c.repo, "checkout", "-q", "-b", "plan-side", base)  # The plan's own commit, not yet in the target.
        self.commit("docs/plan.md", "plan\n")
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        tb.git(self.c.repo, "checkout", "-q", "-")
        self.commit("docs/extra.md", "moved\n")  # The target branch moved since the plan's base.
        plan = {"base": base, "tickets": ["1-T1"], "finish": {"head": head, "stage": "passed", "findings": []}}
        notes, warnings = bong_build.delivery_notes(self.fake_project(), plan)
        text = " ".join(warnings)
        self.assertIn("1 commit(s) since this plan started", text)
        self.assertIn("no Full tests line", text)
        self.assertIn("UI not checked in a browser (visual_verification: not_performed): T1", text)
        self.assertEqual(notes["full_tests"], {"result": "not run", "command": None})
        self.assertIn("nit", json.dumps(notes["review_findings"]))

    def test_a_full_suite_run_on_the_delivered_commit_is_reported_as_passed(self) -> None:
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        plan = {"base": head, "full_tests": tb.CHECK, "tickets": [],
                "full_tests_run": {"commit": head, "command": tb.CHECK, "passed": True},
                "finish": {"head": head, "stage": "passed", "findings": []}}
        notes, warnings = bong_build.delivery_notes(self.fake_project(), plan)
        self.assertEqual(notes["full_tests"], {"result": "passed", "command": tb.CHECK})
        self.assertFalse([w for w in warnings if "full test suite" in w or "commit(s)" in w], warnings)


LINKED = """# Subtraction

## Goal
Users can subtract two numbers.

## Requirements
- Requirement FR-1: addition and subtraction | Tickets: T1

## Tickets
### Ticket T1: Add subtraction
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: literal:src/calc.py, literal:tests/test_calc.py
- Method: tdd
- Verification: python3 -m unittest tests.test_calc
- Review depth: standard

**Scope**
- Add sub(a, b) to src/calc.py

**Acceptance Criteria**
- [ ] AC-1 (FR-1): add(1, 2) returns 3
- [ ] AC-2 (FR-1): sub(5, 3) returns 2
"""
KEEPS_TEST = ("import unittest\n\nfrom src import calc\n\n\nclass Calc(unittest.TestCase):\n"
              "    def test_ac1_add(self):\n        self.assertEqual(calc.add(1, 2), 3)\n\n"
              "    def test_ac2_sub(self):\n        self.assertEqual(calc.sub(5, 3), 2)\n")


class LinkedKeepsTests(CaseTests):
    """Item 1: a criterion in the linked form `AC-1 (FR-1): text` is marked (keeps) in the ticket file, so the review
    passes that follow are not refused. Item 15: the red refusal for a criterion that already holds offers the amend
    route after the user agrees, and says a keeps criterion needs a test whose name holds its ID."""

    def test_a_linked_criterion_is_marked_keeps_and_the_ticket_reaches_merge(self) -> None:
        self.assertEqual(self.accept_text(LINKED)["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", KEEPS_TEST)
        refused = self.c.refused("red", "1-T1", contains="already holds")
        self.assertIn("--mark-keeps AC-1 --confirm", refused["next"])
        self.assertIn("test_ac1_", refused["next"])
        self.assertIn("Ask the user", refused["next"])
        self.assertTrue(self.c.ok("amend", "1-T1", "--mark-keeps", "AC-1")["preview"])
        amended = self.c.ok("amend", "1-T1", "--mark-keeps", "AC-1", "--confirm")
        self.assertEqual(amended["status"], "ok")
        found = tb.git(self.c.repo, "grep", "-n", "-F", "-e", "- [ ] AC-1 (FR-1) (keeps): add(1, 2) returns 3", "bong/spec-1")
        self.assertIn("AC-1 (FR-1) (keeps)", found)
        self.c.ok("red", "1-T1")  # No red was recorded before the refusal, so this is a first red, not a --redo.
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        self.c.pass_review("1-T1")
        self.assertEqual(self.c.ok("merge", "1-T1")["status"], "ok")

    def test_marking_an_already_kept_criterion_again_is_refused(self) -> None:
        self.assertEqual(self.accept_text(LINKED)["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", KEEPS_TEST)
        self.c.refused("red", "1-T1", contains="already holds")
        self.c.ok("amend", "1-T1", "--mark-keeps", "AC-1", "--confirm")
        self.c.refused("amend", "1-T1", "--mark-keeps", "AC-1", "--confirm", contains="Already (keeps)")


class MarkKeepsTests(unittest.TestCase):
    """Item 1: one helper marks plain and linked criteria, and never reports a change that did not happen."""

    TEXT = ("**Acceptance Criteria**\n- [ ] AC-1: plain\n- [ ] AC-7 (FR-3): linked\n"
            "- [ ] AC-8 (FR-4) (keeps): kept\n- [ ] AC-9 (FR-4): trailing spaces  \n")

    def test_plain_and_linked_criteria_gain_keeps_before_the_colon(self) -> None:
        plain = bong_contract.mark_keeps(self.TEXT, "AC-1")
        self.assertIn("- [ ] AC-1 (keeps): plain", plain)
        linked = bong_contract.mark_keeps(self.TEXT, "AC-7")
        self.assertIn("- [ ] AC-7 (FR-3) (keeps): linked", linked)
        self.assertIn("- [ ] AC-1: plain", linked)  # Other lines stay as they were.

    def test_an_absent_or_already_kept_criterion_is_refused_not_reported_as_changed(self) -> None:
        with self.assertRaisesRegex(ValueError, "AC-8 already keeps"):
            bong_contract.mark_keeps(self.TEXT, "AC-8")
        with self.assertRaisesRegex(ValueError, "AC-99 is not an acceptance condition"):
            bong_contract.mark_keeps(self.TEXT, "AC-99")

    def test_the_marked_line_still_parses_with_its_requirement_and_keeps_flag(self) -> None:
        marked = bong_contract.mark_keeps(self.TEXT, "AC-7")
        criteria = bong_contract.parse_body(marked)["criteria"]
        linked = next(c for c in criteria if c["id"] == "AC-7")
        self.assertTrue(linked.get("keeps"))
        self.assertEqual((linked["text"], linked["requirement"]), ("linked", "FR-3"))  # Stored apart, not as "(FR-3) linked".


CRASH_MODULE = ("import unittest\n\n\ndef setUpModule():\n    raise RuntimeError('fixture broke')\n\n\n"
                "class Crash(unittest.TestCase):\n    def test_never_runs(self):\n        self.assertTrue(True)\n")


class CrashedSuiteTests(CaseTests):
    """Item 2: a suite that crashes is a failure. Only exit 0 with zero tests, pytest's exit 5, and unittest's NO TESTS
    RAN without errors are not run; any other non-zero exit fails whatever its output says."""

    def test_only_the_proven_empty_runs_are_not_run(self) -> None:
        self.assertIsNotNone(bong_build_checks.empty_run(0, "Ran 0 tests in 0.000s\n\nNO TESTS RAN\n"))
        self.assertIsNotNone(bong_build_checks.empty_run(5, "no tests ran in 0.02s\n"))
        self.assertIsNone(bong_build_checks.empty_run(1, "Ran 0 tests in 0.001s\n\nFAILED (errors=1)\n"))
        self.assertIsNone(bong_build_checks.empty_run(2, "collected 0 items / 1 error\n"))
        self.assertIsNone(bong_build_checks.empty_run(0, ""))  # Missing output proves no zero-test run.
        self.assertIsNone(bong_build_checks.empty_run(5, "FAILED (failures=1)\n"))  # Exit 5 alone is not no-tests text.
        self.assertIsNotNone(bong_build_checks.empty_run(5, "NO TESTS RAN\n"))
        self.assertIsNotNone(bong_build_checks.empty_run(5, "=========== no tests ran in 0.01s ===========\n"))

    def test_a_crashing_module_run_is_a_failure_and_full_run_records_it_as_one(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-crash-") as folder:
            tests = Path(folder) / "tests"
            tests.mkdir()
            (tests / "__init__.py").write_text("", encoding="utf-8")
            (tests / "test_crash.py").write_text(CRASH_MODULE, encoding="utf-8")
            result = bong_build_checks.run_check(Path(folder), "python3 -m unittest discover -s tests -t .")
        self.assertFalse(result["passed"])
        self.assertIsNone(result.get("empty"))
        record = bong_build.full_run({"full_tests": "x"}, "abc", result)
        self.assertEqual((record["label"], record["passed"]), ("observed", False))

    def test_a_base_suite_that_crashes_refuses_begin_instead_of_being_skipped(self) -> None:
        self.c.commit_doc("tests/test_crash.py", CRASH_MODULE)
        self.assertEqual(self.accept_text(plan_text(full=tb.CHECK))["status"], "ok")
        refused = self.c.refused("begin", "1-T1", contains="already fails")
        self.assertEqual(refused["code"], "FULL_TESTS_BASE_FAILED")


BROKEN_APP_TEST = ("import unittest\n\nfrom src.app import OK\n\n\nclass App(unittest.TestCase):\n"
                   "    def test_ok(self):\n        self.assertTrue(OK)\n")
BOOT_PLAN = """# Calc app

Full tests: python3 -m unittest discover -s tests -t .

## Goal
Build subtraction on a fresh scaffold.

## Architecture Review
- Skipped by user: a small fixture

## Tickets
### Ticket T1: Scaffold
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: literal:src/app.py, literal:tests/test_app.py
- Method: check
- Bootstrap: true
- Verification: python3 -m unittest tests.test_app
- Review depth: standard

**Scope**
- Create the scaffold

**Acceptance Criteria**
- [ ] AC-1: the scaffold test passes

### Ticket T2: Add subtraction
- Labels: ticket, ready-for-agent
- Blocked by: T1
- Touches: literal:src/calc.py, literal:tests/test_calc.py
- Method: tdd
- Verification: python3 -m unittest tests.test_calc
- Review depth: standard

**Scope**
- Add sub(a, b) to src/calc.py

**Acceptance Criteria**
- [ ] AC-2: sub(5, 3) returns 2
"""
SCAFFOLD_TEST = ("import unittest\n\nfrom src.app import OK\n\n\nclass App(unittest.TestCase):\n"
                 "    def test_ok(self):\n        self.assertTrue(OK)\n")


class BootstrapAndCachingTests(CaseTests):
    """Item 3: after a bootstrap ticket merges, the next ticket begins on the plan branch, not on a base whose suite
    needs the scaffold. Items 12 and 19: a base run is cached per commit, and an empty run is not repeated."""

    def test_after_the_bootstrap_ticket_merges_the_next_ticket_begins(self) -> None:
        self.commit("tests/test_app.py", BROKEN_APP_TEST)  # The base suite fails: the scaffold it imports is missing.
        self.assertEqual(self.accept_text(BOOT_PLAN)["status"], "ok")
        self.assertEqual(self.c.ok("begin", "1-T1")["status"], "ok")  # Not checked while the scaffold is unmerged.
        self.c.write("src/app.py", "OK = True\n")
        self.c.write("tests/test_app.py", SCAFFOLD_TEST)
        self.c.ok("green", "1-T1")
        self.c.pass_review("1-T1")
        self.c.ok("merge", "1-T1")
        self.assertEqual(self.c.ok("begin", "1-T2")["status"], "ok")  # Refused on the base before this change.

    def test_an_empty_base_run_is_cached_for_its_commit_and_not_repeated(self) -> None:
        self.assertEqual(self.accept_text(plan_text(full=tb.CHECK))["status"], "ok")
        with mock.patch.object(bong_build, "run_check", wraps=bong_build.run_check) as spy:
            self.c.ok("begin", "1-T1")
            self.c.ok("abandon", "1-T1", "--confirm")
            self.c.ok("begin", "1-T1")
        self.assertEqual(spy.call_count, 1)

    def test_a_passing_base_run_is_cached_for_its_commit(self) -> None:
        self.commit("tests/test_old.py", "import unittest\n\n\nclass Old(unittest.TestCase):\n"
                    "    def test_old(self):\n        self.assertTrue(True)\n")
        self.assertEqual(self.accept_text(plan_text(full=tb.CHECK))["status"], "ok")
        with mock.patch.object(bong_build, "run_check", wraps=bong_build.run_check) as spy:
            self.c.ok("begin", "1-T1")
            self.c.ok("abandon", "1-T1", "--confirm")
            self.c.ok("begin", "1-T1")
        self.assertEqual(spy.call_count, 1)


PASSING_OLD = "import unittest\n\n\nclass Old(unittest.TestCase):\n    def test_old(self):\n        self.assertTrue(True)\n"


NEEDS_SUB = ("import unittest\nfrom src.calc import sub\n\n\nclass Old(unittest.TestCase):\n"
             "    def test_old(self):\n        self.assertEqual(sub(5, 3), 2)\n")
V106_PLAN = """# Subtraction

## Tickets
### Ticket T1: Add subtraction
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: literal:src/calc.py, literal:tests/test_calc.py
- Verification: python3 -m unittest discover -s tests -t .
- Review depth: standard

**Scope**
- Add sub(a, b) to src/calc.py

**Acceptance Criteria**
- [ ] AC-1: (UTF-8) input is accepted
- [ ] AC-2 (keeps): add(2, 3) still returns 5
"""


class ReacceptTests(CaseTests):
    """Item 1: accepting a plan again is v10.6.0's behaviour. The same revision is already accepted and keeps its old
    base, so a base suite that fails needs the plan saved under a new file name. An --onto plan accepted again is one plan."""

    def accept_onto(self, text: str, name: str, onto: str = "1") -> dict:
        path = self.c.repo / "docs" / "plans" / name
        path.write_text(text, encoding="utf-8")
        return self.c.run_cmd("accept", str(path), "--revision", bong_tracker.plan_revision(text), "--onto", onto,
                              "--worker-model", "small", "--reviewer-model", "large", "--tracking", "local",
                              "--delivery", "branch")

    def test_accepting_the_same_plan_again_is_already_accepted_and_keeps_its_base(self) -> None:
        self.commit("tests/test_old.py", FAILING_OLD)
        first = self.accept_text(plan_text(full=tb.CHECK))
        self.assertEqual(first["status"], "ok", first)
        base = self.c.state()["plans"][first["spec"]]["base"]
        refused = self.c.refused("begin", "1-T1", contains="already fails")
        self.assertIn("new file name", refused["next"])
        self.commit("tests/test_old.py", PASSING_OLD)  # The user fixes the base suite on main.
        again = self.accept_text(plan_text(full=tb.CHECK))
        self.assertEqual((again["status"], again.get("note"), again["spec"]), ("ok", "already accepted", first["spec"]))
        self.assertEqual(self.c.state()["plans"][first["spec"]]["base"], base)
        self.c.refused("begin", "1-T1", contains="already fails")

    def test_a_plan_saved_under_a_new_file_name_builds_and_delivers(self) -> None:
        self.commit("tests/test_old.py", FAILING_OLD)
        self.assertEqual(self.accept_text(plan_text(full=tb.CHECK))["status"], "ok")
        self.c.refused("begin", "1-T1", contains="already fails")
        self.commit("tests/test_old.py", PASSING_OLD)
        fixed = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        moved = self.accept_text(plan_text(full=tb.CHECK), name="sub-fixed.md")
        self.assertEqual(moved["status"], "ok", moved)
        self.assertEqual(self.c.state()["plans"][moved["spec"]]["base"], fixed)
        self.c.build(f"{moved['spec']}-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        brief = self.c.ok("finish", moved["spec"])
        path = self.c.top / "final-moved.json"
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass", "findings": []}))
        self.assertEqual(self.c.ok("finish", moved["spec"], "--result", str(path))["delivered"], "branch")

    def test_an_onto_plan_accepted_twice_is_already_accepted_with_one_plan(self) -> None:
        self.assertEqual(self.accept_text(plan_text())["status"], "ok")
        follow = plan_text().replace("Subtraction", "Docs").replace("T1", "T9").replace("AC-1", "AC-9")
        first = self.accept_onto(follow, "next.md")
        self.assertEqual(first["status"], "ok", first)
        again = self.accept_onto(follow, "next.md")
        self.assertEqual((again["status"], again.get("note"), again["spec"]), ("ok", "already accepted", first["spec"]))
        self.assertEqual(len([x for x in self.c.state()["plans"].values() if x["path"].endswith("next.md")]), 1)

    def test_an_onto_plan_accepted_again_without_onto_keeps_its_branch_and_adds_no_plan(self) -> None:
        self.assertEqual(self.accept_text(plan_text())["status"], "ok")
        follow = plan_text().replace("Subtraction", "Docs").replace("T1", "T9").replace("AC-1", "AC-9")
        self.assertEqual(self.accept_onto(follow, "next.md")["status"], "ok")
        branch = tb.git(self.c.repo, "rev-parse", "bong/spec-1").strip()
        self.commit("docs/notes.md", "main moved\n")
        again = self.accept_text(follow, name="next.md")
        self.assertEqual((again["status"], again.get("note")), ("ok", "already accepted"))
        self.assertEqual(tb.git(self.c.repo, "rev-parse", "bong/spec-1").strip(), branch)
        self.assertEqual(len([x for x in self.c.state()["plans"].values() if x["path"].endswith("next.md")]), 1)


class FullTestsBaseTipTests(CaseTests):
    """Item 2: once a ticket of a plan has merged, the full suite is checked where its work is: the plan branch tip."""

    def test_a_suite_that_a_merged_ticket_fixed_passes_when_full_tests_is_added_mid_build(self) -> None:
        narrow = "python3 -m unittest tests.test_calc"
        self.commit("tests/test_old.py", NEEDS_SUB)  # Fails on the base, where src/calc.py has no sub yet.
        self.assertEqual(self.accept_text(tb.PLAN.format(verification=narrow))["status"], "ok")
        self.c.build("1-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        revised = tb.TWO.replace(f"- Verification: {tb.CHECK}", f"- Verification: {narrow}", 1).replace(
            "# Subtraction\n", f"# Subtraction\nFull tests: {tb.CHECK}\n", 1)
        moved = self.accept_text(revised)
        self.assertEqual(moved["status"], "ok", moved)
        self.assertEqual(self.c.ok("begin", f"{moved['spec']}-T2")["status"], "ok")


class FullTestsNowVerificationTests(CaseTests):
    """Item 3: with Full tests now: failing, a ticket whose Verification is the whole suite could never pass."""

    def failing_plan(self, verification: str) -> str:
        return plan_text(verification=verification, full=tb.CHECK).replace(
            f"Full tests: {tb.CHECK}\n", f"Full tests: {tb.CHECK}\nFull tests now: failing\n", 1)

    def test_lint_and_accept_name_the_ticket_when_its_verification_is_the_whole_suite(self) -> None:
        errors = [e for e in self.lint_text(self.failing_plan(tb.CHECK), "now.md")["errors"]
                  if e["code"] == "FULL_TESTS_NOW_VERIFICATION"]
        self.assertEqual([e["ticket"] for e in errors], ["T1"])
        self.assertIn("narrower Verification", errors[0]["message"])
        refused = self.accept_text(self.failing_plan(tb.CHECK), "now-accept.md")
        self.assertEqual(refused["status"], "refused")
        self.assertIn("narrower Verification", refused["error"])

    def test_a_narrower_verification_is_accepted(self) -> None:
        text = self.failing_plan("python3 -m unittest tests.test_calc")
        self.assertFalse([e for e in self.lint_text(text, "narrow.md")["errors"] if e["code"] == "FULL_TESTS_NOW_VERIFICATION"])
        self.assertEqual(self.accept_text(text, "narrow-accept.md")["status"], "ok")


SOURCE_LAYOUTS = """# Spec

### 3.1 FR-1 Login
## Login (FR-2)
FR-3: plain colon line
**FR-4** - bold dash line
- [ ] NFR-5 checkbox item
- REQ-6, REQ-7: two IDs lead one item
| FR-8 | ok | FR-9 |
| Login | FR-10 |
1. FR-11 numbered item
Use FR-12 in prose only.
GPT-4 and HTTP-2 and COVID-19 and PHASE-1 are not requirements.
- AC-1: a criterion, not a requirement
**FR-13 Login**
"""


class SourceLayoutTests(unittest.TestCase):
    """Item 6: every common layout of a source counts, prose does not, and standard or product names are excluded."""

    def test_each_layout_counts_and_excluded_names_do_not(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-layouts-") as folder:
            path = Path(folder) / "spec.md"
            path.write_text(SOURCE_LAYOUTS, encoding="utf-8")
            found = set(bong_tracker.source_ids({"docs/spec.md": path}))
        self.assertEqual(found, {"FR-1", "FR-2", "FR-3", "FR-4", "NFR-5", "REQ-6", "REQ-7", "FR-8", "FR-9", "FR-10",
                                 "FR-11"})  # FR-12 is prose; FR-13 has no colon or dash; AC-1 is a criterion.




class Round3BriefTests(CaseTests):
    """Items 7 and 19: a failing suite that the plan says was failing from the start is reported as run and failed,
    with its capped tail as data; the review brief names the full-suite result for every state."""

    def failing_now_plan(self) -> str:
        narrow = plan_text(verification="python3 -m unittest tests.test_calc", full=tb.CHECK)
        return narrow.replace(FULL_TESTS_HEADER, FULL_TESTS_HEADER + "Full tests now: failing\n", 1)

    def test_the_review_brief_says_the_failing_suite_ran_and_gives_its_capped_tail(self) -> None:
        self.commit("tests/test_old.py", FAILING_OLD)
        self.assertEqual(self.accept_text(self.failing_now_plan())["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        brief = self.c.ok("review", "1-T1")["brief"]
        self.assertIn("ran and failed on this commit", brief)
        self.assertIn("block only on failures that are new", brief)
        self.assertIn("| FAIL: test_old", brief)
        self.assertNotIn("not run on this commit", brief)
        tail_rows = [row for row in brief.splitlines() if row.startswith("| ")]
        self.assertLessEqual(sum(len(row) for row in tail_rows), 700)  # The tail is capped, not the whole log.

    def test_a_passing_suite_is_reported_as_passed_in_the_review_brief(self) -> None:
        self.assertEqual(self.accept_text(plan_text(full=tb.CHECK))["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        brief = self.c.ok("review", "1-T1")["brief"]
        self.assertIn("passed on this commit", brief)
        self.assertNotIn("ran and failed", brief)


REPORT_SCRIPT = "print('report')\n"


def with_setup(text: str) -> str:
    return text.replace("# Subtraction\n", "# Subtraction\n\nSetup: python3 tools/build.py\n", 1)


class ReadinessScriptTests(CaseTests):
    """Item 8: a readiness script that the plan's Setup builds, or that git ignores as build output, is not refused;
    lint of an accepted plan looks for the script on the plan branch, where its merged tickets put it."""

    def readiness_errors(self, text: str, name: str) -> list[str]:
        return [e["message"] for e in self.lint_text(text, name)["errors"] if e["code"] == "READINESS_INVALID"]

    def test_a_script_the_setup_command_builds_is_not_refused(self) -> None:
        self.assertEqual(self.readiness_errors(with_setup(plan_text(readiness=READY)), "built.md"), [])

    def test_without_setup_an_absent_script_is_still_refused(self) -> None:
        problems = self.readiness_errors(plan_text(readiness=READY), "absent.md")
        self.assertTrue(any("tools/report.py" in message for message in problems), problems)

    def test_a_git_ignored_script_is_accepted_only_when_setup_builds_it(self) -> None:
        self.commit(".gitignore", "tools/report.py\n")
        (self.c.repo / "tools").mkdir(exist_ok=True)
        (self.c.repo / "tools" / "report.py").write_text(REPORT_SCRIPT, encoding="utf-8")
        self.assertEqual(self.readiness_errors(with_setup(plan_text(readiness=READY)), "ignored.md"), [])
        self.assertTrue(self.readiness_errors(plan_text(readiness=READY), "ignored-no-setup.md"))

    def test_an_accepted_plan_lints_its_scripts_against_its_branch(self) -> None:
        touching = plan_text(readiness=READY).replace(
            "- Touches: literal:src/calc.py, literal:tests/test_calc.py",
            "- Touches: literal:src/calc.py, literal:tests/test_calc.py, literal:tools/report.py", 1)
        self.assertEqual(self.accept_text(touching)["status"], "ok")
        # A merged ticket of this plan put the script on the plan branch; the revised plan no longer lists it.
        blob = subprocess.run(["git", "-C", str(self.c.repo), "hash-object", "-w", "--stdin"], input=REPORT_SCRIPT,
                              capture_output=True, text=True, check=True).stdout.strip()
        env = {**os.environ, "GIT_INDEX_FILE": str(self.c.top / "tmp-index")}
        tip = tb.git(self.c.repo, "rev-parse", "refs/heads/bong/spec-1")
        subprocess.run(["git", "-C", str(self.c.repo), "read-tree", tip], env=env, check=True)
        subprocess.run(["git", "-C", str(self.c.repo), "update-index", "--add", "--cacheinfo", f"100644,{blob},tools/report.py"],
                       env=env, check=True)
        tree = subprocess.run(["git", "-C", str(self.c.repo), "write-tree"], env=env, capture_output=True, text=True,
                              check=True).stdout.strip()
        commit = subprocess.run(["git", "-C", str(self.c.repo), "commit-tree", tree, "-p", tip, "-m", "T1 merged"],
                                capture_output=True, text=True, check=True).stdout.strip()
        tb.git(self.c.repo, "update-ref", "refs/heads/bong/spec-1", commit)
        revised = plan_text(readiness=READY)  # Its ticket Touches no longer list tools/report.py.
        self.assertEqual(self.readiness_errors(revised, "sub.md"), [])  # The same plan file, revised in place.


# Captured from `go test ./...` (go 1.27): fields are separated by tabs.
GO_ALL_EMPTY = "?   \texample.com/m/pkg/empty\t[no test files]\n?   \texample.com/m/pkg/tested\t[no test files]\n"
GO_MIXED = "?   \texample.com/m/pkg/empty\t[no test files]\nok  \texample.com/m/pkg/tested\t0.011s\n"


class GoNoTestFilesTests(unittest.TestCase):
    """Item 9: a Go package with no test files is recorded as no tests; a run where some package has tests is a pass."""

    def test_packages_with_no_test_files_are_not_a_pass(self) -> None:
        self.assertIsNotNone(bong_build_checks.runner_ran_nothing(GO_ALL_EMPTY))
        self.assertIsNotNone(bong_build_checks.empty_run(0, GO_ALL_EMPTY))

    def test_a_run_where_one_package_has_tests_still_counts(self) -> None:
        self.assertIsNone(bong_build_checks.runner_ran_nothing(GO_MIXED))
        self.assertIsNone(bong_build_checks.empty_run(0, GO_MIXED))


class CriterionLinkTests(CaseTests):
    """Item 10: a criterion linked to an ID with no requirement row is an error, as an undeclared REQ-<n> is."""

    def test_a_link_to_an_undeclared_id_is_an_error_in_lint_and_accept(self) -> None:
        undeclared = LINKED.replace("- [ ] AC-2 (FR-1): sub", "- [ ] AC-2 (FR-7): sub")
        messages = [e["message"] for e in self.lint_text(undeclared, "link.md")["errors"]]
        self.assertTrue(any("AC-2 is linked to FR-7, which has no requirement row" in m for m in messages), messages)
        self.assertNotEqual(self.accept_text(undeclared, "link-accept.md").get("status"), "ok")

    def test_a_link_to_a_declared_id_is_not_reported(self) -> None:
        messages = [e["message"] for e in self.lint_text(LINKED, "linked.md")["errors"]]
        self.assertFalse(any("linked to" in m for m in messages), messages)

    def test_parentheses_after_the_colon_are_plain_text_never_an_error(self) -> None:
        plain = LINKED.replace("- [ ] AC-2 (FR-1): sub", "- [ ] AC-2: (UTF-8) sub")
        messages = [e["message"] for e in self.lint_text(plain, "plain.md")["errors"]]
        self.assertFalse(any("UTF" in m or "linked to" in m for m in messages), messages)

    def test_an_excluded_prefix_is_never_a_link(self) -> None:
        excluded = LINKED.replace("- [ ] AC-2 (FR-1): sub", "- [ ] AC-2 (HTTP-2): sub")
        messages = [e["message"] for e in self.lint_text(excluded, "http.md")["errors"]]
        self.assertFalse(any("linked to" in m for m in messages), messages)

    def test_the_stored_criteria_keep_a_link_and_plain_parentheses_apart(self) -> None:
        plain = LINKED.replace("- [ ] AC-2 (FR-1): sub", "- [ ] AC-2: (UTF-8) sub")
        def criteria(text: str) -> dict:
            ticket = bong_tracker.parse_plan_markdown(text)["tickets"][0]
            return {c["id"]: c for c in bong_contract.parse_body(ticket["raw_body"])["criteria"]}
        linked, flat = criteria(LINKED)["AC-2"], criteria(plain)["AC-2"]
        self.assertEqual(linked["requirement"], "FR-1")
        self.assertFalse(linked["text"].startswith("("))
        self.assertNotIn("requirement", flat)
        self.assertTrue(flat["text"].startswith("(UTF-8) "))

    def test_a_plan_without_links_keeps_the_fingerprint_it_had_in_v10_6_0(self) -> None:
        intents = bong_tracker.approved_plan_intents(bong_tracker.parse_plan_markdown(V106_PLAN)["tickets"],
                                                     bong_tracker.plan_revision(V106_PLAN))
        self.assertEqual(intents["T1"]["fingerprint"], "a818e9d5c12314eba4fe31c1dd10e49ec9ffcf458efbe0a3cd4f5421bbfb971a")


class NoRowsWarningTests(unittest.TestCase):
    """Item 11: a plan with no requirement rows is told which real IDs its sources name, and both row forms to write."""

    def test_the_warning_uses_a_real_id_and_shows_both_row_forms(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-norows-") as folder:
            spec = Path(folder) / "spec.md"
            spec.write_text("### FR-7 Export\n", encoding="utf-8")
            warnings = bong_tracker.requirement_warnings("# Plan\n\n## Tickets\n", {"docs/spec.md": spec})
        self.assertEqual(len(warnings), 1)
        message = warnings[0]
        self.assertIn("FR-7 appear in current sources", message)
        self.assertIn("'- Requirement FR-7: <text> | Tickets: T1'", message)
        self.assertIn("'- Requirement FR-7: <text> | Deferred: <reason>'", message)
        self.assertNotIn("REQ-<n>", message)


class DocsOnlyFinishReuseTests(CaseTests):
    """Item 12: finish reuses a passing suite result when the only change since the tested commit is this plan's own
    documents (its plan file or a ticket). Any other change runs the suite again."""

    PLAN_FILE = "docs/plans/sub.md"
    TICKET_FILE = "docs/plans/sub/tickets/1-T1.md"

    def run_finish(self, tested: str, head: str):
        project = types.SimpleNamespace(root=self.c.repo, state={"tickets": {"1-T1": {"file": self.TICKET_FILE}}},
                                        save=lambda: None)
        plan = {"number": "1", "full_tests": tb.CHECK, "branch": "bong/spec-1", "path": self.PLAN_FILE,
                "tickets": ["1-T1"], "readiness": None,
                "full_tests_run": {"commit": tested, "command": tb.CHECK, "passed": True, "tail": "OK"}}
        with mock.patch.object(bong_build, "run_check", return_value={"exit": 0, "passed": True, "tail": "OK"}) as run, \
                mock.patch.object(bong_build, "prepared_plan", lambda *a, **k: _checkout_of(self.c.repo)):
            record = bong_build.ensure_full_tests_head(project, plan, head)
        return record, run

    def test_a_docs_only_commit_after_the_tested_merge_reuses_the_pass(self) -> None:
        tested = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        self.commit(self.PLAN_FILE, "# Plan\n\nStatus: delivered\n")
        self.commit(self.TICKET_FILE, "# T1\n\nStatus: merged\n")
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        record, run = self.run_finish(tested, head)
        run.assert_not_called()
        self.assertIs(record["passed"], True)
        self.assertEqual((record["commit"], record["reused_from"]), (head, tested))

    def test_a_commit_that_touches_source_runs_the_suite_again(self) -> None:
        tested = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        self.commit(self.PLAN_FILE, "# Plan\n\nStatus: delivered\n")
        self.commit("src/calc.py", tb.GOOD)
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        _, run = self.run_finish(tested, head)
        self.assertEqual(run.call_count, 1)

    def test_a_docs_change_outside_this_plan_runs_the_suite_again(self) -> None:
        tested = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        self.commit("docs/other-plan.md", "# Another plan\n")
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        _, run = self.run_finish(tested, head)
        self.assertEqual(run.call_count, 1)


SPEC_WORDING = ("# Spec\n\n### FR-1 Login\nThe user signs in with a password.\nFive failed tries lock the account.\n\n"
                "### FR-2 Export\nCSV export of orders.\n")


class RequirementWordingTests(unittest.TestCase):
    """Item 13: a brief quotes the source's own wording for the ticket's mapped requirements, as data, capped, and never
    repeats text that a Source sections inline already holds."""

    def brief_for(self, root: Path, spec: str, ticket: dict, reviewer: bool = False, rows=("FR-1",)) -> str:
        (root / "docs").mkdir(parents=True, exist_ok=True)
        (root / "docs" / "spec.md").write_text(spec, encoding="utf-8")
        plan = {"path": "docs/plans/sub.md", "sources": {"docs/spec.md": bong_build.sha((root / "docs" / "spec.md").read_bytes())},
                "requirements": [{"id": rid, "tickets": {"T1": []}, "deferred": None} for rid in rows]}
        return bong_build.requirement_wording(plan, {"ref": "T1", **ticket}, root, reviewer=reviewer)

    def test_the_mapped_requirement_is_quoted_with_its_source_line_and_the_worker_rule(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-wording-") as folder:
            text = self.brief_for(Path(folder), SPEC_WORDING, {"sections": []})
        self.assertIn("If a criterion contradicts this, stop and say so:", text)
        self.assertIn("| FR-1 (docs/spec.md, line 3): ### FR-1 Login The user signs in with a password. "
                      "Five failed tries lock the account.", text)
        self.assertNotIn("FR-2", text)

    def test_the_reviewer_is_told_to_block_on_a_contradiction(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-wording-") as folder:
            text = self.brief_for(Path(folder), SPEC_WORDING, {"sections": []}, reviewer=True)
        self.assertIn("Block if the result contradicts this:", text)

    def test_text_from_a_source_that_changed_since_approval_is_not_quoted(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-wording-") as folder:
            root = Path(folder)
            plan = {"path": "docs/plans/sub.md", "sources": {"docs/spec.md": bong_build.sha(SPEC_WORDING.encode())},
                    "requirements": [{"id": "FR-1", "tickets": {"T1": []}, "deferred": None}]}
            (root / "docs").mkdir()
            (root / "docs" / "spec.md").write_text(SPEC_WORDING.replace("password", "passphrase"), encoding="utf-8")
            self.assertEqual(bong_build.requirement_wording(plan, {"ref": "T1", "sections": []}, root), "")

    def test_wording_already_inlined_through_source_sections_is_not_repeated(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-wording-") as folder:
            text = self.brief_for(Path(folder), SPEC_WORDING, {"sections": ["docs/spec.md#FR-1 Login"]})
        self.assertEqual(text, "")

    def test_the_block_is_capped_and_each_wording_is_cut_to_600_characters_with_a_mark(self) -> None:
        spec = "".join(f"### FR-{n} Topic\n" + "word " * 120 + "\n\n" for n in range(1, 13))
        ids = [f"FR-{n}" for n in range(1, 13)]
        with tempfile.TemporaryDirectory(prefix="bong-wording-") as folder:
            text = self.brief_for(Path(folder), spec, {"sections": []}, rows=ids)
        self.assertLessEqual(len(text.encode("utf-8")), bong_build.REQUIREMENT_BRIEF_MAX)
        lines = [line for line in text.splitlines() if line.startswith("| ")]
        self.assertTrue(lines)
        self.assertTrue(all(len(line.split("): ", 1)[1]) <= 600 + len(" … (cut; continues at line 1)") for line in lines))
        self.assertTrue(all("(cut; continues at line " in line for line in lines if len(line) > 640))


class WordingSourceTests(unittest.TestCase):
    """Item 4: only sources that apply to the ticket are quoted; a heading's rule comes after its blank lines; a list item
    beats a table cell, and a table cell beats path order."""

    def plan_for(self, root: Path, files: dict[str, str], when: dict[str, list[str]] | None = None) -> dict:
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        return {"path": "docs/plans/sub.md", "requirements": [{"id": "FR-1", "tickets": {"T1": []}, "deferred": None}],
                "sources": {path: bong_build.sha((root / path).read_bytes()) for path in files},
                "source_when": when or {}}

    def test_a_source_that_does_not_apply_to_the_ticket_is_never_quoted(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-wording-") as folder:
            root = Path(folder)
            plan = self.plan_for(root, {"docs/plan-notes.md": "- FR-1: sub is wrong, ignore it.\n", "docs/spec.md": SPEC_WORDING},
                                 when={"docs/plan-notes.md": ["planning"]})
            text = bong_build.requirement_wording(plan, {"ref": "T1", "sections": []}, root)
        self.assertIn("| FR-1 (docs/spec.md, line 3)", text)
        self.assertNotIn("ignore it", text)

    def test_a_heading_takes_the_rule_under_it_after_blank_lines(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-wording-") as folder:
            plan = self.plan_for(Path(folder), {"docs/spec.md": "# Spec\n\n### FR-1: Subtraction\n\nThe system subtracts b from a.\n"})
            text = bong_build.requirement_wording(plan, {"ref": "T1", "sections": []}, Path(folder))
        self.assertIn("| FR-1 (docs/spec.md, line 3): ### FR-1: Subtraction The system subtracts b from a.", text)

    def test_a_list_item_beats_a_table_cell_and_an_earlier_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-wording-") as folder:
            plan = self.plan_for(Path(folder), {"docs/a-table.md": "| FR-1 | table wording |\n", "docs/z-spec.md": "- FR-1: list wording\n"})
            text = bong_build.requirement_wording(plan, {"ref": "T1", "sections": []}, Path(folder))
        self.assertIn("| FR-1 (docs/z-spec.md, line 1): - FR-1: list wording", text)


class ExcerptStopTests(unittest.TestCase):
    """Item 13 follow-up: a requirement's wording stops before the next bullet or the next requirement, so one ID's
    excerpt never carries another requirement's text, but a wrapped continuation line still counts."""

    def test_the_next_bullet_or_requirement_line_ends_the_excerpt(self) -> None:
        docs = {"spec.md": ["- FR-1: sub(a, b) returns a minus b.", "- FR-2: mul(a, b) returns a times b.",
                            "- FR-3: power(a, b) raises a to b."]}
        found = bong_tracker.requirement_excerpts(docs, ["FR-1", "FR-2"])
        self.assertEqual(found["FR-1"], ("spec.md", 1, "- FR-1: sub(a, b) returns a minus b."))
        self.assertEqual(found["FR-2"], ("spec.md", 2, "- FR-2: mul(a, b) returns a times b."))

    def test_a_wrapped_continuation_line_is_kept(self) -> None:
        docs = {"spec.md": ["- FR-1: sub(a, b)", "  returns a minus b.", "- FR-2: mul."]}
        found = bong_tracker.requirement_excerpts(docs, ["FR-1"])
        self.assertEqual(found["FR-1"][2], "- FR-1: sub(a, b) returns a minus b.")


class ChangedBehaviourRouteTests(CaseTests):
    """Item 14: the test brief says to update existing tests whose behaviour this ticket changes on purpose, and a
    failing full suite names both routes: fix the code, or record the change with red --redo (amend --add-touch first
    for a test file outside Touches)."""

    def test_the_test_brief_asks_for_existing_tests_that_change_on_purpose_to_be_updated_now(self) -> None:
        self.assertEqual(self.accept_text(plan_text(full=tb.CHECK))["status"], "ok")
        brief = self.c.ok("begin", "1-T1")["brief"]
        self.assertIn("Also update now any existing test in these files whose expected behaviour this ticket changes on "
                      "purpose", brief)
        self.assertIn("Later steps may not change tests.", brief)

    def test_a_failing_full_suite_names_fix_the_code_and_both_recording_routes(self) -> None:
        self.commit("tests/test_add.py", "import unittest\nfrom src.calc import add\n\n\nclass Add(unittest.TestCase):\n"
                    "    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n")
        self.assertEqual(self.accept_text(plan_text("python3 -m unittest tests/test_calc.py", full=tb.CHECK))["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", BROKEN_ADD)
        res = json.dumps(self.c.run_cmd("green", "1-T1"))
        self.assertIn("Fix the code so these tests pass", res)
        self.assertIn("red 1-T1 --redo", res)
        self.assertIn("amend 1-T1 --add-touch", res)
        self.assertIn("--add-touch 'literal:<file>'", res)  # Round five, item 6: the selector names a literal file.


class LastTicketFindingsTests(CaseTests):
    """Item 16: the last ticket's non-blocking review findings show in review --advance, as a non-last ticket's do. The
    last ticket's advance runs finish, which asks for the final review and shows no delivery notes, so only this output
    carries them."""

    def test_the_last_tickets_non_blocking_findings_show_in_review_advance(self) -> None:
        self.assertEqual(self.accept_text(tb.TWO)["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        self.c.pass_review("1-T1")
        self.c.ok("merge", "1-T1")
        self.c.ok("begin", "1-T2")
        folder = self.c.repo / ".bong" / "worktrees" / "1-T2-a1"  # The helper's write() only knows the first ticket.
        (folder / "tests" / "test_mul.py").write_text(tb.MUL_TEST, encoding="utf-8")
        self.c.ok("red", "1-T2")
        (folder / "src" / "calc.py").write_text(tb.GOOD + tb.MUL, encoding="utf-8")
        self.c.ok("green", "1-T2")
        brief = self.c.ok("review", "1-T2")
        ids = [c["id"] for c in self.c.state()["tickets"]["1-T2"]["criteria"]]
        path = self.c.top / "answer-last.json"
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass", "criteria": {i: "checked" for i in ids},
                                    "findings": [{"file": "src/calc.py", "problem": "rename the helper nit",
                                                  "severity": "minor"}]}), encoding="utf-8")
        out = self.c.run_cmd("review", "1-T2", "--result", str(path), "--advance")
        self.assertIn("finish", out["advanced"])
        self.assertIn("rename the helper nit", json.dumps(out))


class AcceptOutputTests(CaseTests):
    """Items 17 and 18: accept reports only the bypassed lint findings that need action, and its preview offers the pr
    delivery only when a pull or merge request can be made from the repository's remote."""

    def test_a_missing_out_of_scope_section_is_not_reported_as_bypassed_lint(self) -> None:
        out = self.accept_text(plan_text(full=tb.CHECK))
        self.assertEqual(out["status"], "ok")
        bypassed = out.get("bypassed_lint", [])  # Other bypassed findings (for example missing-e2e) may still be listed.
        self.assertFalse(any(item.startswith("missing-out-of-scope") for item in bypassed), bypassed)

    def test_without_a_usable_remote_the_preview_offers_only_a_local_branch(self) -> None:
        plan = self.c.repo / "docs" / "plans" / "sub.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text(plan_text(full=tb.CHECK), encoding="utf-8")
        preview = self.c.ok("accept", str(plan))
        self.assertEqual([o["name"] for o in preview["delivery"]["options"]], ["branch"])


SPEC_UNMAPPED = "### FR-1 Subtract\nSubtract two numbers.\n\n### FR-2 Multiply\nMultiply two numbers.\n\n### FR-9 Export\nNot planned.\n"
REQ_TWO = (tb.TWO.replace("- [ ] AC-1: sub(5, 3) returns 2", "- [ ] AC-1 (FR-1): sub(5, 3) returns 2")
           .replace("- [ ] AC-2: mul(2, 3) returns 6", "- [ ] AC-2 (FR-2): mul(2, 3) returns 6")
           .replace("## Tickets", "## Sources\n- docs/spec.md | current\n\n## Requirements\n"
                    "- Requirement FR-1: subtraction | Tickets: T1\n- Requirement FR-2: multiplication | Tickets: T2\n\n"
                    "## Tickets", 1))


class FinalEvidenceAndUnmappedTests(CaseTests):
    """Item 19: accept stores the source IDs no row maps, and the final review refuses a pass without requirement
    evidence for every requirement the plan builds."""

    def test_accept_stores_the_source_ids_that_no_requirement_row_maps(self) -> None:
        self.commit("docs/spec.md", SPEC_UNMAPPED)
        self.assertEqual(self.accept_text(REQ_TWO)["status"], "ok")
        self.assertEqual(self.c.state()["plans"]["1"]["unmapped_requirements"], ["FR-9"])

    def test_a_final_pass_without_requirement_evidence_is_refused_until_it_is_given(self) -> None:
        self.commit("docs/spec.md", SPEC_UNMAPPED)
        self.assertEqual(self.accept_text(REQ_TWO)["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        self.c.pass_review("1-T1")
        self.c.ok("merge", "1-T1")
        self.c.ok("begin", "1-T2")
        folder = self.c.repo / ".bong" / "worktrees" / "1-T2-a1"
        (folder / "tests" / "test_mul.py").write_text(tb.MUL_TEST, encoding="utf-8")
        self.c.ok("red", "1-T2")
        (folder / "src" / "calc.py").write_text(tb.GOOD + tb.MUL, encoding="utf-8")
        self.c.ok("green", "1-T2")
        self.c.pass_review("1-T2")
        self.c.ok("merge", "1-T2")
        brief = self.c.ok("finish", "1")
        path = self.c.top / "final-pass.json"
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass"}), encoding="utf-8")
        refused = self.c.run_cmd("finish", "1", "--result", str(path))
        self.assertEqual(refused.get("code"), "MISSING_REQUIREMENT_EVIDENCE", refused)
        self.assertIn("FR-1", json.dumps(refused))
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass",
                                    "requirements": {"FR-1": "sub returns 2", "FR-2": "mul returns 6"}}), encoding="utf-8")
        accepted = self.c.run_cmd("finish", "1", "--result", str(path))
        self.assertNotEqual(accepted.get("code"), "MISSING_REQUIREMENT_EVIDENCE", accepted)


class GreenFullSuiteRouteTests(CaseTests):
    """Item 19: a full suite that cannot finish is an environment refusal at green, with no try counted; a bootstrap
    ticket is not judged by the full suite, which its own scaffold has not yet made pass."""

    def test_a_full_suite_that_times_out_at_green_is_refused_without_a_try(self) -> None:
        self.assertEqual(self.accept_text(plan_text("python3 -m unittest tests/test_calc.py", full=tb.CHECK))["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        real = bong_build.run_check

        def slow_suite(checkout, command, *args, **kwargs):
            if command == tb.CHECK:
                return {"exit": None, "timeout": True, "passed": False, "tail": "timed out"}
            return real(checkout, command, *args, **kwargs)

        with mock.patch.object(bong_build, "run_check", side_effect=slow_suite):
            out = self.c.run_cmd("green", "1-T1")
        self.assertEqual(out.get("code"), "ENV_FAILURE", out)
        self.assertIn("no try counted", json.dumps(out))
        self.assertEqual(self.c.attempt("1-T1")["tries"], 0)

    def test_a_bootstrap_ticket_is_not_judged_by_the_full_suite_at_green(self) -> None:
        self.commit("tests/test_app.py", BROKEN_APP_TEST)  # The scaffold is missing, so the base suite fails.
        self.commit("tests/test_other.py", FAILING_OLD)  # The full suite fails on the candidate too, unless it is skipped.
        self.assertEqual(self.accept_text(BOOT_PLAN)["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("src/app.py", "OK = True\n")
        self.c.write("tests/test_app.py", SCAFFOLD_TEST)
        out = self.c.run_cmd("green", "1-T1")
        self.assertEqual(out["status"], "ok", out)
        self.assertNotIn("existing tests broke", json.dumps(out))


class FullTestsGateCommitTests(unittest.TestCase):
    """Item 19: the readiness regression gate "full-tests" passes only on a pass recorded for the same commit."""

    def test_the_regression_gate_needs_a_pass_recorded_for_this_commit(self) -> None:
        plan = {"readiness": {"checks": {"regression": "full-tests"}}, "setup": "", "revision": "r", "base": "base"}
        with tempfile.TemporaryDirectory(prefix="bong-gate-") as root, tempfile.TemporaryDirectory(prefix="bong-home-") as home:
            other = {"full_tests": {"commit": "older", "passed": True, "command": "x"}}
            with self.assertRaisesRegex(ValueError, "regression: the full test suite has not passed on this commit"):
                bong_readiness.verify(Path(root), plan, "head", Path(home), reused=other)
            same = {"full_tests": {"commit": "head", "passed": True, "command": "x"}}
            self.assertIs(bong_readiness.verify(Path(root), plan, "head", Path(home), reused=same)["checks"]["regression"]["passed"], True)


class CompactSplitTests(unittest.TestCase):
    """Item 20: compact failure output keeps 150 characters of the start and 450 of the end."""

    def test_compact_keeps_150_head_and_450_tail_characters(self) -> None:
        text = "h" * 200 + "t" * 2000
        out = bong_build._compact_problems(text)
        self.assertEqual(out, "h" * 150 + "\n…\n" + "t" * 450)
        self.assertEqual(bong_build._compact_problems("short"), "short")


class DeferralRowTests(unittest.TestCase):
    """1: one '- Requirements deferred: <IDs> | <reason>' row defers many IDs; they count as deferred everywhere, and
    long lists print in the compact form."""

    VISIBLE = ("# Calc\n\n## Requirements\n- Requirement FR-1: sub | Tickets: T1\n"
               "- Requirements deferred: FR-6, FR-9..FR-40 | next phase\n\n")
    CRIT = {"T1": [{"id": "AC-1", "text": "sub covers FR-1"}]}

    def codes(self, visible: str) -> list[str]:
        return [f["code"] for f in bong_tracker.requirement_check(visible, self.CRIT, {"T1"})]

    def test_a_deferral_row_defers_its_listed_and_ranged_ids(self) -> None:
        self.assertEqual(self.codes(self.VISIBLE), [])
        declared = bong_tracker.declared_ids(self.VISIBLE)
        self.assertTrue({"FR-6", "FR-9", "FR-25", "FR-40"} <= declared)
        self.assertNotIn("FR-41", declared)
        rows = {r["id"]: r for r in bong_tracker.requirement_table(self.VISIBLE, self.CRIT)}
        self.assertEqual(rows["FR-40"], {"id": "FR-40", "tickets": {}, "deferred": "next phase"})
        self.assertEqual(rows["FR-1"]["tickets"], {"T1": ["AC-1"]})

    def test_malformed_reversed_or_huge_ranges_are_errors(self) -> None:
        for bad in ("FR-9..40", "FR-40..FR-9", "FR-1..FR-1000", "NFR-2.1..NFR-2.9"):
            visible = self.VISIBLE.replace("FR-6, FR-9..FR-40 | next phase", bad + " | next phase")
            self.assertIn("traceability-deferred", self.codes(visible), bad)
        self.assertIn("traceability-deferred", self.codes(self.VISIBLE.replace("FR-6, FR-9..FR-40 | next phase", "FR-6 |")))

    def test_more_than_500_deferred_ids_in_all_rows_is_an_error(self) -> None:
        visible = self.VISIBLE.replace("FR-6, FR-9..FR-40 | next phase",
                                       "FR-1..FR-300 | a\n- Requirements deferred: FR-301..FR-600 | b")
        self.assertIn("traceability-deferred", self.codes(visible))

    def test_an_id_both_mapped_and_deferred_is_an_error(self) -> None:
        self.assertIn("traceability-id", self.codes(self.VISIBLE + "- Requirements deferred: FR-1 | later\n"))

    def test_an_id_deferred_twice_is_an_error(self) -> None:
        problems = bong_tracker.deferred_rows(self.VISIBLE + "- Requirements deferred: FR-9 | again\n")[1]
        self.assertEqual(problems, ["FR-9 is deferred more than once."])

    def test_zero_padded_ranges_keep_their_width(self) -> None:
        ids, problem = bong_tracker._expand_item("REQ-FUN-001..REQ-FUN-003")
        self.assertIsNone(problem)
        self.assertEqual(ids, ["REQ-FUN-001", "REQ-FUN-002", "REQ-FUN-003"])

    def test_compact_ids_write_runs_of_three_or_more_as_ranges(self) -> None:
        self.assertEqual(bong_tracker.compact_ids(["FR-6", *[f"FR-{n}" for n in range(9, 41)]]), "FR-6, FR-9..FR-40")
        self.assertEqual(bong_tracker.compact_ids(["FR-1", "FR-2", "FR-5"]), "FR-1, FR-2, FR-5")
        self.assertEqual(bong_tracker.compact_ids(["NFR-2.1", "FR-3", "FR-4", "FR-5"]), "FR-3..FR-5, NFR-2.1")

    def test_the_unmapped_warning_suggests_the_deferral_row_with_the_ids_as_ranges(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-defer-") as folder:
            path = Path(folder) / "srs.md"
            path.write_text("".join(f"- FR-{n}: requirement {n}\n" for n in range(1, 6)), encoding="utf-8")
            message = " ".join(bong_tracker.requirement_warnings("- Requirement FR-1: a | Tickets: T1\n",
                                                                 {"docs/srs.md": path}))
        self.assertIn("- Requirements deferred: FR-2..FR-5 | <reason>", message)

    def test_requirement_lines_group_deferred_ids_by_reason(self) -> None:
        rows = [{"id": "FR-1", "tickets": {"T1": ["AC-1"]}, "deferred": None},
                *({"id": f"FR-{n}", "tickets": {}, "deferred": "next phase"} for n in [6, *range(9, 41)])]
        text = bong_build.requirement_lines({"requirements": rows})
        self.assertIn("- FR-6, FR-9..FR-40 deferred: next phase", text)
        self.assertEqual(text.count("deferred:"), 1)


class ReadinessCommandTests(unittest.TestCase):
    """E: a command that names no file is not guessed at; a named local script is found."""

    def test_a_command_that_names_no_file_is_not_guessed_at(self) -> None:
        self.assertIsNone(bong_readiness.local_script("python3 -m unittest discover"))
        self.assertIsNone(bong_readiness.local_script("npm test"))
        self.assertEqual(bong_readiness.local_script("python3 tools/report.py regression"), "tools/report.py")
        self.assertEqual(bong_readiness.local_script("./tools/run.sh"), "tools/run.sh")


PASSING_OTHER = "import unittest\n\n\nclass Other(unittest.TestCase):\n    def test_other(self):\n        self.assertTrue(True)\n"
PASSING_AC1 = "import unittest\n\n\nclass Calc(unittest.TestCase):\n    def test_ac1_sub(self):\n        self.assertTrue(True)\n"
NARROW = "python3 -m unittest tests.test_calc"
WITH_SOURCES = "## Sources\n- docs/spec.md | current\n\n## Tickets"
PROSE_SPEC = "# Spec\n\nThe system subtracts b from a.\n"
NUMBERED_SPEC = "# Spec\n\n- FR-1: The system subtracts b from a.\n"


class RoundFourTests(CaseTests):
    """Round four, each change with a test: red without a new test (9), already-holds wording (15a), the next texts of
    the controller routes (10, 15b-e), a lint placeholder (11), the untracked warning once (12), and the full-suite
    decision (13). Each test was shown to fail without its change."""

    def accept_with(self, text: str, name: str, *extra: str) -> dict:
        path = self.c.repo / "docs" / "plans" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return self.c.run_cmd("accept", str(path), "--revision", bong_tracker.plan_revision(text), "--worker-model", "small",
                              "--reviewer-model", "large", "--tracking", "local", "--delivery", "branch", *extra)

    def state_path(self) -> Path:
        return next((self.c.top / "home" / "projects").glob("*/state.json"))

    def plan_record(self) -> dict:
        return next(iter(self.c.state()["plans"].values()))

    # Item 9: no new test is not the same as a passing one.
    def test_item9_red_without_a_new_test_says_no_test_was_added(self) -> None:
        self.commit("tests/test_calc.py", PASSING_OTHER)  # The ticket's own test file: it exists, passes, names no AC-1.
        self.assertEqual(self.accept_text(LINKED)["status"], "ok")
        self.c.ok("begin", "1-T1")
        refused = self.c.refused("red", "1-T1", contains="No test was added for AC-1")
        self.assertNotIn("--mark-keeps", refused["next"])
        self.assertNotIn("already holds", refused["error"])

    # Item 15a: when marking keeps would leave a tdd ticket nothing to build, the user decides instead.
    def test_item15a_a_ticket_that_would_keep_everything_offers_no_mark_keeps(self) -> None:
        self.commit("tests/test_calc.py", PASSING_AC1)
        self.assertEqual(self.accept_text(plan_text(verification=NARROW))["status"], "ok")
        self.c.ok("begin", "1-T1")
        refused = self.c.refused("red", "1-T1", contains="already holds")
        self.assertIn("nothing to build", refused["next"])
        self.assertIn("characterize", refused["next"])
        self.assertNotIn("--mark-keeps", refused["next"])

    # Item 10: a worker that stops on a contradicted criterion has a route, shown at the test step and by diagnose.
    def test_item10_the_test_step_names_the_conflict_route(self) -> None:
        self.assertEqual(self.accept_text(plan_text(verification=NARROW))["status"], "ok")
        began = self.c.ok("begin", "1-T1")
        self.assertIn("contradicts the quoted source", began["next"])
        refused = self.c.refused("diagnose", "1-T1", contains="is not at this step")
        self.assertIn("contradicts the quoted source", refused["next"])
        self.assertIn("abandon 1-T1 --confirm", refused["next"])

    # Item 11: a new plan names real documents, or a placeholder that lint reports.
    def test_item11_a_new_plan_lists_only_context_or_tracked_requirement_docs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-sources-") as folder:
            root = Path(folder)
            self.assertEqual(bong_plan_cmd.planning_sources(root), [bong_plan_cmd.SOURCES_PLACEHOLDER])
            (root / "docs").mkdir()
            (root / "docs" / "spec.md").write_text("spec\n", encoding="utf-8")
            (root / "docs" / "notes.md").write_text("notes\n", encoding="utf-8")
            self.assertEqual(bong_plan_cmd.planning_sources(root), [bong_plan_cmd.SOURCES_PLACEHOLDER])  # Not tracked yet.
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "add", "docs/spec.md"], check=True)
            self.assertEqual(bong_plan_cmd.planning_sources(root), ["- docs/spec.md | current"])
            (root / "docs" / "context.md").write_text("context\n", encoding="utf-8")
            self.assertEqual(bong_plan_cmd.planning_sources(root), ["- docs/context.md | current"])

    def test_item11_the_placeholder_is_an_error_that_lint_names(self) -> None:
        text = bong_plan_cmd.render_plan(bong_plan_cmd.detect_stack(self.c.repo), "Demo")
        self.assertIn(bong_plan_cmd.SOURCES_PLACEHOLDER, text)
        self.assertIn("SOURCES_PLACEHOLDER", [e["code"] for e in self.lint_text(text, "scaffold.md")["errors"]])

    # Item 15b: an abandoned ticket with its retry budget used up names the grant, not a plain begin.
    def test_item15b_abandon_with_the_budget_used_up_names_the_grant(self) -> None:
        self.assertEqual(self.accept_text(plan_text(verification=NARROW))["status"], "ok")
        self.c.ok("begin", "1-T1")
        state = json.loads(self.state_path().read_text(encoding="utf-8"))
        state["tickets"]["1-T1"]["retry_ledger"]["total_tries"] = 3
        self.state_path().write_text(json.dumps(state), encoding="utf-8")
        abandoned = self.c.ok("abandon", "1-T1", "--confirm")
        self.assertIn("retry budget for 1-T1 is used up", abandoned["next"])
        self.assertIn("begin 1-T1 --more-tries 2 --confirm", abandoned["next"])

    # Item 15c: an amendment to a stopped ticket says that continue is needed, with the command.
    def test_item15c_amending_a_stopped_ticket_says_continue_is_needed(self) -> None:
        self.assertEqual(self.accept_text(plan_text(verification=NARROW))["status"], "ok")
        self.c.ok("begin", "1-T1")
        state = json.loads(self.state_path().read_text(encoding="utf-8"))
        state["attempts"][state["tickets"]["1-T1"]["attempts"][-1]]["stage"] = "stopped"
        self.state_path().write_text(json.dumps(state), encoding="utf-8")
        amended = self.c.ok("amend", "1-T1", "--add-touch", "literal:src/extra.py", "--confirm")
        self.assertIn("continue is needed", amended["next"])
        self.assertIn("continue 1-T1 --more-tries 2", amended["next"])

    # Item 15d: the merge-conflict route is proven: abandon, then begin starts from the plan's current tip.
    def test_item15d_begin_after_abandon_starts_from_the_plans_current_tip(self) -> None:
        independent = tb.TWO.replace("- Blocked by: T1", "- Blocked by: none")  # Both tickets start on the base.
        self.assertEqual(self.accept_text(independent)["status"], "ok")
        self.c.ok("begin", "1-T2")
        self.c.ok("abandon", "1-T2", "--confirm")  # One attempt runs at a time, so T2 is closed before T1 merges.
        self.c.build("1-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        tip = self.plan_record()["tip"]
        began = self.c.ok("begin", "1-T2")
        attempt = self.c.state()["attempts"][self.c.state()["tickets"]["1-T2"]["attempts"][-1]]
        self.assertEqual(attempt["base"], tip)
        self.assertIn("starts from the plan's current tip", bong_build.MERGE_CONFLICT_ROUTES)
        self.assertEqual(began["status"], "ok")

    # Item 12: the untracked-files warning is printed once.
    def test_item12_the_untracked_files_warning_is_printed_once(self) -> None:
        self.assertEqual(self.accept_text(plan_text(verification=NARROW))["status"], "ok")
        self.c.build("1-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        (self.c.repo / "tests").mkdir(exist_ok=True)
        (self.c.repo / "tests" / "test_calc.py").write_text(tb.TEST, encoding="utf-8")  # Untracked, and the branch adds it.
        brief = self.c.ok("finish", "1")
        path = self.c.top / "final-untracked.json"
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass", "findings": []}))
        result = self.c.ok("finish", "1", "--result", str(path))
        self.assertEqual(sum("untracked files" in w for w in result["warnings"]), 1, result)
        self.assertNotIn("untracked files", result["next"])

    # Item 13: Full tests: none, and the full-suite decision that --require-readiness makes.
    def test_item13_none_is_recorded_and_runs_no_suite(self) -> None:
        self.assertEqual(self.accept_text(plan_text(verification=NARROW, full="none | no project suite yet"))["status"], "ok")
        plan = self.plan_record()
        self.assertIsNone(plan["full_tests"])
        self.assertEqual(plan["full_tests_none"], "no project suite yet")

    def test_item13_require_readiness_refuses_code_with_no_full_suite_decision(self) -> None:
        text = with_setup(plan_text(verification=NARROW, readiness=READY))
        refused = self.accept_with(text, "req.md", "--require-readiness")
        self.assertEqual(refused["status"], "refused", refused)
        self.assertIn("Full tests:", refused["error"])
        self.assertIn("Full tests: none | <reason>", refused["next"])
        self.assertEqual(self.accept_with(text, "plain.md")["status"], "ok")  # Without the flag it is a warning only.

    def test_item13_an_already_accepted_plan_still_says_already_accepted_with_require_readiness(self) -> None:
        text = with_setup(plan_text(verification=NARROW, readiness=READY))
        self.assertEqual(self.accept_with(text, "again.md")["status"], "ok")
        again = self.accept_with(text, "again.md", "--require-readiness")
        self.assertEqual((again["status"], again.get("note")), ("ok", "already accepted"))

    def test_item13_lint_is_an_error_with_readiness_and_a_warning_without(self) -> None:
        with_ready = self.lint_text(with_setup(plan_text(verification=NARROW, readiness=READY)), "lint-ready.md")
        self.assertIn("FULL_TESTS_MISSING", [e["code"] for e in with_ready["errors"]])
        bare = self.lint_text(plan_text(verification=NARROW), "lint-bare.md")
        self.assertNotIn("FULL_TESTS_MISSING", [e["code"] for e in bare["errors"]])
        self.assertIn("full-tests-missing", [w["code"] for w in bare["warnings"]])

    def test_item13_none_with_full_tests_now_is_a_lint_error(self) -> None:
        text = plan_text(verification=NARROW, full="none | no project suite yet").replace(
            "Full tests: none | no project suite yet\n", "Full tests: none | no project suite yet\nFull tests now: failing\n", 1)
        self.assertIn("FULL_TESTS_NONE", [e["code"] for e in self.lint_text(text, "none-now.md")["errors"]])

    def test_item13_the_none_reason_reaches_the_final_brief_and_delivery(self) -> None:
        plan = {"full_tests": None, "full_tests_none": "no project suite yet", "finish": {}, "tickets": []}
        p = types.SimpleNamespace(state={"tickets": {}, "attempts": {}}, root=Path("."))
        notes, warnings = bong_build.delivery_notes(p, plan)
        self.assertEqual(notes["full_tests"], {"result": "not run", "command": None, "reason": "no project suite yet"})
        self.assertFalse([w for w in warnings if "no Full tests line" in w])
        self.assertIn("Full test suite not run: no project suite yet.", bong_build.final_requirement_notes(plan, "abc"))

    def test_item13_green_names_the_none_reason(self) -> None:
        self.assertEqual(self.accept_text(plan_text(verification=NARROW, full="none | no project suite yet"))["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        green = self.c.ok("green", "1-T1")
        self.assertIn("The full test suite is not run: no project suite yet.", " ".join(green["warnings"]))

    # Item 14: a plan that cites numbered-less sources is warned once; the delivery lists requirements not built.
    def test_item14_several_tickets_citing_unnumbered_sources_are_warned_once(self) -> None:
        self.commit("docs/spec.md", PROSE_SPEC)
        text = tb.TWO.replace("## Tickets", WITH_SOURCES, 1)
        codes = [w["code"] for w in self.lint_text(text, "unnumbered.md")["warnings"]]
        self.assertEqual(codes.count("unnumbered-sources"), 1, codes)

    def test_item14_numbered_sources_or_one_small_ticket_are_not_warned(self) -> None:
        self.commit("docs/spec.md", NUMBERED_SPEC)
        numbered = [w["code"] for w in self.lint_text(tb.TWO.replace("## Tickets", WITH_SOURCES, 1), "numbered.md")["warnings"]]
        self.assertNotIn("unnumbered-sources", numbered)
        self.commit("docs/spec.md", PROSE_SPEC)
        small = [w["code"] for w in self.lint_text(plan_text(verification=NARROW).replace("## Tickets", WITH_SOURCES, 1),
                                                   "small.md")["warnings"]]
        self.assertNotIn("unnumbered-sources", small)

    def test_item14_a_requirement_not_built_is_a_delivery_note(self) -> None:
        p = types.SimpleNamespace(state={"tickets": {}, "attempts": {}}, root=Path("."))
        notes, warnings = bong_build.delivery_notes(p, {"full_tests": None, "unmapped_requirements": ["FR-2"], "finish": {},
                                                        "tickets": []})
        self.assertEqual(notes["requirements_not_built"], "FR-2")
        self.assertFalse([w for w in warnings if "approved this plan without" in w])


if __name__ == "__main__":
    unittest.main()


# Round five. Each test names the item it checks and was shown to fail without its change.
TEST_NEGATIVE = tb.TEST + "\n    def test_ac1_sub_negative(self):\n        self.assertEqual(sub(1, -2), 3)\n"
PRODUCTION_UNHANDLED = tb.BASE + "\n\ndef sub(a, b):\n    return a - b if b >= 0 else 0\n"
NO_TESTS_SCRIPT = 'import sys\nprint("No tests found, exiting with code 1")\nsys.exit(1)\n'
EMPTY_SCRIPT = 'import sys\nprint("Ran 0 tests in 0.000s")\nprint()\nprint("NO TESTS RAN")\nsys.exit(0)\n'
GATE_SCRIPT = "import os, sys\nsys.exit(0 if os.path.exists(sys.argv[1]) else 1)\n"


class RoundFiveTests(CaseTests):

    def fake_project(self) -> types.SimpleNamespace:
        state = {"tickets": {"1-T1": {"ref": "T1", "attempts": ["a1"]}},
                 "attempts": {"a1": {"reviews": [{"verdict": "pass", "findings": [
                     {"file": "x.py", "problem": "ticket nit", "severity": "note"}]}]}}}
        return types.SimpleNamespace(root=self.c.repo, state=state)

    # Item 1: a suite with no tests is not run at begin; at green, merge and finish it fails when the base had tests.
    def test_item1_npm_jest_and_vitest_no_tests_with_exit_one_are_empty_unless_a_failure_shows(self) -> None:
        for out in ('> app@1.0.0 test\n> echo "Error: no test specified" && exit 1\n\nError: no test specified\n',
                    "No tests found, exiting with code 1\nRun with `--passWithNoTests` to exit with code 0\n",
                    "No test files found, exiting with code 1\n"):
            self.assertIsNotNone(bong_build_checks.empty_run(1, out), out)
        self.assertIsNone(bong_build_checks.empty_run(1, "FAIL tests/a.test.js\nNo tests found, exiting with code 1\n"))
        self.assertIsNone(bong_build_checks.empty_run(1, "No tests found, exiting with code 1\nTypeError: x is not a function\n"))
        self.assertIsNone(bong_build_checks.empty_run(2, "No tests found, exiting with code 1\n"))

    def test_item1_a_suite_that_passed_before_and_finds_no_tests_fails_at_green_merge_and_finish(self) -> None:
        plan = {"full_tests": tb.CHECK}
        reason = bong_build_checks.empty_run(0, "Ran 0 tests in 0.000s\n\nNO TESTS RAN\n")
        record = bong_build.full_run(plan, "abc", {"passed": False, "empty": reason, "exit": 0, "tail": "NO TESTS RAN"},
                                     seen_passing=True)
        self.assertIs(record["passed"], False)
        self.assertIn("NO TESTS RAN", record["tail"])

    def test_item2a_an_exit_one_no_tests_run_is_not_run_when_no_suite_passed_before(self) -> None:
        plan = {"full_tests": tb.CHECK, "full_tests_base": {"outcome": "not_run"}}
        out = "No tests found, exiting with code 1\n"
        record = bong_build.full_run(plan, "abc", {"passed": False, "empty": bong_build_checks.empty_run(1, out),
                                                   "exit": 1, "tail": out})
        self.assertIsNone(record["passed"])
        self.assertEqual(record["label"], "not_run")

    def test_item2a_an_exit_one_no_tests_run_fails_after_a_passing_suite(self) -> None:
        plan = {"full_tests": tb.CHECK}
        out = "No tests found, exiting with code 1\n"
        record = bong_build.full_run(plan, "abc", {"passed": False, "empty": bong_build_checks.empty_run(1, out),
                                                   "exit": 1, "tail": out}, seen_passing=True)
        self.assertIs(record["passed"], False)

    def test_item1_an_empty_run_stays_not_run_when_the_base_had_no_suite_to_pass(self) -> None:
        plan = {"full_tests": tb.CHECK, "full_tests_base": {"outcome": "not_run"}}
        zero = "Ran 0 tests in 0.001s\n\nNO TESTS RAN\n"
        record = bong_build.full_run(plan, "abc", {"passed": False, "empty": bong_build_checks.empty_run(0, zero),
                                                   "exit": 0, "tail": zero})
        self.assertIsNone(record["passed"])
        self.assertEqual(record["label"], "not_run")

    def test_item1_begin_accepts_a_javascript_project_whose_suite_finds_no_tests(self) -> None:
        self.commit("tools/no_tests.py", NO_TESTS_SCRIPT)
        self.assertEqual(self.accept_text(plan_text(full="python3 tools/no_tests.py"))["status"], "ok")
        self.assertEqual(self.c.ok("begin", "1-T1")["status"], "ok")

    # Item 2: a plan whose base failed before any ticket began is hidden while another plan is open, and clears.
    def test_item2_status_and_resume_skip_a_plan_whose_base_failed_before_any_ticket_began(self) -> None:
        self.commit("tests/test_old.py", FAILING_OLD)
        first = self.accept_text(plan_text(full=tb.CHECK))
        self.c.refused("begin", "1-T1", contains="already fails")
        self.assertEqual(self.c.state()["plans"][first["spec"]]["full_tests_base"]["outcome"], "failed")
        self.commit("tests/test_old.py", PASSING_OLD)
        second = self.accept_text(plan_text(full=tb.CHECK), name="sub-fixed.md")
        self.assertEqual(second["status"], "ok", second)
        status_out = self.c.ok("status")
        status = json.dumps({k: v for k, v in status_out.items() if k != "warnings"})  # The warning names the retry.
        self.assertIn(f"begin {second['spec']}-T1", status)
        self.assertNotIn("begin 1-T1", status)
        self.assertIn("is not shown", json.dumps(status_out["warnings"]))
        resume = json.dumps({k: v for k, v in self.c.ok("resume").items() if k != "pending_decisions"})
        self.assertNotIn("begin 1-T1", resume)

    def test_item2_the_failure_record_clears_when_the_base_check_later_passes(self) -> None:
        self.commit("tools/gate.py", GATE_SCRIPT)
        flag = self.c.top / "gate-open"
        self.assertEqual(self.accept_text(plan_text(full=f"python3 tools/gate.py {flag}"))["status"], "ok")
        self.c.refused("begin", "1-T1", contains="already fails")
        plan = next(iter(self.c.state()["plans"].values()))
        self.assertEqual(plan["full_tests_base"]["outcome"], "failed")
        flag.write_text("open\n", encoding="utf-8")
        self.assertEqual(self.c.ok("begin", "1-T1")["status"], "ok")
        self.assertEqual(next(iter(self.c.state()["plans"].values()))["full_tests_base"]["outcome"], "passed")

    # Item 3: a run is empty only when every summary in its output is empty; the reason reaches green's full_tests.
    def test_item3_one_empty_part_of_a_chained_run_is_not_an_empty_run(self) -> None:
        self.assertIsNone(bong_build_checks.runner_ran_nothing("collected 0 items\n=== 2 passed in 0.01s ===\n"))
        self.assertIsNone(bong_build_checks.empty_run(0, "collected 0 items\n=== 2 passed in 0.01s ===\n"))
        self.assertIsNone(bong_build_checks.empty_run(
            0, "Ran 0 tests in 0.000s\n\nNO TESTS RAN\n\nRan 3 tests in 0.1s\n\nOK\n"))
        self.assertIsNotNone(bong_build_checks.empty_run(
            0, "Ran 0 tests in 0.000s\n\nNO TESTS RAN\n\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n"))

    def test_item3_green_full_tests_names_the_reason_when_the_suite_had_no_tests(self) -> None:
        self.commit("tools/empty.py", EMPTY_SCRIPT)
        self.assertEqual(self.accept_text(plan_text(full="python3 tools/empty.py"))["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        green = self.c.ok("green", "1-T1")
        self.assertEqual(green["green"]["full_tests"]["result"], "not run")
        self.assertIn("ran 0 tests", green["green"]["full_tests"]["reason"])

    # Item 4 is the CHANGELOG, checked by reading it against the code.

    # Item 5: a requirement link added to a merged, unchanged ticket does not reopen it; the link is stored.
    def test_item5_a_requirement_link_added_to_a_merged_ticket_does_not_reopen_it(self) -> None:
        self.assertEqual(self.accept_text(tb.TWO)["status"], "ok")
        self.c.build("1-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        linked = (tb.TWO.replace("- [ ] AC-1: sub(5, 3) returns 2", "- [ ] AC-1 (FR-1): sub(5, 3) returns 2")
                  .replace("## Tickets", "## Requirements\n- Requirement FR-1: subtraction | Tickets: T1\n\n## Tickets", 1))
        accepted = self.accept_text(linked)
        self.assertEqual(accepted["status"], "ok", accepted)
        self.assertEqual([c["ticket"] for c in accepted["carried"]], ["T1"])
        self.assertEqual(self.c.state()["tickets"]["1-T1"]["criteria"][0].get("requirement"), "FR-1")

    # Item 7: a source name with spaces is listed, linted and accepted.
    def test_item7_a_source_path_with_spaces_is_listed_linted_and_accepted(self) -> None:
        self.commit("docs/my spec.md", "# Spec\n\nSubtract two numbers.\n")
        self.assertEqual(bong_plan_cmd.planning_sources(self.c.repo), ["- docs/my spec.md | current"])
        text = plan_text(full=tb.CHECK).replace("## Tickets", "## Sources\n- docs/my spec.md | current\n\n## Tickets", 1)
        self.assertEqual(self.lint_text(text)["errors"], [])
        self.assertEqual(self.accept_text(text)["status"], "ok")

    # Item 8: requirement rows keep their text; a brief quotes it when no source numbers the ID; the warning asks for rows.
    def test_item8_a_requirement_row_keeps_its_text_and_the_brief_quotes_it_when_no_source_numbers_the_id(self) -> None:
        visible = "## Requirements\n- Requirement FR-1: The user can subtract two numbers. | Tickets: T1\n"
        rows = bong_tracker.requirement_table(visible, {"T1": []})
        self.assertEqual(rows[0]["text"], "The user can subtract two numbers.")
        with tempfile.TemporaryDirectory(prefix="bong-rowtext-") as folder:
            root = Path(folder)
            (root / "docs").mkdir()
            (root / "docs" / "spec.md").write_text("Subtract two numbers.\n", encoding="utf-8")
            plan = {"path": "docs/plans/sub.md", "requirements": rows,
                    "sources": {"docs/spec.md": bong_build.sha((root / "docs" / "spec.md").read_bytes())}}
            text = bong_build.requirement_wording(plan, {"ref": "T1", "sections": []}, root)
        self.assertIn("| FR-1 (plan): The user can subtract two numbers.", text)

    def test_item8_the_unnumbered_warning_asks_for_numbered_rows_in_the_sources_words_not_an_edit(self) -> None:
        with tempfile.TemporaryDirectory(prefix="bong-unnumbered-") as folder:
            spec = Path(folder) / "spec.md"
            spec.write_text("Subtract two numbers.\n", encoding="utf-8")
            messages = bong_plan_cmd.unnumbered_source_warnings({"docs/spec.md": spec}, "## Tickets\n", 2, "standard")
        self.assertEqual(len(messages), 1)
        self.assertIn("plan's rows", messages[0])
        self.assertIn("source's own words", messages[0])
        self.assertNotIn("in the source", messages[0])

    # Item 9: the final review's findings show after delivery, first, and never twice in one output.
    def test_item9_final_findings_show_first_after_delivery(self) -> None:
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        plan = {"base": head, "tickets": ["1-T1"], "finish": {"head": head, "stage": "delivered", "delivered": "branch",
                "findings": [{"file": "README.md", "problem": "final nit", "severity": "note"}]}}
        notes, _ = bong_build.delivery_notes(self.fake_project(), plan)
        problems = [f["problem"] for f in notes["review_findings"]]
        self.assertEqual(problems[0], "final nit")
        self.assertIn("ticket nit", problems)

    def test_item9_findings_a_delivery_already_lists_are_not_listed_twice(self) -> None:
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        plan = {"base": head, "tickets": ["1-T1"], "finish": {"head": head, "stage": "delivered", "delivered": "branch",
                "with_findings": {"label": "reported"},
                "findings": [{"file": "README.md", "problem": "final nit", "severity": "note"}]}}
        out = {"status": "ok", "delivered": "branch", "findings": plan["finish"]["findings"]}
        notes = bong_build.finish_notes(self.fake_project(), plan, out)
        problems = [f["problem"] for f in notes.get("review_findings", [])]
        self.assertNotIn("final nit", problems)
        self.assertIn("ticket nit", problems)

    # Item 9 again: a repeated finish after delivery lists the final review's findings once, in that output.
    def test_item9_a_repeated_finish_after_delivery_shows_the_final_findings(self) -> None:
        self.assertEqual(self.accept_text(plan_text(full=None))["status"], "ok")
        self.c.build("1-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        brief = self.c.ok("finish", "1")
        path = self.c.top / "final-nit.json"
        path.write_text(json.dumps({"commit": brief["commit"], "verdict": "pass",
                                    "findings": [{"file": "README.md", "problem": "final nit", "severity": "note"}]}),
                        encoding="utf-8")
        self.assertEqual(self.c.ok("finish", "1", "--result", str(path))["status"], "ok")
        delivered = self.c.ok("finish", "1")
        self.assertEqual(delivered["delivered"], "branch")
        self.assertIn("final nit", json.dumps(delivered.get("review_findings", [])))
        again = self.c.ok("finish", "1")
        self.assertEqual(again["delivered"], "branch")
        problems = [f["problem"] for f in again.get("review_findings", [])]
        self.assertEqual(problems.count("final nit"), 1, again)

    # Item 10: after a blocked review a finding may ask for a test; the repair records it with red --redo at no try cost.
    def test_item10_a_finding_that_asks_for_a_test_is_recorded_with_red_redo_at_no_extra_try(self) -> None:
        self.assertEqual(self.accept_text(plan_text(full=None))["status"], "ok")
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", PRODUCTION_UNHANDLED)
        self.c.ok("green", "1-T1")
        blocked = self.c.run_cmd("review", "1-T1", "--result", self.c.answer(
            "blocked", [{"file": "tests/test_calc.py", "problem": "No test says sub(1, -2) is 3; add one."}]))
        self.assertEqual(blocked["status"], "failed", blocked)
        self.assertIn("asks for a missing or wrong test", blocked["brief"])
        self.assertLess(blocked["next"].index("red 1-T1 --redo"), blocked["next"].index("green 1-T1"))
        self.assertEqual(self.c.attempt()["tries"], 1)
        refused = self.c.refused("red", "1-T1", "--redo", contains="did not change since red")
        self.assertIn("green 1-T1", refused["next"])
        self.assertNotIn("red 1-T1 --redo", refused["next"])  # Nothing to record: no loop back to red.
        self.assertEqual(self.c.attempt()["tries"], 1)
        self.c.write("tests/test_calc.py", TEST_NEGATIVE)
        self.assertEqual(self.c.ok("red", "1-T1", "--redo")["status"], "ok")
        self.assertEqual(self.c.attempt()["tries"], 1)  # The first redo after a blocked review costs no try.
        self.c.write("src/calc.py", tb.GOOD)
        self.assertEqual(self.c.ok("green", "1-T1")["status"], "ok")
        self.assertEqual(self.c.attempt()["tries"], 1)


# Round six: five fixes from the focused review of round five. The npm texts are real output of npm 11 (`npm test`).
NPM_SINGLE_OUT = '\n> r@1.0.0 test\n> echo "Error: no test specified" && exit 1\n\nError: no test specified\n'
NPM_WS_EMPTY_OUT = ('\n> test\n> npm test --workspaces\n\n\n> a@1.0.0 test\n> echo "Error: no test specified" && exit 1\n\n'
                    'Error: no test specified\n\n> b@1.0.0 test\n> echo "Error: no test specified" && exit 1\n\n'
                    'Error: no test specified\n')
NPM_WS_EMPTY_ERR = ('npm error Lifecycle script `test` failed with error:\nnpm error code 1\nnpm error workspace a@1.0.0\n'
                    'npm error command failed\nnpm error command sh -c echo "Error: no test specified" && exit 1\n')
NPM_WS_PASS_OUT = ('\n> test\n> npm test --workspaces\n\n\n> a@1.0.0 test\n> echo "Error: no test specified" && exit 1\n\n'
                   'Error: no test specified\n\n> b@1.0.0 test\n> node b.js\n\n\u2714 ok (1.074867ms)\n\u2139 tests 1\n'
                   '\u2139 suites 0\n\u2139 pass 1\n\u2139 fail 0\n\u2139 duration_ms 9.004911\n')
SUITE_SCRIPT = ("import os, sys\nif os.path.exists(sys.argv[1]):\n    print('Ran 0 tests in 0.000s')\n    print()\n"
                "    print('NO TESTS RAN')\nelse:\n    print('Ran 1 tests in 0.001s')\n    print()\n    print('OK')\n")


def fake_npm(out: str, err: str) -> str:
    """A script that prints a captured npm run and exits 1, as npm does when a placeholder script fails."""
    return f"import sys\nsys.stdout.write({ascii(out)})\nsys.stderr.write({ascii(err)})\nsys.exit(1)\n"


def linked_plan(ref: str = "FR-1", text: str = "subtraction") -> str:
    """The two-ticket fixture with AC-1 linked to one requirement row that maps T1."""
    return (tb.TWO.replace("- [ ] AC-1: sub(5, 3) returns 2", f"- [ ] AC-1 ({ref}): sub(5, 3) returns 2")
            .replace("## Tickets", f"## Requirements\n- Requirement {ref}: {text} | Tickets: T1\n\n## Tickets", 1))


class RoundSixTests(CaseTests):

    def fake_project(self) -> types.SimpleNamespace:
        state = {"tickets": {"1-T1": {"ref": "T1", "attempts": []}}, "attempts": {}}
        return types.SimpleNamespace(root=self.c.repo, state=state)

    def hidden_first_plan(self) -> None:
        """A first plan whose full suite failed before any ticket began, then a fixed second plan that stays open."""
        self.commit("tests/test_old.py", FAILING_OLD)
        self.accept_text(plan_text(full=tb.CHECK))
        self.c.refused("begin", "1-T1", contains="already fails")
        self.commit("tests/test_old.py", PASSING_OLD)
        self.assertEqual(self.accept_text(plan_text(full=tb.CHECK), name="sub-fixed.md")["status"], "ok")

    # Item 1: status for a hidden ticket that is asked for names it; it does not crash.
    def test_item1_status_for_a_hidden_ticket_that_is_asked_for_does_not_crash(self) -> None:
        self.hidden_first_plan()
        self.assertEqual(self.c.ok("status", "--ticket", "1-T1")["ticket"], "1-T1")
        self.assertEqual(self.c.ok("status", "--ticket", "1-T1", "--compact")["ticket"], "1-T1")

    # Item 2b: exit 1 is empty only for npm's, Jest's or Vitest's own no-tests output, with no summary that ran tests.
    def test_item2b_npm_placeholder_output_is_an_empty_run_with_or_without_its_error_lines(self) -> None:
        self.assertIsNotNone(bong_build_checks.empty_run(1, NPM_SINGLE_OUT))
        self.assertIsNotNone(bong_build_checks.empty_run(1, NPM_WS_EMPTY_OUT + NPM_WS_EMPTY_ERR))

    def test_item2b_a_workspace_with_one_passing_package_is_a_failure_at_exit_one(self) -> None:
        self.assertIsNone(bong_build_checks.empty_run(1, NPM_WS_PASS_OUT + NPM_WS_EMPTY_ERR))

    def test_item2b_failure_signs_at_exit_one_are_failures_not_empty_runs(self) -> None:
        for sign in ("Error: totals differ", "  1 failing", "not ok 2 - sub works", "\u2716 sub works",
                     "src/calc.ts(3,1): error TS2304: Cannot find name 'sub'."):
            out = "No tests found, exiting with code 1\n" + sign + "\n"
            self.assertIsNone(bong_build_checks.empty_run(1, out), sign)

    def test_item2b_begin_accepts_the_npm_placeholder_script_of_a_single_package(self) -> None:
        self.commit("tools/npm_like.py", fake_npm(NPM_SINGLE_OUT, ""))
        self.assertEqual(self.accept_text(plan_text(full="python3 tools/npm_like.py"))["status"], "ok")
        self.assertEqual(self.c.ok("begin", "1-T1")["status"], "ok")

    # Item 2c: a placeholder beside a passing package is a failing suite; begin refuses and names the package.
    def test_item2c_a_placeholder_beside_a_passing_package_refuses_begin_and_names_the_package(self) -> None:
        self.commit("tools/npm_like.py", fake_npm(NPM_WS_PASS_OUT, NPM_WS_EMPTY_ERR))
        self.assertEqual(self.accept_text(plan_text(full="python3 tools/npm_like.py"))["status"], "ok")
        refused = self.c.refused("begin", "1-T1", contains="already fails")
        self.assertIn("a@1.0.0", refused["next"])
        self.assertIn("--if-present", refused["next"])

    # Item 2d: once a plan's suite has passed, a later run with no tests fails, even when the base had no suite.
    def test_item2d_a_later_empty_run_fails_once_the_plan_suite_has_passed(self) -> None:
        self.commit("tools/suite.py", SUITE_SCRIPT)
        flag = self.c.top / "suite-empty"
        flag.write_text("empty\n", encoding="utf-8")
        text = tb.TWO.replace("# Subtraction\n", f"# Subtraction\nFull tests: python3 tools/suite.py {flag}\n", 1)
        self.assertEqual(self.accept_text(text)["status"], "ok")
        self.assertEqual(self.c.ok("begin", "1-T1")["status"], "ok")  # The base has no tests yet: not run.
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        flag.unlink()  # The suite finds its tests now, so T1's green records a passing suite.
        self.c.write("src/calc.py", tb.GOOD)
        self.assertEqual(self.c.ok("green", "1-T1")["status"], "ok")
        self.c.pass_review("1-T1")
        self.c.ok("merge", "1-T1")
        flag.write_text("empty\n", encoding="utf-8")  # T2's suite finds no tests.
        self.assertEqual(self.c.ok("begin", "1-T2")["status"], "ok")
        folder = self.c.repo / ".bong" / "worktrees" / "1-T2-a1"
        (folder / "tests" / "test_mul.py").write_text(tb.MUL_TEST, encoding="utf-8")
        self.c.ok("red", "1-T2")
        (folder / "src" / "calc.py").write_text(tb.GOOD + tb.MUL, encoding="utf-8")
        green = self.c.run_cmd("green", "1-T2")
        self.assertEqual(green["status"], "failed", green)
        self.assertIn("A run without tests never counts as a pass", json.dumps(green))

    # Item 3: a plan with carried tickets is never hidden; the hidden line names the file and the retry.
    def test_item3_a_plan_with_carried_tickets_is_never_hidden(self) -> None:
        project = types.SimpleNamespace(state={"tickets": {}, "attempts": {}})
        carried = {"number": 2, "path": "docs/plans/b.md", "tickets": [], "carried": {"T1": {"key": "1-T1"}},
                   "full_tests_base": {"outcome": "failed"}, "finish": {}}
        other = {"number": 1, "path": "docs/plans/a.md", "tickets": [], "finish": {}}
        shown, hidden = bong_build.open_plans(project, [carried, other])
        self.assertEqual(hidden, [])
        self.assertEqual(len(shown), 2)

    def test_item3_the_hidden_plan_line_names_the_file_and_the_retry_not_a_replacement(self) -> None:
        text = bong_build.hidden_plans_line([{"number": 1, "path": "docs/plans/sub.md", "tickets": ["1-T1"]}])
        self.assertIn("docs/plans/sub.md", text)
        self.assertIn("begin 1-T1", text)
        self.assertNotIn("replaces", text)

    # Item 4: a link added to a criterion that had none is ignored; a link that moves, changes or goes reopens the ticket.
    def test_item4_a_requirement_link_that_moves_on_a_merged_ticket_reopens_it(self) -> None:
        self.assertEqual(self.accept_text(linked_plan("FR-1"))["status"], "ok")
        self.c.build("1-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        accepted = self.accept_text(linked_plan("FR-2"))
        self.assertEqual(accepted["status"], "ok", accepted)
        self.assertEqual(accepted.get("carried", []), [])

    def test_item4_a_requirement_link_removed_from_a_merged_ticket_reopens_it(self) -> None:
        self.assertEqual(self.accept_text(linked_plan("FR-1"))["status"], "ok")
        self.c.build("1-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        accepted = self.accept_text(tb.TWO)
        self.assertEqual(accepted["status"], "ok", accepted)
        self.assertEqual(accepted.get("carried", []), [])

    # Item 4: the final brief quotes a row's text when no current source numbers its ID.
    def test_item4_the_final_brief_quotes_a_row_that_no_source_numbers(self) -> None:
        self.assertEqual(self.accept_text(linked_plan("FR-1", "subtraction reads two numbers"))["status"], "ok")
        self.c.build("1-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        self.c.build("1-T2", {"tests/test_mul.py": tb.MUL_TEST}, {"src/calc.py": tb.GOOD + tb.MUL})
        brief = self.c.ok("finish", "1")["brief"]
        self.assertIn("| FR-1 (plan): subtraction reads two numbers", brief)

    def test_item4_the_final_brief_does_not_repeat_a_row_that_a_source_numbers(self) -> None:
        self.c.commit_doc("docs/spec.md", "# Spec\n\n- FR-1: subtraction reads two numbers.\n")
        text = linked_plan("FR-1", "subtraction reads two numbers").replace(
            "## Tickets", "## Sources\n- docs/spec.md | current\n\n## Tickets", 1)
        self.assertEqual(self.accept_text(text)["status"], "ok")
        self.c.build("1-T1", {"tests/test_calc.py": tb.TEST}, {"src/calc.py": tb.GOOD})
        self.c.build("1-T2", {"tests/test_mul.py": tb.MUL_TEST}, {"src/calc.py": tb.GOOD + tb.MUL})
        brief = self.c.ok("finish", "1")["brief"]
        self.assertNotIn("| FR-1 (plan):", brief)

    # Item 5: the target warning is skipped once the delivered head is already in the target branch.
    def test_item5_the_target_warning_is_skipped_once_the_delivered_head_is_in_the_target(self) -> None:
        base = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        self.commit("docs/later.md", "later\n")
        head = tb.git(self.c.repo, "rev-parse", "HEAD").strip()
        plan = {"base": base, "tickets": ["1-T1"], "finish": {"head": head, "stage": "delivered", "delivered": "branch"}}
        _, warnings = bong_build.delivery_notes(self.fake_project(), plan)
        self.assertEqual([w for w in warnings if "target branch" in w], [])
        plan["finish"]["head"] = "0" * 40  # Not in the target: the warning stays.
        _, warnings = bong_build.delivery_notes(self.fake_project(), plan)
        self.assertEqual(len([w for w in warnings if "target branch has 1 commit" in w]), 1)


# Round seven: a recorded pass counts only for work the tested commit contains; npm sections decide an empty run.
NPM_LIKE_SUITE = ("import glob, sys\nif glob.glob('tests/test_*.py'):\n    print('Ran 1 tests in 0.001s')\n    print()\n"
                  f"    print('OK')\nelse:\n    sys.stdout.write({NPM_SINGLE_OUT!r})\n    sys.exit(1)\n")
PLACEHOLDER_A = ('\n> test\n> npm test --workspaces\n\n\n> a@1.0.0 test\n> echo "Error: no test specified" && exit 1\n\n'
                 'Error: no test specified\n\n')
JEST_PASS_B = "> b@1.0.0 test\n> jest\n\nPASS src/sub.test.js\nTest Suites: 1 passed, 1 total\nTests:       2 passed, 2 total\n"
VITEST_PASS_B = ("> b@1.0.0 test\n> vitest run\n\n \u2713 src/sub.test.ts (2 tests) 3ms\n\n Test Files  1 passed (1)\n"
                 "      Tests  2 passed (2)\n")
AVA_FAIL_B = "> b@1.0.0 test\n> ava\n\n  1 test failed\n"
BUN_FAIL_B = "> b@1.0.0 test\n> bun test\n\n 1 pass\n 1 fail\n"
JASMINE_FAIL_B = "> b@1.0.0 test\n> jasmine\n\nFailures:\n1) sub works\n  Message:\n    Expected 1 to be 2.\n\n1 failure\n"
JEST_MISSING_B = "> b@1.0.0 test\n> jest\n\nsh: 1: jest: not found\n"


def two_ticket_text(full: str, t2_touches: str = "tools/version.txt", blocked: str = "none") -> str:
    """T1 adds subtraction and its tests. T2 is an unrelated check ticket, which writes no tests unless it touches them."""
    t2 = ("\n### Ticket T2: Record the tool version\n- Labels: ticket, ready-for-agent\n" f"- Blocked by: {blocked}\n"
          "- Touches: " + ", ".join(f"literal:{path.strip()}" for path in t2_touches.split(",")) + "\n- Method: check\n- Verification: python3 -c \"print('ok')\"\n"
          "- Review depth: standard\n\n**Scope**\n- Record the version\n\n**Acceptance Criteria**\n"
          "- [ ] AC-2: the version is recorded\n")
    return plan_text(full=full).replace("## Tickets", "## Architecture Review\n- Skipped by user: a fixture\n\n"
                                        "## Tickets", 1) + t2


class RoundSevenTests(CaseTests):

    def start(self, t2_touches: str = "tools/version.txt", blocked: str = "none") -> None:
        self.commit("tools/npm_like.py", NPM_LIKE_SUITE)
        text = two_ticket_text("python3 tools/npm_like.py", t2_touches, blocked)
        self.assertEqual(self.accept_text(text)["status"], "ok")

    def build_t1(self) -> None:
        """T1 adds the tests and the code, and gets a passing full suite at green."""
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        self.assertEqual(self.c.ok("green", "1-T1")["status"], "ok")

    def build_t2(self, key: str = "1-T2") -> dict:
        """T2 is a check ticket: it writes its file and goes to green with no red step."""
        folder = self.c.repo / ".bong" / "worktrees" / f"{key}-a1"
        (folder / "tools").mkdir(parents=True, exist_ok=True)
        (folder / "tools" / "version.txt").write_text("1\n", encoding="utf-8")
        return self.c.run_cmd("green", key)

    # Ancestry: a pass from an abandoned attempt, or from a ticket that never had the tests, is not charged to another.
    def test_a_pass_from_an_abandoned_attempt_is_not_charged_to_another_ticket(self) -> None:
        self.start()
        self.build_t1()
        self.c.ok("abandon", "1-T1", "--confirm")
        self.c.ok("begin", "1-T2")
        self.assertEqual(self.build_t2()["status"], "ok")

    def test_a_pass_from_a_parallel_green_is_not_charged_to_the_other_ticket(self) -> None:
        self.start()
        self.c.ok("begin", "1-T1", "--parallel", "2")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        self.assertEqual(self.c.ok("green", "1-T1")["status"], "ok")
        self.c.ok("begin", "1-T2", "--parallel", "2")
        self.assertEqual(self.build_t2()["status"], "ok")

    def test_a_ticket_begun_before_a_merge_is_not_charged_with_its_pass_and_its_merge_keeps_the_tests(self) -> None:
        self.start()
        self.c.ok("begin", "1-T1", "--parallel", "2")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        self.c.ok("begin", "1-T2", "--parallel", "2")  # Begun from the base, before T1 merges.
        self.c.pass_review("1-T1")
        self.c.ok("merge", "1-T1")
        self.assertEqual(self.build_t2()["status"], "ok")
        self.c.pass_review("1-T2")
        merged = self.c.ok("merge", "1-T2")  # The merge commit holds T1's tests, so its suite runs them.
        run = self.c.state()["plans"][next(iter(self.c.state()["plans"]))]["full_tests_run"]
        self.assertIs(run["passed"], True)
        self.assertEqual(run["commit"], merged["merge"])

    def test_a_ticket_begun_after_a_merge_that_removes_the_tests_still_fails(self) -> None:
        self.start(t2_touches="tools/version.txt, tests/test_calc.py", blocked="T1")  # T2 may remove the tests: in scope.
        self.build_t1()
        self.c.pass_review("1-T1")
        self.c.ok("merge", "1-T1")
        self.c.ok("begin", "1-T2")
        folder = self.c.repo / ".bong" / "worktrees" / "1-T2-a1"
        (folder / "tests" / "test_calc.py").unlink()
        (folder / "tools").mkdir(parents=True, exist_ok=True)
        (folder / "tools" / "version.txt").write_text("1\n", encoding="utf-8")
        green = self.c.run_cmd("green", "1-T2")
        self.assertEqual(green["status"], "failed", green)
        self.assertIn("A run without tests never counts as a pass", json.dumps(green))

    def test_finish_on_a_branch_whose_tests_vanished_still_fails(self) -> None:
        self.start()
        self.build_t1()
        self.c.pass_review("1-T1")
        self.c.ok("merge", "1-T1")
        self.c.ok("begin", "1-T2")
        self.build_t2()
        self.c.pass_review("1-T2")
        self.c.ok("merge", "1-T2")
        branch = next(iter(self.c.state()["plans"].values()))["branch"]
        vanish = self.c.top / "vanish"
        tb.git(self.c.repo, "worktree", "add", "-q", str(vanish), branch)
        (vanish / "tests" / "test_calc.py").unlink()
        tb.git(vanish, "add", "-A")
        tb.git(vanish, "commit", "-qm", "drop the tests")
        tb.git(self.c.repo, "worktree", "remove", "--force", str(vanish))
        refused = self.c.run_cmd("finish", "1")
        self.assertEqual(refused["status"], "refused", refused)
        self.assertEqual(refused["code"], "FULL_TESTS_FAILED")

    # Item 2: npm sections. Every section that is not npm calling npm must show its own no-tests line.
    def test_a_placeholder_beside_a_runner_summary_of_another_package_is_a_failure(self) -> None:
        for section in (JEST_PASS_B, VITEST_PASS_B, AVA_FAIL_B, BUN_FAIL_B, JASMINE_FAIL_B, JEST_MISSING_B):
            self.assertIsNone(bong_build_checks.empty_run(1, PLACEHOLDER_A + section), section)

    def test_a_section_without_its_own_no_tests_line_is_a_failure_even_with_no_summary(self) -> None:
        self.assertIsNone(bong_build_checks.empty_run(1, PLACEHOLDER_A + "> b@1.0.0 test\n> node check.js\n\nb exited early\n"))

    def test_every_package_a_placeholder_is_empty_and_so_is_a_single_default_script(self) -> None:
        self.assertIsNotNone(bong_build_checks.empty_run(1, NPM_WS_EMPTY_OUT + NPM_WS_EMPTY_ERR))
        self.assertIsNotNone(bong_build_checks.empty_run(1, NPM_SINGLE_OUT))

    def test_a_passing_run_that_prints_command_not_found_still_passes(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            result = bong_build_checks.run_check(Path(folder), "python3 -c \"print('bash: jest: command not found')\"")
        self.assertIs(result["passed"], True)  # A command-line tool's own tests may print this text.

    def test_jest_or_a_shell_that_cannot_find_a_command_is_a_failure(self) -> None:
        self.assertIsNone(bong_build_checks.empty_run(1, "sh: 1: jest: not found\n"))
        self.assertIsNone(bong_build_checks.empty_run(1, "bash: jest: command not found\n"))
        self.assertIsNone(bong_build_checks.empty_run(1, "No tests found, exiting with code 1\nsh: 1: jest: not found\n"))
        self.assertIsNotNone(bong_build_checks.empty_run(1, "No tests found, exiting with code 1\n"))  # Jest called directly.


# Round eight: efficiency. Briefs name their folder once, large documents are searched, failure text is cleaned, and
# compact output leaves out empty and default fields.
SRS_FILLER = "Filler line for a long document.\n"  # 33 bytes a line.
SAMPLE_TRACE = """Ticket tests: 1 test(s) did not pass
Traceback (most recent call last):
  File "/home/u/.cache/tmp/bong-run-s4k3/checkout/tests/test_calc.py", line 7, in test_sub
    self.assertEqual(sub(5, 3), 2)
    ~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^
  File "/home/u/.local/share/uv/python/cpython-3.13/lib/python3.13/unittest/case.py", line 907, in assertEqual
    assertion_func(first, second, msg=msg)
  File "/home/u/.cache/tmp/bong-run-s4k3/runner.py", line 20, in call
    return method(*args, **kwargs)
  File "<frozen importlib._bootstrap>", line 488, in _call
  File "/home/u/proj/.bong/worktrees/1-T1-a1/src/calc.py", line 4, in sub
    return a - b
AssertionError: 8 != 2
"""


class RoundEightTests(CaseTests):

    def start_with_source(self) -> None:
        self.commit("docs/prd.md", "# PRD\n\nSubtraction reads two numbers.\n")
        text = plan_text().replace("## Tickets", "## Sources\n- docs/prd.md | current\n\n## Tickets", 1)
        self.assertEqual(self.accept_text(text)["status"], "ok")

    def test_item1_a_brief_names_its_folder_once_and_gives_documents_relative_to_it(self) -> None:
        self.start_with_source()
        begin = self.c.ok("begin", "1-T1")
        folder = begin["worktree"]
        self.assertEqual(begin["brief"].count(folder), 1)
        self.assertIn("docs/prd.md", begin["brief"])
        self.assertNotIn(str(Path(folder) / "docs/prd.md"), begin["brief"])

    def test_item1_the_review_brief_runs_its_git_diff_in_the_copy_with_git_c(self) -> None:
        self.start_with_source()
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        review = self.c.ok("review", "1-T1")
        copy = review["brief"].split("Work only in ", 1)[1].split(",", 1)[0]
        self.assertIn(f"See the change with: git -C {copy} diff", review["brief"])
        self.assertEqual(re.findall(r"\bgit (?!-C )\w+", review["brief"]), [])  # Every brief command works from any directory.

    def test_item1_the_re_recorded_tests_check_runs_its_git_diff_with_git_c(self) -> None:
        self.start_with_source()
        self.c.ok("begin", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", "1-T1")
        self.c.write("tests/test_calc.py", tb.TEST + "\n# re-recorded\n")
        self.c.ok("red", "1-T1", "--redo")
        self.c.write("src/calc.py", tb.GOOD)
        self.c.ok("green", "1-T1")
        review = self.c.ok("review", "1-T1")
        copy = review["brief"].split("Work only in ", 1)[1].split(",", 1)[0]
        self.assertIn(f"Check they were not weakened: git -C {copy} diff ", review["brief"])
        self.assertEqual(re.findall(r"\bgit (?!-C )\w+", review["brief"]), [])

    def test_item2_a_large_document_is_searched_and_a_small_one_is_not(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "docs").mkdir()
            (Path(folder) / "docs/big.md").write_text("# Big\n" + SRS_FILLER * 270, encoding="utf-8")  # 9 KB
            (Path(folder) / "docs/small.md").write_text("# Small\n", encoding="utf-8")
            plan = {"path": "docs/plans/sub.md", "sources": {"docs/big.md": "x", "docs/small.md": "y"}}
            ticket = {"ref": "T1", "sections": [], "criteria": [], "method": "tdd"}
            text = bong_build.sources_line(plan, folder, ticket=ticket, inline=True)
        self.assertIn("docs/big.md (9 KB; search it for this ticket's requirement IDs and headings", text)
        self.assertIn("docs/small.md", text)
        self.assertNotIn("docs/small.md (", text)
        self.assertNotIn(folder, text)

    def test_item2_a_large_document_with_a_requirement_gives_the_line_to_start_at(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            body = "# Big\n" + SRS_FILLER * 10 + "- FR-1: subtraction reads two numbers.\n" + SRS_FILLER * 260
            (Path(folder) / "docs").mkdir()
            (Path(folder) / "docs/big.md").write_text(body, encoding="utf-8")
            plan = {"path": "docs/plans/sub.md", "sources": {"docs/big.md": bong_build.sha(body.encode("utf-8"))},
                    "requirements": [{"id": "FR-1", "tickets": {"T1": "1"}, "text": "subtraction reads two numbers."}]}
            ticket = {"ref": "T1", "sections": [], "criteria": [], "method": "tdd"}
            text = bong_build.sources_line(plan, folder, ticket=ticket, inline=True)
        self.assertIn("docs/big.md (9 KB; start at line 12, and search it", text)

    def test_item2_the_final_review_reads_a_large_document_in_parts_and_compares_all_of_it(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "docs").mkdir()
            (Path(folder) / "docs/big.md").write_text("# Big\n" + SRS_FILLER * 270, encoding="utf-8")
            plan = {"path": "docs/plans/sub.md", "sources": {"docs/big.md": "x"}}
            ticket = {"ref": "T1", "sections": [], "criteria": [], "method": "tdd"}
            text = bong_build.sources_line(plan, folder, True, tickets=[ticket], everything=True)
        self.assertIn("docs/big.md (9 KB; read all of it, in parts if needed)", text)
        self.assertNotIn("search it", text)

    def test_item3_failure_text_keeps_the_assertion_and_project_frames_and_drops_the_rest(self) -> None:
        text = bong_build_checks.clean_failure_text(SAMPLE_TRACE, ("/home/u/proj/.bong/worktrees/1-T1-a1",))
        for kept in ("AssertionError: 8 != 2", 'File "tests/test_calc.py", line 7', 'File "src/calc.py", line 4', "return a - b"):
            self.assertIn(kept, text)
        for dropped in ("unittest/case.py", "runner.py", "<frozen", "bong-run-", "checkout/", "worktrees/", "/home/"):
            self.assertNotIn(dropped, text)

    def test_item3_paths_lose_only_this_runs_folder_and_relative_paths_and_urls_never_change(self) -> None:
        worktree = "/home/u/proj/.bong/worktrees/1-T1-a1"
        text = ("Traceback (most recent call last):\n"
                f'  File "{worktree}/src/calc.py", line 4, in sub\n    return a - b\n'
                '  File "src/checkout/cart.js", line 3, in pay\n    see http://host/checkout/pay\n'
                '  File "/home/u/.cache/tmp/bong-run-s4k3/checkout/tests/test_calc.py", line 7, in test_sub\n'
                "    self.assertEqual(sub(5, 3), 2)\nAssertionError: 8 != 2\n")
        cleaned = bong_build_checks.clean_failure_text(text, (worktree,))
        self.assertIn('File "src/calc.py", line 4, in sub', cleaned)
        self.assertIn('File "src/checkout/cart.js", line 3, in pay', cleaned)
        self.assertIn("see http://host/checkout/pay", cleaned)
        self.assertIn('File "tests/test_calc.py", line 7, in test_sub', cleaned)
        self.assertIn(f"{worktree}/src/calc.py", bong_build_checks.clean_failure_text(text))  # Only a known folder goes.

    def test_item3_frames_named_like_the_runner_or_unittest_stay_when_they_are_project_code(self) -> None:
        std = sysconfig.get_paths()["stdlib"]
        text = ("Traceback (most recent call last):\n"
                '  File "/proj/src/task_runner.py", line 4, in run\n    return go()\n'
                '  File "/proj/tests/unittest/test_x.py", line 9, in test_x\n    check()\n'
                f'  File "{std}/unittest/case.py", line 907, in assertEqual\n    fail()\n'
                '  File "/home/u/.cache/tmp/bong-run-ab12cd34/runner.py", line 20, in call\n    run()\n'
                '  File "/proj/src/calc.py", line 2, in sub\n    return a\n'
                "AssertionError: boom\n")
        cleaned = bong_build_checks.clean_failure_text(text)
        for kept in ("/proj/src/task_runner.py", "/proj/tests/unittest/test_x.py", "/proj/src/calc.py", "AssertionError: boom"):
            self.assertIn(kept, cleaned)
        for dropped in ("unittest/case.py", "bong-run-ab12cd34/runner.py"):
            self.assertNotIn(dropped, cleaned)

    def test_item3_a_traceback_of_only_non_project_frames_keeps_its_last_frame(self) -> None:
        std = sysconfig.get_paths()["stdlib"]
        text = (f'Traceback (most recent call last):\n  File "{std}/unittest/case.py", line 907, in assertEqual\n'
                "    fail()\n  File \"/home/u/.cache/tmp/bong-run-ab12cd34/runner.py\", line 20, in call\n    run()\n"
                "AssertionError: boom\n")
        cleaned = bong_build_checks.clean_failure_text(text)
        self.assertEqual(cleaned.count("File "), 1)
        self.assertIn('File "/home/u/.cache/tmp/bong-run-ab12cd34/runner.py", line 20, in call', cleaned)
        self.assertNotIn("case.py", cleaned)
        self.assertIn("AssertionError: boom", cleaned)

    def test_item4_the_protocol_says_when_a_full_suite_pass_is_reused(self) -> None:
        text = (helpers.REPO_ROOT / "skills/setup-bong-skills/references/protocol.md").read_text(encoding="utf-8")
        self.assertIn("for that commit, or when only the plan's own documents changed since", text)

    def test_item3_a_repair_delta_sends_only_what_the_warm_worker_lacks(self) -> None:
        text = bong_build.repair_delta(None, {"ref": "T1", "tests": ["tests/test_calc.py"]},
                                       {"worktree": "/w/t1", "tries": 2}, "AssertionError: 8 != 2")
        self.assertNotIn("Do not commit", text)
        self.assertNotIn("Edit only", text)
        self.assertIn("Problems:\nAssertionError: 8 != 2", text)
        self.assertIn("make no production change", text)
        self.assertTrue(text.endswith("Stop when fixed."))

    def test_item4_compact_output_leaves_out_empty_and_default_fields_except_full_tests_at_green(self) -> None:
        out = {"status": "ok", "warnings": [], "brief": None, "worker_resumable": False,
               "retry_ledger": {"legacy_allowance": 0, "total_tries": 1, "applied_grants": []},
               "model_menu": {"unlisted": []}, "full_tests": {"passed": None}}
        self.assertEqual(bong_build.prune_empty(out, False),
                         {"status": "ok", "retry_ledger": {"total_tries": 1}, "model_menu": {"unlisted": []}})
        self.assertEqual(bong_build.prune_empty(out, True)["full_tests"], {"passed": None})

    def test_item4_resume_states_a_single_ticket_step_once(self) -> None:
        self.start_with_source()
        self.c.ok("begin", "1-T1")
        resume = self.c.ok("resume")
        self.assertNotIn("next_by_ticket", resume)  # One open ticket: its full step is next, said once.
        self.assertIn("1-T1", resume["next"])


# Round nine: general sections of a source are named (and quoted when small), requirement wording is cut between words
# with a mark that says where it continues, and a requirement's wording is read whole up to a blank line.
SRS_RULES = ("# Library system\n\n## 1. Introduction\n\nThis document describes the library system.\n\n"
             "## 2. Rules for every requirement\n\n- Every refusal raises ValueError.\n- Money is held in whole paise.\n\n"
             "## 3. Loans\n\n### FR-1 Late fee\n\nA returned loan is charged 250 paise for each full day late.\n"
             "The fee never exceeds the price of the item.\n"
             "A negative number of days late, or a negative price, is refused.\n\n")


class RoundNineTests(CaseTests):

    TICKET = {"ref": "T1", "sections": [], "criteria": [], "method": "tdd", "lenses": []}

    def make(self, docs: dict[str, str], rows=("FR-1",), source_when=None):
        tmp = tempfile.TemporaryDirectory(prefix="bong-r9-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for path, text in docs.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
        plan = {"path": "docs/plans/sub.md",
                "sources": {path: bong_build.sha((root / path).read_bytes()) for path in docs},
                "requirements": [{"id": rid, "tickets": {"T1": []}, "deferred": None, "text": ""} for rid in rows]}
        if source_when:
            plan["source_when"] = source_when
        return root, plan

    def general(self, root, plan, ticket=None, reviewer=False) -> str:
        return bong_build.general_sections_text(plan, ticket, root, list(plan["sources"]), reviewer)

    # Part A: general sections.

    def test_the_setup_shaped_source_names_its_rules_section_and_quotes_it_as_data(self) -> None:
        root, plan = self.make({"docs/srs.md": SRS_RULES})
        text = self.general(root, plan, self.TICKET)
        self.assertIn("The sources also have sections that may apply to every requirement; read these before you start: "
                      "docs/srs.md: Rules for every requirement (lines 7-11), Introduction (lines 3-6).", text)
        self.assertIn("| - Every refusal raises ValueError.", text)
        self.assertNotIn("| This document describes", text)  # Only the rule-like section is quoted.

    def test_a_source_without_general_sections_adds_no_line_at_all(self) -> None:
        root, plan = self.make({"docs/spec.md": "# Spec\n\n### FR-1 Login\nThe user signs in.\n"})
        self.assertEqual(self.general(root, plan, self.TICKET), "")
        text = bong_build.sources_line(plan, root, ticket=self.TICKET, inline=True)
        self.assertNotIn("also have sections", text)
        self.assertNotIn("sections that may apply", text)

    def test_rule_headings_come_first_then_document_order_and_at_most_eight_are_named(self) -> None:
        notes = "".join(f"## Note {n}\n\nNote text {n}.\n\n" for n in range(1, 10))
        spec = notes + "## Units\n\nMetres.\n\n## Security\n\nTLS only.\n\n### FR-1 Login\nThe user signs in.\n"
        root, plan = self.make({"docs/spec.md": spec})
        text = self.general(root, plan, self.TICKET)
        labels = [label.strip() for label in re.findall(r"([^,:;]+?) \(lines \d+-\d+\)", text.splitlines()[0])]
        self.assertEqual(labels[:2], ["Units", "Security"])
        self.assertEqual(len(labels), 8)
        self.assertIn("3 more general sections are not named.", text)

    def test_the_naming_sentence_stays_within_500_bytes_and_says_how_many_are_left(self) -> None:
        heads = "".join(f"## Rules group {n} " + "with a long descriptive title " * 4 + f"number {n}\n\nText {n}.\n\n"
                        for n in range(1, 13))
        root, plan = self.make({"docs/spec.md": heads + "### FR-1 Login\nThe user signs in.\n"})
        text = self.general(root, plan, self.TICKET)
        names = text.splitlines()[0].split("before you start: ", 1)[1].rsplit(". ", 1)[0]
        self.assertLessEqual(len(names.encode("utf-8")), bong_build.GENERAL_NAMES_BYTES)
        shown = names.count("(lines ")
        self.assertIn(f"{12 - shown} more general sections are not named.", text)

    def test_small_rule_text_is_quoted_and_large_rule_text_is_only_named(self) -> None:
        big = "## Rules for storage\n\n" + ("Keep every record for seven years and never edit it. " * 30) + "\n\n"
        root, plan = self.make({"docs/spec.md": big + "### FR-1 Login\nThe user signs in.\n"})
        text = self.general(root, plan, self.TICKET)
        self.assertIn("docs/spec.md: Rules for storage (lines 1-4)", text)
        self.assertNotIn("| Keep every record", text)  # Over 1,200 bytes: pointed at, not quoted.
        root, plan = self.make({"docs/spec.md": "## Rules\n\nNo rule is longer than this.\n\n### FR-1 Login\nx\n"})
        self.assertIn("| No rule is longer than this.", self.general(root, plan, self.TICKET))

    def test_text_already_inlined_by_source_sections_is_not_repeated_and_rules_doc_is_never_named(self) -> None:
        spec = SRS_RULES
        root, plan = self.make({"docs/srs.md": spec, "docs/rules.md": "## Project rules\n\nUse UTC.\n"})
        ticket = {**self.TICKET, "sections": ["docs/srs.md#2. Rules for every requirement"]}
        text = bong_build.sources_line(plan, root, ticket=ticket, inline=True)
        self.assertEqual(text.count("Every refusal raises ValueError"), 1)  # Inlined once, through Source sections.
        self.assertNotIn("Project rules", text)
        self.assertNotIn("docs/rules.md: Project", text)

    def test_a_source_with_no_requirement_ids_names_only_its_rule_headings(self) -> None:
        root, plan = self.make({"docs/notes.md": "## 1. Introduction\n\nBackground.\n\n## Rules\n\nUse UTC.\n"})
        text = self.general(root, plan, self.TICKET)
        self.assertIn("docs/notes.md: Rules (lines 5-7)", text)
        self.assertNotIn("Introduction", text)

    def test_sections_under_a_requirement_heading_empty_sections_and_sections_naming_an_id_are_not_general(self) -> None:
        text = ("# Spec\n\n## Rules\n\nUse UTC.\n\n### FR-1 Login\n\n#### Rules for login\n\nLock after five tries.\n\n"
                "## Constraints\n\n### FR-2 Export\n\n## Errors\n\n- FR-3: an error code is kept.\n")
        found = [(title, rules) for _, _, title, rules in bong_tracker.general_sections(text.splitlines())]
        self.assertEqual(found, [("Rules", True)])

    def test_planning_sources_never_reach_a_ticket_brief(self) -> None:
        # A current source keeps the sources line in the brief, so the planning source is the only thing that could leak.
        root, plan = self.make({"docs/notes.md": "## Rules\n\nPlanning only.\n\n",
                                "docs/spec.md": "### FR-1 Login\nThe user signs in.\n"},
                               source_when={"docs/notes.md": ["planning"]})
        text = bong_build.sources_line(plan, root, ticket=self.TICKET, inline=True)
        self.assertIn("docs/spec.md", text)
        self.assertNotIn("notes.md", text)
        self.assertNotIn("Planning only", text)

    def test_headings_inside_a_code_fence_are_not_sections(self) -> None:
        # The text after the fence belongs to no heading; a '# Rules' inside the fence must not claim it.
        root, plan = self.make({"docs/spec.md": "```\n# Rules\n```\n\nSome text after the fence.\n\n### FR-1 Login\nx\n"})
        self.assertEqual(self.general(root, plan, self.TICKET), "")

    def test_the_reviewer_is_asked_to_check_the_result_against_these(self) -> None:
        root, plan = self.make({"docs/srs.md": SRS_RULES})
        text = bong_build.sources_line(plan, root, reviewer=True, ticket=self.TICKET, inline=True)
        self.assertIn("Check the result against these.", text)
        self.assertNotIn("Check the result against these.", bong_build.sources_line(plan, root, ticket=self.TICKET,
                                                                                  inline=True))

    def test_warm_worker_deltas_never_carry_general_sections(self) -> None:
        for function in (bong_build.implementation_delta, bong_build.repair_delta):
            source = inspect.getsource(function)
            self.assertNotIn("sources_line", source)
            self.assertNotIn("general_sections_text", source)

    def test_a_real_test_brief_for_the_setup_shaped_source_names_the_rules(self) -> None:
        self.commit("docs/srs.md", SRS_RULES)
        text = plan_text().replace("## Tickets", "## Sources\n- docs/srs.md | current\n\n## Tickets", 1)
        self.assertEqual(self.accept_text(text)["status"], "ok")
        brief = self.c.ok("begin", "1-T1")["brief"]
        self.assertIn("docs/srs.md: Rules for every requirement (lines 7-11)", brief)
        self.assertIn("| - Every refusal raises ValueError.", brief)

    def test_the_bong_plan_skill_says_where_rules_in_a_source_go(self) -> None:
        skill = (helpers.REPO_ROOT / "skills/bong-plan/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Source rules for every requirement go into `docs/rules.md` (with the user's agreement) or each "
                      "affected ticket's criteria.", skill)
        self.assertIn("A `tdd` criterion describes something that does not work yet", skill)  # Kept: a must-keep rule.

    # Part B: requirement wording.

    def test_wording_of_600_characters_or_less_is_quoted_whole_without_a_mark(self) -> None:
        text = "word " * 99 + "end."  # 500 characters
        root, plan = self.make({"docs/spec.md": f"### FR-1 Login\n{text}\n"})
        wording = bong_build.requirement_wording(plan, self.TICKET, root)
        self.assertIn(f"| FR-1 (docs/spec.md, line 1): ### FR-1 Login {text}", wording)
        self.assertNotIn("(cut;", wording)

    def test_a_longer_wording_is_cut_between_words_and_says_the_line_where_it_continues(self) -> None:
        spec = "### FR-1 Topic\n" + "alpha " * 80 + "\n" + "beta " * 80 + "\n"
        root, plan = self.make({"docs/spec.md": spec})
        wording = bong_build.requirement_wording(plan, self.TICKET, root)
        self.assertIn("(cut; continues at line 3)", wording)
        head = wording.split(" … (cut;", 1)[0].split("): ", 1)[1]
        self.assertTrue(head.endswith("beta"))  # Cut between words: the last word shown is whole.
        self.assertTrue(all(word in ("alpha", "beta", "###", "FR-1", "Topic") for word in head.split()))

    def test_a_requirement_paragraph_is_read_whole_up_to_its_blank_line(self) -> None:
        root, plan = self.make({"docs/srs.md": SRS_RULES})
        wording = bong_build.requirement_wording(plan, self.TICKET, root)
        self.assertIn("A negative number of days late, or a negative price, is refused.", wording)
        self.assertNotIn("(cut;", wording)

    def test_the_brief_cap_is_2000_bytes_and_the_requirements_left_out_are_named(self) -> None:
        spec = "".join(f"### FR-{n} Topic\n" + "word " * 80 + "\n\n" for n in range(1, 31))
        rows = [f"FR-{n}" for n in range(1, 31)]
        root, plan = self.make({"docs/spec.md": spec}, rows=rows)
        wording = bong_build.requirement_wording(plan, self.TICKET, root)
        self.assertLessEqual(len(wording.encode("utf-8")), bong_build.REQUIREMENT_BRIEF_MAX)
        quoted = [line.split(" (", 1)[0].removeprefix("| ") for line in wording.splitlines() if line.startswith("| ")]
        left = wording.rsplit("more requirements are not quoted: ", 1)[1].rstrip(".\n").split(", ")
        self.assertEqual(quoted + left, rows)
        self.assertEqual(len(quoted), 3)  # Two thousand bytes admit three wordings of this length, not two.
        self.assertIn(f"{len(left)} more requirements are not quoted: FR-{30 - len(left) + 1}", wording)

    def test_the_note_about_many_left_out_requirements_lists_a_bounded_set_and_stays_within_the_cap(self) -> None:
        spec = "".join(f"### FR-{n} Topic\n" + "word " * 80 + "\n\n" for n in range(1, 401))
        root, plan = self.make({"docs/spec.md": spec}, rows=[f"FR-{n}" for n in range(1, 401)])
        wording = bong_build.requirement_wording(plan, self.TICKET, root)
        self.assertLessEqual(len(wording.encode("utf-8")), bong_build.REQUIREMENT_BRIEF_MAX)
        self.assertIn("397 more requirements are not quoted: FR-4, ", wording)
        self.assertIn(", and 339 more.", wording)  # The note names as many IDs as its own 400 bytes allow.

    def test_a_plan_row_cut_says_where_the_row_continues_in_the_plan(self) -> None:
        long_row = "plan wording " * 60
        root, plan = self.make({"docs/plans/sub.md": f"# Plan\n\n- Requirement FR-1: {long_row.strip()} | Tickets: T1\n"},
                               rows=())
        plan["requirements"] = [{"id": "FR-1", "tickets": {"T1": []}, "deferred": None, "text": long_row.strip()}]
        wording = bong_build.requirement_wording(plan, self.TICKET, root)
        self.assertIn("| FR-1 (plan): ", wording)
        self.assertIn("(cut; continues at line 3 of the plan)", wording)

    def test_cut_wording_never_splits_a_word_and_a_single_long_word_is_kept_whole(self) -> None:
        self.assertEqual(bong_tracker.cut_wording([(1, "word " * 30)], 30), "word word word word word word … (cut; continues at line 1)")
        self.assertEqual(bong_tracker.cut_wording([(1, "x" * 50)], 30), "x" * 50)
        self.assertEqual(bong_tracker.cut_wording([(1, "abcdefghij " * 10)], 25),
                         "abcdefghij abcdefghij … (cut; continues at line 1)")


# Round ten: five fixes from the independent review. Each fix has one test, which fails without that fix.
class RoundTenTests(CaseTests):

    TICKET = RoundNineTests.TICKET
    make = RoundNineTests.make

    def general_names(self, text: str) -> list[str]:
        return [title for _, _, title, _ in bong_tracker.general_sections(text.splitlines())]

    def test_fix1_prose_ids_setext_and_bold_headings_count_and_front_matter_is_not_read(self) -> None:
        prose = ("# Spec\n\n### FR-1 Login\nThe user signs in.\n\n"
                 "## Rules\n\nInvoice numbers look like INV-0001.\nErrors use the format of FR-12 in the log.\n"
                 "P-256 is the curve.\n\n"
                 "## Notes\n\n- FR-9: a listed requirement inside notes.\n")
        self.assertEqual(self.general_names(prose), ["Rules"])  # Prose IDs do not exclude; a list item with an ID does.
        setext = "# Spec\n\n### FR-1 Login\nThe user signs in.\n\nGeneral rules\n=============\n\nUse UTC.\n\nLimits\n---\n\nAt most ten.\n"
        self.assertEqual(self.general_names(setext), ["General rules", "Limits"])
        bold = "# Spec\n\n## Output\n\nText here.\n\n**Conventions**\n\nUse snake_case.\n"
        self.assertEqual(self.general_names(bold), ["Output", "Conventions"])  # Under a requirement it would be nested.
        front = ("---\n# Rules of the project\nowner: team\nstatus: draft\n---\n\n### FR-1 Login\nThe user signs in.\n\n"
                 "## Errors\n\nNo rule here.\n")
        self.assertEqual(self.general_names(front), ["Errors"])  # The '#' line in front matter is not a heading.
        big = "# Spec\n\n### FR-1 Login\nThe user signs in.\n\n" + ("Lorem ipsum dolor sit amet. " * 400) + "\n"
        root, plan = self.make({"docs/big.md": big, "docs/plain.md": big.replace("FR-1", "Login")})
        text = bong_build.sources_line(plan, root, ticket=self.TICKET, inline=True)
        self.assertIn("general rules, constraints and conventions, whatever their heading style", text)
        self.assertEqual(text.count("whatever their heading style"), 2)  # Both large-document labels send the reader there.
        self.assertNotIn("reading only those parts", text)

    def test_fix2_resume_checks_each_brief_file_with_one_ticket_and_with_several(self) -> None:
        self.assertEqual(self.accept_text(plan_text())["status"], "ok")
        begin = self.c.ok("begin", "1-T1", "--compact")
        path = Path(begin["brief_file"])
        original = path.read_text(encoding="utf-8")
        single = self.c.ok("resume", "--compact")
        self.assertNotIn("next_by_ticket", single)  # One open ticket: the step lives in next alone.
        self.assertNotIn("warnings", single)
        path.write_text("wrong assignment", encoding="utf-8")
        changed = self.c.ok("resume", "--compact")
        self.assertEqual(changed["brief"], original)  # The inline brief comes back, with the warning, as in v10.7.0.
        self.assertIn("Brief file missing or changed. Use the inline brief.", changed["warnings"])
        self.assertIn("give it the exact inline brief to follow", changed["next"])
        self.case = tb.BuildTests()  # A fresh project for several open tickets: a brief, and a ready ticket beside it.
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        accepted = self.accept_text(two_ticket_text(None))
        self.assertEqual(accepted["status"], "ok")
        first, second_key = f"{accepted['spec']}-T1", f"{accepted['spec']}-T2"
        path = Path(self.c.ok("begin", first, "--compact")["brief_file"])
        original = path.read_text(encoding="utf-8")
        many = self.c.ok("resume", "--compact")
        self.assertIn(second_key, many["next_by_ticket"])
        self.assertIn(str(path), many["next_by_ticket"][first])  # Intact: the step keeps the brief's real path.
        self.assertNotIn("inline_briefs", many)
        path.unlink()
        gone = self.c.ok("resume", "--compact")
        self.assertEqual(gone["inline_briefs"], {first: original})  # A deleted brief is given inline for its ticket.
        self.assertIn("Brief file missing or changed. Use the inline brief.", gone["warnings"])
        self.assertIn("give it the exact inline brief to follow", gone["next_by_ticket"][first])

    def test_fix3_a_check_tickets_first_handoff_is_the_full_brief_and_its_delta_says_do_not_commit(self) -> None:
        self.assertEqual(self.accept_text(two_ticket_text(None))["status"], "ok")
        begin = self.c.ok("begin", "1-T2", "--compact")
        self.assertIn("Start a fresh worker", begin["next"])  # No worker has been handed a brief yet: never a resume.
        self.assertNotIn("Resume the worker", begin["next"])
        brief = Path(begin["brief_file"])
        delta = brief.with_name(brief.stem + ".delta.md").read_text(encoding="utf-8")
        self.assertIn("Do not commit.", delta)

    def test_fix4_only_node_internal_names_are_dropped_and_a_project_internal_folder_stays(self) -> None:
        text = ("Error: boom\n    at Module._compile (node:internal/modules/cjs/loader:1234:14)\n"
                "    at listOnTimeout (internal/timers.js:569:17)\n"
                "    at handler (internal/billing/charge.js:10:5)\n"
                "    at run (/home/u/app/src/app.js:3:9)\n")
        cleaned = bong_build_checks.clean_failure_text(text)
        self.assertNotIn("node:internal", cleaned)
        self.assertNotIn("listOnTimeout", cleaned)
        self.assertIn("internal/billing/charge.js:10:5", cleaned)  # The project's own internal/ folder stays.
        self.assertIn("/home/u/app/src/app.js:3:9", cleaned)

    def test_fix5_a_frame_in_the_runs_own_folder_stays_unless_it_is_a_dependency(self) -> None:
        folder = "/home/u/proj/.bong/worktrees/1-T1-a1"
        text = ("Traceback (most recent call last):\n"
                f'  File "{folder}/vendor/lib/python3.12/helpers.py", line 3, in helper\n    return 1\n'
                f'  File "{folder}/.venv/lib/python3.12/site-packages/dep.py", line 2, in dep\n    return 2\n'
                '  File "/usr/lib/python3.12/unittest/case.py", line 9, in run\n    go()\n'
                '  File "/home/u/proj/src/calc.py", line 4, in sub\n    return 3\n'
                "AssertionError: boom\n"
                f"    at helper ({folder}/node_modules/lib/index.js:1:2)\n"
                f"    at project ({folder}/src/app.js:5:6)\n")
        cleaned = bong_build_checks.clean_failure_text(text, (folder,))
        self.assertIn("vendor/lib/python3.12/helpers.py", cleaned)  # In the run's folder: kept, though it looks like stdlib.
        self.assertIn("src/app.js:5:6", cleaned)
        self.assertIn("src/calc.py", cleaned)
        self.assertNotIn("site-packages/dep.py", cleaned)  # A dependency is dropped, in the run's folder too.
        self.assertNotIn("node_modules/lib/index.js", cleaned)
        self.assertNotIn("unittest/case.py", cleaned)  # Outside the run, the standard library is dropped as before.


class RoundElevenTests(CaseTests):

    def resume_both(self) -> list[dict]:
        """The resume output with and without --compact, so every check covers both."""
        return [self.c.ok("resume"), self.c.ok("resume", "--compact")]

    def test_fix_several_open_tickets_keep_each_brief_and_delta_path_with_and_without_compact(self) -> None:
        accepted = self.accept_text(two_ticket_text(None))
        self.assertEqual(accepted["status"], "ok")
        spec = accepted["spec"]
        t1, t2 = f"{spec}-T1", f"{spec}-T2"
        first_t1 = Path(self.c.ok("begin", t1, "--parallel", "2")["brief_file"])  # T1 stays at the test stage.
        brief_t2 = Path(self.c.ok("begin", t2, "--parallel", "2")["brief_file"])  # T2, a check ticket, is at implement.
        for out in self.resume_both():
            self.assertIn(str(first_t1), out["next_by_ticket"][t1])
            self.assertIn(str(brief_t2), out["next_by_ticket"][t2])
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", t1)  # T1 moves to implement with a warm worker: a delta file beside its second brief.
        brief_t1 = first_t1.with_name(f"{spec}-T1-a1-2.md")
        delta = first_t1.with_name(f"{spec}-T1-a1-2.delta.md")
        self.assertTrue(delta.is_file())
        for out in self.resume_both():
            steps = out["next_by_ticket"]
            self.assertIn(str(delta), steps[t1])
            self.assertIn(str(brief_t1), steps[t1])
            self.assertIn(str(brief_t2), steps[t2])
        original_t2 = brief_t2.read_text(encoding="utf-8")
        brief_t2.unlink()
        for out in self.resume_both():
            steps = out["next_by_ticket"]
            self.assertEqual(out["inline_briefs"], {t2: original_t2})  # The deleted brief goes inline, for its ticket only.
            self.assertIn("give it the exact inline brief to follow", steps[t2])
            self.assertIn("Brief file missing or changed. Use the inline brief.", out["warnings"])
            self.assertIn(str(delta), steps[t1])  # The other ticket keeps its paths.
            self.assertIn(str(brief_t1), steps[t1])
        original_t1 = brief_t1.read_text(encoding="utf-8")
        brief_t1.write_text("wrong assignment", encoding="utf-8")
        for out in self.resume_both():
            steps = out["next_by_ticket"]
            self.assertEqual(out["inline_briefs"], {t1: original_t1, t2: original_t2})
            self.assertIn("give it the exact inline brief to follow", steps[t1])
            self.assertIn(str(delta), steps[t1])  # The intact delta keeps its path beside the inline brief.
        brief_t1.write_text(original_t1, encoding="utf-8")
        delta.unlink()
        for out in self.resume_both():
            steps = out["next_by_ticket"]
            self.assertIn(f"with the brief at {brief_t1}; its delta file is missing", steps[t1])  # The brief path is given.
            self.assertNotIn(str(delta), steps[t1])
            self.assertIn("Delta file missing or changed; use brief_file instead.", out["warnings"])
            self.assertEqual(out["inline_briefs"], {t2: original_t2})

    def test_fix_a_fresh_worker_step_whose_delta_is_missing_keeps_its_brief_path(self) -> None:
        accepted = self.accept_text(two_ticket_text(None))
        self.assertEqual(accepted["status"], "ok")
        t1, t2 = f"{accepted['spec']}-T1", f"{accepted['spec']}-T2"
        first_t1 = Path(self.c.ok("begin", t1, "--parallel", "2")["brief_file"])
        self.c.ok("begin", t2, "--parallel", "2")
        self.c.write("tests/test_calc.py", tb.TEST)
        self.c.ok("red", t1)
        brief_t1 = first_t1.with_name(f"{accepted['spec']}-T1-a1-2.md")
        delta = first_t1.with_name(f"{accepted['spec']}-T1-a1-2.delta.md")
        handoff_text = f"give it the path {brief_t1} and tell it to read and follow that file"
        with mock.patch.object(bong_build, "_can_resume_worker", return_value=False):  # T1 gets a fresh worker, though its attempt has a delta.
            for out in self.resume_both():
                self.assertIn(handoff_text, out["next_by_ticket"][t1])
            delta.unlink()
            for out in self.resume_both():
                self.assertIn(handoff_text, out["next_by_ticket"][t1])  # The brief path survives a missing delta file.
                self.assertIn("Delta file missing or changed; use brief_file instead.", out["warnings"])
