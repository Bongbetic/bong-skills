"""Tests for v10.3 Phase 2 features: --advance, --result -, delta briefs, lenses, context pack, redundancy skips."""
from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
import bong_build
import bong_build_checks
import bong_common
import bong_plan_cmd
import bong_tracker
import bong_tracker_cli
from tests import test_build as tb


class Phase2Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_advance_collapses_green_review_merge_and_single_ticket_finish(self) -> None:
        c = self.case
        c.accept()
        c.ok("begin", "1-T1")
        c.write("tests/test_calc.py", tb.TEST)
        red = c.ok("red", "1-T1", "--compact")
        self.assertIn("delta_file", red)
        self.assertTrue(Path(red["delta_file"]).is_file())
        c.write("src/calc.py", tb.GOOD)
        rev = c.ok("green", "1-T1", "--advance", "--compact")
        self.assertEqual(rev["advanced"], ["green", "review"])
        self.assertIn("commit", rev)
        self.assertIn("brief_file", rev)
        answer = json.dumps({"commit": rev["commit"], "verdict": "pass", "findings": []})
        with mock.patch.object(bong_build.sys, "stdin", io.TextIOWrapper(io.BytesIO(answer.encode("utf-8")))):
            done = c.ok("review", "1-T1", "--result", "-", "--advance", "--compact")
        self.assertEqual(done["delivered"], "branch")
        self.assertEqual(done["advanced"], ["review", "merge", "finish"])

    def test_deep_review_lenses_are_injected_and_required(self) -> None:
        c = self.case
        plan = c.repo / "docs/plans/deep.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        text = (
            "# Deep test\n\n## Goal\nCheck lenses.\n\n## Tickets\n"
            "### Ticket T1: Secure add\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/calc.py, literal:tests/test_calc.py\n"
            "- Verification: python3 -m unittest\n- Review depth: deep (security)\n\n"
            "**Scope**\n- Add\n\n**Acceptance Criteria**\n- [ ] AC-1: returns sum\n"
        )
        plan.write_text(text, encoding="utf-8")
        c.ok("accept", str(plan), "--revision", bong_tracker.plan_revision(text),
             "--worker-model", "small", "--reviewer-model", "large", "--tracking", "local", "--delivery", "branch")
        c.ok("begin", "1-T1")
        c.write("tests/test_calc.py", tb.TEST)
        c.ok("red", "1-T1")
        c.write("src/calc.py", tb.GOOD)
        c.ok("green", "1-T1")
        rev = c.ok("review", "1-T1")
        self.assertIn("Deep review lenses", rev["brief"])
        self.assertIn("Security:", rev["brief"])
        bad = c.answer_file("pass", rev["commit"])
        refused = c.refused("review", "1-T1", "--result", bad, contains="lenses")
        self.assertEqual(refused.get("code"), "MISSING_LENS_EVIDENCE")
        good_file = Path(c.top) / "lens-pass.json"
        good_file.write_text(json.dumps({
            "commit": rev["commit"], "verdict": "pass", "findings": [],
            "lenses": {"security": "Checked input types and bounds."}
        }), encoding="utf-8")
        self.assertEqual(c.ok("review", "1-T1", "--result", str(good_file))["status"], "passed")

    def test_context_pack_injects_matching_rules_and_learnings(self) -> None:
        c = self.case
        c.commit_doc("docs/rules.md", "# Rules\n- R1 [must] Guard zero | applies: src/**\n- R2 [must] Other | applies: docs/**\n")
        c.commit_doc("docs/learnings/zero.md",
                     "# Zero guard\n- applies: src/**\n- status: active\n\n## Root cause\nMissing check.\n")
        c.accept()
        begun = c.ok("begin", "1-T1")
        brief = begun["brief"]
        self.assertIn("R1 [must] Guard zero", brief)
        self.assertNotIn("R2 [must] Other", brief)
        self.assertIn("Zero guard: Missing check.", brief)
        self.assertIn("Files:", brief)
        self.assertIn("Role: Bong worker.", brief)

    def test_non_python_brief_omits_python_hints(self) -> None:
        c = self.case
        ticket = {"ref": "T1", "tests": ["test/calc.test.mjs"], "sources": ["src/calc.mjs"],
                  "criteria": [{"id": "AC-1", "text": "subtracts"}], "verification": "node --test",
                  "method": "tdd", "lenses": []}
        plan = {"runner": "node --test {report} {files}", "setup": None, "sources": {}, "path": "docs/plans/p.md"}
        with mock.patch.object(bong_build, "plan_of", return_value=plan), \
                mock.patch.object(bong_build, "ticket_text", return_value="# T1\n"):
            attempt = {"worktree": str(c.repo), "base": "HEAD", "candidate": "abc", "red": {"kind": "assertion"}, "reds": 1}
            tb = bong_build.test_brief(None, ticket, attempt)
            rb = bong_build.review_brief(None, ticket, attempt, c.repo)
            self.assertNotIn("PYTHONDONTWRITEBYTECODE", tb)
            self.assertNotIn("time zone ahead of UTC", rb)

    def test_compact_accept_preview_omits_full_model_catalog_when_remembered(self) -> None:
        c = self.case
        plan = c.repo / "docs/plans/p2.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text(
            "# P2\n\n## Goal\nG\n\n## Tickets\n### Ticket T1: A\n- Labels: ticket, ready-for-agent\n"
            "- Blocked by: none\n- Touches: literal:src/calc.py, literal:tests/test_calc.py\n"
            "- Verification: python3 -m unittest\n\n**Scope**\n- A\n\n**Acceptance Criteria**\n- [ ] AC-1: sum\n",
            encoding="utf-8",
        )
        c.accept()
        with mock.patch.object(bong_build.bong_harness, "capabilities", return_value={
            "status": "ok", "harness": "codex", "models": [{"id": f"m-{i}"} for i in range(25)]
        }):
            preview = c.ok("accept", str(plan), "--compact")
        self.assertNotIn("models", preview["harness"])
        self.assertEqual(preview["harness"]["model_count"], 25)


