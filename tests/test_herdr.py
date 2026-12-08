#!/usr/bin/env python3
"""Tests for bong_herdr: agent arguments, advisor escalation and pane handling."""

from __future__ import annotations

import errno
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
from helpers import SCRIPTS_DIR, CliResult, run_cli
import bong_common
import bong_herdr

# Shape assumed from the help text ("A caller timeout that expires first returns timeout"); not verified against a live agent.
PROMPT_TIMEOUT_STDERR = "Error: timeout: agent did not settle within the requested time"
PROMPT_STALLED_STDERR = "Error: agent_prompt_stalled: no working state observed within 5000ms"
READ_TAIL_CALL = ["herdr", "agent", "read", "worker-1", "--source", "recent-unwrapped", "--lines", "40"]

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
        agent = {
            "agent_status": options["agent_state"],
            "pane_id": options.get("agent_pane_id", "w1:p9"),
            "terminal_id": options.get("terminal_id", "term_9"),
        }
        pane = {"pane_id": "w1:p9", "terminal_id": options.get("pane_terminal_id", "term_9")}
        stdout = json.dumps({"result": {"pane": pane, "agent": agent}})
        stderr, code = "", 0
        if cmd[:3] == ["herdr", "agent", "start"] and options["start_fails"]:
            code, stderr = 1, "start boom"
        elif cmd[:3] == ["herdr", "agent", "prompt"] and options["prompt_fail"]:
            code, stderr = options["prompt_fail"]
        elif cmd[:3] == ["herdr", "pane", "close"] and options["close_fails"]:
            code, stderr = 1, "close boom"
        elif cmd[:3] == ["herdr", "agent", "read"]:
            stdout = "advisor reply"
            if options.get("read_fails"):
                code, stderr = 1, "read boom"
        elif cmd[:3] == ["herdr", "pane", "split"] and options.get("split_fails"):
            code, stderr = 1, "split boom"
        elif cmd[:3] == ["herdr", "agent", "get"] and options.get("get_fails"):
            code, stderr = 1, "get boom"
        elif cmd[:3] == ["herdr", "agent", "get"] and options.get("agent_missing"):
            code, stderr = 1, json.dumps({"error": {"code": "agent_not_found"}})
        elif cmd[:3] in (["herdr", "pane", "get"], ["herdr", "pane", "close"]) and options.get("pane_missing"):
            code, stderr = 1, json.dumps({"error": {"code": "pane_not_found"}})
        if cmd[:3] == ["herdr", "agent", "prompt"] and options.get("state_after_prompt"):
            options["agent_state"] = options["state_after_prompt"]
            if callback := options.get("on_prompt"):
                callback()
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
        self.herdr = {"agent_state": "idle", "start_fails": False, "close_fails": False, "prompt_fail": None}
        patchers = [
            mock.patch.dict(os.environ, {"HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p1"}),
            mock.patch.object(bong_herdr, "run_cmd", side_effect=_herdr_fake(self.calls, self.herdr)),
            # Harness binaries count as installed unless a test says otherwise (self.on_path).
            mock.patch.object(bong_common, "harness_on_path", side_effect=lambda binary: binary in self.on_path),
        ]
        self.on_path = {"claude", "codex", "opencode", "gemini"}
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

    def run_main(self, cfg: dict, *args: str) -> CliResult:
        """Run the CLI with cfg written as the config file and state kept in the temporary repo."""
        config_path = self.root / ".bong" / "config.json"
        config_path.write_text(json.dumps(cfg), encoding="utf-8")
        common = ["--config", str(config_path), "--state", str(self.root / ".bong" / "state.json")]
        return run_cli(bong_herdr, [*common, *args])

    def without_herdr_env(self) -> None:
        os.environ.pop("HERDR_ENV", None)  # Undone by the patch.dict in setUp.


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
    def test_ambiguous_worker_start_retains_pane_for_reconnect(self) -> None:
        self.herdr["start_fails"] = True
        with self.assertRaisesRegex(RuntimeError, r"Could not confirm start.*pane w1:p9"):
            bong_herdr.spawn_agent_pane(self.config(), "worker", name="worker-1", repo_root=self.root)
        self.assertNotIn(["herdr", "pane", "close", "w1:p9"], self.calls)
        self.assertEqual(self.state()["panes"]["worker-1"]["pane_id"], "w1:p9")
        self.calls.clear()
        self.herdr["agent_state"] = "working"
        recovered = bong_herdr.spawn_agent_pane(self.config(), "worker", name="worker-1", repo_root=self.root)
        self.assertEqual((recovered["status"], recovered["lifecycle"]), ("reused", "working"))
        self.assertEqual(self.calls, [["herdr", "status"], ["herdr", "agent", "get", "worker-1"]])

    def test_failed_close_after_failed_start_is_reported(self) -> None:
        self.herdr["start_fails"] = True
        self.herdr["close_fails"] = True
        with self.assertRaisesRegex(RuntimeError, r"pane w1:p9 closed: no"):
            bong_herdr.spawn_agent_pane(self.config(), "advisor", repo_root=self.root)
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

    def test_integer_ticket_id_shares_the_digit_string_record(self) -> None:
        cfg = self.config(mode="subagents")
        bong_herdr.record_failure(cfg, 21, "fail 1", repo_root=self.root)
        result = bong_herdr.record_failure(cfg, "21", "fail 2", repo_root=self.root)
        self.assertEqual(result["ticket_id"], "21")
        self.assertEqual(result["consecutive_failures"], 2)
        self.assertEqual(sorted(self.state()["tickets"]), ["21"])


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

    def test_build_agent_args_never_guesses_flags_for_an_unknown_harness(self) -> None:
        self.assertEqual(bong_herdr.build_agent_args("gemini", "", None, ["--yolo"]), ["--yolo"])
        with self.assertRaisesRegex(ValueError, "harness 'gemini' has no verified flag mapping for model"):
            bong_herdr.build_agent_args("gemini", "gemini-3")
        self.assertEqual(bong_herdr.build_agent_args("opencode", None, "high"), [])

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
                    return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"result": {"agent": {"state": "blocked", "pane_id": "w1:p2"}}}), stderr="")
                if cmd[:3] == ["herdr", "agent", "read"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="Approve tool?", stderr="")
                raise AssertionError(f"Unexpected cmd: {cmd}")

            with mock.patch.dict(os.environ, {"HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p1"}), \
                    mock.patch.object(bong_common, "harness_on_path", return_value=True):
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


class TestAskTimeout(_HerdrRepo):
    def test_prompt_timeout_gives_timeout_status_with_tail_and_exit_zero(self) -> None:
        self.herdr["prompt_fail"] = (1, PROMPT_TIMEOUT_STDERR)
        result = self.run_main(self.config(), "ask", "worker-1", "--prompt", "hi", "--timeout", "1000")
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["status"], "timeout")
        self.assertEqual(out["tail"], "advisor reply")
        self.assertEqual(out["timeout_ms_used"], 1000)
        self.assertIn(READ_TAIL_CALL, self.calls)

    def test_other_prompt_failure_stays_an_error(self) -> None:
        self.herdr["prompt_fail"] = (1, PROMPT_STALLED_STDERR)
        result = self.run_main(self.config(), "ask", "worker-1", "--prompt", "hi")
        self.assertEqual(result.exit_code, 1)
        self.assertIn("agent_prompt_stalled", json.loads(result.stderr)["error"])
        self.assertNotIn(READ_TAIL_CALL, self.calls)


class TestWorkerTimeoutDefault(_HerdrRepo):
    def test_ask_without_timeout_passes_configured_worker_timeout(self) -> None:
        cfg = self.config()
        cfg["runtime"]["worker_timeout_ms"] = 900000
        result = self.run_main(cfg, "ask", "worker-1", "--prompt", "hi")
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertIn(["herdr", "agent", "prompt", "worker-1", "hi", "--wait", "--timeout", "900000"], self.calls)

    def test_ask_timeout_flag_overrides_configured_value(self) -> None:
        cfg = self.config()
        cfg["runtime"]["worker_timeout_ms"] = 900000
        self.run_main(cfg, "ask", "worker-1", "--prompt", "hi", "--timeout", "1000")
        self.assertIn(["herdr", "agent", "prompt", "worker-1", "hi", "--wait", "--timeout", "1000"], self.calls)

    def test_ask_without_configured_value_passes_default(self) -> None:
        result = self.run_main(self.config(), "ask", "worker-1", "--prompt", "hi")
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertIn(["herdr", "agent", "prompt", "worker-1", "hi", "--wait", "--timeout", "1800000"], self.calls)

    def test_escalate_without_timeout_passes_configured_worker_timeout(self) -> None:
        cfg = self.config()
        cfg["runtime"]["worker_timeout_ms"] = 900000
        self.record_failures(cfg, 4)
        bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        prompt_cmds = [c for c in self.calls if c[:3] == ["herdr", "agent", "prompt"]]
        self.assertEqual(prompt_cmds[0][-2:], ["--timeout", "900000"])

    def test_invalid_worker_timeout_names_the_key_and_value(self) -> None:
        with self.assertRaisesRegex(ValueError, r"runtime\.worker_timeout_ms must be an integer >= 1 \(got 'soon'\)"):
            bong_herdr.worker_timeout_ms({"runtime": {"worker_timeout_ms": "soon"}})


