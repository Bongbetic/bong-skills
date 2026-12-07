#!/usr/bin/env python3
"""Standard-library test suite for bong-skills scripts and repository structure."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "skills" / "setup-bong-skills" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bong_common  # noqa: E402
import bong_herdr  # noqa: E402
import bong_tracker  # noqa: E402
import bong_worktree  # noqa: E402


SAMPLE_PLAN = """# Build Auth & Billing

## Goal
Ship auth and billing vertical slices.

## Tickets

### Ticket T1: Shared Error Types
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: src/shared/errors.py, tests/test_errors.py
- Verification: pytest tests/test_errors.py

**Scope**
- Shared error classes

**Acceptance Criteria**
- [ ] Errors carry cause and ID

### Ticket T2: Auth Service
- Labels: ticket, ready-for-agent
- Blocked by: T1
- Touches: src/auth/**, tests/auth/**
- Verification: pytest tests/auth/

**Scope**
- Auth login flow

**Acceptance Criteria**
- [ ] Login validates input

### Ticket T3: Billing Service
- Labels: ticket, ready-for-agent
- Blocked by: T1
- Touches: src/billing/**, tests/billing/**
- Verification: pytest tests/billing/

**Scope**
- Billing invoices

**Acceptance Criteria**
- [ ] Invoice totals exact
"""


class TestCommonAndConflicts(unittest.TestCase):
    def test_normalize_remote_url_variants(self) -> None:
        expected = "github.com/bongbetic/bong-skills"
        self.assertEqual(
            bong_common.normalize_remote_url("https://github.com/Bongbetic/bong-skills.git"),
            expected,
        )
        self.assertEqual(
            bong_common.normalize_remote_url("git@github.com:Bongbetic/bong-skills.git"),
            expected,
        )
        self.assertEqual(
            bong_common.normalize_remote_url("ssh://git@github.com/Bongbetic/bong-skills/"),
            expected,
        )

    def test_paths_conflict_matrix(self) -> None:
        self.assertFalse(bong_common.paths_conflict(["src/auth/**"], ["src/billing/**"]))
        self.assertFalse(bong_common.paths_conflict(["src/a.py"], ["src/b.py"]))
        self.assertTrue(bong_common.paths_conflict(["src/auth/**"], ["src/auth/login.py"]))
        self.assertTrue(bong_common.paths_conflict(["src/**/*.ts"], ["src/api/user.ts"]))
        self.assertTrue(bong_common.paths_conflict(["package.json"], ["package-lock.json"]))
        self.assertTrue(bong_common.paths_conflict(["migrations/001.sql"], ["migrations/002.sql"]))
        self.assertFalse(bong_common.paths_conflict(["package.json"], ["pyproject.toml"]))
        self.assertTrue(bong_common.paths_conflict([], ["src/a.py"]))