class Phase3Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_zero_stall_continue_diagnose_and_amend_without_abandon(self) -> None:
        c = self.case
        c.to_red()
        for i in range(3):
            c.write("src/calc.py", tb.BAD + f"\n# try {i}\n")
            res = c.run_cmd("green", "1-T1")
        self.assertEqual(res["status"], "stopped")
        self.assertIn("(4) continue in-place", res["next"])
        # Non-destructive continue in the SAME worktree
        cont = c.ok("continue", "1-T1", "--more-tries", "2", "--worker-model", "stronger", "--hint", "subtract not add")
        self.assertEqual(cont["worker_model"], "stronger")
        self.assertIn("subtract not add", cont["brief"])
        # Diagnose pass
        diag_req = c.ok("diagnose", "1-T1")
        self.assertEqual(diag_req["stage"], "diagnose")
        diag_file = Path(c.top) / "diag.json"
        diag_file.write_text(json.dumps({"root_cause": "used + instead of -", "repair_plan": ["change + to -"]}), encoding="utf-8")
        diag_done = c.ok("diagnose", "1-T1", "--result", str(diag_file))
        self.assertTrue(diag_done["diagnosed"])
        self.assertIn("used + instead of -", diag_done["brief"])
        # Amend preview then confirm
        prev = c.ok("amend", "1-T1", "--add-touch", "literal:src/helper.py")
        self.assertTrue(prev["preview"])
        applied = c.ok("amend", "1-T1", "--add-touch", "literal:src/helper.py", "--confirm")
        self.assertIn("src/helper.py", applied["sources"])
        # Finish successfully in the original worktree!
        c.write("src/calc.py", tb.GOOD)
        self.assertEqual(c.ok("green", "1-T1")["status"], "ok")

    def test_minor_review_finding_gets_one_free_pass_then_costs_try(self) -> None:
        c = self.case
        c.to_green()
        rev1 = c.ok("review", "1-T1")
        minor = Path(c.top) / "minor.json"
        minor.write_text(json.dumps({
            "commit": rev1["commit"], "verdict": "blocked",
            "findings": [{"file": "src/calc.py", "problem": "rename tmp", "severity": "minor"}],
        }), encoding="utf-8")
        r1 = c.run_cmd("review", "1-T1", "--result", str(minor))
        self.assertTrue(r1.get("minor_fix"))
        self.assertEqual(r1["tries"], 0)
        c.write("src/calc.py", tb.GOOD + "\n# polish\n")
        c.ok("green", "1-T1")
        rev2 = c.ok("review", "1-T1")
        minor.write_text(json.dumps({
            "commit": rev2["commit"], "verdict": "blocked",
            "findings": [{"file": "src/calc.py", "problem": "still minor", "severity": "minor"}],
        }), encoding="utf-8")
        r2 = c.run_cmd("review", "1-T1", "--result", str(minor))
        self.assertEqual(r2["tries"], 1)

    def test_plan_new_lint_and_glob_touches(self) -> None:
        c = self.case
        created = c.ok("plan", "new", "docs/plans/feat.md", "--lane", "L2")
        self.assertEqual(created["lane"], "L2")
        lint = c.ok("plan", "lint", "docs/plans/feat.md")
        self.assertEqual(lint["status"], "ok")
        # Bounded glob: allows creating new files matching the glob!
        glob_plan = c.repo / "docs/plans/glob.md"
        text = (
            "# Glob test\n\n## Goal\nG\n\n## Tickets\n"
            "### Ticket T1: Glob ticket\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: glob:src/**, literal:tests/test_calc.py\n"
            "- Verification: python3 -m unittest\n- Review depth: light\n\n"
            "**Scope**\n- Add\n\n**Acceptance Criteria**\n- [ ] AC-1: sum\n"
        )
        glob_plan.write_text(text, encoding="utf-8")
        c.ok("accept", str(glob_plan), "--revision", bong_tracker.plan_revision(text),
             "--worker-model", "small", "--reviewer-model", "large", "--tracking", "local", "--delivery", "branch")
        c.ok("begin", "1-T1")
        c.write("tests/test_calc.py", tb.TEST)
        c.ok("red", "1-T1")
        c.write("src/calc.py", tb.GOOD)
        c.write("src/new_helper.py", "X = 1\n")
        self.assertEqual(c.ok("green", "1-T1")["status"], "ok")

    def test_l2_safety_floor_blocks_protected_path_and_deep_lens(self) -> None:
        c = self.case
        c.commit_doc("docs/rules.md", "# Rules\n- R1 [must] Auth is protected | applies: src/auth/**\n")
        v1 = bong_plan_cmd.enforce_lane_floor(c.repo, ["literal:src/auth/login.py"], [], {"risk": "small"})
        self.assertTrue(v1)
        v2 = bong_plan_cmd.enforce_lane_floor(c.repo, ["literal:src/calc.py"], ["security"], {"risk": "small"})
        self.assertTrue(v2)
        self.assertEqual(bong_common.parse_review_depth_value("light"), ([], ""))

    def test_compiled_red_diagnostics_and_zero_test_parsers_and_hygiene(self) -> None:
        with mock.patch.object(bong_build_checks, "captured_run") as mrun:
            mrun.return_value = mock.Mock(returncode=1, stdout="", stderr="pkg/calc_test.go:10: undefined: Sub")
            res = bong_build_checks.run_junit(Path(self.case.top), self.case.repo, "go test {files}", ["pkg/calc_test.go"])
            self.assertIsNone(res["crash"])
            self.assertTrue(res["results"][0].get("compiled_missing"))
            judged = bong_build_checks.judge_red(res, ["pkg/calc.go"], self.case.repo)
            self.assertTrue(judged["valid"])
            self.assertEqual(judged["kind"], "missing symbol in approved source")
        self.assertIsNotNone(bong_build_checks.runner_ran_nothing("collected 0 items"))
        self.assertIsNotNone(bong_build_checks.runner_ran_nothing("# tests 0"))
        self.assertIsNotNone(bong_build_checks.runner_ran_nothing("?   pkg/foo [no test files]"))
        self.assertIsNotNone(bong_build_checks.runner_ran_nothing("test result: ok. 0 passed; 0 failed; 2 ignored;"))
        self.assertIsNone(bong_build_checks.runner_ran_nothing("test result: ok. 3 passed; 0 failed; 0 ignored;"))
        self.assertTrue(bong_build_checks.diff_hygiene_problems("+<<<<<<< HEAD\n"))
        self.assertTrue(bong_build_checks.diff_hygiene_problems("+token = ghp_abcdefghijklmnopqrstuvwxyz1234\n"))
        self.assertEqual(bong_build_checks.diff_hygiene_problems("+return a - b\n"), [])

    def test_unchanged_cases_uses_word_boundary_for_non_python(self) -> None:
        c = self.case
        target = c.repo / "test/calc.test.mjs"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("test('test_sub_positive', () => {})\n", encoding="utf-8")
        tb.git(c.repo, "add", ".")
        tb.git(c.repo, "commit", "-qm", "base js test")
        base = tb.git(c.repo, "rev-parse", "HEAD")
        target.write_text("test('test_sub_positive', () => {})\ntest('test_sub', () => {})\n", encoding="utf-8")
        tb.git(c.repo, "add", ".")
        tree = tb.git(c.repo, "write-tree")
        old = bong_build_checks.unchanged_cases(c.repo, base, tree, ["test/calc.test.mjs"],
                                                ["suite::test_sub_positive", "suite::test_sub"])
        self.assertIn("suite::test_sub_positive", old)
        self.assertNotIn("suite::test_sub", old)


