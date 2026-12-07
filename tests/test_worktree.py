#!/usr/bin/env python3
"""Tests for bong_worktree: spec and ticket worktrees, touches and merge."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

# helpers puts the scripts directory on sys.path; import it before the scripts.
from helpers import run_cli
import bong_common
import bong_worktree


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


if __name__ == "__main__":
    unittest.main()
