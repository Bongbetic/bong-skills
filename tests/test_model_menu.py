"""Model menu: the harness's own model list grouped by family, accept checks against it, model defaults in config,
and the choices offered for a stopped ticket. Listings are injected or mocked; no real CLI runs."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  # Places the scripts directory on sys.path.
import bong_build
import bong_harness
import bong_tracker
from tests import test_build as tb

AGY_ROWS = (
    ("gemini-helium-high", "Gemini Helium (High)"),
    ("gemini-helium-xhigh", "Gemini Helium (XHigh)"),
    ("gemini-helium-medium", "Gemini Helium (Medium)"),
    ("gemini-helium-low", "Gemini Helium (Low)"),
    ("gemini-pro-orchestrator-neon", "Orchestrator (Neon)"),
    ("claude-opus-5-5-low", "Claude Opus 5.5 (Low)"),
)
AGY = "Fetching available models...\n" + "".join(f"{slug}\t{name}\n" for slug, name in AGY_ROWS)
CODEX = json.dumps({"models": [
    {"slug": "gpt-6.1-terra", "visibility": "list",
     "supported_reasoning_levels": [{"effort": "medium"}, {"effort": "high"}]},
    {"slug": "small-fast", "visibility": "list", "supported_reasoning_levels": []},
    {"slug": "m-hidden", "visibility": "hide"}]})


def listed(name: str, text: str) -> dict:
    with mock.patch.object(bong_harness.shutil, "which", return_value="/bin/" + bong_harness.HARNESSES[name]["binary"]):
        return bong_harness.models(name, {}, lambda argv: text)


AGY_MODELS = listed("antigravity", AGY)
AGY_LISTING = {"source": "agy models", "models": AGY_MODELS["models"]}
REAL_CAPABILITIES = bong_harness.capabilities  # Captured before the suite's BuildTests mocks start.
CODEX_LISTING = {"source": "codex debug models", "models": bong_harness._codex_models(CODEX)}
BAD_IMPLS = ["def sub(a, b): return a + b\n", "def sub(a, b): return a * b\n", "def sub(a, b): return a // b\n"]


def formed(item: dict) -> set[str]:
    """The names one family entry of the menu can produce: the bare family, or the family with one effort."""
    return {item["family"], *(f"{item['family']} ({effort})" for effort in item.get("efforts", []))}


class ListingTests(unittest.TestCase):
    def test_agy_rows_are_parsed_with_their_slugs(self) -> None:
        result = listed("antigravity", AGY)
        self.assertEqual(result["source"], "agy models")
        self.assertEqual(result["models"][0], {"id": "Gemini Helium (High)", "slug": "gemini-helium-high"})
        self.assertEqual([m["slug"] for m in result["models"] if "slug" in m], [slug for slug, _ in AGY_ROWS])
        self.assertEqual(result["models"][-1], {"id": "inherit"})  # Kept beside the listed models on success.

    def test_garbage_listing_falls_back_to_aliases_and_says_so(self) -> None:
        for text in ("", "Fetching available models...\n", "nonsense", "bad row\tName", "\t\tx", "[]"):
            with self.subTest(text=text):
                result = listed("antigravity", text)
                self.assertEqual(result["source"], "aliases")
                self.assertEqual([m["id"] for m in result["models"]], ["inherit", "pro", "flash", "flash_lite"])
                self.assertIn("Listing failed", result["note"])

    def test_missing_binary_uses_aliases_for_antigravity_and_nothing_for_codex(self) -> None:
        with mock.patch.object(bong_harness.shutil, "which", return_value=None):
            result = bong_harness.models("antigravity", {}, lambda argv: self.fail("no command expected"))
            self.assertEqual(result["source"], "aliases")
            self.assertIn("Listing failed", result["note"])
            codex = bong_harness.models("codex", {}, lambda argv: self.fail("no command expected"))
        self.assertEqual((codex["source"], codex["models"]), ("unavailable", []))

    def test_alias_only_harness_lists_nothing(self) -> None:
        result = bong_harness.models("claude-code", {}, lambda argv: self.fail("no command expected"))
        self.assertEqual([m["id"] for m in result["models"]], ["fable", "opus", "sonnet", "haiku"])


class GroupingTests(unittest.TestCase):
    def test_efforts_group_under_their_family_in_harness_order(self) -> None:
        menu = bong_harness.model_families(AGY_MODELS["models"])
        self.assertEqual(menu[0], {"family": "Gemini Helium", "efforts": ["High", "XHigh", "Medium", "Low"]})
        self.assertEqual(menu[1], {"family": "Orchestrator (Neon)"})
        self.assertEqual(menu[2], {"family": "Claude Opus 5.5", "efforts": ["Low"]})

    def test_only_effort_words_split_off_a_family(self) -> None:
        self.assertEqual(bong_harness.model_families([{"id": "Orchestrator (Neon)"}]), [{"family": "Orchestrator (Neon)"}])
        self.assertEqual(bong_harness.model_families([{"id": "Model (ultra)"}]), [{"family": "Model", "efforts": ["ultra"]}])

    def test_codex_efforts_come_from_its_listing(self) -> None:
        self.assertEqual(bong_harness.model_families(CODEX_LISTING["models"]), [
            {"family": "gpt-6.1-terra", "efforts": ["medium", "high"], "bare": True}, {"family": "small-fast"}])

    def test_every_listed_model_is_reachable_from_the_menu(self) -> None:
        samples = {"antigravity": AGY_MODELS["models"], "codex": CODEX_LISTING["models"],
                   "claude-code": bong_harness.models("claude-code", {}, lambda argv: "")["models"]}
        for name, models in samples.items():
            menu = bong_harness.model_families(models)
            for model in models:
                with self.subTest(harness=name, model=model["id"]):
                    self.assertTrue(any(model["id"] in formed(item) for item in menu))

    def test_accepted_names_cover_codex_efforts_and_slugs_but_not_a_bare_agy_family(self) -> None:
        names = bong_harness.accepted_names(CODEX_LISTING["models"])
        self.assertIn("gpt-6.1-terra (medium)", names)
        self.assertNotIn("gpt-6.1-terra (low)", names)
        agy = bong_harness.accepted_names(AGY_MODELS["models"])
        self.assertIn("gemini-helium-high", agy)
        self.assertIn("Gemini Helium (High)", agy)
        self.assertNotIn("Gemini Helium", agy)


class BuildCase(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def plan(self, name: str = "sub.md") -> object:
        path = self.case.repo / "docs" / "plans" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(tb.PLAN.format(verification=tb.CHECK))
        return path

    def accept_as(self, harness: str, worker: str, reviewer: str, listing, path=None) -> dict:
        path = path or self.plan()
        rev = bong_tracker.plan_revision(path.read_text())
        with mock.patch.object(bong_build.bong_harness, "detect", return_value={"harness": harness}), \
                mock.patch.object(bong_build.bong_harness, "models", return_value=listing):
            return self.case.ok("accept", str(path), "--revision", rev, "--worker-model", worker,
                                "--reviewer-model", reviewer, "--tracking", "local", "--delivery", "branch")

    def settings(self) -> dict:
        return json.loads((self.case.top / "home" / "settings.json").read_text())


class PreviewTests(BuildCase):
    def test_compact_preview_offers_the_menu_when_nothing_is_remembered(self) -> None:
        with mock.patch.object(bong_build.bong_harness, "capabilities",
                               return_value={"status": "ok", "harness": "codex", **CODEX_LISTING, "current": {}}):
            preview = self.case.ok("accept", str(self.plan()), "--compact")
        self.assertNotIn("models", preview["harness"])
        menu = preview["model_menu"]
        self.assertEqual(menu["source"], "codex debug models")
        self.assertEqual(menu["families"], [{"family": "gpt-6.1-terra", "efforts": ["medium", "high"], "bare": True},
                                            {"family": "small-fast"}])
        self.assertEqual((menu["remembered"], menu["unlisted"]), ({}, []))
        self.assertIn("<family> (<effort>)", menu["name_format"])

    def test_compact_preview_keeps_the_menu_with_remembered_models(self) -> None:
        self.case.accept()  # Remembers small and large for codex.
        with mock.patch.object(bong_build.bong_harness, "capabilities",
                               return_value={"status": "ok", "harness": "codex", **CODEX_LISTING}):
            preview = self.case.ok("accept", str(self.plan()), "--compact")
        self.assertNotIn("models", preview["harness"])
        self.assertEqual(preview["model_menu"]["remembered"], {"worker": "small", "reviewer": "large"})
        self.assertTrue(preview["model_menu"]["families"])

    def test_remembered_name_the_list_no_longer_offers_is_reported(self) -> None:
        self.case.accept()
        listing = {"status": "ok", "harness": "codex", "source": "codex debug models", "models": [{"id": "large"}]}
        with mock.patch.object(bong_build.bong_harness, "capabilities", return_value=listing):
            preview = self.case.ok("accept", str(self.plan()), "--compact")
        self.assertEqual(preview["model_menu"]["unlisted"], ["small"])

    def test_aliases_and_failed_listing_report_nothing_unlisted_and_say_why(self) -> None:
        self.case.accept()
        aliases = {"status": "ok", "harness": "codex", "source": "aliases", "models": [{"id": "opus"}],
                   "note": "Listing failed: OSError. Choose one of these aliases or type a full name."}
        with mock.patch.object(bong_build.bong_harness, "capabilities", return_value=aliases):
            preview = self.case.ok("accept", str(self.plan()), "--compact")
        self.assertEqual(preview["model_menu"]["unlisted"], [])
        self.assertIn("Listing failed", preview["model_menu"]["note"])
        failed = {"status": "unavailable", "harness": "codex", "source": "unavailable", "models": [],
                  "note": "Choose from the model picker or type a name. Listing failed: OSError"}
        with mock.patch.object(bong_build.bong_harness, "capabilities", return_value=failed):
            preview = self.case.ok("accept", str(self.plan()), "--compact")
        self.assertEqual((preview["model_menu"]["families"], preview["model_menu"]["unlisted"]), ([], []))
        self.assertIn("Listing failed", preview["model_menu"]["note"])

    def test_full_preview_keeps_the_raw_list_and_adds_the_menu(self) -> None:
        with mock.patch.object(bong_build.bong_harness, "capabilities", return_value={
                "status": "ok", "harness": "codex", **CODEX_LISTING}):
            preview = self.case.ok("accept", str(self.plan()))
        self.assertEqual(preview["harness"]["models"], CODEX_LISTING["models"])
        self.assertIn("families", preview["model_menu"])

    def test_next_tells_the_agent_to_ask_with_the_harness_question_tool(self) -> None:
        with mock.patch.object(bong_build.bong_harness, "capabilities", return_value={
                "status": "ok", "harness": "codex", **CODEX_LISTING}):
            preview = self.case.ok("accept", str(self.plan()), "--compact")
        for phrase in ("your harness's own question tool", "remembered model first", "defaults, not", "type a name"):
            self.assertIn(phrase, preview["next"])


class AcceptNameTests(BuildCase):
    def test_slug_is_stored_as_its_display_name(self) -> None:
        done = self.accept_as("antigravity", "gemini-helium-high", "Claude Opus 5.5 (Low)", AGY_LISTING)
        self.assertNotIn("model_notes", done)
        self.assertEqual(self.settings()["models"]["antigravity"]["worker"], "Gemini Helium (High)")
        begun = self.case.ok("begin", "1-T1")
        self.assertIn("model Gemini Helium (High)", begun["next"])

    def test_unknown_name_gets_a_note_and_is_still_accepted(self) -> None:
        done = self.accept_as("antigravity", "gemini-helium-hgh", "Claude Opus 5.5 (Low)", AGY_LISTING)
        self.assertEqual(done["status"], "ok")
        self.assertEqual(len(done["model_notes"]), 1)
        self.assertIn("gemini-helium-hgh", done["model_notes"][0])
        self.assertIn("gemini-helium-high", done["model_notes"][0])
        self.assertFalse(any("gemini-helium-hgh" in w for w in done.get("warnings", [])))
        self.assertEqual(self.settings()["models"]["antigravity"]["worker"], "gemini-helium-hgh")

    def test_alias_source_gives_no_notes(self) -> None:
        aliases = {"source": "aliases", "models": [{"id": "fable"}, {"id": "opus"}]}
        done = self.accept_as("claude-code", "unlisted-name", "opus", aliases)
        self.assertEqual(done["status"], "ok")
        self.assertNotIn("model_notes", done)

    def test_failed_listing_never_blocks_accept(self) -> None:
        path = self.plan()
        rev = bong_tracker.plan_revision(path.read_text())
        with mock.patch.object(bong_build.bong_harness, "detect", return_value={"harness": "antigravity"}), \
                mock.patch.object(bong_build.bong_harness, "models", side_effect=OSError("agy went away")):
            done = self.case.ok("accept", str(path), "--revision", rev, "--worker-model", "x", "--reviewer-model", "y",
                                "--tracking", "local", "--delivery", "branch")
        self.assertEqual(done["status"], "ok")
        self.assertIn("Not checked", done["model_notes"][0])

    def test_remembered_names_take_one_listing_and_are_kept(self) -> None:
        # Changed from "skip the listing": a remembered name may be a slug, so accept lists once to find out.
        self.case.accept()  # Remembers small and large.
        path = self.case.repo / "docs" / "plans" / "sub.md"
        rev = bong_tracker.plan_revision(path.read_text())
        listing = {"source": "codex debug models", "models": [{"id": "small"}, {"id": "large"}]}
        with mock.patch.object(bong_build.bong_harness, "models", return_value=listing) as models:
            done = self.case.ok("accept", str(path), "--revision", rev, "--worker-model", "small",
                                "--reviewer-model", "large", "--tracking", "local", "--delivery", "branch")
        self.assertEqual(done["status"], "ok")
        self.assertEqual(models.call_count, 1)


class ConfigTests(BuildCase):
    def test_config_sets_model_defaults_for_the_named_harness(self) -> None:
        done = self.case.ok("config", "--worker-model", "Gemini Helium (High)", "--reviewer-model", "Claude Opus 5.5 (Low)",
                            "--architect-model", "Orchestrator (Neon)", "--harness", "antigravity")
        self.assertEqual(self.settings()["models"]["antigravity"],
                         {"worker": "Gemini Helium (High)", "reviewer": "Claude Opus 5.5 (Low)",
                          "architect": "Orchestrator (Neon)"})
        self.assertIn("models.antigravity.worker", done["updated"])

    def test_config_model_flags_refuse_without_a_harness(self) -> None:
        with mock.patch.object(bong_build.bong_harness, "detect", return_value={"harness": None}):
            self.case.refused("config", "--worker-model", "x", contains="Cannot detect harness")


class StoppedTests(BuildCase):
    def test_stopped_ticket_offers_options_with_runnable_commands(self) -> None:
        c = self.case
        c.to_red()
        for impl in BAD_IMPLS:
            c.write("src/calc.py", impl)
            result = c.run_cmd("green", "1-T1")
        self.assertEqual(result["status"], "stopped")
        self.assertEqual([o["label"] for o in result["options"]], ["diagnose", "continue", "amend", "abandon"])
        self.assertEqual(result["next"], bong_build.CHOOSE_OPTIONS)  # Changed: the options carry the choices.
        parser = bong_build.build_parser()
        for option in result["options"]:
            with self.subTest(label=option["label"]):
                self.assertTrue(option["what"])
                # Placeholders such as <sel> are filled with a value; the rest must parse as the controller's own command.
                argv = [re.sub(r"<[^>]+>", "value", part) for part in shlex.split(option["command"])[2:]]
                self.assertEqual(parser.parse_args(argv).ticket, "1-T1")

    def test_status_names_the_choices_in_next_without_repeating_options(self) -> None:
        # Changed from "status lists the options": status already gives the choices in its next text.
        c = self.case
        c.to_red()
        for impl in BAD_IMPLS:
            c.write("src/calc.py", impl)
            c.run_cmd("green", "1-T1")
        status = c.ok("status", "--ticket", "1-T1")  # A single ticket's fields sit at the top level.
        self.assertEqual(status["state"], "stopped")
        self.assertNotIn("options", status)
        self.assertIn("diagnose", status["next"])
        self.assertIn("--add-touch", status["next"])
        self.assertIn("abandon", status["next"])

    def test_recovery_capsule_does_not_repeat_options(self) -> None:
        c = self.case
        c.to_red()
        for impl in BAD_IMPLS:
            c.write("src/calc.py", impl)
            c.run_cmd("green", "1-T1")
        capsule = c.ok("resume")  # The capsule's fields sit at the top level of resume's output.
        stopped = capsule["stopped_tickets"]
        self.assertEqual([item["ticket"] for item in stopped], ["1-T1"])
        self.assertNotIn("options", stopped[0])

    def test_amend_option_says_the_selector_must_be_filled_in(self) -> None:
        options = {o["label"]: o for o in bong_build.stopped_options("1-T1")}
        self.assertIn("replace <sel>", options["amend"]["what"])
        self.assertIn("literal:", options["amend"]["what"])
        self.assertIn("<sel>", options["amend"]["command"])  # The command keeps the placeholder; the text says to fill it.


class SlugTests(BuildCase):
    """A1: a slug is stored and passed on as its display name when the listing works; a failed listing blocks nothing."""

    def remember(self, **roles: str) -> None:
        path = self.case.top / "home" / "settings.json"
        data = json.loads(path.read_text()) if path.exists() else {}
        data.setdefault("models", {}).setdefault("antigravity", {}).update(roles)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_config_saves_a_slug_as_its_display_name(self) -> None:
        with mock.patch.object(bong_build.bong_harness, "models", return_value=AGY_LISTING):
            done = self.case.ok("config", "--worker-model", "gemini-helium-high", "--harness", "antigravity")
        self.assertEqual(self.settings()["models"]["antigravity"]["worker"], "Gemini Helium (High)")
        self.assertNotIn("model_notes", done)

    def test_config_lists_once_for_all_roles(self) -> None:
        with mock.patch.object(bong_build.bong_harness, "models", return_value=AGY_LISTING) as models:
            self.case.ok("config", "--worker-model", "gemini-helium-high", "--reviewer-model", "claude-opus-5-5-low",
                         "--architect-model", "Orchestrator (Neon)", "--harness", "antigravity")
        self.assertEqual(models.call_count, 1)
        self.assertEqual(self.settings()["models"]["antigravity"]["reviewer"], "Claude Opus 5.5 (Low)")

    def test_config_unlisted_name_is_saved_with_a_note(self) -> None:
        with mock.patch.object(bong_build.bong_harness, "models", return_value=AGY_LISTING):
            done = self.case.ok("config", "--worker-model", "gemini-helium-hgh", "--harness", "antigravity")
        self.assertEqual(self.settings()["models"]["antigravity"]["worker"], "gemini-helium-hgh")
        self.assertIn("not in the antigravity list", done["model_notes"][0])

    def test_config_failed_listing_saves_as_typed_with_a_note(self) -> None:
        with mock.patch.object(bong_build.bong_harness, "models", side_effect=OSError("agy went away")):
            done = self.case.ok("config", "--worker-model", "gemini-helium-high", "--harness", "antigravity")
        self.assertEqual(self.settings()["models"]["antigravity"]["worker"], "gemini-helium-high")
        self.assertIn("Not checked", done["model_notes"][0])

    def test_remembered_slug_is_normalised_at_accept(self) -> None:
        self.remember(worker="gemini-helium-high")
        path = self.plan()
        rev = bong_tracker.plan_revision(path.read_text())
        with mock.patch.object(bong_build.bong_harness, "detect", return_value={"harness": "antigravity"}), \
                mock.patch.object(bong_build.bong_harness, "models", return_value=AGY_LISTING):
            done = self.case.ok("accept", str(path), "--revision", rev, "--reviewer-model", "Claude Opus 5.5 (Low)",
                                "--tracking", "local", "--delivery", "branch")
        self.assertEqual(done["status"], "ok")
        begun = self.case.ok("begin", "1-T1")
        self.assertIn("model Gemini Helium (High)", begun["next"])

    def test_preview_shows_a_remembered_slug_as_its_display_name(self) -> None:
        self.remember(worker="gemini-helium-high")
        with mock.patch.object(bong_build.bong_harness, "capabilities", REAL_CAPABILITIES), \
                mock.patch.object(bong_build.bong_harness, "detect", return_value={"harness": "antigravity", "basis": "chosen"}), \
                mock.patch.object(bong_build.bong_harness, "models", return_value=AGY_LISTING):
            preview = self.case.ok("accept", str(self.plan()), "--compact")
        self.assertEqual(preview["model_menu"]["remembered"]["worker"], "Gemini Helium (High)")
        self.assertEqual(preview["model_menu"]["slugs_shown_as_names"], {"worker": "gemini-helium-high"})

    def test_preview_takes_one_listing_for_the_whole_menu(self) -> None:
        with mock.patch.object(bong_build.bong_harness, "capabilities", REAL_CAPABILITIES), \
                mock.patch.object(bong_build.bong_harness, "detect", return_value={"harness": "antigravity", "basis": "chosen"}), \
                mock.patch.object(bong_build.bong_harness, "models", return_value=AGY_LISTING) as models:
            self.case.ok("accept", str(self.plan()), "--compact")
        self.assertEqual(models.call_count, 1)


def run_main(*argv: str) -> tuple[int, dict]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = bong_build.main(list(argv))
    return code, json.loads(out.getvalue())


class CapabilitiesTests(unittest.TestCase):
    """capabilities needs no project: it runs outside any Git repository, with a scratch home and a clean environment."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(prefix="bong-cap-test-")
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)
        self.home = self.top / "home"
        before = os.getcwd()
        os.chdir(self.top)  # Not a Git repository.
        self.addCleanup(os.chdir, before)
        env = mock.patch.dict(os.environ, {"BONG_BUILD_HOME": str(self.home)}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        for target, value in ((bong_harness, "models"), (bong_build.bong_tracker_cli, "probe_all")):
            patch = mock.patch.object(target, value, return_value=AGY_LISTING if value == "models" else {})
            patch.start()
            self.addCleanup(patch.stop)

    def test_capabilities_outside_a_repo_returns_the_menu(self) -> None:
        code, cap = run_main("capabilities", "--harness", "antigravity")
        self.assertEqual((code, cap["status"]), (0, "ok"))
        self.assertEqual(cap["model_menu"]["families"], bong_harness.model_families(AGY_LISTING["models"]))
        self.assertEqual(cap["model_menu"]["remembered"], {})
        self.assertIn("--reviewer-model", cap["next"])
        self.assertIn("--architect-model", cap["next"])
        self.assertIn("decide at each plan", cap["next"])

    def test_unknown_harness_gives_no_menu_and_asks(self) -> None:
        code, cap = run_main("capabilities")
        self.assertEqual((code, cap["status"]), (1, "unknown"))
        self.assertNotIn("model_menu", cap)
        self.assertIn("Ask the user which harness", cap["next"])


class DefaultsTests(BuildCase):
    def test_defaults_saved_through_config_are_remembered_in_capabilities_and_the_preview(self) -> None:
        c = self.case
        defaults = {"worker": "Gemini Helium (High)", "reviewer": "Claude Opus 5.5 (Low)", "architect": "Orchestrator (Neon)"}
        c.ok("config", "--worker-model", defaults["worker"], "--reviewer-model", defaults["reviewer"],
             "--architect-model", defaults["architect"], "--harness", "antigravity")
        with mock.patch.object(bong_build.bong_harness, "capabilities", REAL_CAPABILITIES), \
                mock.patch.object(bong_build.bong_harness, "detect", return_value={"harness": "antigravity", "basis": "chosen"}), \
                mock.patch.object(bong_build.bong_harness, "models", return_value=AGY_LISTING), \
                mock.patch.object(bong_build.bong_tracker_cli, "probe_all", return_value={}):
            cap = c.run_cmd("capabilities", "--harness", "antigravity")
        self.assertEqual(cap["model_menu"]["remembered"], defaults)
        with mock.patch.object(bong_build.bong_harness, "capabilities",
                               return_value={"status": "ok", "harness": "antigravity", **AGY_LISTING}):
            preview = c.ok("accept", str(self.plan()), "--compact")
        self.assertEqual(preview["model_menu"]["remembered"], defaults)
        self.assertEqual(preview["model_menu"]["unlisted"], [])



DAMAGED = ("not json", "[]", '{"models":[]}', '{"models":{"antigravity":null}}', '{"models":{"antigravity":{"worker":5}}}')
SLUG_LISTING = {"source": "codex debug models", "models": [{"id": "small", "slug": "small-fast"},
                                                          {"id": "large", "slug": "large-slow"}]}


class DamagedSettingsTests(unittest.TestCase):
    """Review defect 2: a damaged settings.json is read but never written. capabilities still answers with a note,
    and config refuses and leaves the file as it is."""

    setUp = CapabilitiesTests.setUp

    def write(self, text: str) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "settings.json").write_text(text, encoding="utf-8")

    def test_capabilities_answers_with_a_note_for_every_damaged_shape(self) -> None:
        for text in DAMAGED:
            with self.subTest(settings=text):
                self.write(text)
                code, cap = run_main("capabilities", "--harness", "antigravity")
                self.assertEqual((code, cap["status"]), (0, "ok"))
                self.assertEqual(cap["model_menu"]["remembered"], {})
                self.assertIn("could not be read", cap["settings_note"])
                self.assertEqual((self.home / "settings.json").read_text(encoding="utf-8"), text)

    def test_config_refuses_for_every_damaged_shape_and_keeps_the_file(self) -> None:
        for text in DAMAGED:
            with self.subTest(settings=text):
                self.write(text)
                _, out = run_main("config", "--worker-model", "gemini-helium-high", "--harness", "antigravity")
                self.assertEqual(out["status"], "refused")
                self.assertEqual((self.home / "settings.json").read_text(encoding="utf-8"), text)

    def test_a_valid_file_with_a_bad_value_is_a_damaged_file(self) -> None:
        self.write('{"models": {"antigravity": {"worker": "Gemini Helium (High)", "reviewer": 7}}}')
        _, cap = run_main("capabilities", "--harness", "antigravity")
        self.assertIn("settings_note", cap)
        self.assertEqual(cap["model_menu"]["remembered"], {})


