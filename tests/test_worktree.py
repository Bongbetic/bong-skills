#!/usr/bin/env python3
"""Tests for bong_worktree: spec and ticket worktrees, touches and merge."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# helpers puts the scripts directory on sys.path; import it before the scripts.
from helpers import CliResult, make_repo, run_cli
import bong_common
import bong_contract
import bong_authority
import bong_worktree
from test_acceptance_v10 import ProtectedAcceptanceFixture, START, END
from test_execution_v10 import setup_git_candidate

# Identity and signing for git commands run by the tests and by the script (merge commits).
GIT_IDENTITY_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "commit.gpgsign",
    "GIT_CONFIG_VALUE_0": "false",
}


class TestWorktreeCli(unittest.TestCase):
    def test_cli_help_exits_zero(self) -> None:
        result = run_cli(bong_worktree, ["--help"])
        self.assertEqual(result.exit_code, 0)


class _RepoTestCase(unittest.TestCase):
    """Fresh repository per test: main has .gitignore (worktrees), shared.txt, and spec branch bong/spec-42."""

    def setUp(self) -> None:
        env_patch = mock.patch.dict(os.environ, GIT_IDENTITY_ENV)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.repo = make_repo()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self._commit(self.repo, ".gitignore", ".bong/worktrees/\n", "ignore worktrees")
        self._commit(self.repo, "shared.txt", "base\n", "add shared file")
        # Construct a disposable baseline for read-only tests; production checkout creation
        # is exercised through protected grants in test_execution_v10.
        self._git(self.repo, "branch", "bong/spec-42", "main")

    def _git(self, cwd: Path, *args: str) -> str:
        return bong_common.run_cmd(["git", *args], cwd=cwd).stdout

    def _commit(self, cwd: Path, rel: str, text: str, message: str) -> None:
        path = cwd / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self._git(cwd, "add", rel)
        self._git(cwd, "commit", "-m", message)


    def _ticket_wt(self, ticket_id: str) -> Path:
        wt = self.repo / ".bong" / "worktrees" / f"ticket-{ticket_id}"
        wt.parent.mkdir(parents=True, exist_ok=True)
        self._git(self.repo, "worktree", "add", "-b", f"bong/ticket-{ticket_id}", str(wt), "bong/spec-42")
        return wt

    def _status(self, cwd: Path) -> list[str]:
        return self._git(cwd, "status", "--porcelain").splitlines()

    def _branch(self, cwd: Path) -> str:
        return self._git(cwd, "rev-parse", "--abbrev-ref", "HEAD").strip()

    def _branch_exists(self, name: str) -> bool:
        proc = bong_common.run_cmd(
            ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{name}"], cwd=self.repo, check=False
        )
        return proc.returncode == 0

    def _spec_wt(self) -> Path:
        return self.repo / ".bong" / "worktrees" / "spec-42"

    def _cli(self, argv: list[str]) -> CliResult:
        old_cwd = os.getcwd()
        os.chdir(self.repo)
        try:
            return run_cli(bong_worktree, argv)
        finally:
            os.chdir(old_cwd)

    def assert_json_error(self, result: CliResult) -> str:
        """Exit 1, nothing on stdout, one line of JSON with an error key on stderr. Returns the error text."""
        self.assertEqual(result.exit_code, 1, result.stdout)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr.count("\n"), 1, result.stderr)
        return json.loads(result.stderr)["error"]




class TestVerifyTouches(_RepoTestCase):
    def test_untracked_file_deep_in_new_directory_is_named(self) -> None:
        wt = self._ticket_wt("501")
        (wt / "newmod" / "deep").mkdir(parents=True)
        (wt / "newmod" / "deep" / "only.py").write_text("x = 1\n", encoding="utf-8")
        (wt / "newmod" / "deep" / "evil.py").write_text("y = 2\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "501", ["literal:newmod/deep/only.py"], self.repo)
        self.assertIn("newmod/deep/evil.py", str(ctx.exception))
        self.assertEqual(ctx.exception.fields["violations"], ["newmod/deep/evil.py"])

    def test_spaces_and_non_ascii_names_are_listed_exactly(self) -> None:
        wt = self._ticket_wt("601")
        (wt / "sp ace").mkdir()
        (wt / "sp ace" / "my file.txt").write_text("in\n", encoding="utf-8")
        ok = bong_worktree.verify_touches("42", "601", ["literal:sp ace/my file.txt"], self.repo)
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["changed_files"], ["sp ace/my file.txt"])
        (wt / "naïve dir").mkdir()
        (wt / "naïve dir" / "résumé.txt").write_text("out\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "601", ["literal:sp ace/my file.txt"], self.repo)
        self.assertEqual(ctx.exception.fields["violations"], ["naïve dir/résumé.txt"])

    def test_staged_rename_counts_old_and_new_path(self) -> None:
        wt = self._ticket_wt("701")
        (wt / "src").mkdir()
        self._git(wt, "mv", "shared.txt", "src/moved.txt")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "701", ["glob:src/**"], self.repo)
        self.assertEqual(ctx.exception.fields["violations"], ["shared.txt"])

    def test_committed_rename_counts_old_and_new_path(self) -> None:
        wt = self._ticket_wt("702")
        (wt / "src").mkdir()
        self._git(wt, "mv", "shared.txt", "src/moved.txt")
        self._git(wt, "commit", "-m", "move shared file")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "702", ["glob:src/**"], self.repo)
        self.assertEqual(ctx.exception.fields["violations"], ["shared.txt"])

    def test_protected_file_needs_its_exact_path_in_touches(self) -> None:
        wt = self._ticket_wt("801")
        (wt / "docs").mkdir()
        (wt / "docs" / "rules.md").write_text("# rules\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "801", ["glob:docs/**"], self.repo)
        self.assertIn("docs/rules.md", str(ctx.exception))
        self.assertEqual(ctx.exception.status, "fail")
        self.assertEqual(ctx.exception.fields["protected_violations"], ["docs/rules.md"])
        ok = bong_worktree.verify_touches("42", "801", ["literal:docs/rules.md"], self.repo)
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["protected_violations"], [])

    def test_glob_touches_do_not_unlock_protected_files(self) -> None:
        wt = self._ticket_wt("802")
        (wt / "AGENTS.md").write_text("# agents\n", encoding="utf-8")
        (wt / ".bong" / "config.json").write_text("{}\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "802", ["glob:*.md", "glob:.bong/**"], self.repo)
        self.assertEqual(ctx.exception.fields["protected_violations"], [".bong/config.json", "AGENTS.md"])
        self.assertEqual(ctx.exception.fields["violations"], [])

    def test_claude_md_needs_its_exact_path_in_touches(self) -> None:
        wt = self._ticket_wt("803")
        (wt / "CLAUDE.md").write_text("# claude\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "803", ["glob:*.md"], self.repo)
        self.assertEqual(ctx.exception.fields["protected_violations"], ["CLAUDE.md"])
        self.assertEqual(ctx.exception.fields["violations"], [])
        ok = bong_worktree.verify_touches("42", "803", ["literal:CLAUDE.md"], self.repo)
        self.assertEqual(ok["protected_violations"], [])

    def test_bong_scripts_need_their_exact_path_in_touches(self) -> None:
        wt = self._ticket_wt("804")
        (wt / ".bong" / "scripts").mkdir(parents=True)
        (wt / ".bong" / "scripts" / "bong_flow.py").write_text("# edited\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "804", ["glob:.bong/**"], self.repo)
        self.assertEqual(ctx.exception.fields["protected_violations"], [".bong/scripts/bong_flow.py"])
        self.assertEqual(ctx.exception.fields["violations"], [])
        ok = bong_worktree.verify_touches("42", "804", ["literal:.bong/scripts/bong_flow.py"], self.repo)
        self.assertEqual(ok["protected_violations"], [])

    def test_bong_refs_need_their_exact_path_in_touches(self) -> None:
        wt = self._ticket_wt("805")
        (wt / ".bong" / "refs").mkdir(parents=True)
        (wt / ".bong" / "refs" / "gate.md").write_text("# gate\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "805", ["glob:.bong/**"], self.repo)
        self.assertEqual(ctx.exception.fields["protected_violations"], [".bong/refs/gate.md"])
        ok = bong_worktree.verify_touches("42", "805", ["literal:.bong/refs/gate.md"], self.repo)
        self.assertEqual(ok["protected_violations"], [])

    def test_managed_runtime_is_forbidden_even_when_named_literally(self) -> None:
        wt = self._ticket_wt("807")
        runtime = wt / ".bong" / "runtime"
        runtime.mkdir(parents=True)
        (runtime / "current.json").write_text("{}\n", encoding="utf-8")
        for selector in ("literal:.bong/runtime/current.json", "glob:.bong/**"):
            with self.subTest(selector=selector), self.assertRaises(bong_worktree.WorktreeError) as ctx:
                bong_worktree.verify_touches("42", "807", [selector], self.repo)
            self.assertIn(".bong/runtime/current.json", ctx.exception.fields["violations"])
        self.assertFalse(bong_contract.contained_path(wt, ".bong/runtime"))
        self.assertTrue(bong_contract.contained_path(wt, ".bong/runtime-notes.txt"))

    def test_runtime_symlink_alias_cannot_bypass_containment(self) -> None:
        wt = self._ticket_wt("808")
        runtime = wt / ".bong" / "runtime"
        runtime.mkdir(parents=True)
        (runtime / "journal.json").write_text("{}\n", encoding="utf-8")
        (wt / "runtime-alias").symlink_to(".bong/runtime", target_is_directory=True)
        self.assertFalse(bong_contract.contained_path(wt, "runtime-alias/journal.json"))
        with mock.patch.object(bong_worktree, "_touched_paths", return_value=["runtime-alias"]):
            with self.assertRaises(bong_worktree.WorktreeError) as ctx:
                bong_worktree.verify_touches("42", "808", ["literal:runtime-alias"], self.repo)
        self.assertEqual(ctx.exception.fields["violations"], ["runtime-alias"])

    def test_literal_brackets_are_not_treated_as_a_character_class(self) -> None:
        wt = self._ticket_wt("806")
        (wt / "pages").mkdir()
        (wt / "pages" / "[id].tsx").write_text("route\n", encoding="utf-8")
        result = bong_worktree.verify_touches("42", "806", ["literal:pages/[id].tsx"], self.repo)
        self.assertEqual(result["changed_files"], ["pages/[id].tsx"])
        with self.assertRaises(bong_worktree.WorktreeError):
            bong_worktree.verify_touches("42", "806", ["glob:pages/[id].tsx"], self.repo)

    def test_a_symlink_outside_the_checkout_is_a_violation(self) -> None:
        wt = self._ticket_wt("807")
        (wt / "src").mkdir()
        with tempfile.TemporaryDirectory() as outside:
            (wt / "src" / "escape").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(bong_worktree.WorktreeError) as caught:
                bong_worktree.verify_touches("42", "807", ["glob:src/**"], self.repo)
        self.assertEqual(caught.exception.fields["violations"], ["src/escape"])

    def test_untyped_selectors_are_rejected(self) -> None:
        self._ticket_wt("808")
        for selector in ("src/**", "docs/rules.md", "glob:**", "literal:../outside"):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                bong_worktree.verify_touches("42", "808", [selector], self.repo)




class TestCliOutput(_RepoTestCase):
    def test_status_prints_compact_json(self) -> None:
        result = self._cli(["status"])
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stdout, '{"worktrees":[],"all_worktree_count":1}\n')

    def test_pretty_flag_indents_json(self) -> None:
        result = self._cli(["--pretty", "status"])
        self.assertEqual(result.exit_code, 0)
        self.assertTrue(result.stdout.startswith('{\n  "worktrees": [],'))

    def test_invalid_config_is_json_error_with_exit_one(self) -> None:
        (self.repo / ".bong" / "config.json").write_text('{"remote": {"platform": "bogus"}}', encoding="utf-8")
        result = self._cli(["status"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("remote.platform", json.loads(result.stderr)["error"])




class TestCheckTimeout(unittest.TestCase):
    def test_only_a_positive_int_overrides_the_default(self) -> None:
        def timeout(runtime: object) -> int:
            return bong_worktree._check_timeout_s({"runtime": runtime})

        self.assertEqual(timeout({"check_timeout_s": 5}), 5)
        for value in (0, -3, "5", True, 2.5, None):
            self.assertEqual(timeout({"check_timeout_s": value}), 1800, repr(value))
        self.assertEqual(timeout({}), 1800)
        self.assertEqual(bong_worktree._check_timeout_s({}), 1800)




class TestStatusListsOnlyBongWorktrees(_RepoTestCase):
    def test_worktree_under_a_sibling_prefix_is_not_listed(self) -> None:
        ticket_wt = self._ticket_wt("501")
        old = self.repo / ".bong" / "worktrees-old" / "x"
        old.parent.mkdir(parents=True)
        self._git(self.repo, "worktree", "add", "--detach", str(old), "main")
        result = self._cli(["status"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        printed = json.loads(result.stdout)
        self.assertEqual([entry["worktree"] for entry in printed["worktrees"]], [str(ticket_wt.resolve())])
        self.assertEqual(printed["all_worktree_count"], 3)




class TestCheckSelection(unittest.TestCase):
    def test_configured_checks_keep_order_and_validate_values(self) -> None:
        entries = bong_worktree._check_entries({"checks": {"lint": "none", "test": "tool test", "build": None}})
        self.assertEqual(entries, [("lint", ""), ("test", "tool test"), ("build", "")])
        self.assertEqual(bong_worktree._select_checks(entries, None), [("test", "tool test")])
        self.assertEqual(bong_worktree._select_checks(entries, ["test"], ["test"]), [])
        with self.assertRaisesRegex(ValueError, "unknown check"):
            bong_worktree._select_checks(entries, ["missing"])
        with self.assertRaisesRegex(ValueError, "checks.test"):
            bong_worktree._check_entries({"checks": {"test": 7}})
        with self.assertRaisesRegex(ValueError, "checks must be an object"):
            bong_worktree._check_entries({"checks": []})

    def test_observed_failures_zero_tests_and_skips_cannot_pass(self) -> None:
        head = "a" * 40
        self.assertEqual(bong_worktree._checks_record("2", head, [], False)["status"], "fail")
        for result in ({"exit": 1, "tail": []}, {"exit": 0, "tail": [], "test_count": 0},
                       {"exit": 0, "tail": ["Ran 0 tests"]}, {"exit": 0, "tail": [], "skipped": True},
                       {"exit": False, "tail": []}):
            with self.subTest(result=result):
                self.assertEqual(bong_worktree._checks_record("2", head, [result], False)["status"], "fail")
        passed = {"exit": 0, "tail": ["Ran 1 test"], "test_count": 1}
        self.assertEqual(bong_worktree._checks_record("2", head, [passed], False)["status"], "pass")

    def test_preparation_requires_safe_ids_and_full_base(self) -> None:
        for parent, ticket, base in (("../bad", None, "a" * 40), ("1", "../../bad", "a" * 40),
                                     ("1", None, "a" * 12)):
            with self.subTest(parent=parent, ticket=ticket, base=base), self.assertRaises(ValueError):
                bong_worktree.preparation_payload(parent, Path("."), base, ticket_id=ticket,
                                                  scope_fingerprint="b" * 64)


class ProtectedGitFixture(unittest.TestCase):
    """Shared protected authority and independent synthetic witness for disposable Git tests."""

    def setUp(self) -> None:
        env_patch = mock.patch.dict(os.environ, GIT_IDENTITY_ENV)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.fixture = ProtectedAcceptanceFixture(Path(temp.name), setup_repo=setup_git_candidate)

    def command_grant(self, name: str, args: list[str], *, assignment: str = "2", cwd: Path | None = None) -> None:
        fixture = self.fixture
        directory = str((cwd or fixture.checkout).resolve())
        digest = bong_authority.command_fingerprint("project-1", "1", assignment, args, directory, "policy-1")
        approval = "command-approval-" + name
        fixture.approve(approval, digest)
        fixture.auth.record_command_grant("project-1", "1", assignment, args, directory, "policy-1", "command-" + name,
            fixture.generation, approval_id=approval, starts_at=START, expires_at=END)

    def config(self, checks: dict[str, str]) -> None:
        path = self.fixture.repo / ".bong/config.json"
        path.write_text(json.dumps({"checks": checks, "runtime": {"check_timeout_s": 5}}), encoding="utf-8")


class TestProtectedChecks(ProtectedGitFixture):
    def test_exact_granted_commands_run_in_order_under_a_witness(self) -> None:
        self.config({"lint": "none", "test": "python -m unittest"})
        for name, args in (("test", ["python", "-m", "unittest"]),
                           ("rule", ["tool", "rule"]), ("extra", ["tool", "extra"])):
            self.command_grant(name, args)
        seen = []
        def runner(args, cwd, timeout):
            seen.append((args, cwd, timeout))
            return {"exit": 0, "tail": ["Ran 1 test"], "test_count": 1, "evidence": "witnessed"}
        fixture = self.fixture
        record = bong_worktree.run_checks(1, 2, fixture.repo, only=["test"],
            named_cmds=[("rule:R1", "tool rule")], extra_cmds=["tool extra"],
            authority=fixture.auth, runner=runner)
        self.assertEqual([args for args, _, _ in seen],
                         [["python", "-m", "unittest"], ["tool", "rule"], ["tool", "extra"]])
        self.assertTrue(all(cwd == fixture.checkout.resolve() and timeout == 5 for _, cwd, timeout in seen))
        self.assertEqual([result["name"] for result in record["results"]], ["test", "rule:R1", "ticket"])
        self.assertEqual((record["status"], record["head_sha"], record["dirty"]), ("pass", fixture.head, False))
        self.assertTrue(Path(record["evidence_path"]).is_file())

    def test_spec_final_and_filtered_checks_are_bound_to_the_spec_head(self) -> None:
        fixture = self.fixture
        spec = fixture.repo / ".bong/worktrees/spec-1"
        self.config({"test": "tool test"})
        self.command_grant("spec-test", ["tool", "test"], assignment="spec-1", cwd=spec)
        def runner(args, cwd, timeout):
            return {"exit": 0, "tail": ["Ran 1 test"], "test_count": 1, "evidence": "witness"}
        final = bong_worktree.run_checks(1, None, fixture.repo, spec=True, authority=fixture.auth, runner=runner)
        self.assertEqual((final["head_sha"], final["kind"], final["status"]), (fixture.base, "final", "pass"))
        filtered = bong_worktree.run_checks(1, None, fixture.repo, spec=True, only=["test"],
                                             authority=fixture.auth, runner=runner)
        self.assertNotIn("kind", filtered)

    def test_changed_arguments_or_directory_have_no_matching_grant(self) -> None:
        fixture = self.fixture
        self.command_grant("only-allowed", ["tool", "allowed"])
        runner = mock.Mock()
        other = fixture.repo / "other"
        other.mkdir()
        for cmd, cwd in (("tool changed", fixture.checkout), ("tool allowed", other)):
            with self.subTest(cmd=cmd, cwd=cwd), self.assertRaisesRegex(RuntimeError, "no current exact command grant"):
                bong_worktree._run_one("test", cmd, cwd, 5, authority=fixture.auth, repo_root=fixture.repo,
                                       parent="1", assignment="2", runner=runner)
        runner.assert_not_called()

    def test_shell_metacharacters_are_passed_as_arguments_to_the_witness(self) -> None:
        fixture = self.fixture
        args = ["tool", "safe", ";", "tool", "unsafe"]
        self.command_grant("argv", args)
        runner = mock.Mock(return_value={"exit": 0, "tail": [], "test_count": 1, "evidence": "witness"})
        result = bong_worktree._run_one("test", "tool safe ; tool unsafe", fixture.checkout, 5,
            authority=fixture.auth, repo_root=fixture.repo, parent="1", assignment="2", runner=runner)
        self.assertEqual(result["exit"], 0)
        self.assertEqual(runner.call_args.args[0], args)

    def test_incomplete_witness_result_leaves_command_pending(self) -> None:
        fixture = self.fixture
        self.config({"test": "tool test"})
        self.command_grant("test", ["tool", "test"])
        with self.assertRaisesRegex(RuntimeError, "complete observation"):
            bong_worktree.run_checks(1, 2, fixture.repo, authority=fixture.auth,
                                     runner=lambda *_: {"exit": 0, "tail": []})
        with self.assertRaises(bong_authority.AuthorityError):
            fixture.auth.require_no_pending_effects("project-1", fixture.generation)
        self.assertFalse((fixture.repo / ".bong/handoffs/ticket-2-checks.json").exists())

    def test_changed_policy_after_execution_cannot_produce_passing_evidence(self) -> None:
        fixture = self.fixture
        self.config({"test": "tool test"})
        self.command_grant("test", ["tool", "test"])
        def runner(*_):
            rules = fixture.repo / "docs/rules.md"
            rules.parent.mkdir()
            rules.write_text("## Rules\n", encoding="utf-8")
            return {"exit": 0, "tail": [], "test_count": 1, "evidence": "witness"}
        with self.assertRaises(RuntimeError):
            bong_worktree.run_checks(1, 2, fixture.repo, authority=fixture.auth, runner=runner)
        self.assertFalse((fixture.repo / ".bong/handoffs/ticket-2-checks.json").exists())

    def test_caller_cannot_replace_observed_result_fields(self) -> None:
        fixture = self.fixture
        self.config({"test": "tool test"})
        runner = mock.Mock()
        for field in ("status", "head_sha", "results", "dirty", "gate", "kind"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "observed check fields"):
                bong_worktree.run_checks(1, 2, fixture.repo, record_fields={field: "forged"},
                                         authority=fixture.auth, runner=runner)
        runner.assert_not_called()


class TestProtectedWorktreeChanges(ProtectedGitFixture):
    def test_unmerged_checkout_is_kept_even_with_a_cleanup_grant(self) -> None:
        fixture = self.fixture
        payload = {"ticket": "2", "parent": "1", "attempt": fixture.attempt, "head": fixture.head,
                   "worktree": str(fixture.checkout.resolve()), "branch": "bong/ticket-2"}
        fixture.effect_grant("cleanup-op", "cleanup-ticket", payload, "cleanup")
        kwargs = {"parent_id": "1", "authority": fixture.auth, "attempt_key": fixture.attempt,
                  "expected_head": fixture.head, "operation_id": "cleanup-op", "grant_id": "cleanup",
                  "verify_observation": fixture.verify}
        with self.assertRaises(bong_worktree.WorktreeError):
            bong_worktree.cleanup_ticket("2", fixture.repo, force=True, **kwargs)
        with self.assertRaises(bong_worktree.WorktreeError) as caught:
            bong_worktree.cleanup_ticket("2", fixture.repo, **kwargs)
        self.assertEqual(caught.exception.status, "not_merged")
        self.assertTrue(fixture.checkout.is_dir())
        self.assertTrue(bong_worktree._branch_exists(fixture.repo, "bong/ticket-2"))

    def test_short_or_moved_head_does_not_merge(self) -> None:
        fixture = self.fixture
        payload = bong_worktree.merge_payload("1", "2", fixture.attempt, fixture.head, fixture.base, "review-event")
        fixture.effect_grant("merge-op", "integrate-ticket", payload, "merge")
        kwargs = {"authority": fixture.auth, "attempt_key": fixture.attempt, "expected_base": fixture.base,
                  "review_event": "review-event", "operation_id": "merge-op", "grant_id": "merge",
                  "verify_observation": fixture.verify}
        with self.assertRaises(bong_worktree.WorktreeError):
            bong_worktree.merge_ticket("1", "2", fixture.repo, expected_head=fixture.head[:12], **kwargs)
        changed = fixture.checkout / "src/app.py"
        changed.write_text("later\n", encoding="utf-8")
        bong_common.run_cmd(["git", "add", "src/app.py"], cwd=fixture.checkout)
        bong_common.run_cmd(["git", "commit", "-m", "later change"], cwd=fixture.checkout)
        with self.assertRaises(bong_worktree.WorktreeError) as caught:
            bong_worktree.merge_ticket("1", "2", fixture.repo, expected_head=fixture.head, **kwargs)
        self.assertEqual(caught.exception.status, "head_moved")
        actual = bong_common.run_cmd(["git", "rev-parse", "bong/spec-1"], cwd=fixture.repo).stdout.strip()
        self.assertEqual(actual, fixture.base)

    def test_existing_checkout_requires_reconciliation_before_reuse(self) -> None:
        fixture = self.fixture
        payload = bong_worktree.preparation_payload("1", fixture.repo, fixture.base)
        fixture.effect_grant("prepare-op", "prepare-spec", payload, "prepare")
        spec = fixture.repo / ".bong/worktrees/spec-1"
        with self.assertRaises(bong_worktree.WorktreeError) as caught:
            bong_worktree.prepare_spec("1", fixture.base, "unused", fixture.repo, authority=fixture.auth,
                expected_base=fixture.base, operation_id="prepare-op", grant_id="prepare", verify_observation=fixture.verify)
        self.assertEqual(caught.exception.status, "reconcile")
        self.assertTrue(spec.is_dir())
        self.assertEqual(bong_common.run_cmd(["git", "rev-parse", "HEAD"], cwd=spec).stdout.strip(), fixture.base)

    def test_existing_ticket_checkout_is_kept_for_reconciliation(self) -> None:
        fixture = self.fixture
        fingerprint = fixture.intents["T1"]["fingerprint"]
        payload = bong_worktree.preparation_payload("1", fixture.repo, fixture.base, ticket_id="2",
                                                    scope_fingerprint=fingerprint)
        fixture.effect_grant("checkout-op", "create-ticket-worktree", payload, "ticket-checkout")
        with self.assertRaises(bong_worktree.WorktreeError) as caught:
            bong_worktree.create_ticket_worktree("1", "2", fixture.repo, authority=fixture.auth,
                expected_base=fixture.base, operation_id="checkout-op", grant_id="ticket-checkout",
                verify_observation=fixture.verify)
        self.assertEqual(caught.exception.status, "reconcile")
        self.assertTrue(fixture.checkout.is_dir())
        self.assertEqual(bong_common.run_cmd(["git", "rev-parse", "HEAD"], cwd=fixture.checkout).stdout.strip(),
                         fixture.head)


class TestUnmanagedWorktreeCommands(_RepoTestCase):
    def test_write_commands_refuse_without_authority_and_keep_existing_worktree(self) -> None:
        wt = self._ticket_wt("101")
        before = self._git(self.repo, "rev-parse", "bong/ticket-101").strip()
        commands = (["prepare-spec", "42"], ["create-ticket", "42", "102"],
                    ["merge-ticket", "42", "101"], ["cleanup", "101", "--parent", "42", "--force"],
                    ["cleanup-spec", "42", "--force"], ["run-checks", "42", "101"])
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self._cli(command).exit_code, 1)
        self.assertTrue(wt.is_dir())
        self.assertEqual(self._git(self.repo, "rev-parse", "bong/ticket-101").strip(), before)
        self.assertFalse((self.repo / ".bong/worktrees/ticket-102").exists())