class Phase4Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    @contextlib.contextmanager
    def _in_repo(self):
        c = self.case
        before = os.getcwd()
        with mock.patch.dict(os.environ, {"BONG_BUILD_HOME": str(c.top / "home")}):
            os.chdir(c.repo)
            try:
                yield
            finally:
                os.chdir(before)

    def _make_remote_and_plan(self, url: str, text: str) -> Path:
        c = self.case
        bare = Path(c.top) / "remote.git"
        tb.git(Path(c.top), "init", "--bare", "-b", "main", str(bare))
        tb.git(c.repo, "remote", "add", "origin", str(bare))
        tb.git(c.repo, "push", "-u", "origin", "main")
        tb.git(c.repo, "remote", "set-url", "origin", url)
        # Keep push working to local bare repo while reporting remote URL via config
        plan = c.repo / "docs/plans/p4.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text(text, encoding="utf-8")
        return plan

    def test_gitea_gt_adapter_and_pr_summary_and_no_input_flags(self) -> None:
        c = self.case
        calls: list[list[str]] = []

        def fake_run(argv, cwd, *, body=None, timeout=60):
            calls.append(list(argv))
            cmd = " ".join(argv[1:])
            if cmd.startswith("auth status"):
                return mock.Mock(returncode=0, stdout=json.dumps({"host": "gitea.example.org", "user": "dev", "credential_available": True, "verified": True}), stderr="")
            if cmd.startswith("repo view"):
                return mock.Mock(returncode=0, stdout=json.dumps({"full_name": "acme/demo", "default_branch": "main", "private": True}), stderr="")
            if cmd.startswith("label list"):
                return mock.Mock(returncode=0, stdout="[]", stderr="")
            if cmd.startswith("label create"):
                return mock.Mock(returncode=0, stdout="{}", stderr="")
            if cmd.startswith("issue list"):
                return mock.Mock(returncode=0, stdout="[]", stderr="")
            if cmd.startswith("issue create"):
                num = 10 + sum(1 for a in calls if a[1:3] == ["issue", "create"])
                return mock.Mock(returncode=0, stdout=json.dumps({"number": num, "url": f"https://gitea.example.org/acme/demo/issues/{num}"}), stderr="")
            if cmd.startswith(("issue edit", "issue comment", "issue close")):
                return mock.Mock(returncode=0, stdout="{}", stderr="")
            if cmd.startswith("pr list"):
                return mock.Mock(returncode=0, stdout="[]", stderr="")
            if cmd.startswith("pr create"):
                return mock.Mock(returncode=0, stdout=json.dumps({"number": 42, "url": "https://gitea.example.org/acme/demo/pulls/42"}), stderr="")
            raise AssertionError(f"Unexpected gt call: {argv}")

        adapter = bong_tracker_cli.GiteaAdapter()
        with mock.patch.object(bong_tracker_cli.shutil, "which", return_value="/usr/bin/gt"), \
                mock.patch.object(bong_tracker_cli, "_run", side_effect=fake_run):
            info = adapter.probe(c.repo, "https://gitea.example.org/acme/demo.git")
            self.assertEqual(info, {"repository": "acme/demo", "public": False})
            adapter.ensure_labels(c.repo, "acme/demo", {"spec": ("0052cc", "spec")})
            num = adapter.create_issue(c.repo, "acme/demo", "T1", "body", ["ticket"], blocked_by=[9])
            self.assertEqual(num, 11)
            adapter.edit_issue(c.repo, "acme/demo", "11", "T1", "body2")
            adapter.comment_issue(c.repo, "acme/demo", "11", "done")
            adapter.close_issue(c.repo, "acme/demo", "11")
            pr_url = adapter.create_draft_pr(c.repo, "acme/demo", "bong/spec-1", "main", "Plan 1", "Summary")
            self.assertEqual(pr_url, "https://gitea.example.org/acme/demo/pulls/42")

        # Every gt invocation must pass --no-input and explicit -R on repo-scoped commands.
        for argv in calls:
            self.assertIn("--no-input", argv, f"missing --no-input in {argv}")
            if argv[1] != "auth":
                self.assertIn("-R", argv, f"missing -R in {argv}")
        create_call = next(a for a in calls if a[1:3] == ["issue", "create"])
        self.assertIn("--blocked-by", create_call)
        pr_call = next(a for a in calls if a[1:3] == ["pr", "create"])
        self.assertIn("--draft", pr_call)
        self.assertIn("--yes", pr_call)

        # End-to-end finish --pr-summary with simulated gt + push.
        c.accept()
        c.ok("begin", "1-T1")
        c.write("tests/test_calc.py", tb.TEST)
        c.ok("red", "1-T1")
        c.write("src/calc.py", tb.GOOD)
        c.ok("green", "1-T1")
        rev = c.ok("review", "1-T1")
        c.ok("review", "1-T1", "--result", c.answer_file("pass", rev["commit"]))
        c.ok("merge", "1-T1")
        with self._in_repo():
            p = bong_build.Project()
            try:
                next(iter(p.state["plans"].values()))["delivery"] = "pr"
                p.state["tracking"] = "gitea"
                p.state["tracker_repository"] = "acme/demo"
                p.save()
            finally:
                os.close(p.lock)
        tb.git(c.repo, "remote", "add", "origin", "https://gitea.example.org/acme/demo.git")
        captured_pr_body: list[str] = []

        def fake_gt_finish(argv, cwd, *, body=None, timeout=60):
            if argv[1:3] == ["pr", "list"]:
                return mock.Mock(returncode=0, stdout="[]", stderr="")
            if argv[1:3] == ["pr", "create"]:
                captured_pr_body.append(body or "")
                return mock.Mock(returncode=0, stdout=json.dumps({"number": 7, "url": "https://gitea.example.org/acme/demo/pulls/7"}), stderr="")
            return mock.Mock(returncode=0, stdout="{}", stderr="")

        orig_git = bong_build.git
        with mock.patch.object(bong_build, "git") as mgit, \
                mock.patch.object(bong_tracker_cli.shutil, "which", return_value="/usr/bin/gt"), \
                mock.patch.object(bong_tracker_cli, "_run", side_effect=fake_gt_finish):
            mgit.side_effect = lambda root, *a, **kw: "" if a and a[0] == "push" else orig_git(root, *a, **kw)
            c.ok("finish", "1", "--pr-summary")
            c.ok("finish", "1", "--result", c.answer_file("pass", orig_git(c.repo, "rev-parse", "bong/spec-1")))
            fin = c.ok("finish", "1", "--push-approved", "--pr-summary")
        self.assertEqual(fin["delivered"], "pr")
        self.assertEqual(fin["pull_request"], "https://gitea.example.org/acme/demo/pulls/7")
        self.assertTrue(captured_pr_body and "## Bong Verification Summary" in captured_pr_body[0])

    def test_gitlab_glab_adapter_and_draft_mr(self) -> None:
        c = self.case
        calls: list[list[str]] = []

        def fake_run(argv, cwd, *, body=None, timeout=60):
            calls.append(list(argv))
            cmd = " ".join(argv[1:])
            if cmd.startswith("auth status"):
                return mock.Mock(returncode=0, stdout="Logged in", stderr="")
            if cmd.startswith("repo view"):
                return mock.Mock(returncode=0, stdout=json.dumps({"path_with_namespace": "group/sub/app", "visibility": "private"}), stderr="")
            if cmd.startswith("api --paginate") and "/labels" in cmd:
                return mock.Mock(returncode=0, stdout="[]", stderr="")
            if cmd.startswith("label create"):
                return mock.Mock(returncode=0, stdout="", stderr="")
            if cmd.startswith("api --paginate") and "/issues" in cmd:
                return mock.Mock(returncode=0, stdout=json.dumps([{"iid": 3, "description": "<!-- bong-issue 1-T1 -->"}]), stderr="")
            if cmd.startswith("issue create"):
                return mock.Mock(returncode=0, stdout="https://gitlab.example.org/group/sub/app/-/issues/4\n", stderr="")
            if cmd.startswith(("issue update", "issue note", "issue close")):
                return mock.Mock(returncode=0, stdout="", stderr="")
            if cmd.startswith("mr list"):
                return mock.Mock(returncode=0, stdout="[]", stderr="")
            if cmd.startswith("mr create"):
                return mock.Mock(returncode=0, stdout="Creating draft MR\nhttps://gitlab.example.org/group/sub/app/-/merge_requests/12\n", stderr="")
            raise AssertionError(f"Unexpected glab call: {argv}")

        adapter = bong_tracker_cli.GitLabAdapter()
        with mock.patch.object(bong_tracker_cli.shutil, "which", return_value="/usr/bin/glab"), \
                mock.patch.object(bong_tracker_cli, "_run", side_effect=fake_run):
            info = adapter.probe(c.repo, "https://gitlab.example.org/group/sub/app.git")
            self.assertEqual(info, {"repository": "group/sub/app", "public": False})
            adapter.ensure_labels(c.repo, "group/sub/app", {"ticket": ("1d76db", "ticket")})
            self.assertEqual(adapter.find_markers(c.repo, "group/sub/app"), {"<!-- bong-issue 1-T1 -->": 3})
            self.assertEqual(adapter.create_issue(c.repo, "group/sub/app", "T2", "desc", ["ticket"]), 4)
            adapter.edit_issue(c.repo, "group/sub/app", "4", "T2", "desc2")
            adapter.set_label(c.repo, "group/sub/app", "4", "in-progress", "ready-for-agent")
            adapter.comment_issue(c.repo, "group/sub/app", "4", "note")
            adapter.close_issue(c.repo, "group/sub/app", "4")
            mr = adapter.create_draft_pr(c.repo, "group/sub/app", "bong/spec-1", "main", "Plan 1", "Body")
            self.assertEqual(mr, "https://gitlab.example.org/group/sub/app/-/merge_requests/12")
        mr_call = next(a for a in calls if a[1:3] == ["mr", "create"])
        self.assertIn("--draft", mr_call)
        self.assertIn("--yes", mr_call)

    def test_legacy_v102_github_pending_and_repository_compatibility(self) -> None:
        c = self.case
        c.accept()
        with self._in_repo():
            p = bong_build.Project()
            try:
                p.state.pop("tracker_pending", None)
                p.state.pop("tracker_repository", None)
                p.state["github_repository"] = "acme/legacy"
                p.state["github_pending"] = [{"kind": "comment", "key": "1-T1", "body": "legacy note"}]
                p.save()
            finally:
                os.close(p.lock)
            p2 = bong_build.Project()
            try:
                self.assertEqual(bong_build._tracker_repo(p2), "acme/legacy")
                self.assertEqual(len(bong_build._tracker_pending(p2)), 1)
                self.assertEqual(bong_build._tracker_pending(p2)[0]["body"], "legacy note")
            finally:
                os.close(p2.lock)

    def test_parallel_tickets_disjoint_merge_overlap_refusal_and_conflict_refusal(self) -> None:
        c = self.case
        (c.repo / "src/other.py").write_text("def mul(a, b):\n    return 0\n", encoding="utf-8")
        (c.repo / "tests/test_other.py").write_text("", encoding="utf-8")
        tb.git(c.repo, "add", ".")
        tb.git(c.repo, "commit", "-qm", "add other")
        plan = c.repo / "docs/plans/par.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        text = (
            "# Parallel\n\n## Goal\nTwo disjoint tickets.\n\n## Tickets\n"
            "### Ticket T1: Sub\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/calc.py, literal:tests/test_calc.py\n"
            "- Verification: python3 -m unittest tests/test_calc.py\n\n"
            "**Scope**\n- Sub\n\n**Acceptance Criteria**\n- [ ] AC-1: sub\n\n"
            "### Ticket T2: Mul\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/other.py, literal:tests/test_other.py\n"
            "- Verification: python3 -m unittest tests/test_other.py\n\n"
            "**Scope**\n- Mul\n\n**Acceptance Criteria**\n- [ ] AC-2: mul\n\n"
            "## Architecture Review\n- Reviewer: large\n- Blockers: none\n- Decision: proceed\n"
        )
        plan.write_text(text, encoding="utf-8")
        c.ok("accept", str(plan), "--revision", bong_tracker.plan_revision(text),
             "--worker-model", "small", "--reviewer-model", "large", "--tracking", "local", "--delivery", "branch")
        # Default --parallel 1 refuses second open attempt.
        c.ok("begin", "1-T1")
        c.refused("begin", "1-T2", contains="One attempt runs at a time")
        c.ok("abandon", "1-T1", "--confirm")
        # --parallel 2 on both permits two disjoint tickets concurrently.
        c.ok("begin", "1-T1", "--parallel", "2")
        c.ok("begin", "1-T2", "--parallel", "2")
        # Complete both against the shared starting base and merge sequentially via 3-way merge.
        with self._in_repo():
            p = bong_build.Project()
            try:
                wt1 = Path(p.state["attempts"][p.state["tickets"]["1-T1"]["attempts"][-1]]["worktree"])
                wt2 = Path(p.state["attempts"][p.state["tickets"]["1-T2"]["attempts"][-1]]["worktree"])
            finally:
                os.close(p.lock)
        (wt1 / "tests/test_calc.py").write_text(tb.TEST, encoding="utf-8")
        c.ok("red", "1-T1")
        (wt1 / "src/calc.py").write_text(tb.GOOD, encoding="utf-8")
        c.ok("green", "1-T1")
        r1 = c.ok("review", "1-T1")
        c.ok("review", "1-T1", "--result", c.answer_file("pass", r1["commit"]))
        other_test = "import unittest\nfrom src.other import mul\nclass T(unittest.TestCase):\n    def test_m(self):\n        self.assertEqual(mul(2, 3), 6)\n"
        (wt2 / "tests/test_other.py").write_text(other_test, encoding="utf-8")
        c.ok("red", "1-T2")
        (wt2 / "src/other.py").write_text("def mul(a, b):\n    return a * b\n", encoding="utf-8")
        c.ok("green", "1-T2")
        r2 = c.ok("review", "1-T2")
        c.ok("review", "1-T2", "--result", c.answer_file("pass", r2["commit"]))
        self.assertEqual(c.ok("merge", "1-T1")["status"], "ok")
        self.assertEqual(c.ok("merge", "1-T2")["status"], "ok")
        # Overlap check helper and conflict check helper.
        self.assertFalse(bong_build._selectors_disjoint(["literal:src/a.py"], ["glob:src/**"]))
        self.assertTrue(bong_build._selectors_disjoint(["literal:src/a.py"], ["literal:src/b.py"]))
        self.assertFalse(bong_build._selectors_disjoint(["glob:src/**"], ["glob:src/sub/**"]))

    def test_ci_snippet_usage_and_gc(self) -> None:
        c = self.case
        c.accept()
        snip = c.ok("ci-snippet", "1")
        self.assertIn("python3 -m unittest", snip["snippet"])
        c.ok("begin", "1-T1")
        usage = c.ok("status", "--usage")
        self.assertIn("usage", usage)
        self.assertEqual(len(usage["usage"]), 1)
        # Abandon T1, then deliver a separate preview check for gc.
        c.ok("abandon", "1-T1", "--confirm")
        prev = c.ok("gc")
        self.assertTrue(prev["dry_run"])
        self.assertGreaterEqual(len(prev["abandoned_worktrees"]), 1)
        cleaned = c.ok("gc", "--confirm")
        self.assertFalse(cleaned["dry_run"])