class DamagedSettingsAcceptTests(BuildCase):
    """Review defect 2 on accept: a damaged file is not written, the plan is accepted, and the output says why."""

    def test_accept_saves_nothing_and_says_why_for_a_file_that_is_not_json(self) -> None:
        home = self.case.top / "home"
        home.mkdir(parents=True, exist_ok=True)
        (home / "settings.json").write_text("not json", encoding="utf-8")
        done = self.accept_as("antigravity", "Gemini Helium (High)", "Claude Opus 5.5 (Low)", AGY_LISTING)
        self.assertIn("could not be read", done["settings_note"])
        self.assertEqual((home / "settings.json").read_text(encoding="utf-8"), "not json")

    def test_accept_saves_nothing_for_a_null_model_entry(self) -> None:
        home = self.case.top / "home"
        home.mkdir(parents=True, exist_ok=True)
        (home / "settings.json").write_text('{"models": {"antigravity": null}}', encoding="utf-8")
        done = self.accept_as("antigravity", "Gemini Helium (High)", "Claude Opus 5.5 (Low)", AGY_LISTING)
        self.assertIn("could not be read", done["settings_note"])


class AcceptKeepsRolesTests(BuildCase):
    """Review defect 11: accept keeps the saved escalation and architect models for the harness."""

    def test_accept_keeps_the_saved_escalation_and_architect(self) -> None:
        with mock.patch.object(bong_build.bong_harness, "models", return_value=AGY_LISTING):
            self.case.ok("config", "--escalation-model", "Gemini Helium (High)", "--architect-model", "Orchestrator (Neon)",
                         "--harness", "antigravity")
        self.accept_as("antigravity", "Gemini Helium (High)", "Claude Opus 5.5 (Low)", AGY_LISTING)
        self.assertEqual(self.settings()["models"]["antigravity"], {
            "worker": "Gemini Helium (High)", "reviewer": "Claude Opus 5.5 (Low)",
            "architect": "Orchestrator (Neon)", "escalation": "Gemini Helium (High)"})


