#!/usr/bin/env python3
"""Tests for bong_worktree: spec and ticket worktrees, touches and merge."""

from __future__ import annotations

import errno
import json
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# helpers puts the scripts directory on sys.path; import it before the scripts.
from helpers import CliResult, make_repo, run_cli
import bong_common
import bong_worktree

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


def _py(code: str) -> str:
    """A check command that runs Python code with this interpreter, quoted for shlex."""
    return shlex.join([sys.executable, "-c", code])


def _cwd_is(expected: Path) -> str:
    """A check command that exits 0 only when its working directory is expected."""
    code = "import os, sys; sys.exit(0 if os.getcwd() == sys.argv[1] else 3)"
    return shlex.join([sys.executable, "-c", code, str(expected.resolve())])


class TestWorktreeLifecycle(unittest.TestCase):
    def test_parallel_worktrees_verify_touches_and_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bong_common.run_cmd(["git", "init", "-b", "main"], cwd=root)
            bong_common.run_cmd(["git", "config", "user.email", "test@example.com"], cwd=root)
            bong_common.run_cmd(["git", "config", "user.name", "Test"], cwd=root)
            (root / "README.md").write_text("init\n", encoding="utf-8")
            bong_common.run_cmd(["git", "add", "README.md"], cwd=root)
            bong_common.run_cmd(["git", "commit", "-m", "init"], cwd=root)

            prep = bong_worktree.prepare_spec("42", "main", ".bong/config.json", root)
            self.assertEqual(prep["branch"], "bong/spec-42")

            wt1 = Path(bong_worktree.create_ticket_worktree("42", "101", root)["worktree_path"])
            wt2 = Path(bong_worktree.create_ticket_worktree("42", "102", root)["worktree_path"])

            (wt1 / "src").mkdir()
            (wt1 / "src" / "a.py").write_text("a = 1\n", encoding="utf-8")
            bong_common.run_cmd(["git", "add", "src/a.py"], cwd=wt1)
            bong_common.run_cmd(["git", "commit", "-m", "ticket 101"], cwd=wt1)

            (wt2 / "docs").mkdir()
            (wt2 / "docs" / "b.md").write_text("# B\n", encoding="utf-8")
            bong_common.run_cmd(["git", "add", "docs/b.md"], cwd=wt2)
            bong_common.run_cmd(["git", "commit", "-m", "ticket 102"], cwd=wt2)

            ok = bong_worktree.verify_touches("42", "101", ["src/**"], root)
            self.assertEqual(ok["status"], "ok")

            with self.assertRaises(RuntimeError):
                bong_worktree.verify_touches("42", "101", ["other/**"], root)

            # Dirty main working tree must still merge cleanly via spec worktree!
            (root / "scratch.txt").write_text("dirty\n", encoding="utf-8")
            m1 = bong_worktree.merge_ticket("42", "101", root)
            m2 = bong_worktree.merge_ticket("42", "102", root)
            self.assertEqual(m1["status"], "merged")
            self.assertEqual(m2["status"], "merged")

            wt3 = Path(bong_worktree.create_ticket_worktree("42", "103", root)["worktree_path"])
            (wt3 / "unmerged.txt").write_text("wip\n", encoding="utf-8")
            bong_common.run_cmd(["git", "add", "unmerged.txt"], cwd=wt3)
            bong_common.run_cmd(["git", "commit", "-m", "unmerged"], cwd=wt3)
            with self.assertRaises(RuntimeError):
                bong_worktree.cleanup_ticket("103", root, parent_id="42")
            bong_worktree.cleanup_ticket("103", root, parent_id="42", force=True)

            bong_worktree.cleanup_ticket("101", root, parent_id="42")
            bong_worktree.cleanup_ticket("102", root, parent_id="42")
            bong_worktree.cleanup_spec("42", root)
            st = bong_worktree.list_worktree_status(root)
            self.assertEqual(st["worktrees"], [])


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
        bong_worktree.prepare_spec("42", "main", ".bong/config.json", self.repo)

    def _git(self, cwd: Path, *args: str) -> str:
        return bong_common.run_cmd(["git", *args], cwd=cwd).stdout

    def _commit(self, cwd: Path, rel: str, text: str, message: str) -> None:
        path = cwd / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self._git(cwd, "add", rel)
        self._git(cwd, "commit", "-m", message)

    def _ticket(self, ticket_id: str, rel: str = "src/a.py", text: str = "a = 1\n") -> Path:
        wt = Path(bong_worktree.create_ticket_worktree("42", ticket_id, self.repo)["worktree_path"])
        self._commit(wt, rel, text, f"ticket {ticket_id}")
        return wt

    def _ticket_wt(self, ticket_id: str) -> Path:
        return Path(bong_worktree.create_ticket_worktree("42", ticket_id, self.repo)["worktree_path"])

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


