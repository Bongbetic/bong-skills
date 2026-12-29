"""Harness detection and model listing."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import SCRIPTS_DIR

import bong_harness

CODEX = json.dumps({"models": [
    {"slug": "m-1", "visibility": "list", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "max"}]},
    {"slug": "m-hidden", "visibility": "hide"}]})
PI = "provider  model  context\nacme  fast-1  1M\nother  big/2  200K\n"
COPILOT = '  `logLevel`: text\n    - "default"\n\n  `model`: AI model to use\n    - "a-1"\n    - "b-2"\n\n  `mouse`: text\n    - "on"\n'


class DetectTests(unittest.TestCase):
    def test_each_harness_is_found_by_its_own_marker(self) -> None:
        for name, item in bong_harness.HARNESSES.items():
            for marker in item["markers"]:
                with self.subTest(marker=marker):
                    self.assertEqual(bong_harness.detect({marker: "1"}, [])["harness"], name)

    def test_nested_markers_use_the_nearest_process(self) -> None:
        env = {"CLAUDECODE": "1", "COPILOT_CLI": "1"}
        self.assertEqual(bong_harness.detect(env, ["sh", "copilot", "bash", "claude"])["harness"], "copilot")
        self.assertEqual(bong_harness.detect(env, ["sh", "claude", "bash", "copilot"])["harness"], "claude-code")
        agy_env = {"CLAUDECODE": "1", "ANTIGRAVITY_CONVERSATION_ID": "conv-1"}
        self.assertEqual(bong_harness.detect(agy_env, ["bash", "agy", "claude"])["harness"], "antigravity")
        self.assertEqual(bong_harness.detect(agy_env, ["bash", "language_server", "antigravity", "claude"])["harness"],
                         "antigravity")
        self.assertEqual(bong_harness.detect(agy_env, ["bash", "claude", "agy"])["harness"], "claude-code")

    def test_codex_sandbox_hides_its_parents(self) -> None:
        found = bong_harness.detect({"CLAUDECODE": "1", "CODEX_THREAD_ID": "x"}, ["sh"])
        self.assertEqual((found["harness"], found["basis"]), ("codex", "hidden-parents"))

    def test_unresolved_conflict_and_no_marker_never_guess(self) -> None:
        found = bong_harness.detect({"CLAUDECODE": "1", "PI_CODING_AGENT": "true"}, ["sh"])
        self.assertIsNone(found["harness"])
        self.assertEqual(found["candidates"], ["claude-code", "pi"])
        self.assertIsNone(bong_harness.detect({}, ["claude"])["harness"])

    def test_vscode_marker_is_used_only_without_a_stronger_one(self) -> None:
        vscode = {"AI_AGENT": "github_copilot_vscode_agent", "TERM_PROGRAM": "vscode"}
        self.assertEqual(bong_harness.detect(vscode, [])["harness"], "copilot")
        self.assertEqual(bong_harness.detect({**vscode, "CODEX_THREAD_ID": "x"}, [])["harness"], "codex")
        self.assertEqual(bong_harness.detect({**vscode, "CLAUDECODE": "1"}, [])["harness"], "claude-code")
        self.assertIsNone(bong_harness.detect({"TERM_PROGRAM": "vscode"}, [])["harness"])
        agy_weak = {"ANTIGRAVITY_AGENT": "1"}
        self.assertEqual(bong_harness.detect(agy_weak, [])["harness"], "antigravity")
        self.assertEqual(bong_harness.detect({**agy_weak, "CLAUDECODE": "1"}, [])["harness"], "claude-code")

    def test_surface_is_reported_only_when_the_harness_names_it(self) -> None:
        self.assertEqual(bong_harness.surface("claude-code", {"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"}), "claude-desktop")
        self.assertEqual(bong_harness.surface("claude-code", {}), "unknown")
        self.assertEqual(bong_harness.surface("codex", {"TERM_PROGRAM": "vscode"}), "unknown")

    def test_explicit_choice_wins_and_must_be_known(self) -> None:
        self.assertEqual(bong_harness.detect({}, [], "pi"), {"harness": "pi", "basis": "chosen"})
        self.assertEqual(bong_harness.detect({"CLAUDECODE": "1"}, [], "pi")["conflict"], "claude-code")
        with self.assertRaises(ValueError):
            bong_harness.detect({}, [], "nope")


class AncestorTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ps"), "ps is not installed")
    def test_ps_fallback_names_the_parents(self) -> None:
        with mock.patch.object(bong_harness, "Path", return_value=Path("/nonexistent")):
            names = bong_harness.ancestors()
        self.assertTrue(names)
        self.assertNotIn("", names)


class ModelTests(unittest.TestCase):
    def listed(self, name: str, text: str, env: dict[str, str] | None = None) -> dict:
        with mock.patch.object(bong_harness.shutil, "which", return_value="/bin/" + name):
            return bong_harness.models(name, env or {}, lambda argv: text)

    def test_listings_are_parsed(self) -> None:
        self.assertEqual(self.listed("codex", CODEX)["models"], [{"id": "m-1", "efforts": ["low", "max"]}])
        self.assertEqual([m["id"] for m in self.listed("pi", PI)["models"]], ["acme/fast-1", "other/big/2"])
        self.assertEqual([m["id"] for m in self.listed("copilot", COPILOT)["models"]], ["a-1", "b-2"])

    def test_changed_output_falls_back_to_typing_a_name(self) -> None:
        for name in ("codex", "pi", "copilot"):
            for text in ("", "nonsense", "[]", '{"models": [1]}'):
                with self.subTest(name=name, text=text):
                    result = self.listed(name, text)
                    self.assertEqual((result["source"], result["models"]), ("unavailable", []))

    def test_pi_reports_its_current_model(self) -> None:
        env = {"PI_PROVIDER": "acme", "PI_MODEL": "fast-1", "PI_REASONING_LEVEL": "high"}
        self.assertEqual(self.listed("pi", PI, env)["current"], {"model": "acme/fast-1", "effort": "high"})

    def test_claude_code_runs_nothing(self) -> None:
        # antigravity now lists with its own command when agy is installed; without the binary it runs nothing either.
        for name in ("claude-code", "antigravity"):
            with self.subTest(name=name), mock.patch.object(bong_harness.shutil, "which", return_value=None):
                result = bong_harness.models(name, {}, lambda argv: self.fail("no command expected"))
                self.assertEqual(result["source"], "aliases")


class SourceRunTests(unittest.TestCase):
    """Read-only planning commands run from the source package. Everything else still refuses."""

    def call(self, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (Path(folder) / "plan.md").write_text("# T\n", encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPTS_DIR / script), *args], cwd=folder, text=True,
                              capture_output=True, check=False, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})

    def test_capabilities_needs_no_project_and_prints_the_harness_report(self) -> None:
        result = self.call("bong_build.py", "capabilities", "--harness", "pi")
        payload = json.loads(result.stdout)
        self.assertEqual(payload["harness"], "pi")
        if payload.get("status") == "ok":
            self.assertFalse(payload["resumable"])
        self.assertEqual(result.stdout.count("\n"), 1)  # One compact JSON line, as before.

    def test_resumable_flags_and_custom_harnesses(self) -> None:
        self.assertTrue(bong_harness.is_resumable("claude-code"))
        self.assertTrue(bong_harness.is_resumable("codex"))
        self.assertTrue(bong_harness.is_resumable("antigravity"))
        self.assertFalse(bong_harness.is_resumable("pi"))
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "harnesses.json").write_text(json.dumps({
                "my-agent": {"markers": ["MY_AGENT_ID"], "aliases": ["fast", "deep"], "resumable": True},
                "pi": {"markers": ["OVERRIDE_ME"], "resumable": True},  # Built-in must not be overridden.
            }), encoding="utf-8")
            custom = bong_harness.load_custom_harnesses(Path(tmp))
            self.assertIn("my-agent", custom)
            self.assertTrue(custom["my-agent"]["resumable"])
            self.assertNotIn("pi", custom)


if __name__ == "__main__":
    unittest.main()
