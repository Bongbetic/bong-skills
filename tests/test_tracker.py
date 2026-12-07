#!/usr/bin/env python3
"""Tests for bong_tracker: plan parsing, publishing, ready wave and ticket close."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# helpers puts the scripts directory on sys.path; import it before bong_tracker.
from helpers import run_cli
import bong_tracker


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


class TestTrackerCli(unittest.TestCase):
    def test_cli_help_exits_zero(self) -> None:
        result = run_cli(bong_tracker, ["--help"])
        self.assertEqual(result.exit_code, 0)


if __name__ == "__main__":
    unittest.main()