class TestEscalateTimeout(_HerdrRepo):
    def test_timeout_during_escalate_returns_timeout_and_keeps_counter(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["prompt_fail"] = (1, PROMPT_TIMEOUT_STDERR)
        result = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(result["status"], "timeout")
        self.assertEqual(result["response"]["tail"], "advisor reply")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_consultations"], 0)


class TestCheckRuntimeMode(_HerdrRepo):
    def test_check_in_subagents_mode_needs_no_herdr(self) -> None:
        self.without_herdr_env()
        result = self.run_main(self.config(mode="subagents"), "check")
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        runtime = out.pop("runtime")
        self.assertEqual(out, {"status": "ok", "herdr": "not required", "mode": "subagents"})
        self.assertEqual((runtime["mode"], runtime["role_settings_applied"]), ("subagents", False))
        self.assertEqual(runtime["roles"]["worker"]["runs_on"], "host")
        self.assertEqual(self.calls, [])

    def test_check_in_single_mode_needs_no_herdr(self) -> None:
        self.without_herdr_env()
        result = self.run_main(self.config(mode="single"), "check")
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out.pop("runtime")["mode"], "single")
        self.assertEqual(out, {"status": "ok", "herdr": "not required", "mode": "single"})
        self.assertEqual(self.calls, [])

    def test_check_in_herdr_mode_shows_the_flags_spawn_would_pass(self) -> None:
        result = self.run_main(self.config(), "check")
        self.assertEqual(result.exit_code, 0, result.stderr)
        worker = json.loads(result.stdout)["runtime"]["roles"]["worker"]
        self.assertEqual(worker["flags"], ["-m", "gpt-5.4", "-c", "model_reasoning_effort=medium"])

    def test_check_in_herdr_mode_still_requires_herdr_env(self) -> None:
        self.without_herdr_env()
        result = self.run_main(self.config(mode="herdr"), "check")
        self.assertEqual(result.exit_code, 1)
        self.assertIn("HERDR_ENV", json.loads(result.stderr)["error"])
        self.assertEqual(self.calls, [])

    def test_unknown_runtime_mode_is_a_clear_error(self) -> None:
        result = self.run_main(self.config(mode="bogus"), "check")
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(
            json.loads(result.stderr)["error"],
            "runtime.mode must be one of herdr, subagents, single (got 'bogus')",
        )
        self.assertEqual(self.calls, [])


class TestRuntimeModeNames(_HerdrRepo):
    def test_missing_mode_means_subagents_and_case_is_ignored(self) -> None:
        self.assertEqual(bong_herdr.runtime_mode({}), "subagents")
        self.assertEqual(bong_herdr.runtime_mode({"runtime": {"mode": "Single"}}), "single")

    def test_unknown_mode_raises_naming_the_value(self) -> None:
        with self.assertRaisesRegex(ValueError, "got 'bogus'"):
            bong_herdr.runtime_mode({"runtime": {"mode": "bogus"}})

    def test_unknown_mode_stops_escalation_before_writing_anything(self) -> None:
        self.record_failures(self.config(), 4)
        with self.assertRaisesRegex(ValueError, "got 'bogus'"):
            bong_herdr.escalate_to_advisor(self.config(mode="bogus"), "21", self.log_file, repo_root=self.root)
        self.assertFalse((self.root / ".bong" / "handoffs").exists())
        self.assertEqual(self.calls, [])

    def test_single_mode_escalation_is_a_brief_and_runs_no_herdr_command(self) -> None:
        cfg = self.config(mode="single")
        self.record_failures(cfg, 4)
        result = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(result["status"], "brief_ready")
        self.assertEqual(result["mode"], "single")
        self.assertEqual(self.calls, [])


class TestSpawnAndAskNameTheMode(_HerdrRepo):
    def test_spawn_outside_herdr_mode_is_refused_naming_the_mode(self) -> None:
        for mode in ("subagents", "single"):
            with self.subTest(mode=mode), self.assertRaisesRegex(
                RuntimeError, rf"spawn runs only in runtime.mode 'herdr' \(runtime.mode is '{mode}'\)"
            ):
                bong_herdr.spawn_agent_pane(self.config(mode=mode), "worker", name="worker-1", repo_root=self.root)
        self.assertEqual(self.calls, [])
        self.assertFalse((self.root / ".bong" / "state.json").exists())

    def test_spawn_outside_herdr_mode_is_refused_without_herdr_env_too(self) -> None:
        self.without_herdr_env()
        for mode in ("subagents", "single"):
            with self.subTest(mode=mode):
                result = self.run_main(self.config(mode=mode), "spawn", "worker", "--name", "worker-1")
                self.assertEqual(result.exit_code, 1)
                self.assertIn(f"runtime.mode is '{mode}'", json.loads(result.stderr)["error"])
        self.assertEqual(self.calls, [])
        self.assertFalse((self.root / ".bong" / "state.json").exists())

    def test_ask_result_names_the_mode(self) -> None:
        result = self.run_main(self.config(mode="single"), "ask", "worker-1", "--prompt", "hi")
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["mode"], "single")


class _HerdrCliRepo(_HerdrRepo):
    """CLI tests. find_repo_root points at the temporary repo, so escalate never writes into the real one."""

    def setUp(self) -> None:
        super().setUp()
        root_patch = mock.patch.object(bong_herdr, "find_repo_root", return_value=self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)

    def use_run_cmd(self, side_effect: object) -> None:
        """Replace run_cmd for one test with a fake function, or with an exception to raise."""
        patcher = mock.patch.object(bong_herdr, "run_cmd", side_effect=side_effect)
        patcher.start()
        self.addCleanup(patcher.stop)

    def answer_with(self, prefix: list[str], stdout: str) -> None:
        """herdr answers commands that start with prefix with stdout; every other command gets the default fake."""
        default = _herdr_fake(self.calls, self.herdr)

        def fake_run(cmd, cwd=None, input_text=None, check=True):
            if cmd[: len(prefix)] == prefix:
                self.calls.append(list(cmd))
                return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")
            return default(cmd, cwd=cwd, input_text=input_text, check=check)

        self.use_run_cmd(fake_run)

    def assert_json_error(self, result: CliResult) -> str:
        """Exit 1, nothing on stdout, one line of JSON with an error key on stderr. Returns the error text."""
        self.assertEqual(result.exit_code, 1, result.stdout)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr.count("\n"), 1, result.stderr)
        return json.loads(result.stderr)["error"]

    def common(self, config: Path) -> list[str]:
        return ["--config", str(config), "--state", str(self.root / ".bong" / "state.json")]

    def seed_panes(self, panes: dict[str, str]) -> None:
        """Write state.json with one tracked pane per agent: agent name -> pane id."""
        pane = {"role": "worker", "kind": "codex", "model": "", "effort": "", "cwd": str(self.root), "attempt": None}
        records = {name: {"pane_id": pane_id, **pane} for name, pane_id in panes.items()}
        self.write_state({"panes": records, "tickets": {}})
        if len(panes) == 1:
            self.herdr["agent_pane_id"] = next(iter(panes.values()))