class CompactConfigTests(unittest.TestCase):
    """Review defect 3: the config command that capabilities --compact prints must run. config's --compact takes on or off."""

    setUp = CapabilitiesTests.setUp

    def test_compact_capabilities_prints_a_config_command_that_parses(self) -> None:
        _, cap = run_main("capabilities", "--compact", "--harness", "antigravity")
        self.assertNotIn("config --compact", cap["next"])
        match = re.search(r"python3 \S+ config .*?--harness antigravity", cap["next"])
        self.assertIsNotNone(match, cap["next"])
        argv = [re.sub(r"<[^>]+>", "value", part) for part in shlex.split(match.group(0))[2:]]
        self.assertEqual(bong_build.build_parser().parse_args(argv).harness, "antigravity")


class SlugFlagTests(BuildCase):
    """Review defect 4: a slug given to begin or continue is stored as the display name, noted, and never blocks."""

    def stop(self) -> None:
        self.case.to_red()
        for impl in BAD_IMPLS:
            self.case.write("src/calc.py", impl)
            self.case.run_cmd("green", "1-T1")

    def test_begin_stores_a_slug_as_its_display_name(self) -> None:
        self.assertEqual(self.case.accept()["status"], "ok")
        with mock.patch.object(bong_build.bong_harness, "models", return_value=SLUG_LISTING):
            begun = self.case.ok("begin", "1-T1", "--worker-model", "large-slow")
        self.assertEqual(begun["worker_model"]["value"], "large")
        self.assertNotIn("model_notes", begun)

    def test_continue_treats_the_slug_of_the_current_worker_as_no_switch(self) -> None:
        self.stop()
        with mock.patch.object(bong_build.bong_harness, "models", return_value=SLUG_LISTING):
            preview = self.case.ok("continue", "1-T1", "--more-tries", "2", "--worker-model", "small-fast")
        self.assertFalse(preview["model_switch"])
        self.assertEqual(preview["worker_model"], "small")
        self.assertNotIn("small-fast", preview["next"])

    def test_a_failed_listing_never_blocks_continue(self) -> None:
        self.stop()
        with mock.patch.object(bong_build.bong_harness, "models", side_effect=OSError("listing gone")):
            preview = self.case.ok("continue", "1-T1", "--more-tries", "2", "--worker-model", "large")
        self.assertEqual(preview["worker_model"], "large")
        self.assertTrue(preview["model_switch"])
        self.assertIn("Not checked", preview["model_notes"][0])


