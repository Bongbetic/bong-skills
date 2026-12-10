#!/usr/bin/env python3
"""Tests for bong_common: remote URL normalization, path conflicts, state lock, config and id checks, output."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

# helpers puts the scripts directory on sys.path; import it before bong_common.
import helpers  # noqa: F401
from helpers import make_repo
import bong_common

# The child gets the scripts dir and an absolute state path through argv, so it needs no helpers import.
CHILD_CODE = textwrap.dedent(
    """
    import os
    import sys
    import time

    scripts_dir, state_path, ready_path, go_path, lock_off = sys.argv[1:6]
    sys.path.insert(0, scripts_dir)
    import bong_common

    if lock_off == "1":
        bong_common.fcntl = None

    def bump(state):
        counter = state.get("counter", 0)
        time.sleep(0.05)
        state["counter"] = counter + 1

    open(ready_path, "w").close()
    while not os.path.exists(go_path):
        time.sleep(0.005)
    bong_common.update_state(bump, state_path=state_path)
    """
)


class TestReviewCriterionEvidence(unittest.TestCase):
    def test_requires_specific_rows_for_every_gated_criterion(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = bong_common.review_evidence_path(root, 1)
            path.parent.mkdir(parents=True)
            criteria = ["First outcome", "Second outcome"]
            path.write_text("Verdict: PASS\nHead: abcdef0\nRules: none\nContext: abc\n")
            self.assertTrue(bong_common.review_criteria_problems(root, 1, criteria))
            path.write_text("Evidence:\n- Criterion: First outcome | Command: test app | Result: exit 0 and output matched\n")
            self.assertTrue(bong_common.review_criteria_problems(root, 1, criteria))
            with path.open("a") as output:
                output.write("- Criterion: Second outcome | Command: todo | Result: pass\n")
            self.assertTrue(bong_common.review_criteria_problems(root, 1, criteria))
            with path.open("a") as output:
                output.write("- Criterion: Second outcome | Command: test second | Result: expected output\n")
            self.assertTrue(bong_common.review_criteria_problems(root, 1, criteria))
            path.write_text("Evidence:\n- Criterion: First outcome | Command: test app | Result: exit 0 and output matched\n- Criterion: Second outcome | Command: test second | Result: expected output\n")
            self.assertEqual(bong_common.review_criteria_problems(root, 1, criteria), [])
            self.assertTrue(bong_common.review_criteria_problems(root, 1, []))
            path.write_text("Evidence:\n- Criterion: First outcome | Command: <command run> | Result: <observed result>\n")
            self.assertTrue(bong_common.review_criteria_problems(root, 1, [criteria[0]]))
            path.write_text("Evidence:\n- Criterion: First outcome | Command: go | Result: exit 0\n")
            self.assertEqual(bong_common.review_criteria_problems(root, 1, [criteria[0]]), [])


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

    def test_normalize_remote_url_distinguishes_nondefault_ports_and_local_paths(self) -> None:
        url = bong_common.normalize_remote_url
        self.assertEqual(url("https://git.example:8443/group/project.git"), "git.example:8443/group/project")
        self.assertEqual(url("https://git.example:443/group/project.git"), "git.example/group/project")
        self.assertNotEqual(url("git.example/group/project"), url("https://git.example/group/project"))
        self.assertNotEqual(url("/tmp/project"), url("/tmp/project.git"))

    def test_paths_conflict_matrix(self) -> None:
        self.assertFalse(bong_common.paths_conflict(["src/auth/**"], ["src/billing/**"]))
        self.assertFalse(bong_common.paths_conflict(["src/a.py"], ["src/b.py"]))
        self.assertTrue(bong_common.paths_conflict(["src/auth/**"], ["src/auth/login.py"]))
        self.assertTrue(bong_common.paths_conflict(["src/**/*.ts"], ["src/api/user.ts"]))
        self.assertTrue(bong_common.paths_conflict(["package.json"], ["package-lock.json"]))
        self.assertTrue(bong_common.paths_conflict(["migrations/001.sql"], ["migrations/002.sql"]))
        self.assertFalse(bong_common.paths_conflict(["package.json"], ["pyproject.toml"]))
        self.assertTrue(bong_common.paths_conflict([], ["src/a.py"]))

    def test_ticket_with_an_empty_touches_entry_conflicts_with_everything(self) -> None:
        self.assertTrue(bong_common.paths_conflict(["/"], ["/"]))
        self.assertTrue(bong_common.paths_conflict(["/"], ["docs/**"]))
        self.assertTrue(bong_common.paths_conflict([""], ["src/b.py"]))
        self.assertTrue(bong_common.paths_conflict(["src/a.py", "./"], ["src/b.py"]))
        self.assertFalse(bong_common.paths_conflict(["src/a.py"], ["src/b.py"]))

    def test_glob_character_classes_and_dot_directories_overlap(self) -> None:
        self.assertTrue(bong_common.patterns_overlap("*.[jt]s", "*.ts"))
        self.assertTrue(bong_common.patterns_overlap("src/*.[jt]s", "src/app.ts"))
        self.assertFalse(bong_common.patterns_overlap("src/*.[jt]s", "docs/*.py"))
        self.assertTrue(bong_common.pattern_matches_file(".github", ".github/workflows/test.yml"))
        self.assertTrue(bong_common.patterns_overlap(".github", ".github/workflows/**"))
        self.assertFalse(bong_common.pattern_matches_file(".env.local", ".env.local/extra"))


class TestFencedMasking(unittest.TestCase):
    def test_masked_lines_blanks_fenced_blocks_and_keeps_line_count(self) -> None:
        lines = [
            "Outside 1",
            "```markdown",
            "Inside 1",
            "~~~",
            "Inside 2",
            "```",
            "Outside 2",
        ]
        self.assertEqual(bong_common.fenced_lines(lines), [False, True, True, True, True, True, False])
        self.assertEqual(bong_common.masked_lines(lines), ["Outside 1", "", "", "", "", "", "Outside 2"])


class TestEmptyTouchesEntries(unittest.TestCase):
    """An entry that normalises to nothing ('/', './', blank, '.') matches no path; only '**' matches all."""

    EMPTY_ENTRIES = ("/", "./", "", " ", ".", "./.")

    def test_empty_entries_match_no_path(self) -> None:
        for pattern in self.EMPTY_ENTRIES:
            with self.subTest(pattern=pattern):
                self.assertFalse(bong_common.pattern_matches_file(pattern, "src/a.py"))
                self.assertFalse(bong_common.pattern_matches_file(pattern, "README.md"))

    def test_empty_entries_overlap_no_pattern(self) -> None:
        for pattern in self.EMPTY_ENTRIES:
            with self.subTest(pattern=pattern):
                self.assertFalse(bong_common.patterns_overlap(pattern, "**"))
                self.assertFalse(bong_common.patterns_overlap(pattern, "src/**"))

    def test_matches_no_path_is_true_for_each_empty_entry_only(self) -> None:
        for pattern in self.EMPTY_ENTRIES:
            with self.subTest(pattern=pattern):
                self.assertTrue(bong_common.matches_no_path(pattern))
        self.assertFalse(bong_common.matches_no_path("**"))
        self.assertFalse(bong_common.matches_no_path("src/**"))

    def test_explicit_double_star_and_directory_globs_are_unchanged(self) -> None:
        self.assertTrue(bong_common.pattern_matches_file("**", "src/a.py"))
        self.assertTrue(bong_common.pattern_matches_file("src/**", "src/a.py"))
        self.assertFalse(bong_common.pattern_matches_file("src/**", "docs/a.md"))


class TestFindRepoRoot(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = make_repo()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.root = self.repo.resolve()

    def _linked_worktree(self, ticket: str) -> Path:
        wt = self.repo / ".bong" / "worktrees" / f"ticket-{ticket}"
        bong_common.run_cmd(["git", "worktree", "add", "-b", f"bong/ticket-{ticket}", str(wt)], cwd=self.repo)
        return wt

    def test_main_checkout_subdirectory_and_linked_worktree_share_one_root(self) -> None:
        sub = self.repo / "src" / "deep"
        sub.mkdir(parents=True)
        wt = self._linked_worktree("7")
        self.assertEqual(bong_common.find_repo_root(self.repo), self.root)
        self.assertEqual(bong_common.find_repo_root(sub), self.root)
        self.assertEqual(bong_common.find_repo_root(wt), self.root)

    def test_linked_worktree_subdirectory_resolves_to_the_main_checkout(self) -> None:
        wt = self._linked_worktree("8")
        (wt / "src" / "deep").mkdir(parents=True)
        self.assertEqual(bong_common.find_repo_root(wt / "src" / "deep"), self.root)

    def test_without_git_the_nearest_dot_git_is_used(self) -> None:
        wt = self._linked_worktree("9")
        (wt / "src").mkdir()
        with mock.patch.dict(os.environ, {"PATH": ""}):
            self.assertEqual(bong_common.find_repo_root(wt / "src"), wt.resolve())
            self.assertEqual(bong_common.find_repo_root(wt), wt.resolve())

    def test_bare_repository_falls_back_to_the_upward_search(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="bong-bare-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        bare = tmp / "bare.git"
        bong_common.run_cmd(["git", "init", "--bare", str(bare)], cwd=tmp)
        self.assertEqual(bong_common.find_repo_root(bare), bare.resolve())

    def test_git_older_than_2_31_is_read_without_path_format(self) -> None:
        wt = self._linked_worktree("10")
        deep = wt / "src" / "deep"
        deep.mkdir(parents=True)

        def old_git(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            if "--path-format=absolute" in cmd:
                return subprocess.CompletedProcess(cmd, 129, "", "error: unknown option `path-format=absolute'")
            return subprocess.CompletedProcess(cmd, 0, "../../../../../.git\n", "")

        with mock.patch.object(bong_common.subprocess, "run", side_effect=old_git):
            self.assertEqual(bong_common.find_repo_root(deep), self.root)

    def test_git_that_echoes_the_flag_is_not_read_as_the_path(self) -> None:
        wt = self._linked_worktree("11")

        def echoing_git(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            if "--path-format=absolute" in cmd:
                return subprocess.CompletedProcess(cmd, 0, "--path-format=absolute\n../../../.git\n", "")
            return subprocess.CompletedProcess(cmd, 0, "../../../.git\n", "")

        with mock.patch.object(bong_common.subprocess, "run", side_effect=echoing_git):
            self.assertEqual(bong_common.find_repo_root(wt), self.root)


class _StateTempDir(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="bong-state-")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def assert_lock_free(self, lock_path: Path) -> None:
        """Fail if another flock holder still owns lock_path (probe without blocking)."""
        fcntl = bong_common.fcntl
        if fcntl is None:
            self.skipTest("fcntl is unavailable on this platform")
        fd = os.open(lock_path, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


class TestUpdateStateConcurrency(_StateTempDir):
    def run_children(self, state_path: Path, lock_off: bool, count: int = 8) -> None:
        """Start count processes that each call update_state once, released together by a go file."""
        go_path = self.work / "go"
        ready = [self.work / f"ready-{i}" for i in range(count)]
        procs: list[subprocess.Popen[str]] = []
        outputs: list[tuple[str, str]] = []
        try:
            for ready_path in ready:
                procs.append(
                    subprocess.Popen(
                        [
                            sys.executable,
                            "-c",
                            CHILD_CODE,
                            str(helpers.SCRIPTS_DIR),
                            str(state_path),
                            str(ready_path),
                            str(go_path),
                            "1" if lock_off else "0",
                        ],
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

    def test_eight_processes_with_lock_count_every_update(self) -> None:
        state_path = self.work / ".bong" / "state.json"
        self.run_children(state_path, lock_off=False)
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(state["counter"], 8)
        self.assertTrue((self.work / ".bong" / "state.lock").exists())

    def test_eight_processes_without_lock_lose_updates(self) -> None:
        """Control for the test above: with the lock disabled the same race loses updates."""
        state_path = self.work / ".bong" / "state.json"
        self.run_children(state_path, lock_off=True)
        counter = json.loads(state_path.read_text(encoding="utf-8"))["counter"]
        self.assertGreaterEqual(counter, 1)
        self.assertLess(counter, 8)


class TestUpdateState(_StateTempDir):
    def test_missing_state_file_is_created_with_defaults(self) -> None:
        path = self.work / ".bong" / "state.json"

        def add_ticket(state: dict[str, Any]) -> None:
            state["tickets"]["1"] = {"status": "open"}

        saved = bong_common.update_state(add_ticket, state_path=path)
        expected = {"panes": {}, "tickets": {"1": {"status": "open"}}}
        self.assertEqual(saved, expected)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), expected)
        self.assertTrue((self.work / ".bong" / "state.lock").exists())

    def test_returned_dict_replaces_state(self) -> None:
        path = self.work / ".bong" / "state.json"
        replacement = {"panes": {"p1": {"role": "worker"}}, "tickets": {}}
        saved = bong_common.update_state(lambda state: replacement, state_path=path)
        self.assertEqual(saved, replacement)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), replacement)

    def test_mutate_error_saves_nothing_and_releases_lock(self) -> None:
        path = self.work / ".bong" / "state.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"panes": {}, "tickets": {"7": {"status": "open"}}}), encoding="utf-8")
        before = path.read_bytes()

        def fail(state: dict[str, Any]) -> None:
            state["tickets"]["7"]["status"] = "closed"
            raise RuntimeError("boom")

        with self.assertRaisesRegex(RuntimeError, "boom"):
            bong_common.update_state(fail, state_path=path)
        self.assertEqual(path.read_bytes(), before)
        self.assert_lock_free(path.parent / "state.lock")


class TestValidateConfig(unittest.TestCase):
    def example(self) -> dict[str, Any]:
        return json.loads(helpers.CONFIG_TEMPLATE.read_text(encoding="utf-8"))

    def test_example_config_passes(self) -> None:
        bong_common.validate_config(self.example())

    def test_empty_model_is_accepted_for_every_role(self) -> None:
        config = self.example()
        for role in config["roles"].values():
            role["model"] = ""
        bong_common.validate_config(config)

    def test_advisor_turned_on_with_agent_and_empty_model_validates(self) -> None:
        config = self.example()
        config["roles"]["advisor"].update(enabled=True, agent="claude", model="")
        bong_common.validate_config(config)

    def test_bogus_mode_and_missing_agent_are_reported_together(self) -> None:
        config = self.example()
        config["runtime"]["mode"] = "bogus"
        del config["roles"]["worker"]["agent"]
        with self.assertRaises(ValueError) as ctx:
            bong_common.validate_config(config)
        message = str(ctx.exception)
        self.assertIn("runtime.mode", message)
        self.assertIn("bogus", message)
        self.assertIn("roles.worker.agent", message)

    def test_every_problem_is_listed(self) -> None:
        config = self.example()
        config["remote"]["platform"] = "svn"
        config["runtime"]["max_parallel_workers"] = 0
        config["roles"]["advisor"]["trigger_after_failures"] = 0
        with self.assertRaises(ValueError) as ctx:
            bong_common.validate_config(config)
        message = str(ctx.exception)
        for fragment in ("remote.platform", "runtime.max_parallel_workers", "roles.advisor.trigger_after_failures"):
            self.assertIn(fragment, message)

    def test_bool_is_not_an_integer(self) -> None:
        config = self.example()
        config["runtime"]["max_parallel_workers"] = True
        with self.assertRaisesRegex(ValueError, "max_parallel_workers"):
            bong_common.validate_config(config)

    def test_advisor_disabled_needs_no_agent(self) -> None:
        config = self.example()
        config["roles"]["advisor"]["enabled"] = False
        del config["roles"]["advisor"]["agent"]
        bong_common.validate_config(config)

    def test_advisor_enabled_needs_agent(self) -> None:
        config = self.example()
        config["roles"]["advisor"]["enabled"] = True
        del config["roles"]["advisor"]["agent"]
        with self.assertRaisesRegex(ValueError, "roles.advisor.agent"):
            bong_common.validate_config(config)

    def test_advisor_integers_are_checked_even_when_disabled(self) -> None:
        config = self.example()
        config["roles"]["advisor"]["enabled"] = False
        config["roles"]["advisor"]["max_post_advisor_retries"] = -1
        with self.assertRaisesRegex(ValueError, "max_post_advisor_retries"):
            bong_common.validate_config(config)

    def test_optional_keys_may_be_absent(self) -> None:
        config = self.example()
        for key in ("mode", "max_parallel_workers", "worker_timeout_ms"):
            del config["runtime"][key]
        bong_common.validate_config(config)

    def test_mode_and_platform_match_case_insensitively_and_unknown_keys_pass(self) -> None:
        config = self.example()
        config["runtime"]["mode"] = "HERDR"
        config["remote"]["platform"] = " GitHub "
        config["roles"]["researcher"]["spawn"] = "lazy"
        config["roles"]["researcher"]["readonly"] = True
        config["legacy_key"] = {"anything": 1}
        bong_common.validate_config(config)

    def test_unknown_harness_with_model_or_effort_is_rejected_in_herdr_mode(self) -> None:
        for setting, value in (("model", "gemini-3"), ("effort", "high")):
            config = self.example()
            config["runtime"]["mode"] = "HERDR"
            config["roles"]["worker"].update(agent="gemini", model="", effort="")
            config["roles"]["worker"][setting] = value
            with self.subTest(setting=setting), self.assertRaisesRegex(
                ValueError, rf"roles\.worker: harness 'gemini' has no verified flag mapping for {setting}"
            ):
                bong_common.validate_config(config)

    def test_unknown_harness_with_model_or_effort_is_accepted_outside_herdr_mode(self) -> None:
        for mode in ("subagents", "single", None):
            config = self.example()
            if mode is None:
                del config["runtime"]["mode"]  # a missing mode means subagents
            else:
                config["runtime"]["mode"] = mode
            config["roles"]["worker"].update(agent="gemini", model="gemini-3", effort="high")
            with self.subTest(mode=mode):
                bong_common.validate_config(config)

    def test_unknown_harness_without_model_or_effort_is_accepted(self) -> None:
        config = self.example()
        config["roles"]["worker"].update(agent="gemini", model="", effort=" ", extra_args=["--yolo"])
        bong_common.validate_config(config)

    def test_disabled_advisor_with_unknown_harness_settings_is_accepted(self) -> None:
        config = self.example()
        config["roles"]["advisor"].update(enabled=False, agent="gemini", model="gemini-3")
        bong_common.validate_config(config)

    def test_non_object_role_is_reported(self) -> None:
        config = self.example()
        config["roles"]["worker"] = "codex"
        with self.assertRaisesRegex(ValueError, "roles.worker must be an object"):
            bong_common.validate_config(config)

    def test_non_object_config_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            bong_common.validate_config(["not", "an", "object"])

    def test_extended_config_fields_are_validated(self) -> None:
        config = self.example()
        config["remote"]["branch"] = ""
        config["checks"] = {"test": 5}
        config["context7"] = {"enabled": "yes", "cmd": 123}
        config["roles"]["worker"]["effort"] = 3
        config["roles"]["worker"]["extra_args"] = "--verbose"
        with self.assertRaises(ValueError) as ctx:
            bong_common.validate_config(config)
        msg = str(ctx.exception)
        for fragment in (
            "remote.branch",
            "checks.test",
            "context7.enabled",
            "context7.cmd",
            "roles.worker.effort",
            "roles.worker.extra_args",
        ):
            self.assertIn(fragment, msg)

        bad_types = self.example()
        bad_types["checks"] = ["test"]
        bad_types["context7"] = "on"
        bad_types["roles"]["worker"]["extra_args"] = ["--ok", 42]
        with self.assertRaises(ValueError) as ctx2:
            bong_common.validate_config(bad_types)
        msg2 = str(ctx2.exception)
        self.assertIn("checks must be an object", msg2)
        self.assertIn("context7 must be an object", msg2)
        self.assertIn("roles.worker.extra_args", msg2)


class TestResolveRuntime(unittest.TestCase):
    """The runtime block: requested role settings and what takes effect in the configured mode."""

    def config(self, mode: str) -> dict[str, Any]:
        config = json.loads(helpers.CONFIG_TEMPLATE.read_text(encoding="utf-8"))
        config["runtime"]["mode"] = mode
        return config

    def resolve(self, config: dict[str, Any], on_path: set[str], herdr_env: str = "1") -> dict[str, Any]:
        with mock.patch.object(bong_common, "harness_on_path", side_effect=lambda binary: binary in on_path), \
                mock.patch.dict(os.environ, {"HERDR_ENV": herdr_env}):
            return bong_common.resolve_runtime(config)

    def test_herdr_mode_gives_exact_flags_and_dropped_effort(self) -> None:
        config = self.config("herdr")
        config["roles"]["worker"].update(agent="codex", model="gpt-5.4", effort="medium", extra_args=["--search"])
        config["roles"]["researcher"].update(agent="opencode", model="sonnet-4", effort="high")
        runtime = self.resolve(config, {"claude", "codex", "opencode"})
        self.assertEqual((runtime["mode"], runtime["herdr_env"], runtime["role_settings_applied"]), ("herdr", True, True))
        self.assertEqual(
            runtime["roles"]["worker"],
            {
                "agent": "codex", "model": "gpt-5.4", "effort": "medium", "extra_args": ["--search"],
                "applied": True, "runs_on": "harness", "binary": "codex", "binary_on_path": True,
                "flags": ["-m", "gpt-5.4", "-c", "model_reasoning_effort=medium", "--search"],
                "dropped": [], "route": "available",
            },
        )
        researcher = runtime["roles"]["researcher"]
        # opencode 2.3.2 has no model or effort flag on its interactive command: both are dropped, not guessed.
        self.assertEqual((researcher["flags"], researcher["dropped"]), ([], ["model", "effort"]))
        for setting, value in (("model", "sonnet-4"), ("effort", "high")):
            self.assertIn(
                f"roles.researcher: harness 'opencode' has no flag for {setting}; {setting} {value!r} is not applied",
                runtime["warnings"],
            )

    def test_herdr_mode_reports_a_missing_binary_as_unavailable(self) -> None:
        runtime = self.resolve(self.config("herdr"), {"claude"})
        worker = runtime["roles"]["worker"]
        self.assertEqual(
            (worker["applied"], worker["binary_on_path"], worker["route"], worker["reason"]),
            (False, False, "unavailable", "binary_missing"),
        )
        self.assertIn("roles.worker: harness binary 'codex' is not on PATH; Herdr cannot start it", runtime["warnings"])
        self.assertTrue(runtime["roles"]["orchestrator"]["applied"])

    def test_herdr_mode_orchestrator_entry_notes_the_running_session_keeps_its_model(self) -> None:
        runtime = self.resolve(self.config("herdr"), {"claude", "codex"})
        orchestrator = runtime["roles"]["orchestrator"]
        self.assertEqual(
            orchestrator["note"],
            "applies only to an orchestrator started with bong_herdr.py spawn orchestrator; "
            "the running session keeps its own model",
        )
        self.assertEqual((orchestrator["applied"], orchestrator["binary"]), (True, "claude"))
        self.assertIn("flags", orchestrator)
        self.assertNotIn("note", runtime["roles"]["worker"])

    def test_herdr_mode_unknown_harness_gets_only_extra_args(self) -> None:
        config = self.config("herdr")
        config["roles"]["worker"].update(agent="gemini", model="", effort="", extra_args=["--yolo"])
        worker = self.resolve(config, {"claude", "gemini"})["roles"]["worker"]
        self.assertEqual((worker["flags"], worker["route"], worker["binary"]), (["--yolo"], "available", "gemini"))

    def test_herdr_mode_unknown_harness_with_model_is_unavailable(self) -> None:
        config = self.config("herdr")
        config["roles"]["worker"].update(agent="gemini", model="gemini-3")
        worker = self.resolve(config, {"claude", "gemini"})["roles"]["worker"]
        self.assertEqual((worker["route"], worker["reason"]), ("unavailable", "unknown_harness_settings"))

    def test_non_herdr_modes_mark_every_role_not_applied_and_warn_on_differing_roles(self) -> None:
        for mode in ("subagents", "single"):
            with self.subTest(mode=mode):
                runtime = self.resolve(self.config(mode), set(), herdr_env="")
                self.assertEqual((runtime["mode"], runtime["herdr_env"], runtime["role_settings_applied"]), (mode, False, False))
                for name in ("orchestrator", "worker", "researcher"):
                    role = runtime["roles"][name]
                    self.assertEqual((role["applied"], role["runs_on"]), (False, "host"), name)
                    self.assertNotIn("flags", role)
                self.assertIn(f"not applied in {mode} mode", runtime["roles"]["worker"]["note"])
                self.assertEqual(
                    runtime["roles"]["advisor"],
                    {"agent": "claude", "model": "", "effort": "max", "extra_args": [], "enabled": False,
                     "applied": False, "note": "the Advisor is off"},
                )
                self.assertEqual(
                    runtime["warnings"],
                    [
                        f"runtime.mode is '{mode}': every role runs on the host agent's model, so the roles' "
                        "different harnesses (claude, codex) are not applied; use herdr mode to run them, "
                        "or make the roles match"
                    ],
                )

    def test_non_herdr_mode_warns_that_herdr_would_refuse_unknown_harness_settings(self) -> None:
        for mode in ("subagents", "single"):
            config = self.config(mode)
            for name in ("orchestrator", "worker", "reviewer", "researcher"):
                config["roles"][name].update(agent="gemini", model="gemini-3", effort="")
            with self.subTest(mode=mode):
                warnings = self.resolve(config, set(), herdr_env="")["warnings"]
                self.assertEqual(len(warnings), 4, warnings)
                self.assertTrue(
                    warnings[1].startswith("roles.worker: harness 'gemini' has no verified flag mapping for model;")
                )
                self.assertTrue(
                    warnings[1].endswith(
                        f"; no effect in {mode} mode, but herdr mode would refuse it (config validation and spawn)"
                    )
                )

    def test_non_herdr_mode_warns_on_differing_models_and_not_on_matching_roles(self) -> None:
        config = self.config("subagents")
        for name in ("orchestrator", "worker", "researcher"):
            config["roles"][name].update(agent="claude", model="")
        self.assertEqual(self.resolve(config, set())["warnings"], [])
        config["roles"]["worker"]["model"] = "opus"
        self.assertIn("different models ((default), opus)", self.resolve(config, set())["warnings"][0])


class TestValidateId(unittest.TestCase):
    def test_accepts_int_and_digit_strings(self) -> None:
        self.assertEqual(bong_common.validate_id(7), "7")
        self.assertEqual(bong_common.validate_id("7"), "7")
        self.assertEqual(bong_common.validate_id("#7"), "7")
        self.assertEqual(bong_common.validate_id(" 12 "), "12")

    def test_rejects_everything_else_and_names_the_value(self) -> None:
        for bad in ("../../evil", "1;2", "", "#", "-5", "1.5", "##7", "# 7", True, -5, 1.5, None):
            with self.subTest(value=bad), self.assertRaises(ValueError) as ctx:
                bong_common.validate_id(bad)
            self.assertIn(repr(bad), str(ctx.exception))


class TestEmit(unittest.TestCase):
    OBJ = {"a": 1, "b": [1, 2], "c": {"d": "x"}}

    def capture(self, *args: Any, **kwargs: Any) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            bong_common.emit(*args, **kwargs)
        return buf.getvalue()

    def test_default_is_compact(self) -> None:
        self.assertEqual(self.capture(self.OBJ), '{"a":1,"b":[1,2],"c":{"d":"x"}}\n')

    def test_pretty_is_indented(self) -> None:
        expected = '{\n  "a": 1,\n  "b": [\n    1,\n    2\n  ],\n  "c": {\n    "d": "x"\n  }\n}\n'
        self.assertEqual(self.capture(self.OBJ, pretty=True), expected)

    def test_non_ascii_is_not_escaped(self) -> None:
        self.assertEqual(self.capture({"n": "é"}), '{"n":"é"}\n')


class TestCommonArgs(unittest.TestCase):
    def make_parser(self) -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(prog="bong-test")
        bong_common.add_common_args(parser)
        return parser

    def test_version_constant(self) -> None:
        self.assertEqual(bong_common.BONG_VERSION, 5)

    def test_pretty_flag(self) -> None:
        self.assertTrue(self.make_parser().parse_args(["--pretty"]).pretty)
        self.assertFalse(self.make_parser().parse_args([]).pretty)

    def test_version_flag_exits_zero_and_prints_version(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
            self.make_parser().parse_args(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(buf.getvalue().strip(), f"bong-skills {bong_common.BONG_VERSION}")


class TestExampleConfig(unittest.TestCase):
    def test_timeout_present_and_removed_keys_gone(self) -> None:
        config = json.loads(helpers.CONFIG_TEMPLATE.read_text(encoding="utf-8"))
        self.assertEqual(config["runtime"]["worker_timeout_ms"], 1800000)
        self.assertEqual(bong_common.DEFAULT_WORKER_TIMEOUT_MS, 1800000)
        for name, role in config["roles"].items():
            self.assertNotIn("spawn", role, name)
            self.assertNotIn("readonly", role, name)


class TestStateLockProbe(_StateTempDir):
    def test_probe_detects_a_held_lock(self) -> None:
        """Guard for assert_lock_free: a lock held by another open file must be reported as busy."""
        fcntl = bong_common.fcntl
        if fcntl is None:
            self.skipTest("fcntl is unavailable on this platform")
        lock_path = self.work / "held.lock"
        holder = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(holder, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.assert_lock_free(lock_path)
        finally:
            fcntl.flock(holder, fcntl.LOCK_UN)
            os.close(holder)


HEAD = "0123456789abcdef0123456789abcdef01234567"
OLD_HEAD = "fedcba9876543210fedcba9876543210fedcba98"
CHECKS_PASS = json.dumps(
    {"ticket": "7", "head_sha": HEAD, "status": "pass", "results": [], "dirty": False, "gate": True},
    indent=2,
)
REVIEW_PASS = f"Verdict: PASS\nHead: {HEAD}\nRules: none\n"


class TestCheckTimeoutConfig(unittest.TestCase):
    def example(self) -> dict[str, Any]:
        return json.loads(helpers.CONFIG_TEMPLATE.read_text(encoding="utf-8"))

    def test_example_declares_check_timeout(self) -> None:
        self.assertEqual(self.example()["runtime"]["check_timeout_s"], 1800)

    def test_positive_int_is_accepted_and_absent_is_fine(self) -> None:
        config = self.example()
        config["runtime"]["check_timeout_s"] = 1
        bong_common.validate_config(config)
        del config["runtime"]["check_timeout_s"]
        bong_common.validate_config(config)

    def test_zero_string_and_bool_are_rejected(self) -> None:
        for bad in (0, "1800", True):
            with self.subTest(value=bad):
                config = self.example()
                config["runtime"]["check_timeout_s"] = bad
                with self.assertRaisesRegex(ValueError, r"runtime\.check_timeout_s must be an integer >= 1"):
                    bong_common.validate_config(config)


class TestEvidencePaths(unittest.TestCase):
    def test_paths_under_handoffs_with_validated_id(self) -> None:
        root = Path("/repo")
        self.assertEqual(bong_common.HANDOFFS_DIR, ".bong/handoffs")
        self.assertEqual(
            bong_common.checks_evidence_path(root, "#7"),
            Path("/repo/.bong/handoffs/ticket-7-checks.json"),
        )
        self.assertEqual(
            bong_common.review_evidence_path(root, 7),
            Path("/repo/.bong/handoffs/ticket-7-review.md"),
        )

    def test_bad_ticket_id_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid id"):
            bong_common.checks_evidence_path(Path("/repo"), "../7")

    def test_worker_handoff_path_is_the_worker_file_under_handoffs(self) -> None:
        self.assertEqual(
            bong_common.worker_handoff_path(Path("/repo"), "#7"),
            Path("/repo/.bong/handoffs/ticket-7-worker.md"),
        )


class TestParseReviewEvidence(unittest.TestCase):
    def test_pass_with_no_rules(self) -> None:
        parsed = bong_common.parse_review_evidence(REVIEW_PASS)
        self.assertEqual(parsed["verdict"], "PASS")
        self.assertEqual(parsed["head"], HEAD)
        self.assertEqual(parsed["rules"], {})
        self.assertEqual(parsed["problems"], [])

    def test_blocked_with_rule_results(self) -> None:
        text = f"Verdict: BLOCKED\nHead: {HEAD}\nRules: R1 ok, R4 fail\n\n### Blockers\n- none\n"
        parsed = bong_common.parse_review_evidence(text)
        self.assertEqual(parsed["verdict"], "BLOCKED")
        self.assertEqual(parsed["rules"], {"R1": "ok", "R4": "fail"})
        self.assertEqual(parsed["problems"], [])

    def test_blank_lines_before_the_three_lines_are_skipped(self) -> None:
        parsed = bong_common.parse_review_evidence(f"\n\nVerdict: PASS\n\nHead: {HEAD}\n\nRules: none\n")
        self.assertEqual(parsed["verdict"], "PASS")
        self.assertIsNone(parsed["context"])
        self.assertEqual(parsed["problems"], [])

    def test_context_is_read_from_the_fourth_non_empty_line(self) -> None:
        context = "ae" * 32
        parsed = bong_common.parse_review_evidence(f"{REVIEW_PASS}\nContext: {context}\n\nEvidence: tests pass")
        self.assertEqual(parsed["context"], context)
        self.assertEqual(parsed["problems"], [])
        self.assertIsNone(bong_common.parse_review_evidence(f"{REVIEW_PASS}Context: too-short")["context"])

    def test_rule_listed_twice_is_a_problem_and_fail_wins(self) -> None:
        parsed = bong_common.parse_review_evidence(f"Verdict: PASS\nHead: {HEAD}\nRules: R1 fail, R1 ok\n")
        self.assertEqual(parsed["rules"], {"R1": "fail"})
        self.assertEqual(parsed["problems"], ["rule id R1 listed twice on the Rules line"])

    def test_fail_listed_second_also_wins(self) -> None:
        parsed = bong_common.parse_review_evidence(f"Verdict: PASS\nHead: {HEAD}\nRules: R1 ok, R1 fail\n")
        self.assertEqual(parsed["rules"], {"R1": "fail"})
        self.assertEqual(parsed["problems"], ["rule id R1 listed twice on the Rules line"])

    def test_same_outcome_listed_twice_is_still_a_problem(self) -> None:
        parsed = bong_common.parse_review_evidence(f"Verdict: PASS\nHead: {HEAD}\nRules: R2 ok, R2 ok\n")
        self.assertEqual(parsed["rules"], {"R2": "ok"})
        self.assertEqual(parsed["problems"], ["rule id R2 listed twice on the Rules line"])

    def test_missing_rules_line_is_a_problem(self) -> None:
        parsed = bong_common.parse_review_evidence(f"Verdict: PASS\nHead: {HEAD}\n")
        self.assertIsNone(parsed["rules"])
        self.assertEqual(parsed["problems"], ["no 'Rules:' line"])

    def test_malformed_rules_line_is_a_problem(self) -> None:
        parsed = bong_common.parse_review_evidence(f"Verdict: PASS\nHead: {HEAD}\nRules: R1 maybe\n")
        self.assertIsNone(parsed["rules"])
        self.assertEqual(len(parsed["problems"]), 1)
        self.assertIn("malformed", parsed["problems"][0])

    def test_wrong_verdict_and_head_lines_are_named(self) -> None:
        parsed = bong_common.parse_review_evidence("Verdict: pass\nHead: xyz\nRules: none\n")
        self.assertIsNone(parsed["verdict"])
        self.assertIsNone(parsed["head"])
        self.assertEqual(
            parsed["problems"],
            ["line 1 is not 'Verdict: PASS' or 'Verdict: BLOCKED'", "line 2 is not 'Head: <sha>'"],
        )

    def test_empty_text_reports_every_line(self) -> None:
        parsed = bong_common.parse_review_evidence("")
        self.assertEqual(len(parsed["problems"]), 3)
        self.assertEqual(parsed["rules"], None)


class TestReviewHeadMatches(unittest.TestCase):
    def test_equal_and_prefix_of_seven_or_more(self) -> None:
        self.assertTrue(bong_common.review_head_matches(HEAD, HEAD))
        self.assertTrue(bong_common.review_head_matches(HEAD[:7], HEAD))

    def test_short_prefix_other_sha_and_missing_are_refused(self) -> None:
        self.assertFalse(bong_common.review_head_matches(HEAD[:6], HEAD))
        self.assertFalse(bong_common.review_head_matches(OLD_HEAD, HEAD))
        self.assertFalse(bong_common.review_head_matches(None, HEAD))


class TestEvidenceProblems(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.handoffs = self.root / ".bong" / "handoffs"
        self.handoffs.mkdir(parents=True)

    def write_checks(self, text: str) -> None:
        (self.handoffs / "ticket-7-checks.json").write_text(text, encoding="utf-8")

    def write_review(self, text: str) -> None:
        (self.handoffs / "ticket-7-review.md").write_text(text, encoding="utf-8")

    def problems(self, head: str = HEAD, required: tuple[str, ...] = ()) -> list[str]:
        return bong_common.evidence_problems(self.root, "7", head, required_rules=required)

    def test_passing_checks_and_pass_review_are_acceptable(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.write_review(REVIEW_PASS)
        self.assertEqual(self.problems(), [])

    def test_checks_problems_reports_only_the_checks_file(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.assertEqual(bong_common.checks_problems(self.root, "7", HEAD), [])
        self.assertEqual(self.problems(), ["review file .bong/handoffs/ticket-7-review.md is missing"])
        self.assertEqual(
            bong_common.checks_problems(self.root, "7", OLD_HEAD),
            ["checks file .bong/handoffs/ticket-7-checks.json is stale: head 0123456789ab is not fedcba987654"],
        )
        self.write_checks(json.dumps({"head_sha": HEAD, "status": "pass", "gate": True, "dirty": True}))
        self.assertEqual(
            bong_common.checks_problems(self.root, "7", HEAD),
            [
                "checks file .bong/handoffs/ticket-7-checks.json ran on uncommitted changes; "
                "commit, then rerun gate-ticket"
            ],
        )

    def test_missing_checks_file(self) -> None:
        self.write_review(REVIEW_PASS)
        self.assertEqual(self.problems(), ["checks file .bong/handoffs/ticket-7-checks.json is missing"])

    def test_checks_file_not_json(self) -> None:
        self.write_checks("{not json")
        self.write_review(REVIEW_PASS)
        self.assertIn(
            "checks file .bong/handoffs/ticket-7-checks.json is not valid JSON",
            self.problems(),
        )

    def test_checks_status_fail(self) -> None:
        self.write_checks(json.dumps({"head_sha": HEAD, "status": "fail", "gate": True}))
        self.write_review(REVIEW_PASS)
        self.assertEqual(
            self.problems(),
            ["checks file .bong/handoffs/ticket-7-checks.json has status 'fail', not 'pass'"],
        )

    def test_stale_checks_names_both_short_shas(self) -> None:
        self.write_checks(json.dumps({"head_sha": OLD_HEAD, "status": "pass", "gate": True}))
        self.write_review(REVIEW_PASS)
        problems = self.problems()
        self.assertEqual(len(problems), 1)
        self.assertIn("stale", problems[0])
        self.assertIn(OLD_HEAD[:12], problems[0])
        self.assertIn(HEAD[:12], problems[0])

    def test_review_missing(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.assertEqual(self.problems(), ["review file .bong/handoffs/ticket-7-review.md is missing"])

    def test_blocked_review_is_refused(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.write_review(f"Verdict: BLOCKED\nHead: {HEAD}\nRules: none\n")
        self.assertEqual(
            self.problems(),
            ["review file .bong/handoffs/ticket-7-review.md verdict is BLOCKED, not PASS"],
        )

    def test_pass_review_for_old_head_is_stale(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.write_review(f"Verdict: PASS\nHead: {OLD_HEAD}\nRules: none\n")
        problems = self.problems()
        self.assertEqual(len(problems), 1)
        self.assertIn("review file .bong/handoffs/ticket-7-review.md is stale", problems[0])

    def test_checks_not_written_by_gate_ticket_is_refused(self) -> None:
        record = {"ticket": "7", "head_sha": HEAD, "status": "pass", "results": [], "dirty": False, "gate": False}
        self.write_checks(json.dumps(record))
        self.write_review(REVIEW_PASS)
        self.assertEqual(
            self.problems(),
            ["checks file .bong/handoffs/ticket-7-checks.json was not written by gate-ticket; rerun gate-ticket"],
        )

    def test_checks_without_a_gate_key_is_refused(self) -> None:
        self.write_checks(json.dumps({"head_sha": HEAD, "status": "pass", "results": [], "dirty": False}))
        self.write_review(REVIEW_PASS)
        self.assertEqual(
            self.problems(),
            ["checks file .bong/handoffs/ticket-7-checks.json was not written by gate-ticket; rerun gate-ticket"],
        )

    def test_checks_that_ran_on_uncommitted_changes_are_refused(self) -> None:
        record = {"ticket": "7", "head_sha": HEAD, "status": "pass", "results": [], "dirty": True, "gate": True}
        self.write_checks(json.dumps(record))
        self.write_review(REVIEW_PASS)
        self.assertEqual(
            self.problems(),
            [
                "checks file .bong/handoffs/ticket-7-checks.json ran on uncommitted changes; "
                "commit, then rerun gate-ticket"
            ],
        )

    def test_rule_listed_twice_with_a_fail_is_refused_as_both(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.write_review(f"Verdict: PASS\nHead: {HEAD}\nRules: R1 fail, R1 ok\n")
        self.assertEqual(
            self.problems(required=("R1",)),
            [
                "review file .bong/handoffs/ticket-7-review.md: rule id R1 listed twice on the Rules line",
                "review file .bong/handoffs/ticket-7-review.md marks rule R1 as fail",
            ],
        )

    def test_review_head_prefix_of_seven_is_accepted(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.write_review(f"Verdict: PASS\nHead: {HEAD[:7]}\nRules: none\n")
        self.assertEqual(self.problems(), [])

    def test_failed_rule_is_named(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.write_review(f"Verdict: PASS\nHead: {HEAD}\nRules: R1 ok, R4 fail\n")
        self.assertEqual(
            self.problems(),
            ["review file .bong/handoffs/ticket-7-review.md marks rule R4 as fail"],
        )

    def test_required_rule_absent_from_line_is_named(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.write_review(f"Verdict: PASS\nHead: {HEAD}\nRules: R1 ok\n")
        self.assertEqual(self.problems(), [])
        self.assertEqual(
            self.problems(required=("R1", "R7")),
            ["review file .bong/handoffs/ticket-7-review.md does not list required rule R7"],
        )

    def test_rules_none_with_required_rule_is_missing_it(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.write_review(REVIEW_PASS)
        self.assertEqual(
            self.problems(required=("R7",)),
            ["review file .bong/handoffs/ticket-7-review.md does not list required rule R7"],
        )

    def test_missing_rules_line_names_the_file(self) -> None:
        self.write_checks(CHECKS_PASS)
        self.write_review(f"Verdict: PASS\nHead: {HEAD}\n")
        self.assertEqual(
            self.problems(),
            [
                "review file .bong/handoffs/ticket-7-review.md: no 'Rules:' line",
                "review file .bong/handoffs/ticket-7-review.md has no usable Rules: line",
            ],
        )


class TestTicketHeadSha(unittest.TestCase):
    def test_returns_branch_head_and_fails_for_missing_branch(self) -> None:
        repo = helpers.make_repo()
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        head = bong_common.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        bong_common.run_cmd(["git", "branch", "bong/ticket-7", "HEAD"], cwd=repo)
        self.assertEqual(bong_common.ticket_head_sha(repo, "#7"), head)
        with self.assertRaises(RuntimeError):
            bong_common.ticket_head_sha(repo, "8")


GH_CLASH_STDERR = """specify only one of --comments or --json