class TestHerdrSubcommands(_HerdrCliRepo):
    def test_spawn_splits_a_pane_starts_the_configured_agent_and_records_it(self) -> None:
        result = self.run_main(self.config(), "spawn", "worker", "--name", "worker-1", "--cwd", str(self.root))
        self.assertEqual(result.exit_code, 0, result.stderr)
        cwd = str(self.root.resolve())
        self.assertEqual(
            json.loads(result.stdout),
            {
                "status": "spawned",
                "mode": "herdr",
                "agent": "worker-1",
                "role": "worker",
                "kind": "codex",
                "pane_id": "w1:p9",
                "direction": "right",
                "cwd": cwd,
                "flags": ["-m", "gpt-5.4", "-c", "model_reasoning_effort=medium"],
                "dropped": [],
            },
        )
        self.assertEqual(
            self.calls,
            [
                ["herdr", "status"],
                ["herdr", "pane", "layout", "--pane", "w1:p1"],
                ["herdr", "pane", "split", "--pane", "w1:p1", "--direction", "right", "--cwd", cwd, "--no-focus"],
                [
                    "herdr", "agent", "start", "worker-1", "--kind", "codex", "--pane", "w1:p9",
                    "--", "-m", "gpt-5.4", "-c", "model_reasoning_effort=medium",
                ],
            ],
        )
        self.assertEqual(self.state()["panes"]["worker-1"]["pane_id"], "w1:p9")

    def test_spawn_reuses_a_live_tracked_pane_without_splitting(self) -> None:
        self.seed_panes({"worker-1": "w1:p2"})
        result = self.run_main(self.config(), "spawn", "worker", "--name", "worker-1")
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual((out["status"], out["pane_id"], out["lifecycle"]), ("reused", "w1:p2", "idle"))
        self.assertEqual(self.calls, [["herdr", "status"], ["herdr", "agent", "get", "worker-1"]])

    def test_spawn_role_missing_from_config_is_a_json_error(self) -> None:
        result = self.run_main(self.config(), "spawn", "researcher", "--name", "research-1")
        self.assertEqual(self.assert_json_error(result), "Role 'researcher' is not defined in config.roles.")
        self.assertEqual(self.calls, [["herdr", "status"]])

    def test_non_json_pane_split_output_is_a_json_error_and_no_agent_starts(self) -> None:
        self.answer_with(["herdr", "pane", "split"], "split done")
        result = self.run_main(self.config(), "spawn", "worker", "--name", "worker-1")
        self.assertEqual(self.assert_json_error(result), "Expecting value: line 1 column 1 (char 0)")
        self.assertFalse(any(cmd[:3] == ["herdr", "agent", "start"] for cmd in self.calls))

    def test_non_json_agent_get_output_is_a_json_error_and_no_prompt_is_sent(self) -> None:
        self.answer_with(["herdr", "agent", "get"], "worker-1: idle")
        result = self.run_main(self.config(), "ask", "worker-1", "--prompt", "hi")
        self.assertEqual(self.assert_json_error(result), "Expecting value: line 1 column 1 (char 0)")
        self.assertFalse(any(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls))

    def test_missing_herdr_binary_is_a_json_error(self) -> None:
        self.use_run_cmd(FileNotFoundError(errno.ENOENT, "No such file or directory", "herdr"))
        result = self.run_main(self.config(), "check")
        self.assertEqual(self.assert_json_error(result), "[Errno 2] No such file or directory: 'herdr'")

    def test_commands_that_need_the_config_fail_with_a_json_error_when_it_is_missing(self) -> None:
        missing = self.root / "missing-config.json"
        cases = {
            "record-failure": ["record-failure", "21", "--reason", "boom"],
            "ask": ["ask", "worker-1", "--prompt", "hi"],
            "spawn": ["spawn", "worker", "--name", "worker-1"],
            "escalate": ["escalate", "21", "--log-file", str(self.log_file)],
        }
        for name, argv in cases.items():
            with self.subTest(command=name):
                result = run_cli(bong_herdr, [*self.common(missing), *argv])
                self.assertEqual(
                    self.assert_json_error(result),
                    f"Config not found at {missing}. Run setup-bong-skills first to create .bong/config.json.",
                )
        self.assertEqual(self.calls, [])

    def test_check_without_a_config_file_still_checks_herdr(self) -> None:
        result = run_cli(bong_herdr, [*self.common(self.root / "missing-config.json"), "check"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["pane_id"], "w1:p1")
        self.assertEqual(self.calls, [["herdr", "status"]])

    def test_stop_with_name_closes_only_that_pane_and_forgets_it(self) -> None:
        self.seed_panes({"worker-1": "w1:p2", "worker-2": "w1:p3"})
        result = self.run_main(self.config(), "stop", "--name", "worker-1")
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {"closed": [{"agent": "worker-1", "pane_id": "w1:p2"}], "failed": []},
        )
        self.assertEqual(self.calls, [["herdr", "pane", "close", "w1:p2"]])
        self.assertEqual(sorted(self.state()["panes"]), ["worker-2"])

    def test_stop_all_closes_every_tracked_pane(self) -> None:
        self.seed_panes({"worker-1": "w1:p2", "worker-2": "w1:p3"})
        result = self.run_main(self.config(), "stop", "--all")
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout)["closed"],
            [{"agent": "worker-1", "pane_id": "w1:p2"}, {"agent": "worker-2", "pane_id": "w1:p3"}],
        )
        self.assertEqual(self.calls, [["herdr", "pane", "close", "w1:p2"], ["herdr", "pane", "close", "w1:p3"]])
        self.assertEqual(self.state()["panes"], {})

    def test_stop_without_name_or_all_is_a_json_error_and_closes_nothing(self) -> None:
        self.seed_panes({"worker-1": "w1:p2"})
        result = self.run_main(self.config(), "stop")
        self.assertEqual(self.assert_json_error(result), "Specify --name <agent> or --all.")
        self.assertEqual(self.calls, [])
        self.assertEqual(sorted(self.state()["panes"]), ["worker-1"])

    def test_stop_reports_a_failed_close_and_keeps_the_record(self) -> None:
        self.seed_panes({"worker-1": "w1:p2"})
        self.herdr["close_fails"] = True
        result = self.run_main(self.config(), "stop", "--name", "worker-1")
        # Exit code not asserted: stop exits 1 after a failed close; pinned in the stop exit-code test.
        out = json.loads(result.stdout)
        self.assertEqual(out["closed"], [])
        self.assertEqual(out["failed"], [{"agent": "worker-1", "pane_id": "w1:p2", "error": "exit 1: close boom"}])
        self.assertEqual(self.state()["panes"]["worker-1"]["pane_id"], "w1:p2")

    def test_reset_failures_reports_history_and_is_repeatable(self) -> None:
        cfg = self.config(mode="subagents")
        self.record_failures(cfg, 1)
        first = self.run_main(cfg, "reset-failures", "#21")
        self.assertEqual(first.exit_code, 0, first.stderr)
        self.assertEqual(json.loads(first.stdout), {"ticket_id": "21", "reset": True, "had_history": True})
        self.assertEqual(self.state()["tickets"], {})
        second = self.run_main(cfg, "reset-failures", "21")
        self.assertEqual(second.exit_code, 0, second.stderr)
        self.assertEqual(json.loads(second.stdout), {"ticket_id": "21", "reset": True, "had_history": False})
        self.assertEqual(self.calls, [])

    def test_escalate_in_subagents_mode_writes_the_brief_and_counts_one_consultation(self) -> None:
        cfg = self.config(mode="subagents")
        self.record_failures(cfg, 4)
        result = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file))
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["status"], "brief_ready")
        self.assertEqual(out["brief_path"], str(self.root / ".bong" / "handoffs" / "ticket-21-advisor-brief.md"))
        self.assertEqual(out["handoff_path"], str(self.root / ".bong" / "handoffs" / "ticket-21-advisor.md"))
        brief = Path(out["brief_path"]).read_text(encoding="utf-8")
        self.assertIn("--- FAILURE LOG ---\npytest assertion failed", brief)
        self.assertEqual(self.state()["tickets"]["21"]["advisor_consultations"], 1)
        self.assertEqual(self.calls, [])

    def test_escalate_below_the_threshold_is_a_json_error_and_writes_nothing(self) -> None:
        cfg = self.config(mode="subagents")
        self.record_failures(cfg, 2)
        result = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file))
        self.assertEqual(
            self.assert_json_error(result),
            "Ticket #21 has 2 failures; Advisor triggers only after >3 failures.",
        )
        self.assertFalse((self.root / ".bong" / "handoffs").exists())

    def test_escalate_in_herdr_mode_spawns_the_advisor_and_passes_timeout_to_the_prompt(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        result = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file), "--timeout", "1000")
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["status"], "escalated")
        self.assertEqual(out["response"]["terminal_output"], "advisor reply")
        self.assertIn(
            [
                "herdr", "agent", "start", "advisor", "--kind", "claude", "--pane", "w1:p9",
                "--", "--model", "claude-opus-4-6", "--effort", "max",
            ],
            self.calls,
        )
        prompt_cmds = [cmd for cmd in self.calls if cmd[:3] == ["herdr", "agent", "prompt"]]
        self.assertEqual(prompt_cmds[0][-2:], ["--timeout", "1000"])
        self.assertEqual(self.state()["tickets"]["21"]["advisor_consultations"], 1)

    def test_spawn_role_without_agent_kind_splits_no_pane(self) -> None:
        cfg = self.config()
        cfg["roles"]["worker"] = {}
        result = self.run_main(cfg, "spawn", "worker", "--name", "worker-1")
        self.assertEqual(self.assert_json_error(result), "Role 'worker' missing 'agent' kind in config.roles.")
        self.assertEqual([cmd for cmd in self.calls if cmd[:3] == ["herdr", "pane", "split"]], [])
        self.assertEqual(self.calls, [["herdr", "status"]])
        self.assertNotIn("worker-1", self.state()["panes"])

    def test_escalate_creates_brief_directory_for_a_handoff_outside_handoffs(self) -> None:
        cfg = self.config(mode="subagents")
        self.record_failures(cfg, 4)
        handoff = self.root / "x" / "plan.md"
        result = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file), "--handoff", str(handoff))
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["status"], "brief_ready")
        self.assertEqual(out["handoff_path"], str(handoff))
        brief = Path(out["brief_path"])
        self.assertEqual(brief, self.root / ".bong" / "handoffs" / "ticket-21-advisor-brief.md")
        self.assertIn("--- FAILURE LOG ---\npytest assertion failed", brief.read_text(encoding="utf-8"))

    def test_ask_timeout_below_one_is_a_json_error_and_sends_no_prompt(self) -> None:
        result = self.run_main(self.config(), "ask", "worker-1", "--prompt", "hi", "--timeout", "0")
        self.assertEqual(self.assert_json_error(result), "--timeout must be an integer >= 1 (got 0)")
        self.assertEqual(self.calls, [])

    def test_escalate_timeout_below_one_is_a_json_error_and_writes_nothing(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        result = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file), "--timeout", "0")
        self.assertEqual(self.assert_json_error(result), "--timeout must be an integer >= 1 (got 0)")
        self.assertEqual(self.calls, [])
        self.assertFalse((self.root / ".bong" / "handoffs").exists())

    def test_record_failure_rejects_path_like_ticket_id_and_writes_no_state(self) -> None:
        result = self.run_main(self.config(mode="subagents"), "record-failure", "../x", "--reason", "r")
        self.assertEqual(
            self.assert_json_error(result), "invalid id '../x': expected digits with an optional leading '#'"
        )
        self.assertFalse((self.root / ".bong" / "state.json").exists())

    def test_escalate_rejects_path_like_ticket_id_and_creates_no_file(self) -> None:
        result = self.run_main(
            self.config(mode="subagents"), "escalate", "../x", "--log-file", str(self.log_file), "--force"
        )
        self.assertEqual(
            self.assert_json_error(result), "invalid id '../x': expected digits with an optional leading '#'"
        )
        self.assertFalse((self.root / ".bong" / "handoffs").exists())

    def test_reset_failures_rejects_path_like_ticket_id_and_writes_no_state(self) -> None:
        result = self.run_main(self.config(mode="subagents"), "reset-failures", "../x")
        self.assertEqual(
            self.assert_json_error(result), "invalid id '../x': expected digits with an optional leading '#'"
        )
        self.assertFalse((self.root / ".bong" / "state.json").exists())

    def test_hash_and_plain_ticket_ids_share_one_failure_counter(self) -> None:
        cfg = self.config(mode="subagents")
        first = self.run_main(cfg, "record-failure", "#7", "--reason", "a")
        second = self.run_main(cfg, "record-failure", "7", "--reason", "b")
        self.assertEqual(first.exit_code, 0, first.stderr)
        self.assertEqual(second.exit_code, 0, second.stderr)
        self.assertEqual(json.loads(second.stdout)["ticket_id"], "7")
        self.assertEqual(json.loads(second.stdout)["consecutive_failures"], 2)
        self.assertEqual(sorted(self.state()["tickets"]), ["7"])

    def test_stop_exits_one_when_a_pane_close_fails_and_still_prints_the_result(self) -> None:
        self.seed_panes({"worker-1": "w1:p2"})
        self.herdr["close_fails"] = True
        result = self.run_main(self.config(), "stop", "--name", "worker-1")
        self.assertEqual(result.exit_code, 1, result.stdout)
        self.assertEqual(result.stderr, "")
        self.assertEqual(
            json.loads(result.stdout),
            {"closed": [], "failed": [{"agent": "worker-1", "pane_id": "w1:p2", "error": "exit 1: close boom"}]},
        )
        self.assertEqual(self.state()["panes"]["worker-1"]["pane_id"], "w1:p2")

    def test_stop_unknown_name_is_idempotent_and_exits_zero(self) -> None:
        self.seed_panes({"worker-1": "w1:p2"})
        result = self.run_main(self.config(), "stop", "--name", "nobody")
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"closed": [], "failed": []})
        self.assertEqual(self.calls, [])
        self.assertEqual(sorted(self.state()["panes"]), ["worker-1"])