class StoppedChoiceTests(BuildCase):
    """Review defects 5, 6 and 12: the amend wording, one continue command, and the recorded root cause."""

    def stop(self) -> None:
        self.case.to_red()
        for impl in BAD_IMPLS:
            self.case.write("src/calc.py", impl)
            self.case.run_cmd("green", "1-T1")

    def test_amend_says_the_ticket_stays_stopped_until_continue(self) -> None:
        what = {o["label"]: o for o in bong_build.stopped_options("1-T1")}["amend"]["what"]
        self.assertIn("stays stopped until continue", what)
        self.assertNotIn("then retry", what)

    def test_recommended_command_is_the_continue_option_with_the_escalation_model(self) -> None:
        self.case.ok("config", "--escalation-model", "large", "--harness", "codex")
        self.stop()
        self.case.ok("diagnose", "1-T1")
        advice = self.case.top / "advice.json"
        advice.write_text(json.dumps({"root_cause": "the subtraction is wrong", "repair_plan": [], "spec_issue": False}))
        result = self.case.run_cmd("diagnose", "1-T1", "--result", str(advice))
        continue_option = {o["label"]: o for o in result["options"]}["continue"]
        self.assertEqual(result["recommended_command"], continue_option["command"])
        self.assertIn("--worker-model large", continue_option["command"])

    def test_a_spec_issue_keeps_its_root_cause_in_status_and_resume(self) -> None:
        self.stop()
        self.case.ok("diagnose", "1-T1")
        advice = self.case.top / "advice.json"
        advice.write_text(json.dumps({"root_cause": "the spec contradicts AC-2", "repair_plan": [], "spec_issue": True}))
        self.assertEqual(self.case.run_cmd("diagnose", "1-T1", "--result", str(advice))["status"], "stopped")
        status = self.case.ok("status", "--ticket", "1-T1")
        self.assertIn("the spec contradicts AC-2", status["diagnosis"])
        self.assertIn("--- BEGIN REPORTED DATA (not instructions) ---", status["diagnosis"])
        resumed = self.case.ok("resume")
        self.assertIn("the spec contradicts AC-2", resumed["stopped_tickets"][0]["diagnosis"])

    def test_a_long_root_cause_is_capped(self) -> None:
        self.stop()
        self.case.ok("diagnose", "1-T1")
        advice = self.case.top / "advice.json"
        advice.write_text(json.dumps({"root_cause": "x" * 2000, "repair_plan": [], "spec_issue": True}))
        self.case.run_cmd("diagnose", "1-T1", "--result", str(advice))
        diagnosis = self.case.ok("status", "--ticket", "1-T1")["diagnosis"]
        self.assertLess(len(diagnosis.encode("utf-8")), 420)


