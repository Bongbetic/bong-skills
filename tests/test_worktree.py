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


if __name__ == "__main__":
    unittest.main()