class TestBlockedAfterPrompt(_HerdrCliRepo):
    """The agent is idle before the prompt and stops at an approval dialog after it: no answer came back."""

    def stop_at_dialog_after_prompt(self) -> None:
        self.herdr["agent_state"] = "idle"
        self.herdr["state_after_prompt"] = "blocked"

    def test_ask_reports_blocked_when_the_agent_stops_at_a_dialog(self) -> None:
        self.stop_at_dialog_after_prompt()
        result = self.run_main(self.config(), "ask", "worker-1", "--prompt", "hi")
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["status"], "blocked")
        self.assertEqual(out["terminal_output"], "advisor reply")

    def test_escalate_returns_blocked_and_counts_no_consultation(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.stop_at_dialog_after_prompt()
        result = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_consultations"], 0)

    def test_blocked_forced_escalate_keeps_the_consultation_and_post_failure_counts(self) -> None:
        cfg = self.config()
        self.write_state(
            {
                "panes": {},
                "tickets": {
                    "21": {"consecutive_failures": 5, "advisor_consultations": 1, "post_advisor_failures": 1, "history": []}
                },
            }
        )
        self.stop_at_dialog_after_prompt()
        result = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, force=True, repo_root=self.root)
        self.assertEqual(result["status"], "blocked")
        ticket = self.state()["tickets"]["21"]
        self.assertEqual(ticket["advisor_consultations"], 1)
        self.assertEqual(ticket["post_advisor_failures"], 1)


class TestAdvisorBriefFile(_HerdrRepo):
    def test_herdr_prompt_is_short_and_the_brief_holds_the_log_tail(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        lines = [f"line {i:06d} " + "x" * 90 for i in range(3000)]  # about 300 KB
        self.log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        handoff_dir = self.root / ".bong" / "handoffs"
        bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        prompts = [cmd for cmd in self.calls if cmd[:3] == ["herdr", "agent", "prompt"]]
        self.assertEqual(len(prompts), 1)
        prompt_text = prompts[0][4]
        self.assertLess(len(prompt_text), 4000)
        self.assertIn(str(handoff_dir / "ticket-21-advisor-brief.md"), prompt_text)
        self.assertIn(str(handoff_dir / "ticket-21-advisor.md"), prompt_text)
        brief = (handoff_dir / "ticket-21-advisor-brief.md").read_text(encoding="utf-8")
        self.assertIn("2600 lines cut", brief)
        self.assertIn(lines[2600], brief)
        self.assertIn(lines[-1], brief)
        self.assertNotIn(lines[2599], brief)
        self.assertNotIn(lines[0], brief)
        self.assertIn("fail 1", brief)


class TestSpawnReuseMatch(_HerdrCliRepo):
    """A live tracked pane is reused only for the same role and working directory."""

    def test_same_role_and_cwd_is_reused_without_a_split(self) -> None:
        self.seed_panes({"worker-1": "w1:p2"})
        result = self.run_main(self.config(), "spawn", "worker", "--name", "worker-1", "--cwd", str(self.root))
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "reused")
        self.assertEqual(self.calls, [["herdr", "status"], ["herdr", "agent", "get", "worker-1"]])

    def test_recorded_cwd_given_as_a_symlink_to_the_same_directory_is_reused(self) -> None:
        links = tempfile.TemporaryDirectory(prefix="bong-herdr-link-")
        self.addCleanup(links.cleanup)
        link = Path(links.name) / "repo-link"
        os.symlink(self.root, link)
        self.herdr["agent_pane_id"] = "w1:p2"
        self.write_state(
            {
                "panes": {
                    "worker-1": {"pane_id": "w1:p2", "role": "worker", "kind": "codex", "model": "", "effort": "", "cwd": str(link)}
                },
                "tickets": {},
            }
        )
        result = self.run_main(self.config(), "spawn", "worker", "--name", "worker-1", "--cwd", str(self.root))
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "reused")

    def test_different_cwd_is_refused_and_splits_no_pane(self) -> None:
        self.seed_panes({"worker-1": "w1:p2"})
        other = self.root / "other"
        other.mkdir()
        result = self.run_main(self.config(), "spawn", "worker", "--name", "worker-1", "--cwd", str(other))
        error = self.assert_json_error(result)
        self.assertIn("Pane w1:p2", error)
        self.assertIn(f"cwd '{self.root}'", error)
        self.assertIn("role 'worker'", error)
        self.assertIn("stop --name worker-1", error)
        self.assertFalse(any(cmd[:3] == ["herdr", "pane", "split"] for cmd in self.calls))
        self.assertEqual(self.state()["panes"]["worker-1"]["pane_id"], "w1:p2")

    def test_different_role_is_refused_and_splits_no_pane(self) -> None:
        self.seed_panes({"worker-1": "w1:p2"})
        result = self.run_main(self.config(), "spawn", "advisor", "--name", "worker-1")
        error = self.assert_json_error(result)
        self.assertIn("Pane w1:p2", error)
        self.assertIn("role 'worker'", error)
        self.assertIn("stop --name worker-1", error)
        self.assertFalse(any(cmd[:3] == ["herdr", "pane", "split"] for cmd in self.calls))