Display the title, body, and other information about an issue.

When `--comments` is used, terminal output includes the issue details and comments.
When output is piped or redirected, only the comments are printed.

With `--web` flag, open the issue in a web browser instead.

For more information about output formatting flags, see `gh help formatting`.

USAGE
  gh issue view {<number> | <url>} [flags]

FLAGS
  -c, --comments[=true|false]   View issue comments
  -q, --jq expression           Filter JSON output using a jq expression
      --json fields             Output JSON with the specified fields
  -t, --template string         Format JSON output using a Go template; see "gh help formatting"
  -w, --web[=true|false]        Open an issue in the browser

INHERITED FLAGS
      --help[=true|false]        Show help for command
  -R, --repo [HOST/]OWNER/REPO   Select another repository using the [HOST/]OWNER/REPO format

JSON FIELDS
  assignees, author, blockedBy, blocking, body, closed, closedAt,
  closedByPullRequestsReferences, comments, createdAt, id, isPinned, issueType,
  labels, milestone, number, parent, projectCards, projectItems, reactionGroups,
  state, stateReason, subIssues, subIssuesSummary, title, updatedAt, url

LEARN MORE
  Use `gh <command> <subcommand> --help` for more information about a command.
  Read the manual at https://cli.github.com/manual
  Learn about exit codes using `gh help exit-codes`
  Learn about accessibility experiences using `gh help accessibility`

