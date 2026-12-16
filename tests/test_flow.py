#!/usr/bin/env python3
"""Tests for bong_flow: preflight, resume, the ticket flow commands and release, with the tracker faked."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

# helpers puts the scripts directory on sys.path; import it before the scripts.
import helpers
from helpers import CliResult, make_repo, run_cli
import bong_common
import bong_contract
import bong_flow
import bong_runtime
import bong_tracker
import bong_worktree

GIT_IDENTITY_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "commit.gpgsign",
    "GIT_CONFIG_VALUE_0": "false",
}
PARENT = 42
PASS_CMD = shlex.join([sys.executable, "-c", "pass"])
FAIL_CMD = shlex.join([sys.executable, "-c", "import sys; sys.exit(3)"])
WRITE_FILE_CMD = shlex.join([sys.executable, "-c", "open('made.txt', 'w').write('x')"])
TRACKER_CALLS = (
    "ticket_view",
    "list_issues",
    "ticket_label",
    "ticket_state",
    "ticket_comment",
    "ticket_close",
    "verify_remote_lock",
    "verify_tracker_auth",
)


def config_text(test_cmd: str) -> str:
    """The v10 serial config with one configured test check."""
    config = json.loads(helpers.CONFIG_TEMPLATE.read_text(encoding="utf-8"))
    config["runtime"]["mode"] = "single"
    config["checks"] = {"lint": "none", "test": test_cmd}
    return json.dumps(config, indent=2) + "\n"


def issue_body(touches: str = "glob:src/**", verification: str | None = None, parent: int | None = 42) -> str:
    """A child issue body shaped like format_ticket_issue_body output; parent None leaves the Parent line out."""
    lines = [] if parent is None else [f"Parent: #{parent}"]
    lines += ["Blocked by: none", f"Touches: {touches}", ""]
    if verification is not None:
        lines.append(f"- Verification: {verification}")
    lines += ["", "**Acceptance Criteria**", "- [ ] AC-1: Login validates input", "- [ ] AC-2: Errors carry a cause"]
    return "\n".join(lines) + "\n"


RULE_FORBIDDEN = "- R3 [must] No forbidden file | check: test ! -e forbidden.txt"
REAL_RULES_TEMPLATE = helpers.REPO_ROOT / "skills" / "setup-bong-skills" / "templates" / "rules.md"


def rules_doc(*lines: str, heading: str = "## Rules") -> str:
    """A docs/rules.md: a title, an overview section, then one Rules section holding the given lines.

    The first rule line is line 7.
    """
    return "\n".join(["# Project Rules", "", "## 1. Overview", "", heading, "", *lines, ""])


def make_issue(
    number: int,
    labels: list[str],
    body: str = "",
    *,
    parent: int | None = PARENT,
    state: str = "OPEN",
    blocked_by: tuple[int, ...] = (),
) -> dict[str, Any]:
    """An issue as the gh JSON reports it (state in upper case, parent as an object)."""
    return {
        "number": number,
        "title": f"Ticket {number}",
        "body": body,
        "state": state,
        "labels": [{"name": label} for label in labels],
        "parent": None if parent is None else {"number": parent},
        "blockedBy": [{"number": n} for n in blocked_by],
        "_bong_blockers_complete": True,
    }


class FakeTracker:
    """Stands in for the bong_tracker calls bong_flow makes. It records calls and runs no command.

    Ids arrive as str, as the real functions require; a call with an int fails the test.
    """

    def __init__(self) -> None:
        self.issues: dict[int, dict[str, Any]] = {}
        self.state_calls: list[tuple[int, str]] = []
        self.comments: list[tuple[int, str]] = []
        self.closed: list[int] = []
        self.close_comments: dict[int, str] = {}
        self.fail_close: set[int] = set()
        self.close_parents: list[Any] = []
        self.close_config_paths: list[str] = []
        self.state_error: Exception | None = None
        self.label_errors: dict[int, str] = {}
        self.label_calls: list[tuple[int, list[str], list[str]]] = []

    def add(self, *issues: dict[str, Any]) -> None:
        for issue in issues:
            self.issues[issue["number"]] = issue

    def _id(self, ticket_id: Any) -> int:
        assert isinstance(ticket_id, str), f"tracker calls take str ids, got {ticket_id!r}"
        return int(ticket_id.lstrip("#"))

    def ticket_view(self, config: dict[str, Any], repo_root: Path, ticket_id: str) -> dict[str, Any]:
        number = self._id(ticket_id)
        if number not in self.issues:
            raise RuntimeError(f"issue #{number} not found")
        return self.issues[number]

    def list_issues(self, config: dict[str, Any], repo_root: Path, state: str = "all", limit: Any = None) -> list:
        return list(self.issues.values())

    def ticket_state(
        self,
        config: dict[str, Any],
        repo_root: Path,
        ticket_id: str,
        state: str,
        *,
        state_path: str = bong_common.DEFAULT_STATE_PATH,
        approved: bool = False,
    ) -> dict[str, Any]:
        number = self._id(ticket_id)
        if self.state_error is not None:
            raise self.state_error
        if state == bong_tracker.READY_STATE and not approved:
            # The real decision check, against the live issue and the state file.
            bong_tracker.require_ticket_decision(
                repo_root, state_path, ticket_id, self.issues[number], bong_tracker.READY_DECISION, "Ready?",
                "ticket-state ready-for-agent",
            )
        self.state_calls.append((number, state))
        issue = self.issues[number]
        kept = [lbl for lbl in issue["labels"] if lbl["name"] not in bong_tracker.TICKET_STATE_LABELS]
        issue["labels"] = kept + [{"name": state}]
        return {"status": "ok", "issue": number, "state": state}

    def ticket_label(
        self, config: dict[str, Any], repo_root: Path, ticket_id: str, add_labels: list[str], remove_labels: list[str]
    ) -> dict[str, Any]:
        number = self._id(ticket_id)
        self.label_calls.append((number, list(add_labels), list(remove_labels)))
        issue = self.issues[number]
        kept = [lbl for lbl in issue["labels"] if lbl["name"] not in remove_labels]
        issue["labels"] = kept + [{"name": name} for name in add_labels]
        return {"ticket": number, "added": add_labels, "removed": remove_labels}

    def ticket_comment(self, config: dict[str, Any], repo_root: Path, ticket_id: str, body_text: str) -> dict:
        self.comments.append((self._id(ticket_id), body_text))
        return {"ticket": self._id(ticket_id), "commented": True}

    def ticket_close(
        self,
        config: dict[str, Any],
        repo_root: Path,
        ticket_id: str,
        verified: bool,
        comment_text: str = "",
        parent: Any = None,
        config_path: str = bong_common.DEFAULT_CONFIG_PATH,
    ) -> dict[str, Any]:
        number = self._id(ticket_id)
        self.close_parents.append(parent)
        self.close_config_paths.append(config_path)
        if number in self.fail_close:
            raise RuntimeError(f"close of #{number} refused by the tracker")
        self.closed.append(number)
        self.close_comments[number] = comment_text
        if number in self.label_errors:
            return {
                "ticket": number,
                "closed": True,
                "verified": verified,
                "labels": "failed",
                "labels_error": self.label_errors[number],
            }
        return {"ticket": number, "closed": True, "verified": verified, "labels": "cleared"}

    def verify_remote_lock(self, config: dict[str, Any], repo_root: Path | None = None) -> dict[str, str]:
        return {
            "platform": "github",
            "cli": "gh",
            "repo": "owner/repo",
            "origin": "git@github.com:owner/repo.git",
            "normalized_origin": "github.com/owner/repo",
        }

    def verify_tracker_auth(self, config: dict[str, Any], repo_root: Path | None = None) -> dict[str, Any]:
        return {"status": "ok", **self.verify_remote_lock(config, repo_root)}


def _not_gate_problem(ticket: int) -> str:
    return f"checks file .bong/handoffs/ticket-{ticket}-checks.json was not written by gate-ticket; rerun gate-ticket"


def _no_tracker_cli(cmd: list[str], cwd: Any = None, input_text: Any = None, check: bool = True) -> None:
    raise AssertionError(f"tests must not run a tracker command: {cmd}")


REAL_GIT = shutil.which("git")
THIS_PYTHON = f"python {sys.version_info[0]}.{sys.version_info[1]}"


def _put_on_path(test: unittest.TestCase, *tools: str, git: bool = True) -> None:
    """Point PATH at a new directory that holds the named tools as empty executables, and git when git is true.

    Only these stubs can run, so a test never reaches a real tracker. PATH is restored at cleanup.
    """
    bin_dir = Path(tempfile.mkdtemp(prefix="bong-tools-"))
    test.addCleanup(shutil.rmtree, bin_dir, ignore_errors=True)
    if git:
        os.symlink(REAL_GIT, bin_dir / "git")
    for tool in tools:
        stub = bin_dir / tool
        stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        stub.chmod(0o755)
    patcher = mock.patch.dict(os.environ, {"PATH": str(bin_dir)})
    patcher.start()
    test.addCleanup(patcher.stop)


class FlowRepoTestCase(unittest.TestCase):
    """A disposable repository with explicitly constructed read-only fixture checkouts."""

    def setUp(self) -> None:
        env = mock.patch.dict(os.environ, GIT_IDENTITY_ENV)
        env.start()
        self.addCleanup(env.stop)
        self.repo = make_repo()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.tracker = FakeTracker()
        self.tracker.add(make_issue(42, ["spec"], "Fixture spec", parent=None),
                         make_issue(43, ["spec"], "Second fixture spec", parent=None))
        self._patch_tracker()
        self._commit(self.repo, ".gitignore", ".bong/worktrees/\n.bong/handoffs/\n.bong/state.json\n.bong/state.lock\n",
                     "ignore runtime files")
        self._commit(self.repo, ".bong/config.json", config_text(PASS_CMD), "serial mode, passing test check")
        self._commit(self.repo, "docs/rules.md", rules_doc("Rules decision: none"), "record the rules decision")
        self._commit(self.repo, "shared.txt", "base\n", "add shared file")
        worktrees = self.repo / ".bong" / "worktrees"
        worktrees.mkdir(parents=True, exist_ok=True)
        self._git(self.repo, "worktree", "add", "-b", "bong/spec-42", str(worktrees / "spec-42"), "main")

    def _patch_tracker(self) -> None:
        for name in TRACKER_CALLS:
            patcher = mock.patch.object(bong_flow.bong_tracker, name, new=getattr(self.tracker, name))
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(bong_tracker, "run_cmd", new=_no_tracker_cli)
        patcher.start()
        self.addCleanup(patcher.stop)
        # v10's runtime has no command runner; keep a guard if one is added.
        patcher = mock.patch.object(bong_runtime, "run_cmd", new=_no_tracker_cli, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _git(self, cwd: Path, *args: str) -> str:
        return bong_common.run_cmd(["git", *args], cwd=cwd).stdout

    def _commit(self, cwd: Path, rel: str, text: str, message: str) -> None:
        path = cwd / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self._git(cwd, "add", rel)
        self._git(cwd, "commit", "-m", message)

    def _head(self, cwd: Path) -> str:
        return self._git(cwd, "rev-parse", "HEAD").strip()

    def _ticket(self, ticket: int, rel: str = "src/a.py", text: str = "a = 1\n") -> Path:
        """A ticket worktree with one commit. An unknown ticket gets an issue whose Touches is rel."""
        if ticket not in self.tracker.issues:
            self.tracker.add(make_issue(ticket, ["ticket", "in-progress"], issue_body(touches="literal:" + rel)))
        wt = self.repo / ".bong" / "worktrees" / f"ticket-{ticket}"
        self._git(self.repo, "worktree", "add", "-b", f"bong/ticket-{ticket}", str(wt), "bong/spec-42")
        self._commit(wt, rel, text, f"ticket {ticket}")
        return wt






    def _write_rules(self, text: str) -> None:
        path = self.repo / "docs" / "rules.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _write_checks(self, checks: dict[str, str]) -> None:
        config = json.loads(config_text(PASS_CMD))
        config["checks"] = checks
        (self.repo / ".bong" / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


    def _state_file(self) -> dict[str, Any]:
        path = self.repo / ".bong" / "state.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def _spec_files(self) -> list[str]:
        return self._git(self.repo, "ls-tree", "-r", "--name-only", "bong/spec-42").splitlines()

    def _cli(self, argv: list[str]) -> CliResult:
        return run_cli(bong_flow, argv)


    @staticmethod
    def _json(result: CliResult) -> dict[str, Any]:
        return json.loads(result.stdout)




class TestPreflight(FlowRepoTestCase):
    def setUp(self) -> None:
        super().setUp()
        _put_on_path(self, "gh")  # the tools row needs git and the tracker CLI; the tracker itself is faked

    def test_need_above_version_fails_and_names_the_upgrade(self) -> None:
        result = self._cli(["preflight", "--need", str(bong_common.BONG_VERSION + 1)])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["status"], "fail")
        self.assertEqual(out["need"], bong_common.BONG_VERSION + 1)
        version = out["checks"][0]
        self.assertEqual((version["name"], version["status"]), ("version", "fail"))
        self.assertIn("run setup-bong-skills to upgrade", result.stdout)

    def test_need_met_is_ok_with_all_checks(self) -> None:
        result = self._cli(["preflight", "--need", "10"])
        self.assertEqual(result.exit_code, 0)
        out = self._json(result)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(
            [c["name"] for c in out["checks"]], ["version", "tools", "config", "rules", "remote", "auth"]
        )
        self.assertEqual(out["runtime"]["mode"], "single")
        self.assertEqual(out["runtime"]["route"], "unverified")
        self.assertFalse(out["runtime"]["role_settings_applied"])

    def test_uncommitted_rules_file_warns_without_failing(self) -> None:
        (self.repo / "docs").mkdir(exist_ok=True)
        (self.repo / "docs" / "rules.md").write_text("## Rules\n", encoding="utf-8")
        result = self._cli(["preflight", "--need", "10"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(out["status"], "ok")
        self.assertTrue(any(w.startswith("docs/rules.md is not committed") for w in out["warnings"]), out["warnings"])

    def test_untracked_rules_file_warns_without_failing(self) -> None:
        self._git(self.repo, "rm", "--cached", "--", "docs/rules.md")
        self.assertTrue((self.repo / "docs" / "rules.md").is_file())
        self.assertEqual(self._git(self.repo, "ls-files", "--", "docs/rules.md").strip(), "")
        result = self._cli(["preflight", "--need", "10"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(out["status"], "ok")
        self.assertTrue(any(w.startswith("docs/rules.md is not committed") for w in out["warnings"]), out["warnings"])

    def test_invalid_config_fails_config_and_still_reports_version(self) -> None:
        bad = json.loads(config_text(PASS_CMD))
        bad["runtime"]["mode"] = "bogus"
        (self.repo / ".bong" / "config.json").write_text(json.dumps(bad), encoding="utf-8")
        result = self._cli(["preflight", "--need", "10"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        by_name = {c["name"]: c for c in out["checks"]}
        self.assertEqual(by_name["version"]["status"], "ok")
        self.assertEqual(by_name["config"]["status"], "fail")
        self.assertIn("runtime.mode", by_name["config"]["detail"])

    def test_missing_agents_file_and_modified_config_warn(self) -> None:
        bad = json.loads(config_text(PASS_CMD))
        bad["runtime"]["worker_timeout_ms"] = 5
        (self.repo / ".bong" / "config.json").write_text(json.dumps(bad), encoding="utf-8")
        out = self._json(self._cli(["preflight", "--need", "10"]))
        self.assertEqual(out["status"], "ok")
        self.assertIn("AGENTS.md is missing", out["warnings"])
        self.assertTrue(
            any(w.startswith(".bong/config.json is not committed") for w in out["warnings"]), out["warnings"]
        )

    def test_missing_config_skips_the_checks_that_need_it(self) -> None:
        os.remove(self.repo / ".bong" / "config.json")
        out = self._json(self._cli(["preflight", "--need", "10"]))
        by_name = {c["name"]: c for c in out["checks"]}
        self.assertEqual(by_name["config"]["status"], "fail")
        for name in ("remote", "auth"):
            self.assertEqual(by_name[name]["status"], "skipped", name)




class TestPreflightTools(FlowRepoTestCase):
    """Preflight uses only test tracker stubs and the tools placed on PATH."""

    def setUp(self) -> None:
        _put_on_path(self)
        super().setUp()
        self._git(self.repo, "remote", "add", "origin", "https://github.com/owner/repo.git")

    def _patch_tracker(self) -> None:
        """Use tracker auth checks against inert commands supplied by the test."""

    def _set_config(self, section: str, key: str, value: Any) -> None:
        path = self.repo / ".bong" / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        config[section][key] = value
        path.write_text(json.dumps(config), encoding="utf-8")

    def _rows(self, result: CliResult) -> dict[str, dict[str, Any]]:
        return {c["name"]: c for c in self._json(result)["checks"]}

    def test_missing_tracker_cli_fails_tools_and_skips_auth(self) -> None:
        result = self._cli(["preflight", "--need", "10"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(self._json(result)["status"], "fail")
        rows = self._rows(result)
        self.assertEqual(rows["tools"]["status"], "fail")
        self.assertEqual(rows["tools"]["detail"], "missing: gh (GitHub CLI, https://cli.github.com)")
        self.assertEqual(rows["auth"], {"name": "auth", "status": "skipped", "detail": "needs gh"})


    def test_missing_git_fails_tools_and_skips_the_rows_that_need_it(self) -> None:
        _put_on_path(self, "gh", git=False)
        result = self._cli(["preflight", "--need", "10"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(result.stderr, "", "a missing git is a failed check, not an error payload")
        rows = self._rows(result)
        self.assertEqual(
            rows["tools"], {"name": "tools", "status": "fail", "detail": "missing: git (https://git-scm.com)"}
        )
        self.assertEqual(rows["remote"], {"name": "remote", "status": "skipped", "detail": "needs git"})
        self.assertEqual(rows["auth"], {"name": "auth", "status": "skipped", "detail": "needs git"})

    def test_python_older_than_3_10_fails_tools(self) -> None:
        _put_on_path(self, "gh")
        with mock.patch.object(bong_flow, "_running_python", return_value=(3, 9)):
            rows = self._rows(self._cli(["preflight", "--need", "10"]))
        self.assertEqual(
            rows["tools"],
            {
                "name": "tools",
                "status": "fail",
                "detail": "missing: python (Python 3.10 or later, https://www.python.org, running 3.9)",
            },
        )



    def test_context7_on_without_its_command_warns_and_stays_ok(self) -> None:
        _put_on_path(self, "gh")
        result = self._cli(["preflight", "--need", "10"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(out["status"], "ok")
        self.assertIn(
            "Context7 is on but npx is not installed (Node.js, https://nodejs.org); "
            "agents will read installed sources instead",
            out["warnings"],
        )

    def test_context7_off_gives_no_warning(self) -> None:
        self._set_config("context7", "enabled", False)
        _put_on_path(self, "gh")
        out = self._json(self._cli(["preflight", "--need", "10"]))
        self.assertFalse(any(w.startswith("Context7") for w in out["warnings"]), out["warnings"])

    def test_context7_with_its_command_on_path_gives_no_warning(self) -> None:
        _put_on_path(self, "gh", "npx")
        out = self._json(self._cli(["preflight", "--need", "10"]))
        self.assertFalse(any(w.startswith("Context7") for w in out["warnings"]), out["warnings"])

    def test_context7_cmd_of_two_quotes_names_no_command(self) -> None:
        self._set_config("context7", "cmd", '""')
        _put_on_path(self, "gh")
        result = self._cli(["preflight", "--need", "10"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(out["status"], "ok")
        self.assertIn("context7.cmd names no command", out["warnings"])
        self.assertFalse(any(w.startswith("Context7 is on but") for w in out["warnings"]), out["warnings"])

    def test_context7_cmd_that_splits_to_no_words_names_no_command(self) -> None:
        _put_on_path(self, "gh")
        with mock.patch.object(bong_flow.shlex, "split", return_value=[]):
            out = self._json(self._cli(["preflight", "--need", "10"]))
        self.assertEqual(out["status"], "ok")
        self.assertIn("context7.cmd names no command", out["warnings"])

    def test_unreadable_config_still_checks_python_and_git(self) -> None:
        os.remove(self.repo / ".bong" / "config.json")
        rows = self._rows(self._cli(["preflight", "--need", "10"]))
        self.assertEqual(rows["tools"], {"name": "tools", "status": "ok", "detail": f"{THIS_PYTHON}, git"})
        self.assertEqual(rows["config"]["status"], "fail")










ACTION_TABLE: list[tuple[str, dict[str, Any], str]] = [
    ("needs-human", {"blockers_closed": True}, "human"),
    ("needs-human", {"blockers_closed": False}, "wait"),
    ("needs-grilling", {}, "human"),
    ("blocked", {}, "human"),
    ("none", {}, "human"),
    ("needs-human", {"blockers_closed": True, "merged": True}, "human"),
    ("in-review", {"merged": True}, "close"),
    ("in-review", {"evidence_ok": True}, "land"),
    ("in-review", {"review_blocked": True}, "dispatch"),
    ("in-review", {}, "review"),
    ("in-review", {"checks_stale": True}, "gate"),
    ("in-review", {"checks_stale": True, "review_blocked": True}, "gate"),
    ("in-review", {"evidence_ok": True, "checks_stale": True}, "land"),
    ("in-review", {"landed": True, "landed_evidence_ok": True}, "close"),
    ("in-review", {"landed": True, "landed_evidence_ok": False}, "human"),
    ("in-progress", {"landed": True, "landed_evidence_ok": False, "worktree_exists": True}, "human"),
    ("in-progress", {"worktree_exists": False}, "release"),
    ("in-progress", {"worktree_exists": True, "ahead": 2}, "gate"),
    ("in-progress", {"worktree_exists": True, "ahead": 2, "review_blocked": True}, "dispatch"),
    ("in-progress", {"worktree_exists": False, "review_blocked": True}, "release"),
    ("in-progress", {"worktree_exists": True, "ahead": 2, "dirty": True}, "dispatch"),
    ("in-progress", {"worktree_exists": True, "ahead": 0}, "dispatch"),
    ("ready-for-agent", {"blockers_closed": True}, "dispatch"),
    ("ready-for-agent", {"blockers_closed": False}, "wait"),
    ("ready-for-agent", {"merged": True}, "close"),
]


def _facts(state: str, overrides: dict[str, Any]) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "state": state,
        "merged": False,
        "evidence_ok": False,
        "review_blocked": False,
        "checks_stale": False,
        "landed": False,
        "landed_evidence_ok": False,
        "worktree_exists": False,
        "dirty": False,
        "ahead": 0,
        "blockers_closed": True,
    }
    facts.update(overrides)
    return facts


class TestActionRule(unittest.TestCase):
    def test_table(self) -> None:
        for state, overrides, expected in ACTION_TABLE:
            with self.subTest(state=state, overrides=overrides):
                self.assertEqual(bong_flow.next_action(_facts(state, overrides)), expected)

    def test_every_action_is_reachable(self) -> None:
        reached = {bong_flow.next_action(_facts(s, o)) for s, o, _ in ACTION_TABLE}
        self.assertEqual(reached, {"dispatch", "gate", "review", "land", "close", "release", "wait", "human"})

    def test_in_progress_without_worktree_is_release(self) -> None:
        self.assertEqual(bong_flow.next_action(_facts("in-progress", {"worktree_exists": False})), "release")


class TestHumanDecisions(FlowRepoTestCase):
    KEY = "publish"
    REVISION = "revision-one"
    QUESTION = "Publish spec #42 to origin?\n\nThis exact question includes details.\n"

    def _open(
        self, revision: str = REVISION, question: str = QUESTION, replaces: str | None = None, parent: str = "42",
    ) -> CliResult:
        argv = ["decision-open", parent, self.KEY, revision, "--question", question]
        if replaces is not None:
            argv.extend(("--replaces", replaces))
        return self._cli(argv)

    def _answer(
        self, decision: dict[str, Any], answer: str, parent: str = "42",
    ) -> CliResult:
        return self._cli(self._answer_argv(decision, answer, parent))

    def _answer_argv(self, decision: dict[str, Any], answer: str, parent: str = "42") -> list[str]:
        return ["decision-answer", parent, self.KEY, decision["revision"], "--id", decision["id"], "--answer", answer]

    def _decision(self, result: CliResult) -> dict[str, Any]:
        self.assertEqual(result.exit_code, 0, result.stderr)
        return self._json(result)["decision"]

    def _refuses(self, result: CliResult, fragment: str) -> None:
        self.assertEqual(result.exit_code, 1, result.stdout)
        self.assertIn(fragment, result.stderr)

    def test_new_session_recovers_exact_question_and_explicit_answer(self) -> None:
        self.assertEqual(self._json(self._cli(["resume", "--parent", "42"]))["decisions"], [])
        pending = self._decision(self._open())
        self.assertEqual(pending["question"], self.QUESTION)
        self.assertIsNone(pending["answer"])
        self.assertEqual(self._json(self._cli(["resume", "--parent", "42"]))["decisions"], [pending])
        self.assertEqual(self._decision(self._open()), pending)

        answered = self._decision(self._answer(pending, "approve"))
        self.assertEqual(answered, {**pending, "answer": "approve"})
        self.assertEqual(self._decision(self._answer(pending, "approve")), answered)
        self.assertEqual(self._decision(self._open()), answered)
        self.assertEqual(self._json(self._cli(["resume", "--parent", "42"]))["decisions"], [answered])
        self._refuses(self._answer(pending, "reject"), "already has answer approve")

    def test_reopening_rejection_under_same_revision_requires_fresh_id(self) -> None:
        first = self._decision(self._open())
        veto = self._decision(self._answer(first, "reject"))
        self.assertEqual(self._decision(self._open()), veto)
        second = self._decision(self._open(replaces=first["id"]))
        self.assertEqual(second["revision"], first["revision"])
        self.assertNotEqual(second["id"], first["id"])
        self.assertIsNone(second["answer"])
        self.assertEqual(self._decision(self._open(replaces=first["id"])), second)
        self._refuses(self._answer(first, "approve"), "answer its current question")
        self.assertEqual(self._decision(self._answer(second, "approve"))["answer"], "approve")

    def test_changed_inputs_need_compare_and_swap_and_stale_open_does_not_override(self) -> None:
        first = self._decision(self._open())
        self._refuses(self._open(question="Different question"), "different question")
        self._refuses(self._open(revision="two"), "--replaces")
        second = self._decision(self._open(revision="two", question="Different question", replaces=first["id"]))
        self._refuses(self._open(revision="three", replaces=first["id"]), second["id"])
        self._refuses(self._open(), second["id"])
        self._refuses(self._open(question="New question", replaces=second["id"]), "different question")
        self._refuses(self._answer(first, "approve"), "answer its current question")
        self._refuses(self._answer({**second, "revision": first["revision"]}, "approve"), "answer its current question")
        self.assertEqual(self._json(self._cli(["resume", "--parent", "42"]))["decisions"], [second])

    def test_spec_scope_and_custom_state_preserve_existing_runtime_data(self) -> None:
        default = self._decision(self._open())
        custom = self.repo / "other state.json"
        old = {"tickets": {"1": {"consecutive_failures": 2}}, "panes": {"1": "worker"}, "legacy": [1, 2]}
        custom.write_text(json.dumps(old), encoding="utf-8")
        self._refuses(self._answer(default, "approve", parent="43"), "not open for spec #43")
        opened = self._decision(self._cli([
            "--state", str(custom), "decision-open", "43", self.KEY, self.REVISION, "--question", self.QUESTION,
        ]))
        self.assertNotEqual(opened["id"], default["id"])
        pairs = (("42", []), ("43", [opened]))
        for parent, expected in pairs:
            result = self._cli(["--state", str(custom), "resume", "--parent", parent])
            self.assertEqual(self._json(result)["decisions"], expected)
        saved = json.loads(custom.read_text(encoding="utf-8"))
        self.assertEqual({key: saved[key] for key in old}, old)

    def test_conflicting_concurrent_answers_cannot_both_pass(self) -> None:
        pending = self._decision(self._open())
        def answer(value: str) -> tuple[str, Any]:
            try:
                out = bong_flow.decision_answer(self.repo, ".bong/state.json", 42, self.KEY,
                                                self.REVISION, pending["id"], value)
                return "ok", out["decision"]
            except ValueError as exc:
                return "error", str(exc)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(answer, ("approve", "reject")))
        self.assertEqual(sorted(status for status, _ in results), ["error", "ok"])
        winner = next(result for status, result in results if status == "ok")
        self.assertEqual(self._json(self._cli(["resume", "--parent", "42"]))["decisions"], [winner])
        self.assertIn("already has answer", next(result for status, result in results if status == "error"))

    def test_decision_validation_does_not_create_state(self) -> None:
        self._refuses(self._open(question=" \n"), "decision question must not be empty")
        self._refuses(self._open(revision="with spaces"), "decision revision")
        self._refuses(self._open(parent="0"), "positive spec issue number")
        self._refuses(self._open(replaces="not a generated id"), "decision ID")
        self.assertEqual(self._state_file(), {})

    def test_malformed_existing_decision_never_looks_unmanaged(self) -> None:
        valid = self._decision(self._open())
        self.assertIsNone(bong_flow.current_decision({}, 42, self.KEY))
        self.assertIsNone(bong_flow.current_decision({"decisions": {"42": {}}}, 42, self.KEY))
        for state in ([], {"decisions": None}, {"decisions": {"42": None}}):
            with self.subTest(state=state), self.assertRaisesRegex(ValueError, "must be an object|a JSON object"):
                bong_flow.current_decision(state, 42, self.KEY)
        for record in (None, [], {}, {"current": None}, {"current": []}):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, "expected a current decision object"):
                bong_flow.current_decision({"decisions": {"42": {self.KEY: record}}}, 42, self.KEY)
        for field, bad_value, error in (
            ("key", "other", "key"),
            ("id", "not-generated", "ID"),
            ("revision", [], "revision"),
            ("question", "", "question"),
            ("answer", True, "answer"),
        ):
            with self.subTest(field=field, bad_value=bad_value):
                record = {"current": {**valid, field: bad_value}}
                with self.assertRaisesRegex(ValueError, f"invalid current {error}"):
                    bong_flow.current_decision({"decisions": {"42": {self.KEY: record}}}, 42, self.KEY)
        del valid["answer"]
        record = {"current": valid, "history": []}
        state = {"decisions": {"42": {self.KEY: record}}}
        bong_common.save_state(state, repo_root=self.repo)
        self._refuses(self._open(), "invalid current answer")
        self._refuses(self._answer(valid, "approve"), "invalid current answer")
        self._refuses(self._cli(["resume", "--parent", "42"]), "invalid current answer")
        self.assertEqual(self._state_file(), state)




class TestBodyParsing(unittest.TestCase):
    def test_verification_line_forms(self) -> None:
        cases = {
            "Parent: #42\nTouches: glob:src/**\n- Verification: pytest -q\n": "pytest -q",
            "Verification: `python3 -m pytest tests/auth -q`\n": "python3 -m pytest tests/auth -q",
            "Verification:   spaced command   \n": "spaced command",
            "- Verification: none\n": "",
            "Verification: -\n": "",
            "Verification: n/a\n": "",
            "Run the Verification: step by hand\n": "",
            "Touches: glob:src/**\n": "",
        }
        for body, expected in cases.items():
            with self.subTest(body=body):
                self.assertEqual(bong_flow.parse_verification(body), expected)

    def test_acceptance_criteria_include_stable_ids(self) -> None:
        body = (
            "**Acceptance Criteria**\n"
            "- [ ] AC-1: Login validates input\n"
            "- [x] AC-2: Logout clears the session\n"
            "- [ ] AC-3: trailing spaces  \n"
            "  - [ ] AC-4: Indented criterion\n"
        )
        self.assertEqual(
            bong_flow.parse_acceptance_criteria(body),
            [
                "AC-1: Login validates input",
                "AC-2: Logout clears the session",
                "AC-3: trailing spaces",
                "AC-4: Indented criterion",
            ],
        )

    def test_no_criteria_gives_empty_list(self) -> None:
        self.assertEqual(bong_flow.parse_acceptance_criteria("Parent: #42\n"), [])

    def test_unidentified_and_duplicate_conditions_are_refused(self) -> None:
        for body in ("## Acceptance Criteria\n- [ ] Does a thing\n",
                     "## Acceptance Criteria\n- [ ] AC-1: One\n- [ ] AC-1: Two\n"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                bong_flow.parse_acceptance_criteria(body)


class TestParseRules(unittest.TestCase):
    def test_three_line_shapes(self) -> None:
        text = rules_doc(
            "- R1 [must] Text only",
            "- R2 [should] With applies | applies: src/**, lib/**",
            "- R3 [must] With applies and check | applies: src/** | check: test -e x",
            "- R4 [must] Check only | check: test -e y",
        )
        out = bong_flow.parse_rules(text)
        self.assertEqual((out["errors"], out["warnings"]), ([], []))
        self.assertEqual(
            out["rules"],
            [
                {"id": "R1", "level": "must", "text": "Text only", "applies": [], "check": "", "line": 7},
                {
                    "id": "R2",
                    "level": "should",
                    "text": "With applies",
                    "applies": ["src/**", "lib/**"],
                    "check": "",
                    "line": 8,
                },
                {
                    "id": "R3",
                    "level": "must",
                    "text": "With applies and check",
                    "applies": ["src/**"],
                    "check": "test -e x",
                    "line": 9,
                },
                {"id": "R4", "level": "must", "text": "Check only", "applies": [], "check": "test -e y", "line": 10},
            ],
        )

    def test_template_examples_are_commented_out(self) -> None:
        text = REAL_RULES_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("- R3 [must] No .env file in src", text)
        self.assertEqual(bong_flow.parse_rules(text), {"rules": [], "errors": [], "warnings": []})

    def test_numbered_and_plain_headings_both_count(self) -> None:
        for heading in ("## Rules", "## 9. Rules", "## 9. rules", "## RULES"):
            with self.subTest(heading=heading):
                out = bong_flow.parse_rules(rules_doc("- R1 [must] One", heading=heading))
                self.assertEqual([rule["id"] for rule in out["rules"]], ["R1"])

    def test_rules_after_the_next_heading_are_ignored(self) -> None:
        text = "## Rules\n- R1 [must] Inside\n## 10. Other\n- R2 [must] Outside\n"
        self.assertEqual([rule["id"] for rule in bong_flow.parse_rules(text)["rules"]], ["R1"])

    def test_bullets_outside_the_rules_section_are_not_rules(self) -> None:
        text = "# Project Rules\n\n## 5. Environment\n\n- Dev start: npm run dev\n- R1 [must] not a rule here\n"
        self.assertEqual(bong_flow.parse_rules(text), {"rules": [], "errors": [], "warnings": []})

    def test_html_comments_hide_rule_lines_including_multiline_ones(self) -> None:
        text = (
            "## Rules\n<!--\n- R1 [must] Commented out\n-->\n- R2 [must] Real\n"
            "<!-- - R3 [must] inline --> - R4 [must] After inline\n"
        )
        out = bong_flow.parse_rules(text)
        self.assertEqual([rule["id"] for rule in out["rules"]], ["R2", "R4"])
        self.assertEqual(out["errors"], [])

    def test_prose_in_the_rules_section_is_ignored(self) -> None:
        text = rules_doc("One rule per line: `- R1 [must] text`.", "", "Only the user edits this.")
        out = bong_flow.parse_rules(text)
        self.assertEqual(out, {"rules": [], "errors": [], "warnings": []})

    def test_malformed_lines_are_reported_with_their_line(self) -> None:
        cases = {
            "- R1 must have no brackets": "malformed-rule",
            "- R1 [must] Empty check | check:": "malformed-rule",
            "- R1 [must] Empty applies | applies:": "malformed-rule",
            "- R1 [must] Applies after check | check: x | applies: src/**": "malformed-rule",
            "- R1 [must]": "malformed-rule",
            "- R2 [maybe] Level is wrong": "bad-level",
            "- X3 [must] Id is wrong": "bad-id",
            "- R [must] No digits": "bad-id",
        }
        for line, code in cases.items():
            with self.subTest(line=line):
                out = bong_flow.parse_rules(rules_doc(line))
                self.assertEqual([(e["code"], e["line"]) for e in out["errors"]], [(code, 7)])

    def test_duplicate_id_names_the_id_and_both_lines(self) -> None:
        out = bong_flow.parse_rules(rules_doc("- R1 [must] First", "- R1 [should] Second"))
        self.assertEqual([(e["code"], e["line"]) for e in out["errors"]], [("duplicate-id", 8)])
        self.assertIn("R1", out["errors"][0]["message"])
        self.assertIn("line 7", out["errors"][0]["message"])

    def test_thirty_rules_are_fine_and_the_31st_is_an_error(self) -> None:
        lines = [f"- R{n} [must] Rule {n}" for n in range(1, 32)]
        self.assertEqual(bong_flow.parse_rules(rules_doc(*lines[:30]))["errors"], [])
        out = bong_flow.parse_rules(rules_doc(*lines))
        self.assertEqual(len(out["rules"]), 31)
        self.assertEqual([(e["code"], e["line"]) for e in out["errors"]], [("too-many-rules", 37)])

    def test_text_limit_is_160_characters(self) -> None:
        self.assertEqual(bong_flow.parse_rules(rules_doc("- R1 [must] " + "x" * 160))["errors"], [])
        out = bong_flow.parse_rules(rules_doc("- R1 [must] " + "x" * 161))
        self.assertEqual([(e["code"], e["line"]) for e in out["errors"]], [("text-too-long", 7)])
        self.assertIn("161 characters", out["errors"][0]["message"])

    def test_should_with_check_warns_and_keeps_the_check(self) -> None:
        out = bong_flow.parse_rules(rules_doc("- R2 [should] Soft | check: test -e x"))
        self.assertEqual(out["errors"], [])
        self.assertEqual([(w["code"], w["line"]) for w in out["warnings"]], [("should-with-check", 7)])
        self.assertEqual(out["rules"][0]["check"], "test -e x")

    def test_check_command_may_contain_pipes(self) -> None:
        out = bong_flow.parse_rules(rules_doc("- R5 [must] Pipes | check: grep -q a foo | grep -q b"))
        self.assertEqual(out["rules"][0]["check"], "grep -q a foo | grep -q b")
        self.assertEqual(out["rules"][0]["applies"], [])

    def test_no_rules_section_gives_nothing(self) -> None:
        self.assertEqual(bong_flow.parse_rules("# Title\n\nJust prose.\n"), {"rules": [], "errors": [], "warnings": []})


class TestApplyingRules(unittest.TestCase):
    def test_glob_scope_for_api_rule(self) -> None:
        rules = bong_flow.parse_rules(rules_doc("- R4 [must] API only | applies: src/api/**"))["rules"]
        self.assertEqual(bong_flow.applying_rules(rules, ["glob:docs/**"]), [])
        self.assertEqual([r["id"] for r in bong_flow.applying_rules(rules, ["literal:src/api/users.py"])], ["R4"])
        self.assertEqual([r["id"] for r in bong_flow.applying_rules(rules, ["glob:src/**"])], ["R4"])

    def test_rule_without_applies_applies_to_every_ticket(self) -> None:
        rules = bong_flow.parse_rules(rules_doc("- R1 [must] Everywhere"))["rules"]
        self.assertEqual(bong_flow.applying_rules(rules, ["glob:docs/**"]), rules)

    def test_rule_on_one_lockfile_does_not_apply_to_a_sibling_lockfile(self) -> None:
        rules = bong_flow.parse_rules(rules_doc("- R6 [must] npm lock | applies: package-lock.json"))["rules"]
        self.assertEqual(bong_flow.applying_rules(rules, ["literal:yarn.lock"]), [])
        self.assertEqual([r["id"] for r in bong_flow.applying_rules(rules, ["literal:package-lock.json"])], ["R6"])

    def test_empty_touches_entry_applies_only_rules_without_applies(self) -> None:
        rules = bong_flow.parse_rules(
            rules_doc("- R1 [must] Everywhere", "- R2 [must] Src only | applies: src/**")
        )["rules"]
        self.assertEqual([r["id"] for r in bong_flow.applying_rules(rules, [])], ["R1"])
        for selector in ("src/**", "literal:../escape", "glob:/"):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                bong_contract.validate_selector(selector)


class TestRulesCommand(FlowRepoTestCase):
    def test_lists_all_rules_then_only_those_that_apply(self) -> None:
        self._write_rules(
            rules_doc(
                "- R1 [must] Everywhere",
                "- R2 [should] Soft rule | applies: docs/**",
                "- R3 [must] API only | applies: src/api/**",
            )
        )
        listed = self._json(self._cli(["rules"]))
        self.assertEqual(listed["count"], 3)
        self.assertEqual(
            listed["rules"][1],
            {"id": "R2", "level": "should", "text": "Soft rule", "applies": ["docs/**"], "check": ""},
        )
        docs = self._json(self._cli(["rules", "--touches", "glob:docs/**"]))
        self.assertEqual([r["id"] for r in docs["rules"]], ["R1", "R2"])
        api = self._json(self._cli(["rules", "--touches", "literal:src/api/users.py"]))
        self.assertEqual([r["id"] for r in api["rules"]], ["R1", "R3"])

    def test_lint_fails_on_duplicate_id_and_passes_on_clean_file(self) -> None:
        self._write_rules(rules_doc("- R1 [must] One", "- R1 [must] Two"))
        result = self._cli(["rules", "--lint"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["count"]), ("fail", 2))
        self.assertEqual([e["code"] for e in out["errors"]], ["duplicate-id"])

        self._write_rules(rules_doc("- R1 [must] One"))
        result = self._cli(["rules", "--lint"])
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(self._json(result), {"status": "ok", "count": 1, "errors": [], "warnings": []})

    def test_setup_requires_a_visible_decision_consistent_with_the_rules(self) -> None:
        command = ["rules", "--lint", "--require-interview"]
        (self.repo / "docs" / "rules.md").unlink()
        self.assertEqual(self._cli(command).exit_code, 1)
        rule = "- R1 [must] Reuse native Frappe DocTypes"
        for lines in (
            (), (rule,), ("<!-- Rules decision: none -->",), ("## Other", "Rules decision: none"),
            ("Rules decision: confirmed",), ("Rules decision: none", rule),
            ("Rules decision: none", "Rules decision: none"), ("Rules decision: pending",),
        ):
            with self.subTest(lines=lines):
                self._write_rules(rules_doc(*lines))
                result = self._cli(command)
                self.assertEqual(result.exit_code, 1)
                self.assertEqual(self._json(result)["errors"][0]["code"], "rules-decision")
        for lines in (("Rules decision: none",), ("Rules decision: confirmed", rule)):
            self._write_rules(rules_doc(*lines, heading="## 9. Rules"))
            self.assertEqual(self._cli(command).exit_code, 0)
        self._write_rules(rules_doc("Rules decision: confirmed", rule, rule))
        self.assertEqual(self._json(self._cli(command))["errors"][0]["code"], "duplicate-id")

    def test_missing_rules_file_holds_an_initialized_project(self) -> None:
        (self.repo / "docs" / "rules.md").unlink()
        self.assertEqual(self._json(self._cli(["rules"])), {"count": 0, "rules": []})
        result = self._cli(["rules", "--lint"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(self._json(result)["errors"][0]["code"], "rules-missing")
        (self.repo / ".bong" / "config.json").unlink()
        self.assertEqual(self._cli(["rules", "--lint"]).exit_code, 0)


class TestRulesFromATicketWorktree(FlowRepoTestCase):
    def test_rules_run_inside_a_ticket_worktree_read_the_main_checkouts_file(self) -> None:
        self._write_rules(rules_doc("- R1 [must] Main checkout rule"))
        wt = self._ticket(621, "docs/rules.md", rules_doc("- R9 [must] Ticket branch rule"))
        os.chdir(wt)
        self.addCleanup(os.chdir, self.repo)
        out = self._json(self._cli(["rules"]))
        self.assertEqual([rule["id"] for rule in out["rules"]], ["R1"])


class TestPreflightRules(FlowRepoTestCase):
    def test_duplicate_id_fails_the_rules_check(self) -> None:
        self._write_rules(rules_doc("- R1 [must] One", "- R1 [must] Two"))
        result = self._cli(["preflight", "--need", "10"])
        self.assertEqual(result.exit_code, 1)
        by_name = {c["name"]: c for c in self._json(result)["checks"]}
        self.assertEqual(by_name["rules"]["status"], "fail")
        self.assertIn("rule R1 is already defined on line 7", by_name["rules"]["detail"])

    def test_valid_rules_file_reports_the_rule_count(self) -> None:
        self._write_rules(rules_doc("- R1 [must] One", "- R2 [should] Two"))
        by_name = {c["name"]: c for c in self._json(self._cli(["preflight", "--need", "10"]))["checks"]}
        self.assertEqual(by_name["rules"], {"name": "rules", "status": "ok", "detail": "2 rules"})




class TestRuleEvidence(FlowRepoTestCase):






    def _write_rule_results(self, ticket: int, results: list[dict[str, Any]]) -> None:
        path = bong_common.checks_evidence_path(self.repo, ticket)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"ticket": ticket, "results": results}), encoding="utf-8")

    def test_failed_rule_result_asks_for_a_fix_not_a_rerun_only(self) -> None:
        self._write_rule_results(415, [{"name": "rule:R1", "cmd": "make lint", "exit": 1, "tail": "E501"}])
        problems = bong_flow._rule_result_problems(self.repo, 415, [{"id": "R1", "check": "make lint"}])
        self.assertEqual(
            problems,
            [
                "checks file .bong/handoffs/ticket-415-checks.json has a failing rule:R1 result; "
                "fix the rule break, then rerun gate-ticket"
            ],
        )

    def test_result_with_a_non_text_name_is_skipped_and_does_not_raise(self) -> None:
        self._write_rule_results(
            417,
            [{"name": ["x"], "exit": 1}, {"name": "rule:R1", "exit": 0}],
        )
        problems = bong_flow._rule_result_problems(self.repo, 417, [{"id": "R1", "check": "make lint"}])
        self.assertEqual(problems, [])

    def test_failed_rule_results_keep_the_order_of_the_applied_rules(self) -> None:
        self._write_rule_results(
            416,
            [
                {"name": "rule:R3", "cmd": "make fmt", "exit": 2, "tail": ""},
                {"name": "rule:R2", "cmd": "make test", "exit": 0, "tail": ""},
                {"name": "rule:R1", "cmd": "make lint", "exit": 1, "tail": ""},
            ],
        )
        applied = [
            {"id": "R1", "check": "make lint"},
            {"id": "R2", "check": "make test"},
            {"id": "R3", "check": "make fmt"},
        ]
        self.assertEqual(
            bong_flow._rule_result_problems(self.repo, 416, applied),
            [
                "checks file .bong/handoffs/ticket-416-checks.json has a failing rule:R1 result; "
                "fix the rule break, then rerun gate-ticket",
                "checks file .bong/handoffs/ticket-416-checks.json has a failing rule:R3 result; "
                "fix the rule break, then rerun gate-ticket",
            ],
        )



    def test_load_rules_without_a_file_holds_only_an_initialized_project(self) -> None:
        (self.repo / "docs" / "rules.md").unlink()
        parsed = bong_flow.load_rules(self.repo)
        self.assertEqual(parsed["rules"], [])
        self.assertEqual([error["code"] for error in parsed["errors"]], ["rules-missing"])
        (self.repo / ".bong" / "config.json").unlink()
        self.assertEqual(bong_flow.load_rules(self.repo), {"rules": [], "errors": [], "warnings": []})









class TestHardeningStep5(FlowRepoTestCase):




    def test_parse_rules_and_lint_hardening(self) -> None:
        for bad_line in (
            "- R1 [must] Tight |applies: src/**",
            "- R1 [must] Spaced |  applies: src/**",
            "- R1 [must] Check |check: make test",
            "- R1 [must] Both | applies: src/** |check: make test",
        ):
            with self.subTest(line=bad_line):
                out = bong_flow.parse_rules(rules_doc(bad_line))
                self.assertEqual([e["code"] for e in out["errors"]], ["malformed-rule"])

        bad_applies = bong_flow.parse_rules(rules_doc("- R1 [must] Bad glob | applies: /"))
        self.assertEqual([e["code"] for e in bad_applies["errors"]], ["bad-applies"])

        bad_check = bong_flow.parse_rules(rules_doc("- R1 [must] Bad quote | check: echo 'unclosed"))
        self.assertEqual([e["code"] for e in bad_check["errors"]], ["bad-check"])

        shell_warn = bong_flow.parse_rules(rules_doc("- R1 [must] Chain | check: make lint && make test"))
        self.assertEqual(shell_warn["errors"], [])
        self.assertEqual([w["code"] for w in shell_warn["warnings"]], ["shell-syntax-check"])

        wrapped = bong_flow.parse_rules(rules_doc("- R1 [must] Chain | check: sh -c 'make lint && make test'"))
        self.assertEqual((wrapped["errors"], wrapped["warnings"]), ([], []))

    def test_parse_verification_and_acceptance_ignore_fenced_blocks(self) -> None:
        body = ("```markdown\n- Verification: echo fake\n- [ ] AC-X: Fake box\n```\n"
                "- Verification: pytest\n## Acceptance Criteria\n- [ ] AC-1: Real box\n")
        self.assertEqual(bong_flow.parse_verification(body), "pytest")
        self.assertEqual(bong_flow.parse_acceptance_criteria(body), ["AC-1: Real box"])

    def test_preflight_warns_on_optional_uncommitted_files_and_empty_remote_branch(self) -> None:
        _put_on_path(self, "gh")
        (self.repo / "docs").mkdir(exist_ok=True)
        (self.repo / "docs" / "principles.md").write_text("# Principles\n", encoding="utf-8")
        (self.repo / "docs" / "design.md").write_text("Status: pending\n", encoding="utf-8")
        (self.repo / ".bong" / "refs").mkdir(exist_ok=True)
        (self.repo / ".bong" / "refs" / "protocol.md").write_text("# Protocol\n", encoding="utf-8")

        cfg = json.loads(config_text(PASS_CMD))
        cfg["remote"]["branch"] = ""
        (self.repo / ".bong" / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

        # Note: validate_config rejects empty remote.branch when present, so delete it to test missing/empty branch warning.
        del cfg["remote"]["branch"]
        (self.repo / ".bong" / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

        out = self._json(self._cli(["preflight", "--need", "10"]))
        self.assertEqual(out["status"], "ok")
        for expected in (
            "docs/principles.md is not committed",
            "docs/design.md is not committed",
            "remote.branch is empty",
        ):
            self.assertTrue(any(expected in w for w in out["warnings"]), out["warnings"])
        self.assertFalse(any(w.startswith((".bong/refs ", ".bong/scripts ", ".bong/runtime ")) for w in out["warnings"]))





class TestCli(unittest.TestCase):
    def test_help_exits_zero_through_run_cli(self) -> None:
        self.assertEqual(run_cli(bong_flow, ["--help"]).exit_code, 0)

    def test_script_help_exits_zero_as_a_program(self) -> None:
        script = helpers.SCRIPTS_DIR / "bong_flow.py"
        proc = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("preflight", proc.stdout)




def lesson_doc(
    title: str = "Mock the clock in token tests",
    applies: str = "src/**",
    status: str = "active",
    updated: str = "2026-12-01",
    retire: str | None = None,
    fix: str = "Freeze time with a fixture.",
) -> str:
    """A docs/learnings/<slug>.md in the lesson format of references/learn.md."""
    lines = [f"# {title}", "", f"- applies: {applies}", f"- status: {status}", f"- updated: {updated}"]
    if retire is not None:
        lines.append(f"- retire when: {retire}")
    lines += [
        "",
        "## Root cause",
        "Token expiry used the wall clock.",
        "",
        "## Evidence",
        "Ticket #7 failed the gate three times near midnight.",
        "",
        "## Fix",
        fix,
        "",
        "## Prevention",
        "tests/test_token.py::test_expiry_is_clock_independent",
    ]
    return "\n".join(lines) + "\n"


LEARN_REFERENCE = helpers.REPO_ROOT / "skills" / "bong-orchestrate" / "references" / "learn.md"


class TestParseLesson(unittest.TestCase):
    def _codes(self, text: str, slug: str = "mock-the-clock") -> list[str]:
        return [error["code"] for error in bong_flow.parse_lesson(slug, text, f"docs/learnings/{slug}.md")["errors"]]

    def test_valid_lesson_gives_every_field(self) -> None:
        parsed = bong_flow.parse_lesson("mock-the-clock", lesson_doc(retire="the clock library is removed"), "p.md")
        self.assertEqual(parsed["errors"], [])
        lesson = parsed["lesson"]
        self.assertEqual(lesson["title"], "Mock the clock in token tests")
        self.assertEqual(lesson["applies"], ["src/**"])
        self.assertEqual((lesson["status"], lesson["updated"]), ("active", "2026-12-01"))
        self.assertEqual(lesson["retire_when"], "the clock library is removed")
        self.assertEqual(lesson["root_cause"], "Token expiry used the wall clock.")
        self.assertEqual(lesson["fix"], "Freeze time with a fixture.")
        self.assertEqual(lesson["prevention"], "tests/test_token.py::test_expiry_is_clock_independent")

    def test_stale_lesson_parses_with_its_status(self) -> None:
        parsed = bong_flow.parse_lesson("x", lesson_doc(status="stale"), "p.md")
        self.assertEqual(parsed["lesson"]["status"], "stale")

    def test_malformed_lessons_report_their_errors_and_give_no_lesson(self) -> None:
        cases = {
            "missing-title": "no title here\n",
            "bad-status": lesson_doc(status="maybe"),
            "bad-updated": lesson_doc(updated="2026-13-40"),
            "bad-applies": lesson_doc(applies="/"),
            "missing-section": lesson_doc().replace("## Evidence", "## Notes"),
            "bad-field": lesson_doc().replace("- status: active", "- status: active\n- owner: me"),
        }
        for code, text in cases.items():
            with self.subTest(code=code):
                self.assertIn(code, self._codes(text))
                self.assertIsNone(bong_flow.parse_lesson("x", text, "p.md")["lesson"])
        self.assertIn("missing-field", self._codes(lesson_doc().replace("- updated: 2026-12-01\n", "")))
        self.assertIn("bad-slug", self._codes(lesson_doc(), slug="Mock_Clock"))

    def test_oversize_lesson_is_an_error(self) -> None:
        self.assertIn("too-large", self._codes(lesson_doc(fix="x" * bong_flow.LESSON_BYTE_LIMIT)))

    def test_learn_reference_and_parser_preserve_advisory_evidence(self) -> None:
        text = LEARN_REFERENCE.read_text(encoding="utf-8")
        for requirement in ("failure", "evidence", "fix", "prevention", "scope", "retire", "no telemetry"):
            self.assertIn(requirement, text.lower())
        self.assertIn("cannot alter a specification", text.lower())
        parsed = bong_flow.parse_lesson("example", lesson_doc(), "example.md")
        self.assertEqual(parsed["errors"], [])
        self.assertEqual(parsed["lesson"]["status"], "active")


class LessonRepoTestCase(FlowRepoTestCase):
    def _main_lesson(self, slug: str, text: str) -> None:
        path = self.repo / "docs" / "learnings" / f"{slug}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _spec_lesson(self, slug: str, text: str) -> None:
        """Commit a lesson on bong/spec-42 in the spec worktree, where the Orchestrator writes lessons."""
        spec_wt = bong_worktree._ensure_spec_worktree(self.repo, "42", ".bong/config.json")
        self._commit(spec_wt, f"docs/learnings/{slug}.md", text, f"lesson {slug}")



class TestLearningsCommand(LessonRepoTestCase):
    def test_lists_matching_lessons_newest_first(self) -> None:
        self._main_lesson("api-a", lesson_doc("Api older", "src/api/**", updated="2026-11-01"))
        self._main_lesson("api-b", lesson_doc("Api newer", "src/api/**", updated="2026-12-05"))
        self._main_lesson("docs", lesson_doc("Docs only", "docs/**"))
        self._main_lesson("old", lesson_doc("Retired api", "src/api/**", status="stale", updated="2026-12-08"))
        out = self._json(self._cli(["learnings", "--touches", "literal:src/api/users.py"]))
        self.assertEqual([lesson["slug"] for lesson in out["learnings"]], ["api-b", "api-a", "old"])
        self.assertEqual(out["learnings"][2]["status"], "stale")
        self.assertEqual(self._json(self._cli(["learnings"]))["count"], 4)
        self.assertEqual(self._json(self._cli(["learnings", "--touches", "glob:lib/**"]))["learnings"], [])

    def test_lint_reports_errors_oversize_and_duplicate_slugs(self) -> None:
        self._main_lesson("good", lesson_doc("Same lesson"))
        self._main_lesson("good-again", lesson_doc("Same  lesson!"))
        self._main_lesson("big", lesson_doc("Big", fix="y" * 2000))
        self._main_lesson("broken", "# Broken\n\n- status: active\n")
        result = self._cli(["learnings", "--lint"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["count"]), ("fail", 1))
        by_file = {(error["file"], error["code"]) for error in out["errors"]}
        self.assertIn(("docs/learnings/good-again.md", "duplicate-slug"), by_file)
        self.assertIn(("docs/learnings/big.md", "too-large"), by_file)
        self.assertIn(("docs/learnings/broken.md", "missing-field"), by_file)
        self.assertIn(("docs/learnings/broken.md", "missing-section"), by_file)

    def test_lint_is_clean_without_lessons_and_with_good_ones(self) -> None:
        self.assertEqual(self._json(self._cli(["learnings", "--lint"]))["status"], "ok")
        self._main_lesson("good", lesson_doc())
        result = self._cli(["learnings", "--lint"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertEqual(self._json(result)["count"], 1)

    def test_listing_skips_a_bad_file_with_a_warning(self) -> None:
        self._main_lesson("good", lesson_doc())
        self._main_lesson("bad", "not a lesson\n")
        out = self._json(self._cli(["learnings"]))
        self.assertEqual([lesson["slug"] for lesson in out["learnings"]], ["good"])
        self.assertIn("docs/learnings/bad.md", out["warnings"][0])

    def test_parent_adds_the_spec_branch_lessons_and_its_copy_wins(self) -> None:
        self._spec_lesson("spec-only", lesson_doc("Written in this spec"))
        self._main_lesson("shared", lesson_doc("Shared lesson"))
        self._spec_lesson("shared", lesson_doc("Shared lesson", status="stale"))
        without = self._json(self._cli(["learnings"]))
        self.assertEqual([lesson["slug"] for lesson in without["learnings"]], ["shared"])
        with_parent = self._json(self._cli(["learnings", "--parent", "42"]))
        by_slug = {lesson["slug"]: lesson for lesson in with_parent["learnings"]}
        self.assertEqual(set(by_slug), {"spec-only", "shared"})
        self.assertEqual(by_slug["shared"]["status"], "stale")
        self.assertEqual(by_slug["shared"]["path"], "bong/spec-42:docs/learnings/shared.md")
        self.assertEqual(with_parent["sources"], ["docs/learnings", "bong/spec-42:docs/learnings"])

    def test_lint_with_parent_sees_a_broken_lesson_committed_on_the_spec_branch(self) -> None:
        self._main_lesson("good", lesson_doc())
        self._spec_lesson("broken", "# Broken\n\n- applies: src/**\n")
        self.assertEqual(self._cli(["learnings", "--lint"]).exit_code, 0)
        result = self._cli(["learnings", "--parent", "42", "--lint"])
        self.assertEqual(result.exit_code, 1)
        files = {error["file"] for error in self._json(result)["errors"]}
        self.assertEqual(files, {"bong/spec-42:docs/learnings/broken.md"})

    def test_a_lesson_that_is_not_utf8_is_skipped_alone(self) -> None:
        self._spec_lesson("good", lesson_doc())
        spec_wt = self.repo / ".bong" / "worktrees" / "spec-42"
        (spec_wt / "docs" / "learnings" / "latin.md").write_bytes(b"\xe9\xe9 not a lesson\n")
        self._git(spec_wt, "add", "docs/learnings/latin.md")
        self._git(spec_wt, "commit", "-m", "latin-1 file")
        out = self._json(self._cli(["learnings", "--parent", "42"]))
        self.assertEqual([lesson["slug"] for lesson in out["learnings"]], ["good"])
        self.assertIn("bong/spec-42:docs/learnings/latin.md", out["warnings"][0])




class TestGatedReviewCriteria(unittest.TestCase):
    def test_only_acceptance_section_and_indented_continuations(self) -> None:
        body = """- [ ] AC-0: Outside