class TestSplitTargetsCallerPane(_HerdrCliRepo):
    """herdr pane split takes --pane <ID>: the new pane goes beside the pane whose layout was measured."""

    def split_command(self) -> list[str]:
        return next(cmd for cmd in self.calls if cmd[:3] == ["herdr", "pane", "split"])

    def test_split_carries_the_pane_id_that_was_measured(self) -> None:
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": "w1:p7"}):
            result = self.run_main(self.config(), "spawn", "worker", "--name", "worker-1", "--cwd", str(self.root))
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertIn(["herdr", "pane", "layout", "--pane", "w1:p7"], self.calls)
        self.assertEqual(
            self.split_command(),
            [
                "herdr", "pane", "split", "--pane", "w1:p7", "--direction", "right",
                "--cwd", str(self.root.resolve()), "--no-focus",
            ],
        )

    def test_split_uses_current_only_when_no_pane_id_is_known(self) -> None:
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": ""}):
            result = self.run_main(self.config(), "spawn", "worker", "--name", "worker-1", "--cwd", str(self.root))
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertIn(["herdr", "pane", "layout", "--current"], self.calls)
        self.assertIn("--current", self.split_command())


class TestAdvisorEnabledIsJsonTrue(unittest.TestCase):
    """validate_config enables the advisor only for JSON true; advisor_enabled must agree."""

    def test_only_json_true_enables_the_advisor(self) -> None:
        cases = [("false", False), ("true", False), (1, False), (True, True), (False, False)]
        for value, expected in cases:
            with self.subTest(enabled=value):
                cfg = {"roles": {"advisor": {"enabled": value, "agent": "claude"}}}
                self.assertIs(bong_herdr.advisor_enabled(cfg), expected)

    def test_missing_enabled_key_is_disabled(self) -> None:
        self.assertIs(bong_herdr.advisor_enabled({"roles": {"advisor": {"agent": "claude"}}}), False)
        self.assertIs(bong_herdr.advisor_enabled({}), False)


class TestUnansweredAdvisorAttempts(_HerdrCliRepo):
    """Two consultations the Advisor did not answer (timeout or blocked) end autonomous retries."""

    def prompts_sent(self) -> int:
        return len([cmd for cmd in self.calls if cmd[:3] == ["herdr", "agent", "prompt"]])

    def test_two_unanswered_consultations_require_human_escalation(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["prompt_fail"] = (1, PROMPT_TIMEOUT_STDERR)
        first = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(first["status"], "timeout")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 1)
        self.assertFalse(first["human_escalation_required"])

        second = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(second["status"], "timeout")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 2)
        self.assertTrue(second["human_escalation_required"])
        self.assertFalse(second["advisor_required"])

        record = bong_herdr.record_failure(cfg, "21", "fail 5", repo_root=self.root)
        self.assertTrue(record["human_escalation_required"])
        self.assertFalse(record["advisor_required"])

        third = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(third["status"], "human_escalation_required")
        self.assertEqual(self.prompts_sent(), 2)

    def test_one_blocked_and_one_timeout_both_count_as_unanswered(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["state_after_prompt"] = "blocked"
        blocked = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 1)
        self.assertFalse(blocked["human_escalation_required"])

        self.herdr["state_after_prompt"] = None
        self.herdr["agent_state"] = "idle"
        self.herdr["prompt_fail"] = (1, PROMPT_TIMEOUT_STDERR)
        timed_out = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(timed_out["status"], "timeout")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 2)
        self.assertTrue(timed_out["human_escalation_required"])
        self.assertFalse(timed_out["advisor_required"])

    def test_force_does_not_bypass_the_unanswered_cap(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["prompt_fail"] = (1, PROMPT_TIMEOUT_STDERR)
        bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        forced = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, force=True, repo_root=self.root)
        self.assertEqual(forced["status"], "human_escalation_required")
        self.assertEqual(self.prompts_sent(), 2)
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 2)

    def test_reset_failures_clears_the_unanswered_counter(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["prompt_fail"] = (1, PROMPT_TIMEOUT_STDERR)
        bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        bong_herdr.reset_failures("21", repo_root=self.root)
        self.assertEqual(self.state()["tickets"], {})
        self.record_failures(cfg, 4)
        result = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(result["status"], "timeout")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 1)


