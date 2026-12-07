#!/usr/bin/env python3
"""Tests for bong_herdr: agent arguments, advisor escalation and pane handling."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

# helpers puts the scripts directory on sys.path; import it before bong_herdr.
from helpers import SCRIPTS_DIR, run_cli
import bong_herdr

# Each child records one failure. slow_write widens the load-to-save window so a missing lock loses updates.
CHILD_CODE = textwrap.dedent(
    """
    import os
    import sys
    import time
    from pathlib import Path

    scripts_dir, repo, ready_path, go_path, index = sys.argv[1:6]
    sys.path.insert(0, scripts_dir)
    import bong_common
    import bong_herdr

    real_write = bong_common.save_json_atomic

    def slow_write(path, data):
        time.sleep(0.05)
        real_write(path, data)

    bong_common.save_json_atomic = slow_write
    open(ready_path, "w").close()
    while not os.path.exists(go_path):
        time.sleep(0.005)
    bong_herdr.record_failure({}, "21", f"fail {index}", repo_root=Path(repo))
    """
)


def _herdr_fake(calls: list[list[str]], options: dict) -> Callable[..., subprocess.CompletedProcess]:
    """Fake bong_herdr.run_cmd: records each command, answers like herdr, raises when check is set (as run_cmd does)."""

    def fake_run(cmd, cwd=None, input_text=None, check=True):
        calls.append(list(cmd))
        stdout = json.dumps({"result": {"pane": {"pane_id": "w1:p9"}, "agent": {"state": options["agent_state"]}}})
        stderr, code = "", 0
        if cmd[:3] == ["herdr", "agent", "start"] and options["start_fails"]:
            code, stderr = 1, "start boom"
        elif cmd[:3] == ["herdr", "pane", "close"] and options["close_fails"]:
            code, stderr = 1, "close boom"
        elif cmd[:3] == ["herdr", "agent", "read"]:
            stdout = "advisor reply"
        if check and code != 0:
            raise RuntimeError(f"Command failed ({code}): {' '.join(cmd)}\n{stderr}")
        return subprocess.CompletedProcess(cmd, code, stdout=stdout, stderr=stderr)

    return fake_run


class _HerdrRepo(unittest.TestCase):
    """Temporary repo root. Every herdr command goes to the fake; HERDR_ENV=1 is set for spawn checks."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="bong-herdr-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / ".bong").mkdir()
        self.log_file = self.root / "fail.log"
        self.log_file.write_text("pytest assertion failed", encoding="utf-8")
        self.calls: list[list[str]] = []
        self.herdr = {"agent_state": "idle", "start_fails": False, "close_fails": False}
        patchers = [
            mock.patch.dict(os.environ, {"HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p1"}),
            mock.patch.object(bong_herdr, "run_cmd", side_effect=_herdr_fake(self.calls, self.herdr)),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def config(self, mode: str = "herdr") -> dict:
        return {
            "runtime": {"mode": mode},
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

    def record_failures(self, cfg: dict, count: int) -> None:
        for i in range(1, count + 1):
            bong_herdr.record_failure(cfg, "21", f"fail {i}", repo_root=self.root)

    def state(self) -> dict:
        return bong_herdr.load_state(self.root / ".bong" / "state.json")

    def write_state(self, data: dict) -> None:
        (self.root / ".bong" / "state.json").write_text(json.dumps(data), encoding="utf-8")


class TestEscalateKeepsAdvisorPane(_HerdrRepo):
    def test_escalate_in_herdr_mode_keeps_advisor_pane_record(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        result = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(result["status"], "escalated")
        self.assertIn("advisor", self.state()["panes"])
        self.assertEqual(self.state()["panes"]["advisor"]["pane_id"], "w1:p9")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_consultations"], 1)


class TestAdvisorConsultationCounter(_HerdrRepo):
    def test_blocked_ask_does_not_count_and_answered_ask_counts_once(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["agent_state"] = "blocked"
        blocked = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_consultations"], 0)

        self.herdr["agent_state"] = "idle"
        answered = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(answered["status"], "escalated")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_consultations"], 1)


class TestSpawnAndStopPanes(_HerdrRepo):
    def test_failed_agent_start_closes_the_new_pane(self) -> None:
        self.herdr["start_fails"] = True
        with self.assertRaisesRegex(RuntimeError, r"pane w1:p9 closed: yes"):
            bong_herdr.spawn_agent_pane(self.config(), "worker", name="worker-1", repo_root=self.root)
        self.assertIn(["herdr", "pane", "close", "w1:p9"], self.calls)
        self.assertNotIn("worker-1", self.state()["panes"])

    def test_failed_close_after_failed_start_is_reported(self) -> None:
        self.herdr["start_fails"] = True
        self.herdr["close_fails"] = True
        with self.assertRaisesRegex(RuntimeError, r"pane w1:p9 closed: no"):
            bong_herdr.spawn_agent_pane(self.config(), "worker", name="worker-1", repo_root=self.root)
        self.assertIn(["herdr", "pane", "close", "w1:p9"], self.calls)

    def seed_worker_pane(self) -> None:
        self.write_state(
            {
                "panes": {
                    "worker-1": {"pane_id": "w1:p2", "role": "worker", "kind": "codex", "model": "", "effort": "", "cwd": str(self.root)}
                },
                "tickets": {},
            }
        )

    def test_stop_keeps_record_when_pane_close_fails(self) -> None:
        self.seed_worker_pane()
        self.herdr["close_fails"] = True
        result = bong_herdr.stop_panes(name="worker-1", repo_root=self.root)
        self.assertEqual(result["closed"], [])
        self.assertEqual(result["failed"][0]["pane_id"], "w1:p2")
        self.assertEqual(self.state()["panes"]["worker-1"]["pane_id"], "w1:p2")

    def test_stop_drops_record_when_pane_close_succeeds(self) -> None:
        self.seed_worker_pane()
        result = bong_herdr.stop_panes(name="worker-1", repo_root=self.root)
        self.assertEqual(result["closed"], [{"agent": "worker-1", "pane_id": "w1:p2"}])
        self.assertNotIn("worker-1", self.state()["panes"])


class TestFailureHistory(_HerdrRepo):
    def test_seven_failures_keep_the_five_newest_reasons_in_order(self) -> None:
        self.record_failures(self.config(mode="subagents"), 7)
        record = self.state()["tickets"]["21"]
        self.assertEqual(record["consecutive_failures"], 7)
        self.assertEqual(len(record["history"]), 5)
        self.assertEqual(
            [item["reason"] for item in record["history"]],
            ["fail 3", "fail 4", "fail 5", "fail 6", "fail 7"],
        )

    def test_ticket_record_without_history_loads_as_empty_list(self) -> None:
        self.write_state(
            {
                "panes": {},
                "tickets": {"21": {"consecutive_failures": 2, "advisor_consultations": 0, "post_advisor_failures": 0}},
            }
        )
        result = bong_herdr.record_failure(self.config(mode="subagents"), "21", "fail 3", repo_root=self.root)
        self.assertEqual(result["consecutive_failures"], 3)
        self.assertEqual([item["reason"] for item in self.state()["tickets"]["21"]["history"]], ["fail 3"])


class TestAdvisorEnabledDefault(_HerdrRepo):
    def test_missing_enabled_key_is_disabled_at_every_call_site(self) -> None:
        cfg = self.config()
        del cfg["roles"]["advisor"]["enabled"]
        self.record_failures(cfg, 3)
        result = bong_herdr.record_failure(cfg, "21", "fail 4", repo_root=self.root)
        self.assertFalse(result["advisor_enabled"])
        self.assertFalse(result["advisor_required"])
        self.assertTrue(result["human_escalation_required"])
        with self.assertRaisesRegex(RuntimeError, "Advisor role is disabled"):
            bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        with self.assertRaisesRegex(RuntimeError, "Advisor role is disabled"):
            bong_herdr.spawn_agent_pane(cfg, "advisor", repo_root=self.root)
        self.assertEqual(self.calls, [["herdr", "status"]])


class TestCliOutput(_HerdrRepo):
    def test_output_is_compact_and_pretty_flag_indents(self) -> None:
        config_path = self.root / ".bong" / "config.json"
        config_path.write_text(json.dumps(self.config(mode="subagents")), encoding="utf-8")
        common = ["--config", str(config_path), "--state", str(self.root / ".bong" / "state.json")]
        compact = run_cli(bong_herdr, [*common, "record-failure", "21", "--reason", "boom"])
        self.assertEqual(compact.exit_code, 0)
        self.assertEqual(compact.stdout.count("\n"), 1)
        self.assertEqual(json.loads(compact.stdout)["consecutive_failures"], 1)
        pretty = run_cli(bong_herdr, ["--pretty", *common, "status"])
        self.assertEqual(pretty.exit_code, 0)
        self.assertIn('\n  "tickets": {', pretty.stdout)
        self.assertEqual(json.loads(pretty.stdout)["tickets"]["21"]["consecutive_failures"], 1)


class TestParallelRecordFailure(_HerdrRepo):
    def test_eight_parallel_record_failures_count_every_failure(self) -> None:
        go_path = self.root / "go"
        ready = [self.root / f"ready-{i}" for i in range(8)]
        procs: list[subprocess.Popen[str]] = []
        outputs: list[tuple[str, str]] = []
        try:
            for i, ready_path in enumerate(ready):
                procs.append(
                    subprocess.Popen(
                        [sys.executable, "-c", CHILD_CODE, str(SCRIPTS_DIR), str(self.root), str(ready_path), str(go_path), str(i)],
                        cwd=str(self.root),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                    )
                )
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and not all(path.exists() for path in ready):
                if any(proc.poll() is not None for proc in procs):
                    break
                time.sleep(0.01)
            go_path.touch()
            outputs = [proc.communicate(timeout=60) for proc in procs]
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
        for proc, (_, err) in zip(procs, outputs):
            self.assertEqual(proc.returncode, 0, err)
        record = self.state()["tickets"]["21"]
        self.assertEqual(record["consecutive_failures"], 8)
        self.assertEqual(len(record["history"]), 5)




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