class TestMergeTicket(_RepoTestCase):
    def test_clean_main_checkout_stays_on_its_branch(self) -> None:
        self._ticket("101")
        before = self._branch(self.repo)
        result = bong_worktree.merge_ticket("42", "101", self.repo)
        self.assertEqual(result["status"], "merged")
        self.assertEqual(before, "main")
        self.assertEqual(self._branch(self.repo), "main")
        self.assertEqual(self._status(self.repo), [])
        self.assertEqual(self._branch(self._spec_wt()), "bong/spec-42")

    def test_dirty_main_checkout_keeps_branch_and_changes(self) -> None:
        self._ticket("101")
        (self.repo / "scratch.txt").write_text("notes\n", encoding="utf-8")
        with (self.repo / ".bong" / "config.json").open("a", encoding="utf-8") as fh:
            fh.write("\n")
        result = bong_worktree.merge_ticket("42", "101", self.repo)
        self.assertEqual(result["status"], "merged")
        self.assertEqual(self._branch(self.repo), "main")
        self.assertEqual(sorted(self._status(self.repo)), [" M .bong/config.json", "?? scratch.txt"])
        self.assertEqual((self.repo / "scratch.txt").read_text(encoding="utf-8"), "notes\n")

    def test_missing_spec_branch_is_recreated_from_base(self) -> None:
        self._ticket("101")
        self._git(self.repo, "branch", "-D", "bong/spec-42")
        result = bong_worktree.merge_ticket("42", "101", self.repo)
        self.assertEqual(result["status"], "merged")
        self.assertTrue(self._branch_exists("bong/spec-42"))
        self.assertEqual((self._spec_wt() / "src" / "a.py").read_text(encoding="utf-8"), "a = 1\n")

    def test_spec_branch_checked_out_in_main_is_refused(self) -> None:
        self._ticket("101")
        self._git(self.repo, "checkout", "bong/spec-42")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.merge_ticket("42", "101", self.repo)
        self.assertIn("bong/spec-42", str(ctx.exception))
        self.assertIn("checked out in the main checkout", str(ctx.exception))
        self.assertEqual(self._branch(self.repo), "bong/spec-42")
        self.assertFalse(self._spec_wt().exists())

    def test_second_conflicting_merge_names_file_and_leaves_spec_worktree_clean(self) -> None:
        self._ticket("201", "shared.txt", "one\n")
        self._ticket("202", "shared.txt", "two\n")
        self.assertEqual(bong_worktree.merge_ticket("42", "201", self.repo)["status"], "merged")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.merge_ticket("42", "202", self.repo)
        self.assertIn("shared.txt", str(ctx.exception))
        self.assertEqual(ctx.exception.status, "conflict")
        self.assertEqual(ctx.exception.fields["conflict_files"], ["shared.txt"])
        self.assertEqual(self._status(self._spec_wt()), [])
        no_merge_in_progress = bong_common.run_cmd(
            ["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=self._spec_wt(), check=False
        )
        self.assertNotEqual(no_merge_in_progress.returncode, 0)

    def test_expected_head_merges_that_commit(self) -> None:
        wt = self._ticket("102")
        checked = self._git(wt, "rev-parse", "HEAD").strip()
        result = bong_worktree.merge_ticket("42", "102", self.repo, expected_head=checked)
        self.assertEqual(result["status"], "merged")
        self.assertEqual((self._spec_wt() / "src" / "a.py").read_text(encoding="utf-8"), "a = 1\n")

    def test_branch_that_moved_after_the_check_is_head_moved_and_nothing_merges(self) -> None:
        wt = self._ticket("103")
        checked = self._git(wt, "rev-parse", "HEAD").strip()
        self._commit(wt, "src/b.py", "b = 2\n", "late commit")
        moved = self._git(wt, "rev-parse", "HEAD").strip()
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.merge_ticket("42", "103", self.repo, expected_head=checked)
        self.assertEqual(ctx.exception.status, "head_moved")
        self.assertEqual(ctx.exception.fields, {"expected_head": checked, "branch_head": moved})
        self.assertIn("moved", str(ctx.exception))
        spec_files = self._git(self.repo, "ls-tree", "-r", "--name-only", "bong/spec-42").splitlines()
        self.assertNotIn("src/a.py", spec_files)

    def test_expected_head_that_is_not_a_full_sha_is_refused_before_any_merge(self) -> None:
        self._ticket("104")
        with self.assertRaises(ValueError) as ctx:
            bong_worktree.merge_ticket("42", "104", self.repo, expected_head="--abort")
        self.assertIn("invalid expected_head", str(ctx.exception))
        self.assertFalse(self._spec_wt().exists())

    def test_refused_merge_without_conflict_is_merge_failed(self) -> None:
        self._ticket("301", "shared.txt", "ticket\n")
        self._git(self.repo, "worktree", "add", str(self._spec_wt()), "bong/spec-42")
        (self._spec_wt() / "shared.txt").write_text("uncommitted\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.merge_ticket("42", "301", self.repo)
        self.assertEqual(ctx.exception.status, "merge_failed")
        self.assertNotIn("conflict_files", ctx.exception.fields)
        self.assertIn("shared.txt", str(ctx.exception))
        self.assertEqual(self._status(self._spec_wt()), [" M shared.txt"])

    def test_missing_branch_and_dirty_ticket_worktree_raise_structured_status(self) -> None:
        missing_res = self._cli(["merge-ticket", "42", "999"])
        self.assertIn("bong/ticket-999", self.assert_json_error(missing_res))
        self.assertEqual(json.loads(missing_res.stderr)["status"], "ticket_branch_missing")

        wt = self._ticket("302")
        (wt / "untracked.tmp").write_text("junk\n", encoding="utf-8")
        dirty_res = self._cli(["merge-ticket", "42", "302"])
        self.assertIn("uncommitted changes", self.assert_json_error(dirty_res))
        self.assertEqual(json.loads(dirty_res.stderr)["status"], "ticket_dirty")


class TestCleanupTicket(_RepoTestCase):
    def test_unmerged_ticket_keeps_worktree_and_branch_without_force(self) -> None:
        wt = self._ticket("401", "wip.txt", "wip\n")
        with self.assertRaises(RuntimeError):
            bong_worktree.cleanup_ticket("401", self.repo, parent_id="42")
        self.assertTrue(wt.is_dir())
        self.assertTrue(self._branch_exists("bong/ticket-401"))

    def test_force_removes_unmerged_worktree_and_branch(self) -> None:
        wt = self._ticket("402", "wip.txt", "wip\n")
        result = bong_worktree.cleanup_ticket("402", self.repo, parent_id="42", force=True)
        self.assertEqual(result, {"ticket_id": "402", "worktree_removed": True, "branch_deleted": True})
        self.assertFalse(wt.exists())
        self.assertFalse(self._branch_exists("bong/ticket-402"))

    def test_merged_ticket_is_removed(self) -> None:
        wt = self._ticket("403")
        bong_worktree.merge_ticket("42", "403", self.repo)
        result = bong_worktree.cleanup_ticket("403", self.repo, parent_id="42")
        self.assertEqual(result, {"ticket_id": "403", "worktree_removed": True, "branch_deleted": True})
        self.assertFalse(wt.exists())


class TestVerifyTouches(_RepoTestCase):
    def test_untracked_file_deep_in_new_directory_is_named(self) -> None:
        wt = self._ticket_wt("501")
        (wt / "newmod" / "deep").mkdir(parents=True)
        (wt / "newmod" / "deep" / "only.py").write_text("x = 1\n", encoding="utf-8")
        (wt / "newmod" / "deep" / "evil.py").write_text("y = 2\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "501", ["newmod/deep/only.py"], self.repo)
        self.assertIn("newmod/deep/evil.py", str(ctx.exception))
        self.assertEqual(ctx.exception.fields["violations"], ["newmod/deep/evil.py"])

    def test_spaces_and_non_ascii_names_are_listed_exactly(self) -> None:
        wt = self._ticket_wt("601")
        (wt / "sp ace").mkdir()
        (wt / "sp ace" / "my file.txt").write_text("in\n", encoding="utf-8")
        ok = bong_worktree.verify_touches("42", "601", ["sp ace/my file.txt"], self.repo)
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["changed_files"], ["sp ace/my file.txt"])
        (wt / "naïve dir").mkdir()
        (wt / "naïve dir" / "résumé.txt").write_text("out\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "601", ["sp ace/my file.txt"], self.repo)
        self.assertEqual(ctx.exception.fields["violations"], ["naïve dir/résumé.txt"])

    def test_staged_rename_counts_old_and_new_path(self) -> None:
        wt = self._ticket_wt("701")
        (wt / "src").mkdir()
        self._git(wt, "mv", "shared.txt", "src/moved.txt")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "701", ["src/**"], self.repo)
        self.assertEqual(ctx.exception.fields["violations"], ["shared.txt"])

    def test_committed_rename_counts_old_and_new_path(self) -> None:
        wt = self._ticket_wt("702")
        (wt / "src").mkdir()
        self._git(wt, "mv", "shared.txt", "src/moved.txt")
        self._git(wt, "commit", "-m", "move shared file")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "702", ["src/**"], self.repo)
        self.assertEqual(ctx.exception.fields["violations"], ["shared.txt"])

    def test_protected_file_needs_its_exact_path_in_touches(self) -> None:
        wt = self._ticket_wt("801")
        (wt / "docs").mkdir()
        (wt / "docs" / "rules.md").write_text("# rules\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "801", ["docs/**"], self.repo)
        self.assertIn("docs/rules.md", str(ctx.exception))
        self.assertEqual(ctx.exception.status, "fail")
        self.assertEqual(ctx.exception.fields["protected_violations"], ["docs/rules.md"])
        ok = bong_worktree.verify_touches("42", "801", ["docs/rules.md"], self.repo)
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["protected_violations"], [])

    def test_glob_touches_do_not_unlock_protected_files(self) -> None:
        wt = self._ticket_wt("802")
        (wt / "AGENTS.md").write_text("# agents\n", encoding="utf-8")
        (wt / ".bong" / "config.json").write_text("{}\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "802", ["**"], self.repo)
        self.assertEqual(ctx.exception.fields["protected_violations"], [".bong/config.json", "AGENTS.md"])
        self.assertEqual(ctx.exception.fields["violations"], [])

    def test_claude_md_needs_its_exact_path_in_touches(self) -> None:
        wt = self._ticket_wt("803")
        (wt / "CLAUDE.md").write_text("# claude\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "803", ["*.md"], self.repo)
        self.assertEqual(ctx.exception.fields["protected_violations"], ["CLAUDE.md"])
        self.assertEqual(ctx.exception.fields["violations"], [])
        ok = bong_worktree.verify_touches("42", "803", ["CLAUDE.md"], self.repo)
        self.assertEqual(ok["protected_violations"], [])

    def test_bong_scripts_need_their_exact_path_in_touches(self) -> None:
        wt = self._ticket_wt("804")
        (wt / ".bong" / "scripts").mkdir(parents=True)
        (wt / ".bong" / "scripts" / "bong_flow.py").write_text("# edited\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "804", ["**"], self.repo)
        self.assertEqual(ctx.exception.fields["protected_violations"], [".bong/scripts/bong_flow.py"])
        self.assertEqual(ctx.exception.fields["violations"], [])
        ok = bong_worktree.verify_touches("42", "804", [".bong/scripts/bong_flow.py"], self.repo)
        self.assertEqual(ok["protected_violations"], [])

    def test_bong_refs_need_their_exact_path_in_touches(self) -> None:
        wt = self._ticket_wt("805")
        (wt / ".bong" / "refs").mkdir(parents=True)
        (wt / ".bong" / "refs" / "gate.md").write_text("# gate\n", encoding="utf-8")
        with self.assertRaises(RuntimeError) as ctx:
            bong_worktree.verify_touches("42", "805", ["**"], self.repo)
        self.assertEqual(ctx.exception.fields["protected_violations"], [".bong/refs/gate.md"])
        ok = bong_worktree.verify_touches("42", "805", [".bong/refs/gate.md"], self.repo)
        self.assertEqual(ok["protected_violations"], [])


class TestTicketWorktreePath(_RepoTestCase):
    """An existing path is the ticket worktree only when it is a worktree of this repo on bong/ticket-<id>."""

    def test_plain_directory_at_the_ticket_path_is_refused_and_kept(self) -> None:
        wt = self.repo / ".bong" / "worktrees" / "ticket-901"
        wt.mkdir(parents=True)
        (wt / "notes.txt").write_text("mine\n", encoding="utf-8")
        with self.assertRaises(bong_worktree.WorktreeError) as ctx:
            bong_worktree.create_ticket_worktree("42", "901", self.repo)
        self.assertEqual(ctx.exception.status, "ticket_worktree_invalid")
        self.assertIn(str(wt), str(ctx.exception))
        self.assertIn("remove it", str(ctx.exception))
        self.assertTrue((wt / "notes.txt").is_file())

    def test_worktree_on_another_branch_is_refused(self) -> None:
        wt = self.repo / ".bong" / "worktrees" / "ticket-902"
        wt.parent.mkdir(parents=True)
        self._git(self.repo, "worktree", "add", "-b", "side-902", str(wt), "bong/spec-42")
        with self.assertRaises(bong_worktree.WorktreeError) as ctx:
            bong_worktree.create_ticket_worktree("42", "902", self.repo)
        self.assertEqual(ctx.exception.status, "ticket_worktree_invalid")
        self.assertIn("side-902", str(ctx.exception))
        self.assertIn("remove it", str(ctx.exception))

    def test_directory_recreated_after_its_worktree_was_removed_is_refused(self) -> None:
        wt = self._ticket_wt("903")
        shutil.rmtree(wt)
        wt.mkdir()
        with self.assertRaises(bong_worktree.WorktreeError) as ctx:
            bong_worktree.create_ticket_worktree("42", "903", self.repo)
        self.assertEqual(ctx.exception.status, "ticket_worktree_invalid")
        self.assertIn("leftover", str(ctx.exception))

    def test_valid_ticket_worktree_is_reused_as_existing(self) -> None:
        first = bong_worktree.create_ticket_worktree("42", "904", self.repo)
        second = bong_worktree.create_ticket_worktree("42", "904", self.repo)
        self.assertEqual((first["status"], second["status"]), ("created", "existing"))
        self.assertEqual(second["worktree_path"], first["worktree_path"])


class TestIds(_RepoTestCase):
    def test_cli_rejects_traversal_ticket_id_and_creates_nothing(self) -> None:
        bong_worktree.prepare_spec("10", "main", ".bong/config.json", self.repo)
        result = self._cli(["create-ticket", "10", "../../evil"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("invalid id", json.loads(result.stderr)["error"])
        self.assertFalse((self.repo / ".bong" / "worktrees").exists())

    def test_function_rejects_bad_parent_id_before_creating_anything(self) -> None:
        with self.assertRaises(ValueError):
            bong_worktree.create_ticket_worktree("../x", "10", self.repo)
        self.assertFalse((self.repo / ".bong" / "worktrees").exists())

    def test_prepare_spec_and_cleanup_reject_bad_ids(self) -> None:
        with self.assertRaises(ValueError):
            bong_worktree.prepare_spec("../evil", "main", ".bong/config.json", self.repo)
        refs = self._git(self.repo, "for-each-ref", "--format=%(refname)", "refs/heads/bong/")
        self.assertEqual(refs.splitlines(), ["refs/heads/bong/spec-42"])
        with self.assertRaises(ValueError):
            bong_worktree.cleanup_ticket("../x", self.repo)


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


class TestRunChecks(_RepoTestCase):
    def test_spec_only_accepts_name_present_only_in_committed_config(self) -> None:
        spec = bong_worktree._ensure_spec_worktree(self.repo, "42", ".bong/config.json")
        cfg = json.loads((spec / ".bong/config.json").read_text())
        cfg["checks"] = {"committed_only": "true"}
        self._commit(spec, ".bong/config.json", json.dumps(cfg), "spec check")
        self._write_config({"local_only": "true"})
        result = bong_worktree.run_checks("42", None, self.repo, spec=True, only=["committed_only"])
        self.assertEqual([r["name"] for r in result["results"]], ["committed_only"])
        self.assertNotIn("kind", result)

    def test_spec_retains_distinct_names_for_identical_commands(self) -> None:
        self._write_config({"alpha": "true", "beta": "true"})
        result = bong_worktree.run_checks("42", None, self.repo, spec=True)
        names = [r["name"] for r in result["results"]]
        self.assertIn("alpha", names)
        self.assertIn("beta", names)

    def test_spec_runs_committed_custom_and_default_with_local_override(self) -> None:
        spec = bong_worktree._ensure_spec_worktree(self.repo, "42", ".bong/config.json")
        cfg = json.loads((spec / ".bong/config.json").read_text())
        cfg["checks"] = {"default": "true"}
        self._commit(spec, ".bong/config.json", json.dumps(cfg), "default check")
        cfg["checks"] = {"custom": "false"}
        self._commit(spec, "custom.json", json.dumps(cfg), "custom check")
        cfg["checks"] = {"local": "true"}
        (self.repo / "custom.json").write_text(json.dumps(cfg))
        result = bong_worktree.run_checks("42", None, self.repo, config_path="custom.json", spec=True)
        self.assertEqual(result["status"], "fail")
        self.assertEqual({r["name"] for r in result["results"]}, {"local", "default", "custom"})

    def _write_config(self, checks: object, timeout_s: int | None = None) -> None:
        path = self.repo / ".bong" / "config.json"
        cfg = json.loads(path.read_text(encoding="utf-8"))
        cfg["checks"] = checks
        if timeout_s is not None:
            cfg["runtime"]["check_timeout_s"] = timeout_s
        path.write_text(json.dumps(cfg), encoding="utf-8")

    def _evidence(self, name: str) -> dict:
        return json.loads((self.repo / ".bong" / "handoffs" / name).read_text(encoding="utf-8"))

    def _printed(self, result: CliResult) -> dict:
        return json.loads(result.stdout)

    def test_passing_check_writes_pass_evidence_for_head_commit(self) -> None:
        wt = self._ticket("101")
        cmd = _py("import sys; sys.exit(0)")
        self._write_config({"test": cmd})
        result = self._cli(["run-checks", "42", "101"])
        head = self._git(wt, "rev-parse", "HEAD").strip()
        self.assertNotEqual(head, self._git(self.repo, "rev-parse", "HEAD").strip())
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stderr, "")
        expected = {
            "ticket": "101",
            "head_sha": head,
            "status": "pass",
            "results": [{"name": "test", "cmd": cmd, "exit": 0, "tail": []}],
            "dirty": False,
            "gate": False,
        }
        self.assertEqual(self._evidence("ticket-101-checks.json"), expected)
        printed = self._printed(result)
        evidence_path = printed.pop("evidence_path")
        self.assertEqual(printed, expected)
        self.assertEqual(
            Path(evidence_path).resolve(), (self.repo / ".bong" / "handoffs" / "ticket-101-checks.json").resolve()
        )

    def test_all_checks_none_without_cmd_is_a_failure_with_no_verification(self) -> None:
        self._ticket("101")
        self._write_config({"format": "none", "lint": " NONE ", "test": ""})
        result = self._cli(["run-checks", "42", "101"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(result.stderr, "")
        printed = self._printed(result)
        self.assertEqual(printed["status"], "fail")
        self.assertEqual(printed["results"], [])
        self.assertEqual(printed["reason"], "no verification ran")
        evidence = self._evidence("ticket-101-checks.json")
        self.assertEqual(evidence["status"], "fail")
        self.assertEqual(evidence["reason"], "no verification ran")

    def test_failing_check_tail_is_last_twenty_lines_and_passing_tail_is_empty(self) -> None:
        self._ticket("101")
        fifty = _py("import sys; [print('line', i) for i in range(50)]; sys.exit(1)")
        self._write_config({"test": fifty, "lint": _py("import sys; sys.exit(0)")})
        result = self._cli(["run-checks", "42", "101"])
        self.assertEqual(result.exit_code, 1)
        printed = self._printed(result)
        last_twenty = [f"line {i}" for i in range(30, 50)]
        self.assertEqual(printed["results"][0]["tail"], last_twenty)
        self.assertEqual(printed["results"][1]["tail"], [])
        self.assertEqual(self._evidence("ticket-101-checks.json")["results"][0]["tail"], last_twenty)

    def test_tail_is_stdout_then_stderr(self) -> None:
        self._ticket("101")
        code = (
            "import sys; [print('out', i) for i in range(40)]; "
            "[print('err', i, file=sys.stderr) for i in range(10)]; sys.exit(1)"
        )
        self._write_config({"test": _py(code)})
        printed = self._printed(self._cli(["run-checks", "42", "101"]))
        expected = [f"out {i}" for i in range(30, 40)] + [f"err {i}" for i in range(10)]
        self.assertEqual(printed["results"][0]["tail"], expected)

    def test_later_check_still_runs_after_an_earlier_failure(self) -> None:
        self._ticket("101")
        self._write_config({"format": _py("import sys; sys.exit(2)"), "lint": _py("import sys; sys.exit(0)")})
        printed = self._printed(self._cli(["run-checks", "42", "101"]))
        self.assertEqual(printed["status"], "fail")
        self.assertEqual([(r["name"], r["exit"]) for r in printed["results"]], [("format", 2), ("lint", 0)])

    def test_only_runs_just_the_named_check(self) -> None:
        self._ticket("101")
        self._write_config({"test": _py("import sys; sys.exit(0)"), "lint": _py("import sys; sys.exit(3)")})
        printed = self._printed(self._cli(["run-checks", "42", "101", "--only", "test"]))
        self.assertEqual(printed["status"], "pass")
        self.assertEqual([r["name"] for r in printed["results"]], ["test"])

    def test_only_keeps_extra_commands_running(self) -> None:
        self._ticket("101")
        self._write_config({"test": _py("import sys; sys.exit(0)"), "lint": _py("import sys; sys.exit(3)")})
        extra = _py("import sys; sys.exit(0)")
        printed = self._printed(self._cli(["run-checks", "42", "101", "--only", "test", "--cmd", extra]))
        self.assertEqual(printed["status"], "pass")
        self.assertEqual([r["name"] for r in printed["results"]], ["test", "ticket"])

    def test_unknown_only_name_is_an_error_listing_valid_names(self) -> None:
        self._ticket("101")
        self._write_config({"format": "none", "test": _py("import sys; sys.exit(0)")})
        result = self._cli(["run-checks", "42", "101", "--only", "bogus"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(
            json.loads(result.stderr)["error"],
            "unknown check name(s) for --only: bogus; valid names: format, test",
        )
        self.assertFalse((self.repo / ".bong" / "handoffs").exists())

    def test_cmd_is_recorded_as_ticket_and_runs_in_ticket_worktree(self) -> None:
        wt = self._ticket("101")
        self._write_config({"test": "none"})
        cwd_cmd = _cwd_is(wt)
        other = _py("import sys; sys.exit(0)")
        printed = self._printed(self._cli(["run-checks", "42", "101", "--cmd", cwd_cmd, "--cmd", other]))
        self.assertEqual(printed["status"], "pass")
        self.assertEqual([(r["name"], r["exit"]) for r in printed["results"]], [("ticket", 0), ("ticket-2", 0)])
        self.assertEqual(printed["results"][0]["cmd"], cwd_cmd)

    def test_missing_program_is_exit_127_and_unsplittable_command_too(self) -> None:
        self._ticket("101")
        self._write_config({"format": "echo 'unclosed", "test": "bong-no-such-program --check"})
        result = self._cli(["run-checks", "42", "101"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(result.stderr, "")
        printed = self._printed(result)
        self.assertEqual(printed["results"][0]["exit"], 127)
        self.assertTrue(printed["results"][0]["tail"][0].startswith("cannot split command:"))
        self.assertEqual(printed["results"][1]["exit"], 127)
        self.assertEqual(printed["results"][1]["tail"], ["command not found: bong-no-such-program"])

    def test_command_that_cannot_be_executed_is_exit_126(self) -> None:
        self._ticket("101")
        self._write_config({"test": str(self.repo)})
        printed = self._printed(self._cli(["run-checks", "42", "101"]))
        self.assertEqual(printed["results"][0]["exit"], 126)
        self.assertTrue(printed["results"][0]["tail"][0].startswith(f"cannot run {self.repo}:"))

    def test_empty_extra_command_is_exit_127(self) -> None:
        self._ticket("101")
        result = bong_worktree.run_checks("42", "101", self.repo, extra_cmds=["  "])
        self.assertEqual(result["results"], [{"name": "ticket", "cmd": "  ", "exit": 127, "tail": ["empty command"]}])
        self.assertEqual(result["status"], "fail")

    def test_dirty_flag_and_head_sha_are_read_before_the_checks_run(self) -> None:
        wt = self._ticket("101")
        self._write_config({"test": _py("open('made.txt', 'w').write('x')")})
        pre_head = self._git(wt, "rev-parse", "HEAD").strip()
        self._cli(["run-checks", "42", "101", "--cmd", shlex.join(["git", "commit", "--allow-empty", "-m", "x"])])
        evidence = self._evidence("ticket-101-checks.json")
        self.assertEqual(evidence["dirty"], False)
        self.assertEqual(evidence["head_sha"], pre_head)
        self.assertNotEqual(self._git(wt, "rev-parse", "HEAD").strip(), pre_head)

    def test_gate_flag_is_recorded_in_the_evidence(self) -> None:
        self._ticket("101")
        self._write_config({"test": _py("import sys; sys.exit(0)")})
        result = bong_worktree.run_checks("42", "101", self.repo, gate=True)
        self.assertIs(result["gate"], True)
        self.assertIs(self._evidence("ticket-101-checks.json")["gate"], True)

    def test_record_fields_are_written_into_the_gate_evidence_and_plain_runs_keep_the_base_keys(self) -> None:
        self._ticket("101")
        self._write_config({"test": _py("import sys; sys.exit(0)")})
        brief = {"touches": ["src/a.py"], "verification": ""}
        bong_worktree.run_checks("42", "101", self.repo, gate=True, record_fields={"brief": brief, "rules": ["R1"]})
        record = self._evidence("ticket-101-checks.json")
        self.assertEqual(sorted(record), ["brief", "dirty", "gate", "head_sha", "results", "rules", "status", "ticket"])
        self.assertEqual(record["brief"], {"touches": ["src/a.py"], "verification": ""})
        self.assertEqual(record["rules"], ["R1"])
        bong_worktree.run_checks("42", "101", self.repo)
        plain = ["dirty", "gate", "head_sha", "results", "status", "ticket"]
        self.assertEqual(sorted(self._evidence("ticket-101-checks.json")), plain)

    def test_dirty_flag_is_false_when_check_creates_files_in_worktree(self) -> None:
        wt = self._ticket("101")
        self._write_config({"test": _py("open('made.txt', 'w').write('x')")})
        printed = self._printed(self._cli(["run-checks", "42", "101"]))
        self.assertEqual(printed["status"], "pass")
        self.assertIs(printed["dirty"], False)
        self.assertTrue((wt / "made.txt").exists())

    def test_null_check_value_is_skipped_and_non_object_checks_is_an_error(self) -> None:
        self._ticket("101")
        self._write_config({"format": None, "test": _py("import sys; sys.exit(0)")})
        printed = self._printed(self._cli(["run-checks", "42", "101"]))
        self.assertEqual([r["name"] for r in printed["results"]], ["test"])
        self._write_config(["test"])
        result = self._cli(["run-checks", "42", "101"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("checks must be an object", json.loads(result.stderr)["error"])

    def test_spec_run_with_unknown_only_name_creates_no_spec_worktree(self) -> None:
        self._write_config({"test": _py("import sys; sys.exit(0)")})
        result = self._cli(["run-checks", "42", "--spec", "--only", "bogus"])
        self.assertEqual(result.exit_code, 1)
        self.assertFalse(self._spec_wt().exists())

    def test_shell_syntax_is_not_interpreted(self) -> None:
        self._ticket("101")
        self._write_config({"test": "echo hi && exit 1"})
        printed = self._printed(self._cli(["run-checks", "42", "101"]))
        self.assertEqual(printed["status"], "pass")
        self.assertEqual(printed["results"][0]["exit"], 0)

    def test_non_utf8_output_is_recorded_not_a_crash(self) -> None:
        self._ticket("101")
        code = "import sys; sys.stdout.buffer.write(b'\\xff done\\n'); sys.exit(1)"
        self._write_config({"test": _py(code)})
        result = self._cli(["run-checks", "42", "101"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(self._printed(result)["results"][0]["tail"], ["� done"])

    def test_check_that_outlives_its_timeout_is_exit_124(self) -> None:
        self._ticket("101")
        self._write_config({"test": _py("import time; time.sleep(5)")}, timeout_s=1)
        result = self._cli(["run-checks", "42", "101"])
        self.assertEqual(result.exit_code, 1)
        printed = self._printed(result)
        self.assertEqual(printed["status"], "fail")
        self.assertEqual(printed["results"][0]["exit"], 124)
        self.assertEqual(printed["results"][0]["tail"], ["timed out after 1 seconds"])

    def test_spec_mode_runs_in_spec_worktree_and_writes_spec_evidence(self) -> None:
        spec_wt = self._spec_wt()
        self._write_config({"test": _cwd_is(spec_wt)})
        result = self._cli(["run-checks", "42", "--spec"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertTrue(spec_wt.is_dir())
        evidence = self._evidence("spec-42-checks.json")
        self.assertEqual(evidence["ticket"], "spec-42")
        self.assertEqual(evidence["status"], "pass")
        self.assertEqual(evidence["kind"], "final")
        self.assertEqual(evidence["head_sha"], self._git(spec_wt, "rev-parse", "HEAD").strip())
        self.assertEqual([r["name"] for r in evidence["results"]], ["test"])

    def test_spec_filtered_run_is_not_final_and_dirty_final_is_recorded(self) -> None:
        self._write_config({"test": _py("open('made.txt', 'w').write('x')"), "e2e": "true"})
        filtered = bong_worktree.run_checks("42", None, self.repo, spec=True, only=["e2e"])
        self.assertNotIn("kind", filtered)
        final = bong_worktree.run_checks("42", None, self.repo, spec=True)
        self.assertEqual(final["kind"], "final")
        self.assertIs(final["dirty"], True)

    def test_spec_final_marks_head_changed_during_checks_dirty(self) -> None:
        self._write_config({"test": "true"})
        wt = bong_worktree._ensure_spec_worktree(self.repo, "42", ".bong/config.json")
        before = self._git(wt, "rev-parse", "HEAD").strip()
        result = bong_worktree.run_checks(
            "42", None, self.repo, spec=True,
            extra_cmds=[shlex.join(["git", "commit", "--allow-empty", "-m", "changed during check"])],
        )
        self.assertEqual(result["head_sha"], before)
        self.assertNotEqual(self._git(wt, "rev-parse", "HEAD").strip(), before)
        self.assertIs(result["dirty"], True)

    def test_named_and_extra_commands_run_after_configured_checks_in_order(self) -> None:
        self._ticket("101")
        pass_cmd = _py("import sys; sys.exit(0)")
        self._write_config({"test": pass_cmd})
        result = bong_worktree.run_checks(
            "42", "101", self.repo, extra_cmds=[pass_cmd], named_cmds=[("rule:R3", pass_cmd)]
        )
        self.assertEqual([r["name"] for r in result["results"]], ["test", "rule:R3", "ticket"])
        self.assertEqual(result["status"], "pass")
        self.assertEqual(self._evidence("ticket-101-checks.json")["results"][1]["name"], "rule:R3")

    def test_exclude_skips_the_named_configured_check(self) -> None:
        self._ticket("101")
        self._write_config({"test": _py("import sys; sys.exit(0)"), "e2e": "false"})
        result = bong_worktree.run_checks("42", "101", self.repo, exclude=["e2e"])
        self.assertEqual(result["status"], "pass")
        self.assertEqual([r["name"] for r in result["results"]], ["test"])

    def test_cli_exclude_flag_skips_the_named_check(self) -> None:
        self._ticket("101")
        self._write_config({"test": _py("import sys; sys.exit(0)"), "e2e": "false"})
        printed = self._printed(self._cli(["run-checks", "42", "101", "--exclude", "e2e"]))
        self.assertEqual(printed["status"], "pass")
        self.assertEqual([r["name"] for r in printed["results"]], ["test"])

    def test_only_and_exclude_together_exclude_a_name_in_both(self) -> None:
        self._ticket("101")
        self._write_config({"test": _py("import sys; sys.exit(0)"), "lint": _py("import sys; sys.exit(0)"), "e2e": "false"})
        argv = ["run-checks", "42", "101", "--only", "test", "e2e", "--exclude", "e2e"]
        printed = self._printed(self._cli(argv))
        self.assertEqual(printed["status"], "pass")
        self.assertEqual([r["name"] for r in printed["results"]], ["test"])

    def test_exclude_does_not_drop_named_or_extra_commands(self) -> None:
        self._ticket("101")
        self._write_config({"e2e": "false"})
        pass_cmd = _py("import sys; sys.exit(0)")
        result = bong_worktree.run_checks(
            "42", "101", self.repo, exclude=["e2e"], extra_cmds=[pass_cmd], named_cmds=[("rule:R3", pass_cmd)]
        )
        self.assertEqual([r["name"] for r in result["results"]], ["rule:R3", "ticket"])
        self.assertEqual(result["status"], "pass")

    def test_spec_run_without_exclude_runs_e2e_and_fails(self) -> None:
        self._write_config({"test": _py("import sys; sys.exit(0)"), "e2e": "false"})
        result = self._cli(["run-checks", "42", "--spec"])
        self.assertEqual(result.exit_code, 1)
        printed = self._printed(result)
        self.assertEqual([(r["name"], r["exit"]) for r in printed["results"]], [("test", 0), ("e2e", 1)])

    def test_uncommitted_changes_set_dirty_without_failing_the_checks(self) -> None:
        wt = self._ticket("101")
        (wt / "scratch.txt").write_text("wip\n", encoding="utf-8")
        self._write_config({"test": _py("import sys; sys.exit(0)")})
        printed = self._printed(self._cli(["run-checks", "42", "101"]))
        self.assertEqual(printed["status"], "pass")
        self.assertIs(printed["dirty"], True)

    def test_missing_ticket_worktree_is_a_clear_error(self) -> None:
        self._write_config({"test": _py("import sys; sys.exit(0)")})
        result = self._cli(["run-checks", "42", "999"])
        self.assertEqual(result.exit_code, 1)
        error = json.loads(result.stderr)
        self.assertEqual(error["status"], "ticket_worktree_missing")
        self.assertIn("ticket-999", error["error"])
        self.assertFalse((self.repo / ".bong" / "handoffs").exists())

    def test_non_string_check_value_is_an_error_naming_the_check(self) -> None:
        self._ticket("101")
        self._write_config({"test": 5})
        result = self._cli(["run-checks", "42", "101"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("checks.test", json.loads(result.stderr)["error"])

    def test_ticket_id_and_spec_flag_are_mutually_exclusive(self) -> None:
        with self.assertRaises(ValueError):
            bong_worktree.run_checks("42", "101", self.repo, spec=True)
        with self.assertRaises(ValueError):
            bong_worktree.run_checks("42", None, self.repo)


class TestCheckTimeout(unittest.TestCase):
    def test_only_a_positive_int_overrides_the_default(self) -> None:
        def timeout(runtime: object) -> int:
            return bong_worktree._check_timeout_s({"runtime": runtime})

        self.assertEqual(timeout({"check_timeout_s": 5}), 5)
        for value in (0, -3, "5", True, 2.5, None):
            self.assertEqual(timeout({"check_timeout_s": value}), 1800, repr(value))
        self.assertEqual(timeout({}), 1800)
        self.assertEqual(bong_worktree._check_timeout_s({}), 1800)


class TestWorktreeSubcommands(_RepoTestCase):
    def test_prepare_spec_creates_the_branch_then_reports_it_existing(self) -> None:
        result = self._cli(["prepare-spec", "77", "--base", "main"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {"parent_id": "77", "branch": "bong/spec-77", "base": "main", "status": "created"},
        )
        self.assertTrue(self._branch_exists("bong/spec-77"))
        again = self._cli(["prepare-spec", "77"])
        self.assertEqual(json.loads(again.stdout), {"parent_id": "77", "branch": "bong/spec-77", "status": "existing"})

    def test_prepare_spec_with_an_unknown_base_is_a_json_error_and_creates_no_branch(self) -> None:
        result = self._cli(["prepare-spec", "78", "--base", "no-such-branch"])
        error = self.assert_json_error(result)
        self.assertIn("git branch bong/spec-78 no-such-branch", error)
        self.assertFalse(self._branch_exists("bong/spec-78"))

    def test_prepare_spec_uses_the_configured_origin_ref_from_a_feature_checkout(self) -> None:
        self._git(self.repo, "update-ref", "refs/remotes/origin/main", "main")
        self._git(self.repo, "switch", "-c", "feature")
        self._git(self.repo, "branch", "-d", "main")
        self._commit(self.repo, "feature.txt", "feature\n", "feature commit")

        result = self._cli(["prepare-spec", "78"])

        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["base"], "refs/remotes/origin/main")
        self.assertEqual(
            self._git(self.repo, "rev-parse", "bong/spec-78"),
            self._git(self.repo, "rev-parse", "refs/remotes/origin/main"),
        )
        self.assertEqual(self._branch(self.repo), "feature")

    def test_prepare_spec_prefers_the_configured_local_branch(self) -> None:
        self._git(self.repo, "update-ref", "refs/remotes/origin/main", "main~1")
        self._git(self.repo, "tag", "main", "main~1")
        self._git(self.repo, "switch", "-c", "feature")

        result = self._cli(["prepare-spec", "78"])

        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(
            self._git(self.repo, "rev-parse", "bong/spec-78"),
            self._git(self.repo, "rev-parse", "refs/heads/main"),
        )

    def test_prepare_spec_refuses_a_missing_configured_base(self) -> None:
        self._git(self.repo, "switch", "-c", "feature")
        self._git(self.repo, "branch", "-d", "main")

        error = self.assert_json_error(self._cli(["prepare-spec", "78"]))

        self.assertIn("Configured base 'main' is missing", error)
        self.assertFalse(self._branch_exists("bong/spec-78"))

    def test_prepare_spec_uses_current_checkout_without_a_configured_base(self) -> None:
        path = self.repo / ".bong" / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        del config["remote"]["branch"]
        path.write_text(json.dumps(config), encoding="utf-8")
        self._git(self.repo, "switch", "-c", "feature")
        self._commit(self.repo, "feature.txt", "feature\n", "feature commit")

        result = self._cli(["prepare-spec", "78"])

        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(self._git(self.repo, "rev-parse", "bong/spec-78"), self._git(self.repo, "rev-parse", "HEAD"))

    def test_create_ticket_adds_a_worktree_on_the_ticket_branch(self) -> None:
        result = self._cli(["create-ticket", "42", "601"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        wt = self.repo.resolve() / ".bong" / "worktrees" / "ticket-601"
        self.assertEqual(
            json.loads(result.stdout),
            {
                "parent_id": "42",
                "ticket_id": "601",
                "branch": "bong/ticket-601",
                "worktree_path": str(wt),
                "status": "created",
            },
        )
        self.assertTrue(wt.is_dir())
        self.assertTrue(self._branch_exists("bong/ticket-601"))

    def test_create_ticket_without_the_spec_branch_is_a_json_error(self) -> None:
        result = self._cli(["create-ticket", "99", "601"])
        self.assertEqual(
            self.assert_json_error(result),
            "Spec integration branch 'bong/spec-99' missing; run prepare-spec first.",
        )
        self.assertFalse(self._branch_exists("bong/ticket-601"))

    def test_verify_touches_passes_inside_touches_and_names_the_violation_outside(self) -> None:
        self._ticket("701")
        ok = self._cli(["verify-touches", "42", "701", "--touches", "src/**"])
        self.assertEqual(ok.exit_code, 0, ok.stderr)
        self.assertEqual(
            json.loads(ok.stdout),
            {
                "ticket_id": "701",
                "touches": ["src/**"],
                "changed_files": ["src/a.py"],
                "violations": [],
                "protected_violations": [],
                "status": "ok",
            },
        )
        bad = self._cli(["verify-touches", "42", "701", "--touches", "other/**"])
        self.assertEqual(
            self.assert_json_error(bad),
            "Ticket #701 changed outside declared Touches (other/**): src/a.py",
        )
        self.assertEqual(json.loads(bad.stderr)["status"], "fail")
        self.assertEqual(json.loads(bad.stderr)["violations"], ["src/a.py"])

    def test_merge_ticket_merges_into_the_spec_worktree_and_reports_it(self) -> None:
        self._ticket("101")
        result = self._cli(["merge-ticket", "42", "101"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {
                "parent_id": "42",
                "ticket_id": "101",
                "merged_branch": "bong/ticket-101",
                "target_branch": "bong/spec-42",
                "merge_cwd": str(self._spec_wt().resolve()),
                "status": "merged",
            },
        )
        self.assertEqual((self._spec_wt() / "src" / "a.py").read_text(encoding="utf-8"), "a = 1\n")

    def test_merge_ticket_conflict_is_a_json_error_with_the_conflicting_files(self) -> None:
        self._ticket("201", "shared.txt", "one\n")
        self._ticket("202", "shared.txt", "two\n")
        self.assertEqual(self._cli(["merge-ticket", "42", "201"]).exit_code, 0)
        result = self._cli(["merge-ticket", "42", "202"])
        error = self.assert_json_error(result)
        self.assertEqual(
            error.splitlines()[0],
            "Merge conflict merging bong/ticket-202 into bong/spec-42. Conflicting files: shared.txt",
        )
        payload = json.loads(result.stderr)
        self.assertEqual(payload["status"], "conflict")
        self.assertEqual(payload["conflict_files"], ["shared.txt"])

    def test_cleanup_removes_a_merged_ticket(self) -> None:
        wt = self._ticket("403")
        bong_worktree.merge_ticket("42", "403", self.repo)
        result = self._cli(["cleanup", "403", "--parent", "42"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {"ticket_id": "403", "worktree_removed": True, "branch_deleted": True},
        )
        self.assertFalse(wt.exists())
        self.assertFalse(self._branch_exists("bong/ticket-403"))

    def test_cleanup_of_an_unmerged_ticket_is_refused_until_force(self) -> None:
        wt = self._ticket("404", "wip.txt", "wip\n")
        refused = self._cli(["cleanup", "404", "--parent", "42"])
        self.assertTrue(
            self.assert_json_error(refused).startswith(
                "Could not delete branch bong/ticket-404: not merged into spec branch or HEAD (use --force)."
            )
        )
        self.assertEqual(json.loads(refused.stderr)["status"], "not_merged")
        self.assertTrue(wt.is_dir())
        forced = self._cli(["cleanup", "404", "--parent", "42", "--force"])
        self.assertEqual(forced.exit_code, 0, forced.stderr)
        self.assertEqual(
            json.loads(forced.stdout),
            {"ticket_id": "404", "worktree_removed": True, "branch_deleted": True},
        )
        self.assertFalse(wt.exists())

    def test_cleanup_spec_removes_a_clean_spec_worktree_and_keeps_its_branch(self) -> None:
        self._ticket("101")
        bong_worktree.merge_ticket("42", "101", self.repo)
        self.assertTrue(self._spec_wt().is_dir())
        result = self._cli(["cleanup-spec", "42"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"parent_id": "42", "spec_worktree_removed": True})
        self.assertFalse(self._spec_wt().exists())
        self.assertTrue(self._branch_exists("bong/spec-42"))

    def test_published_cleanup_keeps_a_moved_worktree_then_accepts_exact_head(self) -> None:
        self._ticket("101")
        bong_worktree.merge_ticket("42", "101", self.repo)
        wt = self._spec_wt()
        published = self._git(wt, "rev-parse", "HEAD").strip()
        self._git(wt, "commit", "--allow-empty", "-m", "later local change")
        newer = self._git(wt, "rev-parse", "HEAD").strip()
        refused = self._cli(["cleanup-spec", "42", "--expected-head", published])
        self.assertEqual(json.loads(refused.stderr)["status"], "head_moved")
        self.assertTrue(wt.is_dir())
        result = self._cli(["cleanup-spec", "42", "--expected-head", newer])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertTrue(self._branch_exists("bong/spec-42"))
        self.assertFalse(wt.exists())

    def test_published_cleanup_cannot_force_removal(self) -> None:
        self.assertNotEqual(self._cli(["cleanup-spec", "42", "--expected-head", "HEAD", "--force"]).exit_code, 0)

    def test_cleanup_spec_without_force_keeps_a_dirty_worktree_and_force_removes_it(self) -> None:
        self._git(self.repo, "worktree", "add", str(self._spec_wt()), "bong/spec-42")
        (self._spec_wt() / "scratch.txt").write_text("wip\n", encoding="utf-8")
        refused = self._cli(["cleanup-spec", "42"])
        self.assertIn("contains modified or untracked files", self.assert_json_error(refused))
        self.assertTrue(self._spec_wt().is_dir())
        forced = self._cli(["cleanup-spec", "42", "--force"])
        self.assertEqual(forced.exit_code, 0, forced.stderr)
        self.assertEqual(json.loads(forced.stdout), {"parent_id": "42", "spec_worktree_removed": True})
        self.assertFalse(self._spec_wt().exists())

    def test_cleanup_spec_with_no_spec_worktree_reports_nothing_removed(self) -> None:
        result = self._cli(["cleanup-spec", "42"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"parent_id": "42", "spec_worktree_removed": False})

    def test_missing_git_binary_is_a_json_error(self) -> None:
        missing = FileNotFoundError(errno.ENOENT, "No such file or directory", "git")
        with mock.patch.object(bong_worktree, "run_cmd", side_effect=missing):
            result = self._cli(["status"])
        self.assertEqual(self.assert_json_error(result), "[Errno 2] No such file or directory: 'git'")

    def test_run_checks_with_a_missing_config_file_is_a_json_error(self) -> None:
        missing = self.repo / "missing-config.json"
        result = self._cli(["--config", str(missing), "run-checks", "42", "--spec"])
        self.assertEqual(
            self.assert_json_error(result),
            f"Config not found at {missing}. Run setup-bong-skills first to create .bong/config.json.",
        )
        self.assertFalse(self._spec_wt().exists())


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


if __name__ == "__main__":
    unittest.main()