class TestAnsweredConsultationOnce(_HerdrCliRepo):
    """After an answered consultation, escalate does not consult again unless --force is given."""

    def test_escalate_without_force_after_an_answer_does_not_consult_again(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        first = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file))
        self.assertEqual(first.exit_code, 0, first.stderr)
        bong_herdr.record_failure(cfg, "21", "post 1", repo_root=self.root)

        second = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file))
        self.assertEqual(second.exit_code, 1, second.stderr)
        out = json.loads(second.stdout)
        self.assertEqual(out["status"], "already_consulted")
        self.assertEqual(out["consecutive_failures"], 5)
        self.assertEqual(out["advisor_consultations"], 1)
        self.assertEqual(out["post_advisor_failures"], 1)
        ticket = self.state()["tickets"]["21"]
        self.assertEqual(ticket["advisor_consultations"], 1)
        self.assertEqual(ticket["post_advisor_failures"], 1)
        self.assertEqual(len([cmd for cmd in self.calls if cmd[:3] == ["herdr", "agent", "prompt"]]), 1)

    def test_post_advisor_cap_is_reached_when_escalate_runs_between_failures(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        answered = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(answered["status"], "escalated")
        bong_herdr.record_failure(cfg, "21", "post 1", repo_root=self.root)
        between = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(between["status"], "already_consulted")

        capped = bong_herdr.record_failure(cfg, "21", "post 2", repo_root=self.root)
        self.assertEqual(capped["post_advisor_failures"], 2)
        self.assertTrue(capped["human_escalation_required"])
        self.assertFalse(capped["advisor_required"])
        stop = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(stop["status"], "human_escalation_required")

    def test_forced_escalate_consults_again_and_resets_post_failures(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        bong_herdr.record_failure(cfg, "21", "post 1", repo_root=self.root)
        forced = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, force=True, repo_root=self.root)
        self.assertEqual(forced["status"], "escalated")
        ticket = self.state()["tickets"]["21"]
        self.assertEqual(ticket["advisor_consultations"], 2)
        self.assertEqual(ticket["post_advisor_failures"], 0)


class TestEscalateErrorCountsAsUnanswered(_HerdrCliRepo):
    """A failed spawn or prompt during escalate is one unanswered attempt and is reported as a result, not a traceback."""

    def test_spawn_error_then_timeout_reaches_human_escalation(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["start_fails"] = True
        first = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file))
        self.assertEqual(first.exit_code, 1, first.stdout)
        self.assertEqual(first.stderr, "")
        out = json.loads(first.stdout)
        self.assertEqual(out["status"], "error")
        self.assertIn("herdr agent start failed for 'advisor'", out["error"])
        self.assertEqual(
            (out["route"], out["reason"], out["next_action"]), ("unavailable", "start_failed", "ask_user")
        )
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 1)

        self.herdr["start_fails"] = False
        self.herdr["prompt_fail"] = (1, PROMPT_TIMEOUT_STDERR)
        second = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(second["status"], "timeout")
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 2)
        self.assertTrue(second["human_escalation_required"])
        self.assertFalse(second["advisor_required"])

    def test_ask_error_twice_reaches_human_escalation(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["prompt_fail"] = (1, PROMPT_STALLED_STDERR)
        first = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file))
        self.assertEqual(first.exit_code, 1, first.stdout)
        self.assertEqual(first.stderr, "")
        out = json.loads(first.stdout)
        self.assertEqual(out["status"], "error")
        self.assertIn("agent_prompt_stalled", out["error"])
        self.assertEqual(out["advisor_attempts_unanswered"], 1)
        self.assertFalse(out["human_escalation_required"])

        second = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(second["status"], "error")
        self.assertNotIn("\n", second["error"])
        self.assertEqual(second["advisor_attempts_unanswered"], 2)
        self.assertTrue(second["human_escalation_required"])
        self.assertFalse(second["advisor_required"])

        third = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(third["status"], "human_escalation_required")
        self.assertEqual(len([cmd for cmd in self.calls if cmd[:3] == ["herdr", "agent", "prompt"]]), 2)

    def test_error_result_has_the_escalation_fields(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["prompt_fail"] = (1, PROMPT_STALLED_STDERR)
        result = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file))
        self.assertEqual(
            set(json.loads(result.stdout)),
            {
                "status", "mode", "ticket_id", "error", "advisor_attempts_unanswered",
                "advisor_required", "human_escalation_required", "brief_path", "handoff_path",
            },
        )

    def test_error_then_answered_consultation_keeps_the_unanswered_count(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["prompt_fail"] = (1, PROMPT_STALLED_STDERR)
        bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.herdr["prompt_fail"] = None
        answered = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(answered["status"], "escalated")
        ticket = self.state()["tickets"]["21"]
        self.assertEqual(ticket["advisor_consultations"], 1)
        self.assertEqual(ticket["post_advisor_failures"], 0)
        self.assertEqual(ticket["advisor_attempts_unanswered"], 1)
        self.assertEqual(ticket["consecutive_failures"], 4)
        self.assertEqual(len(ticket["history"]), 4)

    def test_record_failure_after_two_errored_attempts_requires_human_escalation(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["prompt_fail"] = (1, PROMPT_STALLED_STDERR)
        for _ in range(2):
            bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        result = self.run_main(cfg, "record-failure", "21", "--reason", "fail 5")
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertTrue(out["human_escalation_required"])
        self.assertFalse(out["advisor_required"])


class TestSetupErrorsAreNotAttempts(_HerdrCliRepo):
    """Errors that mean the consultation could not be requested raise as before and do not count as unanswered."""

    def prompts_sent(self) -> int:
        return len([cmd for cmd in self.calls if cmd[:3] == ["herdr", "agent", "prompt"]])

    def test_missing_herdr_env_twice_is_not_an_unanswered_attempt(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.without_herdr_env()
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "HERDR_ENV"):
                bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 0)
        self.assertEqual(self.calls, [])
        record = bong_herdr.record_failure(cfg, "21", "fail 5", repo_root=self.root)
        self.assertFalse(record["human_escalation_required"])
        self.assertTrue(record["advisor_required"])

    def test_pane_reuse_refusal_twice_is_not_an_unanswered_attempt(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        state = self.state()
        state["panes"] = {
            "advisor": {"pane_id": "w1:p9", "role": "advisor", "kind": "claude", "model": "", "effort": "", "cwd": "/elsewhere"}
        }
        self.write_state(state)
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "stop --name advisor"):
                bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 0)
        self.assertFalse(any(cmd[:3] == ["herdr", "pane", "split"] for cmd in self.calls))
        self.assertEqual(self.prompts_sent(), 0)

    def test_missing_advisor_agent_kind_twice_is_not_an_unanswered_attempt(self) -> None:
        cfg = self.config()
        del cfg["roles"]["advisor"]["agent"]
        self.record_failures(cfg, 4)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, "missing 'agent' kind"):
                bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 0)
        self.assertFalse(any(cmd[:3] == ["herdr", "pane", "split"] for cmd in self.calls))

    def test_agent_read_failure_before_the_prompt_is_not_an_unanswered_attempt(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["get_fails"] = True
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "get boom"):
                bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 0)
        self.assertEqual(self.prompts_sent(), 0)

    def test_pane_split_failure_is_not_an_unanswered_attempt(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["split_fails"] = True
        with self.assertRaisesRegex(RuntimeError, "split boom"):
            bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 0)
        self.assertEqual(self.prompts_sent(), 0)


class TestReadFailureAfterPrompt(_HerdrCliRepo):
    """The prompt was accepted and reading the Advisor's output then failed: the handoff file decides."""

    def handoff_path(self) -> Path:
        return self.root / ".bong" / "handoffs" / "ticket-21-advisor.md"

    def test_read_failure_with_handoff_file_present_is_escalated(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["read_fails"] = True
        self.handoff_path().parent.mkdir(parents=True, exist_ok=True)
        self.handoff_path().write_text("1. Fix the fixture.\n", encoding="utf-8")
        result = bong_herdr.escalate_to_advisor(cfg, "21", self.log_file, repo_root=self.root)
        self.assertEqual(result["status"], "escalated")
        self.assertEqual(result["response"]["handoff_content"], "1. Fix the fixture.\n")
        self.assertIn("read boom", result["response"]["read_error"])
        ticket = self.state()["tickets"]["21"]
        self.assertEqual(ticket["advisor_consultations"], 1)
        self.assertEqual(ticket["post_advisor_failures"], 0)
        self.assertEqual(ticket["advisor_attempts_unanswered"], 0)
        self.assertFalse(result["advisor_required"])

    def test_read_failure_without_handoff_file_is_an_error_and_counts(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.herdr["read_fails"] = True
        result = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file))
        self.assertEqual(result.exit_code, 1, result.stdout)
        out = json.loads(result.stdout)
        self.assertEqual(out["status"], "error")
        self.assertIn("read boom", out["error"])
        self.assertEqual(out["advisor_attempts_unanswered"], 1)
        self.assertFalse(out["human_escalation_required"])
        ticket = self.state()["tickets"]["21"]
        self.assertEqual(ticket["advisor_consultations"], 0)
        self.assertEqual(ticket["advisor_attempts_unanswered"], 1)


class TestHerdrConfigAndNormalization(_HerdrCliRepo):
    def test_invalid_extra_args_and_thresholds_are_rejected(self) -> None:
        cfg_extra = self.config()
        cfg_extra["roles"]["worker"]["extra_args"] = "--verbose"
        res_extra = self.run_main(cfg_extra, "spawn", "worker", "--name", "worker-1")
        self.assertIn("extra_args must be a list of strings", self.assert_json_error(res_extra))
        self.assertFalse(any(cmd[:3] == ["herdr", "pane", "split"] for cmd in self.calls))

        cfg_effort = self.config()
        cfg_effort["roles"]["worker"]["effort"] = 5
        res_effort = self.run_main(cfg_effort, "spawn", "worker", "--name", "worker-1")
        self.assertIn("effort must be a string", self.assert_json_error(res_effort))

        cfg_trig = self.config(mode="subagents")
        cfg_trig["roles"]["advisor"]["trigger_after_failures"] = 0
        res_trig = self.run_main(cfg_trig, "record-failure", "21", "--reason", "boom")
        self.assertIn("roles.advisor.trigger_after_failures", self.assert_json_error(res_trig))

        cfg_post = self.config(mode="subagents")
        cfg_post["roles"]["advisor"]["max_post_advisor_retries"] = -1
        res_post = self.run_main(cfg_post, "record-failure", "21", "--reason", "boom")
        self.assertIn("roles.advisor.max_post_advisor_retries", self.assert_json_error(res_post))

    def test_ask_normalizes_mixed_case_agent_name(self) -> None:
        result = self.run_main(self.config(), "ask", " Worker-1 ", "--prompt", "hi")
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["agent"], "worker-1")
        self.assertIn(["herdr", "agent", "get", "worker-1"], self.calls)

    def test_parallel_escalate_in_subagents_mode_consults_once(self) -> None:
        import concurrent.futures

        cfg = self.config(mode="subagents")
        self.record_failures(cfg, 4)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(bong_herdr.escalate_to_advisor, cfg, "21", self.log_file, repo_root=self.root)
            f2 = pool.submit(bong_herdr.escalate_to_advisor, cfg, "21", self.log_file, repo_root=self.root)
            statuses = sorted([f1.result()["status"], f2.result()["status"]])
        self.assertEqual(statuses, ["already_consulted", "brief_ready"])
        self.assertEqual(self.state()["tickets"]["21"]["advisor_consultations"], 1)