**Acceptance Criteria**
- [ ] AC-1: Supports punctuation: x | y
  and continuation
- [x] AC-2: Second
**Scope**
- [ ] AC-3: Outside too
"""
        self.assertEqual(bong_flow._gated_review_criteria(body), ["AC-1: Supports punctuation: x | y and continuation", "AC-2: Second"])
        self.assertEqual(bong_flow._gated_review_criteria("**Acceptance Criteria**\n- [ ] ...\n"), [])
        self.assertEqual(bong_flow._gated_review_criteria("- [ ] Outside\n"), [])



class TestDesignReviewBinding(unittest.TestCase):
    @mock.patch.dict(os.environ, GIT_IDENTITY_ENV)
    def test_review_context_tracks_design_blob_not_spec_commit(self):
        repo = make_repo()
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        subprocess.run(["git", "branch", "bong/spec-42"], cwd=repo, check=True)
        brief = {"body": "No parent line", "parent": 42, "touches": ["glob:src/ui/**"]}
        first = bong_flow._gate_fields(7, brief, [], repo)
        design = repo / "docs/design.md"
        design.parent.mkdir(exist_ok=True)
        design.write_text("Status: active\n")
        subprocess.run(["git", "add", "docs/design.md"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-qm", "design"], cwd=repo, check=True)
        subprocess.run(["git", "branch", "-f", "bong/spec-42", "HEAD"], cwd=repo, check=True)
        second = bong_flow._gate_fields(7, brief, [], repo)
        self.assertNotEqual(first["review_context"], second["review_context"])
        (repo / "unrelated").write_text("x")
        subprocess.run(["git", "add", "unrelated"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-qm", "unrelated"], cwd=repo, check=True)
        subprocess.run(["git", "branch", "-f", "bong/spec-42", "HEAD"], cwd=repo, check=True)
        self.assertEqual(second, bong_flow._gate_fields(7, brief, [], repo))


class TestProtectedFlowBoundaries(FlowRepoTestCase):
    """Legacy entry points retain no authority to create or release a writer."""

    def test_start_and_release_hold_without_any_mutation(self) -> None:
        config = json.loads(config_text(PASS_CMD))
        with (mock.patch.object(bong_worktree, "prepare_spec") as prepare,
              mock.patch.object(bong_worktree, "create_ticket_worktree") as create,
              mock.patch.object(bong_tracker, "ticket_state") as state,
              mock.patch.object(bong_tracker, "ticket_comment") as comment):
            start = bong_flow.start_ticket(config, self.repo, 42, 2, ".bong/config.json")
            release = bong_flow.release_ticket(config, self.repo, 2, "ready-for-agent", "done")
        self.assertEqual((start["status"], start["stage"]), ("refused", "authority"))
        self.assertEqual((release["status"], release["stage"]), ("refused", "settlement"))
        for effect in (prepare, create, state, comment):
            effect.assert_not_called()
        self.assertFalse((self.repo / ".bong/worktrees/ticket-2").exists())

    def test_wrong_parent_and_missing_blocker_completeness_hold_before_checks(self) -> None:
        config = json.loads(config_text(PASS_CMD))
        wrong = make_issue(2, ["ticket", "in-progress"], issue_body(parent=99), parent=99)
        incomplete = make_issue(2, ["ticket", "in-progress"], issue_body())
        incomplete["_bong_blockers_complete"] = False
        for issue, expected in ((wrong, "wrong-parent"), (incomplete, "state")):
            with (
                self.subTest(expected=expected),
                mock.patch.object(bong_tracker, "ticket_view", return_value=issue),
                mock.patch.object(bong_worktree, "run_checks") as checks,
                mock.patch.object(bong_worktree, "merge_ticket") as merge,
            ):
                result = bong_flow.gate_ticket(config, self.repo, 42, 2, ".bong/config.json", ".bong/state.json")
                self.assertEqual((result["status"], result["stage"]), ("fail", expected))
                if expected == "wrong-parent":
                    landed = bong_flow.land_ticket(config, self.repo, 42, 2, ".bong/config.json")
                    self.assertEqual(landed["status"], "refused")
                    self.assertIn("#99", " ".join(landed["problems"]))
                checks.assert_not_called()
                merge.assert_not_called()

    def test_human_hold_or_ambiguous_labels_never_run_checks(self) -> None:
        config = json.loads(config_text(PASS_CMD))
        for labels in (["ticket", "needs-human"], ["ticket", "in-progress", "needs-human"],
                       ["ticket", "in-progress", "needs-triage"]):
            issue = make_issue(2, labels, issue_body())
            with (
                self.subTest(labels=labels),
                mock.patch.object(bong_tracker, "ticket_view", return_value=issue),
                mock.patch.object(bong_worktree, "run_checks") as checks,
            ):
                result = bong_flow.gate_ticket(config, self.repo, 42, 2, ".bong/config.json", ".bong/state.json")
            self.assertEqual((result["status"], result["stage"]), ("fail", "state"))
            checks.assert_not_called()

    def test_retry_limit_needs_current_scoped_answer_before_gate_can_continue(self) -> None:
        config = json.loads(config_text(PASS_CMD))
        config["roles"] = {"advisor": {"enabled": True, "model": "advisor-A"}}
        issue = make_issue(2, ["ticket", "in-progress"], issue_body(verification=PASS_CMD))
        for index in range(4):
            bong_runtime.record_failure(config, 2, "delivery failed", repo_root=self.repo,
                attempt_id=f"attempt-{index}", event_id=f"event-{index}", scope="42", revision="scope-v1")
        bong_runtime.prepare_advisor(config, 2, scope="42", revision="scope-v1",
                                     request_id="request", repo_root=self.repo)
        bong_runtime.record_advisor_reply(2, scope="42", revision="scope-v1", request_id="request",
            advisor="advisor-A", answer="Investigate", decision="Retry safely", repo_root=self.repo)
        for index in range(2):
            bong_runtime.record_failure(config, 2, "retry failed", repo_root=self.repo,
                attempt_id=f"retry-{index}", event_id=f"retry-event-{index}", scope="42", revision="scope-v1")
        with (mock.patch.object(bong_tracker, "ticket_view", return_value=issue),
              mock.patch.object(bong_worktree, "run_checks") as checks):
            refusal = bong_flow.gate_ticket(config, self.repo, 42, 2, ".bong/config.json", ".bong/state.json")
            self.assertEqual((refusal["status"], refusal["stage"]), ("fail", "human-decision"))
            decision = refusal["decision"]
            opened = bong_flow.decision_open(self.repo, ".bong/state.json", 42, decision["key"],
                                             decision["revision"], decision["question"])["decision"]
            bong_flow.decision_answer(self.repo, ".bong/state.json", 42, decision["key"],
                                      decision["revision"], opened["id"], "approve")
            after = bong_flow.gate_ticket(config, self.repo, 42, 2, ".bong/config.json", ".bong/state.json")
        self.assertEqual((after["status"], after["stage"]), ("fail", "worktree"))
        checks.assert_not_called()

    def test_changed_scope_verification_or_condition_invalidates_recorded_brief(self) -> None:
        config = json.loads(config_text(PASS_CMD))
        body = issue_body(verification=PASS_CMD)
        original = make_issue(2, ["ticket", "in-progress"], body)
        recorded = bong_flow._issue_brief(original, config)
        changes = (body.replace("glob:src/**", "glob:src/api/**"),
                   body.replace(PASS_CMD, "python -m unittest"),
                   body.replace("AC-1: Login validates input", "AC-1: Login rejects blank input"))
        for updated in changes:
            issue = make_issue(2, ["ticket", "in-progress"], updated)
            with (
                self.subTest(body=updated),
                mock.patch.object(bong_tracker, "ticket_view", return_value=issue),
                mock.patch.object(bong_flow, "_brief_record", return_value=recorded),
                mock.patch.object(bong_worktree, "run_checks") as checks,
                mock.patch.object(bong_worktree, "verify_touches") as verify,
            ):
                gate = bong_flow.gate_ticket(config, self.repo, 42, 2, ".bong/config.json", ".bong/state.json")
                land = bong_flow.land_ticket(config, self.repo, 42, 2, ".bong/config.json")
            self.assertEqual((gate["status"], gate["stage"]), ("fail", "ticket-changed"))
            self.assertEqual(land["status"], "refused")
            checks.assert_not_called()
            verify.assert_not_called()

    def test_checks_bind_the_brief_and_the_full_rule_definitions(self) -> None:
        config = json.loads(config_text(PASS_CMD))
        issue = make_issue(2, ["ticket", "in-progress"], issue_body(verification=PASS_CMD))
        brief = bong_flow._issue_brief(issue, config)
        first_rule = bong_flow.parse_rules(rules_doc("- R1 [must] Original | check: make test"))["rules"]
        changed_rule = bong_flow.parse_rules(rules_doc("- R1 [must] Changed | check: make test"))["rules"]
        fields = bong_flow._gate_fields(2, brief, first_rule, self.repo)
        path = bong_common.checks_evidence_path(self.repo, 2)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"gate": True, **fields}), encoding="utf-8")
        self.assertEqual(bong_flow._checks_input_problems(self.repo, 2, brief, first_rule), [])
        self.assertIn("mandatory rule definitions changed", " ".join(
            bong_flow._checks_input_problems(self.repo, 2, brief, changed_rule)))
        altered = {**brief, "verification": "python -m unittest"}
        self.assertIn("another ticket brief", " ".join(
            bong_flow._checks_input_problems(self.repo, 2, altered, first_rule)))

    def test_review_depth_is_monotonic_and_bound_into_context(self) -> None:
        config = {"review": {"deep_paths": [{"paths": ["src/api/**"], "lenses": ["api"]}]}}
        standard = bong_flow._issue_brief(make_issue(2, ["in-review"], issue_body(touches="literal:docs/a.md")), config)
        deep_body = issue_body(touches="literal:src/api/a.py").replace(
            "Blocked by: none", "Blocked by: none\nReview depth: deep (security)")
        deep = bong_flow._issue_brief(make_issue(2, ["in-review"], deep_body), config)
        self.assertEqual(bong_flow._review_lenses(standard), [])
        self.assertEqual(bong_flow._review_lenses(deep), ["security", "api"])
        self.assertNotEqual(bong_flow._gate_fields(2, standard, [])["review_context"],
                            bong_flow._gate_fields(2, deep, [])["review_context"])
        bad_body = deep_body.replace("deep (security)", "deep (unknown)")
        invalid = bong_flow._issue_brief(make_issue(2, ["in-review"], bad_body), config)
        self.assertIn("unknown", bong_flow._review_depth_error(invalid))

    def test_full_head_and_independent_review_are_required(self) -> None:
        head = "a" * 40
        self.assertTrue(bong_common.review_head_matches(head, head))
        self.assertFalse(bong_common.review_head_matches(head[:12], head))
        self.assertFalse(bong_common.review_head_matches("b" * 40, head))
        self.assertIn("protected independent review", " ".join(
            bong_flow._reviewer_dispatch_problems({}, self.repo, 2)))

    def test_lesson_candidate_counts_failures_and_blocked_review(self) -> None:
        evidence = {"2": {"failures": 2, "reasons": ["checks: failed", "review: blocked", 4]}}
        self.assertEqual(bong_flow._lesson_candidate(evidence, 2), {
            "ticket": 2, "failures": 2, "blocked_review": True,
            "reasons": ["checks: failed", "review: blocked"],
        })
        self.assertIsNone(bong_flow._lesson_candidate({"2": {"failures": 0}}, 2))
        self.assertIsNone(bong_flow._lesson_candidate({"2": {"failures": True}}, 2))


class TestBriefLessons(LessonRepoTestCase):
    def test_only_three_newest_active_matching_lessons_are_returned(self) -> None:
        for name, date in (("one", "2026-11-01"), ("two", "2026-11-02"),
                           ("three", "2026-11-03"), ("four", "2026-11-04")):
            self._main_lesson(name, lesson_doc(name, "src/api/**", updated=date))
        self._main_lesson("stale", lesson_doc("stale", "src/api/**", status="stale", updated="2026-12-01"))
        self._main_lesson("other", lesson_doc("other", "docs/**"))
        lessons, warnings = bong_flow._brief_lessons(self.repo, 42, ["literal:src/api/a.py"])
        self.assertEqual([item["slug"] for item in lessons], ["four", "three", "two"])
        self.assertEqual(warnings, [])

    def test_committed_spec_lesson_is_visible_and_bad_file_warns(self) -> None:
        self._spec_lesson("spec", lesson_doc("Spec lesson", "src/**"))
        self._main_lesson("bad", "not a lesson\n")
        lessons, warnings = bong_flow._brief_lessons(self.repo, 42, ["glob:src/**"])
        self.assertEqual([item["slug"] for item in lessons], ["spec"])
        self.assertTrue(any("docs/learnings/bad.md" in warning for warning in warnings))
