#!/usr/bin/env python3
"""Tests for bong_herdr: agent arguments, advisor escalation and pane handling."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# helpers puts the scripts directory on sys.path; import it before bong_herdr.
from helpers import run_cli
import bong_herdr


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


class TestHerdrCli(unittest.TestCase):
    def test_cli_help_exits_zero(self) -> None:
        result = run_cli(bong_herdr, ["--help"])
        self.assertEqual(result.exit_code, 0)


if __name__ == "__main__":
    unittest.main()