class TestTrackerLogic(unittest.TestCase):
    def _config(self, platform: str = "github") -> dict:
        cli = {"github": "gh", "gitea": "gt", "gitlab": "glab"}[platform]
        return {
            "remote": {
                "platform": platform,
                "cli": cli,
                "repo": "Bongbetic/demo",
                "url": "https://github.com/Bongbetic/demo.git",
                "branch": "main",
            },
            "runtime": {"max_parallel_workers": 2},
        }

    def test_verify_remote_lock_mismatch_raises(self) -> None:
        cfg = self._config("github")
        fake_proc = subprocess.CompletedProcess([], 0, stdout="https://github.com/Bongbetic/other.git\n", stderr="")
        with mock.patch.object(bong_tracker, "run_cmd", return_value=fake_proc):
            with self.assertRaises(RuntimeError):
                bong_tracker.verify_remote_lock(cfg)

    def test_parse_and_topo_sort_detects_cycle(self) -> None:
        parsed = bong_tracker.parse_plan_markdown(SAMPLE_PLAN)
        self.assertEqual(parsed["title"], "Build Auth & Billing")
        self.assertEqual(len(parsed["tickets"]), 3)
        ordered = bong_tracker.topological_sort_tickets(parsed["tickets"])
        self.assertEqual([t["id"] for t in ordered], ["T1", "T2", "T3"])

        cyclic = [
            {"id": "A", "blocked_by": ["B"]},
            {"id": "B", "blocked_by": ["A"]},
        ]
        with self.assertRaises(ValueError):
            bong_tracker.topological_sort_tickets(cyclic)

    def test_build_create_issue_cmd_gt_and_gh(self) -> None:
        gt_cmd, _ = bong_tracker.build_create_issue_cmd(
            "gitea", "gt", "Bongbetic/demo", "[T2] Auth", ["ticket", "ready-for-agent"], blocked_by_nums=[10]
        )
        self.assertIn("--no-input", gt_cmd)
        self.assertIn("--blocked-by", gt_cmd)
        self.assertIn("10", gt_cmd)
        self.assertIn("--json", gt_cmd)

        gh_cmd, _ = bong_tracker.build_create_issue_cmd(
            "github", "gh", "Bongbetic/demo", "[T2] Auth", ["ticket"], parent_num=9, blocked_by_nums=[10]
        )
        self.assertIn("--parent", gh_cmd)
        self.assertIn("9", gh_cmd)
        self.assertIn("--blocked-by", gh_cmd)

    def test_publish_plan_is_crash_safe_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan_file = root / "plan.md"
            plan_file.write_text(SAMPLE_PLAN, encoding="utf-8")
            cfg = self._config("gitea")

            created_counter = {"n": 99}

            def fake_run(cmd, cwd=None, input_text=None, check=True):
                if cmd[:3] == ["git", "remote", "get-url"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/Bongbetic/demo.git\n", stderr="")
                created_counter["n"] += 1
                num = created_counter["n"]
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"number": num, "url": f"http://x/{num}"}), stderr="")

            with mock.patch.object(bong_tracker, "run_cmd", side_effect=fake_run):
                first = bong_tracker.publish_plan(plan_file, cfg, root)
                self.assertEqual(first["parent_issue"], 100)
                self.assertEqual([t["issue_number"] for t in first["tickets"]], [101, 102, 103])

                # Second run must reuse persisted markers and create zero duplicates.
                second = bong_tracker.publish_plan(plan_file, cfg, root)
                self.assertFalse(second["parent_created"])
                self.assertTrue(all(t["status"] == "existing" for t in second["tickets"]))

    def test_compute_ready_wave_respects_blockers_conflicts_and_human(self) -> None:
        all_issues = [
            {"number": 10, "title": "Spec", "state": "open", "labels": [{"name": "spec"}], "body": ""},
            {
                "number": 11,
                "title": "HITL key",
                "state": "open",
                "labels": [{"name": "ticket"}, {"name": "needs-human"}],
                "body": "Parent: #10\nBlocked by: none\nTouches: .env",
            },
            {
                "number": 12,
                "title": "Auth API",
                "state": "open",
                "labels": [{"name": "ticket"}, {"name": "ready-for-agent"}],
                "body": "Parent: #10\nBlocked by: none\nTouches: src/auth/**",
            },
            {
                "number": 13,
                "title": "Auth Tests",
                "state": "open",
                "labels": [{"name": "ticket"}, {"name": "ready-for-agent"}],
                "body": "Parent: #10\nBlocked by: none\nTouches: src/auth/login.py",
            },
            {
                "number": 14,
                "title": "Billing API",
                "state": "open",
                "labels": [{"name": "ticket"}, {"name": "ready-for-agent"}],
                "body": "Parent: #10\nBlocked by: none\nTouches: src/billing/**",
            },
            {
                "number": 15,
                "title": "Deploy Secret Step",
                "state": "open",
                "labels": [{"name": "ticket"}, {"name": "ready-for-agent"}],
                "body": "Parent: #10\nBlocked by: #11\nTouches: deploy/**",
            },
        ]
        res = bong_tracker.compute_ready_wave(all_issues, parent_id=10, max_workers=3)
        self.assertEqual([t["number"] for t in res["wave"]], [12, 14])
        self.assertEqual([t["number"] for t in res["deferred_conflicts"]], [13])
        self.assertEqual([t["number"] for t in res["needs_human"]], [11])
        self.assertEqual(res["waiting_on_blockers"][0]["blocked_by_human"], [11])

    def test_ticket_close_requires_verified_flag(self) -> None:
        with self.assertRaises(ValueError):
            bong_tracker.ticket_close(self._config(), Path("."), "12", verified=False)