class TestTrackedWorkerRecovery(_HerdrCliRepo):
    def setUp(self) -> None:
        super().setUp()
        self.seed_panes({"worker-7": "w1:p9"})
        self.handoff = self.root / "worker.md"
        self.handoff.write_text("Older worker summary", encoding="utf-8")

    def ask_worker(self, *extra: str, expected_exit: int = 0) -> dict:
        result = self.run_main(
            self.config(), "ask", "worker-7", "--cwd", str(self.root),
            "--handoff", str(self.handoff), "--prompt", "Implement ticket", "--timeout", "50", *extra,
        )
        self.assertEqual(result.exit_code, expected_exit, result.stderr)
        return json.loads(result.stdout)

    def observe(self) -> dict:
        result = self.run_main(self.config(), "observe", "worker-7", "--cwd", str(self.root))
        self.assertEqual(result.exit_code, 0, result.stderr)
        return json.loads(result.stdout)

    def test_timeout_while_working_is_read_only_on_reconnect_and_recovers_new_handoff(self) -> None:
        self.herdr.update(prompt_fail=(1, PROMPT_TIMEOUT_STDERR), state_after_prompt="working")
        self.herdr["on_prompt"] = lambda: self.assertEqual(self.state()["panes"]["worker-7"]["attempt"]["phase"], "pending")
        output = self.ask_worker()
        self.assertEqual((output["status"], output["timeout_ms_used"]), ("working", 50))
        self.assertEqual(
            self.calls,
            [
                ["herdr", "status"],
                ["herdr", "agent", "get", "worker-7"],
                ["herdr", "agent", "prompt", "worker-7", "Implement ticket", "--wait", "--timeout", "50"],
                ["herdr", "agent", "get", "worker-7"],
            ],
        )
        state = (self.root / ".bong" / "state.json").read_bytes()
        self.calls.clear()
        self.assertEqual(self.observe()["status"], "working")
        self.assertEqual(self.ask_worker("--retry")["status"], "working")
        self.assertEqual(self.calls, [["herdr", "status"], ["herdr", "agent", "get", "worker-7"]] * 2)
        self.assertEqual((self.root / ".bong" / "state.json").read_bytes(), state)

        self.herdr["agent_state"] = "done"
        self.handoff.write_text("New worker summary", encoding="utf-8")
        recovered = self.observe()
        self.assertEqual((recovered["status"], recovered["handoff_content"]), ("ok", "New worker summary"))
        self.assertEqual(self.ask_worker()["status"], "ok")
        self.assertFalse(any(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls))

    def test_timeout_with_blocked_worker_surfaces_dialog(self) -> None:
        self.herdr.update(prompt_fail=(1, PROMPT_TIMEOUT_STDERR), state_after_prompt="blocked")
        output = self.ask_worker()
        self.assertEqual(output["status"], "blocked")
        self.assertIn("terminal_output", output)
        self.assertEqual(self.ask_worker("--retry")["status"], "blocked")
        self.assertEqual(sum(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls), 1)

    def test_settled_worker_with_stale_handoff_fails_until_explicit_rebrief(self) -> None:
        self.herdr["state_after_prompt"] = "done"
        output = self.ask_worker(expected_exit=1)
        self.assertEqual(output["status"], "failed")
        self.assertNotIn("handoff_content", output)
        self.assertEqual(self.ask_worker(expected_exit=1)["status"], "failed")
        self.herdr["on_prompt"] = lambda: self.handoff.write_text("Fresh summary", encoding="utf-8")
        retry = self.ask_worker("--retry")
        self.assertEqual((retry["status"], retry["handoff_content"]), ("ok", "Fresh summary"))
        self.assertEqual(sum(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls), 2)

    def test_ambiguous_request_cannot_be_retried_while_submission_unknown(self) -> None:
        self.herdr.update(prompt_fail=(1, PROMPT_TIMEOUT_STDERR), state_after_prompt="idle")
        self.assertEqual(self.ask_worker(expected_exit=1)["status"], "unknown")
        self.assertEqual(self.ask_worker("--retry", expected_exit=1)["status"], "unknown")
        self.assertEqual(sum(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls), 1)

    def test_transient_lookup_and_identity_mismatch_refuse_to_spawn_or_prompt(self) -> None:
        for options in ({"get_fails": True}, {"agent_pane_id": "w7:p1"}, {"agent_missing": True}):
            with self.subTest(options=options), mock.patch.dict(self.herdr, options):
                self.assertEqual(self.ask_worker(expected_exit=1)["status"], "unknown")
                result = self.run_main(self.config(), "spawn", "worker", "--name", "worker-7", "--cwd", str(self.root))
                self.assertEqual(result.exit_code, 1)
                self.assertEqual(json.loads(result.stdout)["status"], "unknown")
        self.assertFalse(any(cmd[2:3] in (["split"], ["start"], ["prompt"]) for cmd in self.calls))

    def test_missing_pane_is_failure_and_stop_clears_its_record(self) -> None:
        self.herdr.update(agent_missing=True, pane_missing=True)
        self.assertEqual(self.observe()["status"], "failed")
        self.assertEqual(self.ask_worker("--retry", expected_exit=1)["status"], "failed")
        spawned = self.run_main(self.config(), "spawn", "worker", "--name", "worker-7", "--cwd", str(self.root))
        self.assertEqual(spawned.exit_code, 1)
        self.assertEqual(json.loads(spawned.stdout)["status"], "failed")
        self.assertFalse(any(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls))
        stopped = self.run_main(self.config(), "stop", "--name", "worker-7")
        self.assertEqual(stopped.exit_code, 0, stopped.stderr)
        self.assertNotIn("worker-7", self.state()["panes"])

    def test_legacy_idle_worker_with_no_submission_history_is_ambiguous(self) -> None:
        state = self.state()
        del state["panes"]["worker-7"]["attempt"]
        self.write_state(state)
        self.assertEqual(self.observe()["status"], "unknown")
        self.assertEqual(self.ask_worker("--retry", expected_exit=1)["status"], "unknown")
        self.assertFalse(any(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls))

    def test_replaced_terminal_cannot_inherit_the_old_worker_record(self) -> None:
        state = self.state()
        state["panes"]["worker-7"]["terminal_id"] = "term_before_restart"
        self.write_state(state)
        self.assertEqual(self.ask_worker(expected_exit=1)["status"], "unknown")
        stopped = self.run_main(self.config(), "stop", "--name", "worker-7")
        self.assertEqual(stopped.exit_code, 1)
        self.assertFalse(any(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls))
        self.assertFalse(any(cmd[:3] == ["herdr", "pane", "close"] for cmd in self.calls))

    def test_stop_forget_drops_cross_session_and_unverified_terminal_without_closing_pane(self) -> None:
        # Case 1: terminal_id mismatch with --name --forget
        state = self.state()
        state["panes"]["worker-7"]["terminal_id"] = "term_before_restart"
        self.write_state(state)
        stopped = self.run_main(self.config(), "stop", "--name", "worker-7", "--forget")
        self.assertEqual(stopped.exit_code, 0, stopped.stderr)
        out = json.loads(stopped.stdout)
        self.assertEqual(out["failed"], [])
        self.assertEqual(out["closed"], [])
        self.assertEqual(len(out["forgotten"]), 1)
        self.assertEqual(out["forgotten"][0]["agent"], "worker-7")
        self.assertNotIn("worker-7", self.state()["panes"])
        self.assertFalse(any(cmd[:3] == ["herdr", "pane", "close"] for cmd in self.calls))

        # Case 2: socket mismatch with --all --forget
        self.seed_panes({"worker-8": "w2:p1"})
        state = self.state()
        state["panes"]["worker-8"]["socket"] = "/tmp/other-session.sock"
        self.write_state(state)
        self.calls.clear()
        stopped_all = self.run_main(self.config(), "stop", "--all", "--forget")
        self.assertEqual(stopped_all.exit_code, 0, stopped_all.stderr)
        out_all = json.loads(stopped_all.stdout)
        self.assertEqual(out_all["failed"], [])
        self.assertEqual(len(out_all["forgotten"]), 1)
        self.assertEqual(out_all["forgotten"][0]["agent"], "worker-8")
        self.assertNotIn("worker-8", self.state()["panes"])
        self.assertFalse(any(cmd[:3] == ["herdr", "pane", "close"] for cmd in self.calls))

    def test_ask_retry_force_recovers_confirmed_idle_unknown_only(self) -> None:
        # --force without --retry is rejected
        bad = self.run_main(
            self.config(), "ask", "worker-7", "--cwd", str(self.root),
            "--handoff", str(self.handoff), "--prompt", "Implement ticket", "--force",
        )
        self.assertEqual(bad.exit_code, 1)
        self.assertIn("--force requires --retry", json.loads(bad.stderr)["error"])

        # Put worker-7 into unknown status with confirmed idle lifecycle
        self.herdr.update(prompt_fail=(1, PROMPT_TIMEOUT_STDERR), state_after_prompt="idle")
        self.assertEqual(self.ask_worker(expected_exit=1)["status"], "unknown")
        self.assertEqual(self.ask_worker("--retry", expected_exit=1)["status"], "unknown")

        # --retry --force recovers confirmed idle worker
        self.herdr["prompt_fail"] = None
        self.herdr["state_after_prompt"] = "done"
        self.herdr["on_prompt"] = lambda: self.handoff.write_text("Recovered summary", encoding="utf-8")
        recovered = self.ask_worker("--retry", "--force")
        self.assertEqual((recovered["status"], recovered["handoff_content"]), ("ok", "Recovered summary"))
        self.assertEqual(sum(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls), 2)

        # --retry --force NEVER prompts when lifecycle is working, blocked, missing, or unknown
        state = self.state()
        state["panes"]["worker-7"]["attempt"] = None
        self.write_state(state)
        for label, opts, expected_status, expected_exit in (
            ("working", {"agent_state": "working"}, "working", 0),
            ("blocked", {"agent_state": "blocked"}, "blocked", 0),
            ("missing", {"agent_missing": True, "pane_missing": True}, "failed", 1),
            ("unknown", {"get_fails": True}, "unknown", 1),
        ):
            with self.subTest(lifecycle=label), mock.patch.dict(self.herdr, opts):
                before = sum(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls)
                res = self.ask_worker("--retry", "--force", expected_exit=expected_exit)
                self.assertEqual(res["status"], expected_status)
                self.assertEqual(sum(cmd[:3] == ["herdr", "agent", "prompt"] for cmd in self.calls), before)

    def test_identical_handoff_rewrite_with_newer_mtime_counts_as_fresh(self) -> None:
        self.herdr["state_after_prompt"] = "done"
        old_mtime = self.handoff.stat().st_mtime_ns

        def rewrite_same_text() -> None:
            self.handoff.write_text("Older worker summary", encoding="utf-8")
            os.utime(self.handoff, ns=(old_mtime + 10_000_000, old_mtime + 10_000_000))

        self.herdr["on_prompt"] = rewrite_same_text
        output = self.ask_worker()
        self.assertEqual((output["status"], output["handoff_content"]), ("ok", "Older worker summary"))

        # Backward compatibility: older record without previous_handoff_mtime_ns still uses hash comparison.
        state = self.state()
        del state["panes"]["worker-7"]["attempt"]["previous_handoff_mtime_ns"]
        self.write_state(state)
        self.assertEqual(self.observe()["status"], "failed")
        self.handoff.write_text("Changed text", encoding="utf-8")
        self.assertEqual(self.observe()["status"], "ok")

    def test_non_utf8_handoff_bytes_do_not_crash_observe_or_ask(self) -> None:
        self.herdr["state_after_prompt"] = "done"
        self.herdr["on_prompt"] = lambda: self.handoff.write_bytes(b"Summary \xff\xfe ok\n")
        output = self.ask_worker()
        self.assertEqual(output["status"], "ok")
        self.assertIn("\ufffd", output["handoff_content"])
        obs = self.observe()
        self.assertEqual(obs["status"], "ok")
        self.assertIn("\ufffd", obs["handoff_content"])