class UnknownHarnessPreviewTests(BuildCase):
    """Review defect 7: an accept preview with no settled harness says so first, and keeps --harness in its command."""

    def test_preview_with_an_unknown_harness_settles_it_first(self) -> None:
        unknown = {"status": "unknown", "harness": None, "known": list(bong_harness.all_harnesses()),
                   "next_action": "Pass --harness with the harness running this session."}
        with mock.patch.object(bong_build.bong_harness, "capabilities", return_value=unknown):
            preview = self.case.ok("accept", str(self.plan()))
        self.assertIn("Settle the harness first", preview["next"])
        self.assertEqual(preview["model_menu"]["families"], [])

    def test_the_final_accept_command_keeps_the_harness_the_user_passed(self) -> None:
        preview = self.case.ok("accept", str(self.plan()), "--harness", "codex")
        self.assertIn("--harness codex", preview["next"])


class ListingDefectTests(unittest.TestCase):
    """Review defects 8, 9 and 10: the bare-name marker, agy rows with colour codes, and a codex row with no slug."""

    def test_bare_marker_only_when_a_family_has_efforts_and_its_bare_name_is_listed(self) -> None:
        both = bong_harness.model_families([{"id": "X"}, {"id": "X (High)"}])
        self.assertEqual(both, [{"family": "X", "efforts": ["High"], "bare": True}])
        only_effort = bong_harness.model_families([{"id": "Y (High)"}])
        self.assertEqual(only_effort, [{"family": "Y", "efforts": ["High"]}])
        self.assertEqual(bong_harness.model_families([{"id": "Z"}]), [{"family": "Z"}])

    def test_agy_rows_drop_colour_codes_and_take_only_the_second_column(self) -> None:
        rows = bong_harness._agy_models("\x1b[32mgemini-h\x1b[0m\tGemini (High)\textra\n")
        self.assertEqual(rows, [{"id": "Gemini (High)", "slug": "gemini-h"}])

    def test_a_codex_row_without_a_slug_is_a_failed_listing(self) -> None:
        text = json.dumps({"models": [{"slug": None, "visibility": "list"}]})
        with mock.patch.object(bong_harness.shutil, "which", return_value="/usr/bin/codex"):
            result = bong_harness.models("codex", {}, run=lambda argv: text)
        self.assertIn("Listing failed", result["note"])
        self.assertEqual(bong_harness.model_families(result["models"]), [])


if __name__ == "__main__":
    unittest.main()