class TestHerdrAndAdvisorEscalation(unittest.TestCase):
    def _config(self) -> dict:
        return {
            "runtime": {"mode": "herdr"},
            "roles": {
                "worker": {"agent": "codex", "model": "gpt-5.4", "effort": "medium", "extra_args": []},
                "advisor": {
                    "enabled": True,
                    "agent": "claude",
                    "model": "claude-opus-4-6",
                    "effort": "max",
                    "trigger_after_failures": 3,
                    "max_post_advisor_retries": 2,
                    "extra_args": [],
                },
            },
        }

    def test_build_agent_args_adapters(self) -> None:
        self.assertEqual(
            bong_herdr.build_agent_args("claude", "claude-opus-4-6", "max"),
            ["--model", "claude-opus-4-6", "--effort", "max"],
        )
        self.assertEqual(
            bong_herdr.build_agent_args("codex", "gpt-5.4", "medium"),
            ["-m", "gpt-5.4", "-c", "model_reasoning_effort=medium"],
        )
        self.assertEqual(
            bong_herdr.build_agent_args("opencode", "sonnet-4", None, ["--verbose"]),
            ["-m", "sonnet-4", "--verbose"],
        )

    def test_failure_escalation_threshold_and_retry_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = self._config()
            cfg["runtime"]["mode"] = "subagents"
            log_file = root / "fail.log"
            log_file.write_text("pytest assertion failed", encoding="utf-8")

            for i in range(1, 4):
                r = bong_herdr.record_failure(cfg, "21", f"fail {i}", repo_root=root)
                self.assertFalse(r["advisor_required"])
                self.assertFalse(r["human_escalation_required"])

            # 4th consecutive failure triggers >3 Advisor threshold.
            r4 = bong_herdr.record_failure(cfg, "21", "fail 4", repo_root=root)
            self.assertTrue(r4["advisor_required"])

            esc = bong_herdr.escalate_to_advisor(cfg, "21", log_file, repo_root=root)
            self.assertEqual(esc["status"], "brief_ready")

            # Post-advisor retries: 1st allowed, 2nd hits human escalation cap.
            p1 = bong_herdr.record_failure(cfg, "21", "post 1", repo_root=root)
            self.assertFalse(p1["human_escalation_required"])
            p2 = bong_herdr.record_failure(cfg, "21", "post 2", repo_root=root)
            self.assertTrue(p2["human_escalation_required"])

            rst = bong_herdr.reset_failures("21", repo_root=root)
            self.assertTrue(rst["reset"])
            self.assertTrue(rst["had_history"])

    def test_herdr_spawn_reuse_and_blocked_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = self._config()

            def fake_run(cmd, cwd=None, input_text=None, check=True):
                if cmd[:2] == ["herdr", "status"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="running", stderr="")
                if cmd[:3] == ["herdr", "pane", "layout"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"result": {"cols": 160, "rows": 40}}), stderr="")
                if cmd[:3] == ["herdr", "pane", "split"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"result": {"pane": {"pane_id": "w1:p2"}}}), stderr="")
                if cmd[:3] == ["herdr", "agent", "start"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"ok": True}), stderr="")
                if cmd[:3] == ["herdr", "agent", "get"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"result": {"agent": {"state": "blocked"}}}), stderr="")
                if cmd[:3] == ["herdr", "agent", "read"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="Approve tool?", stderr="")
                raise AssertionError(f"Unexpected cmd: {cmd}")

            with mock.patch.dict(os.environ, {"HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p1"}):
                with mock.patch.object(bong_herdr, "run_cmd", side_effect=fake_run):
                    sp = bong_herdr.spawn_agent_pane(cfg, "worker", name="worker-1", repo_root=root)
                    self.assertEqual(sp["status"], "spawned")
                    self.assertEqual(sp["pane_id"], "w1:p2")

                    reused = bong_herdr.spawn_agent_pane(cfg, "worker", name="worker-1", repo_root=root)
                    self.assertEqual(reused["status"], "reused")

                    asked = bong_herdr.ask_agent_pane("worker-1", "hi", repo_root=root)
                    self.assertEqual(asked["status"], "blocked")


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


class TestRepoSkillPackaging(unittest.TestCase):
    def test_all_skills_have_valid_frontmatter_and_symlinks(self) -> None:
        skills_dir = REPO_ROOT / "skills"
        found = sorted(p.name for p in skills_dir.iterdir() if p.is_dir())
        expected = [
            "bong-orchestrate",
            "bong-plan",
            "bong-prototype",
            "bong-review",
            "bong-triage",
            "setup-bong-skills",
        ]
        self.assertEqual(found, expected)

        for name in expected:
            skill_md = skills_dir / name / "SKILL.md"
            self.assertTrue(skill_md.exists(), f"Missing {skill_md}")
            text = skill_md.read_text(encoding="utf-8")
            m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
            self.assertIsNotNone(m, f"Missing YAML frontmatter in {skill_md}")
            fm = m.group(1)  # type: ignore[union-attr]
            self.assertIsNotNone(re.search(rf"^name:\s*{re.escape(name)}\s*$", fm, re.MULTILINE))
            self.assertIn("description:", fm)

        self.assertEqual((REPO_ROOT / "CLAUDE.md").resolve(), (REPO_ROOT / "AGENTS.md").resolve())
        self.assertEqual((REPO_ROOT / ".claude" / "skills").resolve(), skills_dir.resolve())


if __name__ == "__main__":
    unittest.main()