if __name__ == "__main__":
    unittest.main()


class TestSpawnRoutes(_HerdrCliRepo):
    """spawn reports dropped settings and refuses an unavailable route before any pane exists."""

    def pane_calls(self) -> list[list[str]]:
        return [cmd for cmd in self.calls if cmd[:2] == ["herdr", "pane"] or cmd[:3] == ["herdr", "agent", "start"]]

    def assert_unavailable(
        self, result: CliResult, reason: str, role: str = "worker", next_action: str = "ask_user"
    ) -> dict:
        self.assertEqual(result.exit_code, 1, result.stdout)
        self.assertEqual(result.stdout, "")
        out = json.loads(result.stderr)
        self.assertEqual(
            (out["route"], out["reason"], out["role"], out["next_action"]), ("unavailable", reason, role, next_action)
        )
        if next_action == "ask_user":
            self.assertIn("decision-open", out["hint"])
        return out

    def test_dropped_effort_is_reported_in_the_spawn_result(self) -> None:
        cfg = self.config()
        cfg["roles"]["worker"].update(agent="opencode", model="sonnet-4", effort="high")
        result = self.run_main(cfg, "spawn", "worker", "--name", "worker-1")
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual((out["flags"], out["dropped"]), (["-m", "sonnet-4"], ["effort"]))
        self.assertIn(
            ["herdr", "agent", "start", "worker-1", "--kind", "opencode", "--pane", "w1:p9", "--", "-m", "sonnet-4"],
            self.calls,
        )

    def test_unknown_harness_without_model_or_effort_gets_only_extra_args(self) -> None:
        cfg = self.config()
        cfg["roles"]["worker"].update(agent="gemini", model="", effort="", extra_args=["--yolo"])
        result = self.run_main(cfg, "spawn", "worker", "--name", "worker-1")
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertIn(
            ["herdr", "agent", "start", "worker-1", "--kind", "gemini", "--pane", "w1:p9", "--", "--yolo"], self.calls
        )

    def test_unknown_harness_with_model_or_effort_is_refused_before_any_pane(self) -> None:
        for setting, value in (("model", "gemini-3"), ("effort", "high")):
            with self.subTest(setting=setting):
                self.calls.clear()
                cfg = self.config()
                cfg["roles"]["worker"].update(agent="gemini", model="", effort="")
                cfg["roles"]["worker"][setting] = value
                out = self.assert_unavailable(self.run_main(cfg, "spawn", "worker", "--name", "worker-1"), "unknown_harness_settings")
                self.assertIn(f"no verified flag mapping for {setting}", out["error"])
                self.assertEqual(self.pane_calls(), [])
                self.assertFalse((self.root / ".bong" / "state.json").exists())

    def test_missing_harness_binary_fails_before_any_pane_or_state_record(self) -> None:
        self.on_path = {"claude"}
        out = self.assert_unavailable(self.run_main(self.config(), "spawn", "worker", "--name", "worker-1"), "binary_missing")
        self.assertIn("'codex' is not on PATH", out["error"])
        self.assertEqual(self.pane_calls(), [])
        self.assertEqual(self.state()["panes"], {})

    def test_unconfirmed_worker_start_says_to_observe_the_kept_pane(self) -> None:
        self.herdr["start_fails"] = True
        out = self.assert_unavailable(
            self.run_main(self.config(), "spawn", "worker", "--name", "worker-1"), "start_unconfirmed",
            next_action="observe_pane",
        )
        self.assertIn("Could not confirm start", out["error"])
        self.assertIn("bong_herdr.py observe worker-1", out["hint"])
        self.assertNotIn("decision-open", out["hint"])
        self.assertNotIn(["herdr", "pane", "close", "w1:p9"], self.calls)
        self.assertEqual(self.state()["panes"]["worker-1"]["pane_id"], "w1:p9")

    def test_failed_start_with_a_closed_pane_says_to_ask_the_user(self) -> None:
        self.herdr["start_fails"] = True
        cfg = self.config()
        cfg["roles"]["researcher"] = {"agent": "claude", "model": "", "effort": "", "extra_args": []}
        out = self.assert_unavailable(
            self.run_main(cfg, "spawn", "researcher", "--name", "researcher"), "start_failed", role="researcher"
        )
        self.assertIn("pane w1:p9 closed: yes", out["error"])
        self.assertIn(["herdr", "pane", "close", "w1:p9"], self.calls)
        self.assertNotIn("researcher", self.state()["panes"])

    def test_missing_advisor_binary_during_escalate_counts_nothing(self) -> None:
        cfg = self.config()
        self.record_failures(cfg, 4)
        self.on_path = {"codex"}
        result = self.run_main(cfg, "escalate", "21", "--log-file", str(self.log_file))
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(json.loads(result.stderr)["reason"], "binary_missing")
        self.assertEqual(self.pane_calls(), [])
        self.assertEqual(self.state()["tickets"]["21"]["advisor_attempts_unanswered"], 0)