"""

GT_CLASH_STDERR = """Error: --comments cannot be combined with --json, --jq or --csv; use gt issue comment list <number> --json
"""


GT_CLASH_LINE = "Error: --comments cannot be combined with --json, --jq or --csv; use gt issue comment list <number> --json"
GIT_CONFLICT_OUTPUT = (
    "Auto-merging a.py\n"
    "CONFLICT (content): Merge conflict in a.py\n"
    "\n"
    "Automatic merge failed; fix conflicts and then commit the result.\n"
)


class TestErrorDetail(unittest.TestCase):
    @staticmethod
    def proc(stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["tool"], 1, stdout=stdout, stderr=stderr)

    def test_gh_usage_error_keeps_only_the_decisive_line(self) -> None:
        detail = bong_common.error_detail(self.proc(stderr=GH_CLASH_STDERR))
        self.assertEqual(detail, "specify only one of --comments or --json")

    def test_gt_one_line_error_is_returned_unchanged(self) -> None:
        self.assertEqual(bong_common.error_detail(self.proc(stderr=GT_CLASH_STDERR)), GT_CLASH_LINE)

    def test_output_without_a_help_heading_is_returned_whole(self) -> None:
        detail = bong_common.error_detail(self.proc(stderr=GIT_CONFLICT_OUTPUT))
        self.assertEqual(
            detail,
            "Auto-merging a.py\nCONFLICT (content): Merge conflict in a.py\n\nAutomatic merge failed; "
            "fix conflicts and then commit the result.",
        )

    def test_a_line_that_only_starts_like_a_heading_is_not_one(self) -> None:
        detail = bong_common.error_detail(self.proc(stderr="fatal: bad value\noptions: x is invalid\n"))
        self.assertEqual(detail, "fatal: bad value\noptions: x is invalid")

    def test_cobra_error_before_usage_keeps_the_error_line(self) -> None:
        stderr = "Error: unknown flag: --x\nUsage:\n  tool cmd [flags]\n\nFlags:\n  -h\n"
        self.assertEqual(bong_common.error_detail(self.proc(stderr=stderr)), "Error: unknown flag: --x")

    def test_help_before_the_error_returns_the_last_paragraph(self) -> None:
        stderr = "Usage: tool [flags]\n\nFlags:\n  -h\n\ntool: error: bad value\n"
        self.assertEqual(bong_common.error_detail(self.proc(stderr=stderr)), "tool: error: bad value")

    def test_stdout_is_used_when_stderr_is_empty(self) -> None:
        self.assertEqual(bong_common.error_detail(self.proc(stdout="out line\n", stderr="")), "out line")

    def test_run_cmd_failure_ends_with_the_decisive_line_and_omits_the_help(self) -> None:
        code = "import sys; sys.stderr.write(sys.stdin.read()); sys.exit(1)"
        with self.assertRaises(RuntimeError) as ctx:
            bong_common.run_cmd([sys.executable, "-c", code], input_text=GH_CLASH_STDERR)
        message = str(ctx.exception)
        self.assertTrue(message.endswith("\nspecify only one of --comments or --json"), message)
        self.assertNotIn("USAGE", message)

    def test_usage_first_then_an_error_paragraph_returns_the_error(self) -> None:
        stderr = "Usage: tool [flags]\n\nFlags:\n  -h\n\nError: bad thing\n\nRun 'tool --help' for usage."
        self.assertEqual(bong_common.error_detail(self.proc(stderr=stderr)), "Error: bad thing")

    def test_name_heading_starts_the_help_and_the_decisive_line_is_kept(self) -> None:
        stderr = "NAME:\n   tea issues - list\n\nUSAGE:\n   tea issues [flags]\n\nflag provided but not defined: -x"
        self.assertEqual(bong_common.error_detail(self.proc(stderr=stderr)), "flag provided but not defined: -x")

    def test_error_paragraph_follows_the_first_paragraph_on_a_new_line(self) -> None:
        stderr = "warning: config is old\n\nError: unknown flag: --x\n\nUsage:\n  tool cmd"
        self.assertEqual(
            bong_common.error_detail(self.proc(stderr=stderr)),
            "warning: config is old\nError: unknown flag: --x",
        )

    def test_error_description_after_the_first_paragraph_is_added_below_it(self) -> None:
        stderr = (
            "specify only one of --a or --b\n\nThis command exits with an error if the issue is missing.\n\n"
            "USAGE\n  tool view"
        )
        self.assertEqual(
            bong_common.error_detail(self.proc(stderr=stderr)),
            "specify only one of --a or --b\nThis command exits with an error if the issue is missing.",
        )

    def test_first_paragraph_with_the_word_error_is_returned_alone(self) -> None:
        stderr = "Error: unknown flag: --x\n\nThis error is printed twice.\n\nUsage:\n  tool cmd"
        self.assertEqual(bong_common.error_detail(self.proc(stderr=stderr)), "Error: unknown flag: --x")

    def test_incorrect_usage_line_before_the_help_is_kept(self) -> None:
        stderr = "Incorrect Usage: flag provided but not defined: -x\n\nNAME:\n   tea issues - list\n\nUSAGE:\n   tea issues"
        self.assertEqual(
            bong_common.error_detail(self.proc(stderr=stderr)),
            "Incorrect Usage: flag provided but not defined: -x",
        )


class TestReviewDepth(unittest.TestCase):
    """The 'Review depth:' declaration, the review.deep_paths floor and the Lenses line of a deep review."""

    def test_standard_and_deep_values(self) -> None:
        self.assertEqual(bong_common.parse_review_depth_value("standard"), ([], ""))
        self.assertEqual(bong_common.parse_review_depth_value(" `Standard` "), ([], ""))
        self.assertEqual(
            bong_common.parse_review_depth_value("deep (data, security, data)"), (["security", "data"], "")
        )
        self.assertEqual(bong_common.parse_review_depth_value("Deep(API,money)"), (["api", "money"], ""))

    def test_bad_values_are_errors_not_standard(self) -> None:
        for value, fragment in (
            ("deep", "names no lens"),
            ("deep ()", "names no lens"),
            ("deep (security, speed)", "unknown lens(es) speed"),
            ("deeper (security)", "cannot be read"),
            ("high", "cannot be read"),
            ("", "cannot be read"),
        ):
            with self.subTest(value=value):
                lenses, error = bong_common.parse_review_depth_value(value)
                self.assertEqual(lenses, [])
                self.assertIn(fragment, error)

    def test_body_without_the_line_is_standard_and_fenced_lines_are_ignored(self) -> None:
        self.assertEqual(bong_common.parse_review_depth("Touches: src/**\n- [ ] works\n"), ([], ""))
        fenced = "```\nReview depth: deep (data)\n```\n"
        self.assertEqual(bong_common.parse_review_depth(fenced), ([], ""))
        body = "Touches: db/**\n- Review depth: deep (data)\n"
        self.assertEqual(bong_common.parse_review_depth(body), (["data"], ""))

    def test_two_depth_lines_are_an_error(self) -> None:
        lenses, error = bong_common.parse_review_depth("Review depth: standard\nReview depth: deep (data)\n")
        self.assertEqual(lenses, [])
        self.assertIn("more than one", error)

    def test_floor_adds_the_lenses_of_entries_that_overlap_the_touches(self) -> None:
        config = {
            "review": {
                "deep_paths": [
                    {"paths": ["db/migrations/**"], "lenses": ["data"]},
                    {"paths": ["src/auth/**", "src/session.py"], "lenses": ["security", "api"]},
                ]
            }
        }
        self.assertEqual(bong_common.review_floor_lenses(config, ["src/ui/**"]), [])
        self.assertEqual(bong_common.review_floor_lenses(config, ["db/**"]), ["data"])
        self.assertEqual(
            bong_common.review_floor_lenses(config, ["src/**", "db/migrations/0002.sql"]), ["security", "data", "api"]
        )
        self.assertEqual(bong_common.review_floor_lenses({}, ["db/**"]), [])
        self.assertEqual(bong_common.review_floor_lenses({"review": {"deep_paths": []}}, ["db/**"]), [])

    def test_validate_config_accepts_a_floor_and_rejects_bad_entries(self) -> None:
        config = json.loads(helpers.CONFIG_TEMPLATE.read_text(encoding="utf-8"))
        self.assertEqual(config["review"], {"deep_paths": []})
        config["review"]["deep_paths"] = [{"paths": ["db/migrations/**"], "lenses": ["data"]}]
        bong_common.validate_config(config)
        for deep_paths, fragment in (
            ({"db/**": ["data"]}, "review.deep_paths must be a list"),
            (["db/**"], "review.deep_paths[0] must be an object"),
            ([{"paths": [], "lenses": ["data"]}], "review.deep_paths[0].paths must be a non-empty list"),
            ([{"paths": ["/"], "lenses": ["data"]}], "review.deep_paths[0].paths entry '/' matches no path"),
            ([{"paths": ["db/**"], "lenses": []}], "review.deep_paths[0].lenses must be a non-empty list"),
            ([{"paths": ["db/**"], "lenses": ["speed"]}], "unknown lens(es) speed"),
        ):
            with self.subTest(deep_paths=deep_paths):
                config["review"]["deep_paths"] = deep_paths
                with self.assertRaises(ValueError) as ctx:
                    bong_common.validate_config(config)
                self.assertIn(fragment, str(ctx.exception))
        config["review"] = []
        with self.assertRaisesRegex(ValueError, "review must be an object"):
            bong_common.validate_config(config)

    def test_lenses_line_is_the_fifth_non_empty_line(self) -> None:
        context = "ae" * 32
        text = f"{REVIEW_PASS}Context: {context}\n\nLenses: security ok, data fail\n\nBlockers: none\n"
        self.assertEqual(bong_common.parse_review_lenses(text), ({"security": "ok", "data": "fail"}, []))
        parsed = bong_common.parse_review_evidence(text)
        self.assertEqual((parsed["verdict"], parsed["context"], parsed["problems"]), ("PASS", context, []))

    def test_missing_malformed_and_repeated_lenses_lines(self) -> None:
        header = f"{REVIEW_PASS}Context: {'ae' * 32}\n"
        lenses, problems = bong_common.parse_review_lenses(header + "Blockers: none\n")
        self.assertIsNone(lenses)
        self.assertIn("line right after the header", problems[0])
        for line in ("Lenses: security", "Lenses: speed ok", "Lenses:"):
            with self.subTest(line=line):
                lenses, problems = bong_common.parse_review_lenses(header + line + "\n")
                self.assertIsNone(lenses)
                self.assertIn("malformed", problems[0])
        lenses, problems = bong_common.parse_review_lenses(header + "Lenses: data fail, data ok\n")
        self.assertEqual(lenses, {"data": "fail"})
        self.assertEqual(problems, ["lens data listed twice on the Lenses line"])


class TestLensEvidence(unittest.TestCase):
    """evidence_problems with required lenses; without them a review is read exactly as before."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        handoffs = self.root / ".bong" / "handoffs"
        handoffs.mkdir(parents=True)
        (handoffs / "ticket-7-checks.json").write_text(CHECKS_PASS, encoding="utf-8")
        self.review = handoffs / "ticket-7-review.md"
        self.context = "ae" * 32

    def problems(self, lenses_line: str | None, required: tuple[str, ...], verdict: str = "PASS") -> list[str]:
        text = f"Verdict: {verdict}\nHead: {HEAD}\nRules: none\nContext: {self.context}\n"
        if lenses_line is not None:
            text += lenses_line + "\n"
        self.review.write_text(text + "\nBlockers: none\n", encoding="utf-8")
        return bong_common.evidence_problems(self.root, "7", HEAD, (), self.context, required)

    def test_standard_review_ignores_any_lenses_line(self) -> None:
        self.assertEqual(self.problems(None, ()), [])
        self.assertEqual(self.problems("Lenses: data fail", ()), [])

    def test_complete_deep_review_is_acceptable(self) -> None:
        self.assertEqual(self.problems("Lenses: security ok, data ok", ("security", "data")), [])
        self.assertEqual(self.problems("Lenses: data ok, security ok, api ok", ("security", "data")), [])

    def test_deep_review_without_a_lenses_line_is_refused(self) -> None:
        problems = self.problems(None, ("data",))
        self.assertEqual(len(problems), 1)
        self.assertIn("ticket-7-review.md: no 'Lenses:", problems[0])

    def test_missing_required_lens_is_refused(self) -> None:
        self.assertEqual(
            self.problems("Lenses: security ok", ("security", "data")),
            ["review file .bong/handoffs/ticket-7-review.md does not list required lens data"],
        )

    def test_failed_lens_with_a_pass_verdict_is_refused(self) -> None:
        self.assertEqual(
            self.problems("Lenses: security ok, data fail", ("security", "data")),
            ["review file .bong/handoffs/ticket-7-review.md marks lens data as fail"],
        )


if __name__ == "__main__":
    unittest.main()
