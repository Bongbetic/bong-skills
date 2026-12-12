#!/usr/bin/env python3
"""Tests for bong_flow: preflight, resume, the ticket flow commands and release, with the tracker faked."""

from __future__ import annotations

import datetime
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any
from unittest import mock

# helpers puts the scripts directory on sys.path; import it before the scripts.
import helpers
from helpers import CliResult, make_repo, run_cli
import bong_common
import bong_flow
import bong_herdr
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
    """The example config in subagents mode, with one configured check (test) and a 'none' check."""
    config = json.loads(helpers.CONFIG_TEMPLATE.read_text(encoding="utf-8"))
    config["runtime"]["mode"] = "subagents"
    config["checks"] = {"lint": "none", "test": test_cmd}
    return json.dumps(config, indent=2) + "\n"


def issue_body(touches: str = "src/**", verification: str | None = None, parent: int | None = 42) -> str:
    """A child issue body shaped like format_ticket_issue_body output; parent None leaves the Parent line out."""
    lines = [] if parent is None else [f"Parent: #{parent}"]
    lines += ["Blocked by: none", f"Touches: {touches}", ""]
    if verification is not None:
        lines.append(f"- Verification: {verification}")
    lines += ["", "**Acceptance Criteria**", "- [ ] Login validates input", "- [ ] Errors carry a cause"]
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
    raise AssertionError(f"tests must not run a tracker or Herdr command: {cmd}")


REAL_GIT = shutil.which("git")
THIS_PYTHON = f"python {sys.version_info[0]}.{sys.version_info[1]}"


def _put_on_path(test: unittest.TestCase, *tools: str, git: bool = True) -> None:
    """Point PATH at a new directory that holds the named tools as empty executables, and git when git is true.

    Only these stubs can run, so a test never reaches a real gh, gt, glab or herdr. PATH is restored at cleanup.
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
    """A temporary repository on main: worktrees ignored, subagents mode, one passing 'test' check,
    spec branch bong/spec-42. The tracker is faked and the working directory is the repository."""

    def setUp(self) -> None:
        env = mock.patch.dict(os.environ, GIT_IDENTITY_ENV)
        env.start()
        self.addCleanup(env.stop)
        self.repo = make_repo()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.tracker = FakeTracker()
        self._patch_tracker()
        self._commit(self.repo, ".gitignore", ".bong/worktrees/\n.bong/handoffs/\n.bong/state.json\n.bong/state.lock\n",
                     "ignore runtime files")
        self._commit(self.repo, ".bong/config.json", config_text(PASS_CMD), "subagents mode, passing test check")
        self._commit(self.repo, "shared.txt", "base\n", "add shared file")
        bong_worktree.prepare_spec("42", "main", ".bong/config.json", self.repo)

    def _patch_tracker(self) -> None:
        for name in TRACKER_CALLS:
            patcher = mock.patch.object(bong_flow.bong_tracker, name, new=getattr(self.tracker, name))
            patcher.start()
            self.addCleanup(patcher.stop)
        for module in (bong_tracker, bong_herdr):
            patcher = mock.patch.object(module, "run_cmd", new=_no_tracker_cli)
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
            self.tracker.add(make_issue(ticket, ["ticket", "in-progress"], issue_body(touches=rel)))
        wt = Path(bong_worktree.create_ticket_worktree("42", str(ticket), self.repo)["worktree_path"])
        self._commit(wt, rel, text, f"ticket {ticket}")
        return wt

    def _started(self, ticket: int) -> None:
        """Record the ticket's brief as start-ticket does, so the ticket counts as started."""
        config = json.loads((self.repo / ".bong" / "config.json").read_text(encoding="utf-8"))
        live = bong_flow._issue_brief(self.tracker.issues[ticket], config)
        bong_flow._record_brief(bong_common.DEFAULT_STATE_PATH, self.repo, ticket, live, refresh=False)

    def _gate_fields(self, ticket: int) -> dict[str, Any]:
        issue = self.tracker.issues[ticket]
        config = json.loads((self.repo / ".bong" / "config.json").read_text(encoding="utf-8"))
        live = bong_flow._issue_brief(issue, config)
        applied = bong_flow._applying_must(bong_flow.load_rules(self.repo), live["touches"])
        return bong_flow._gate_fields(ticket, live, applied, self.repo)

    def _ready(self, ticket: int, rel: str = "src/a.py", text: str = "a = 1\n") -> Path:
        """A committed ticket with a passing checks evidence file at its head, written as gate-ticket writes it."""
        wt = self._ticket(ticket, rel, text)
        bong_worktree.run_checks(
            42, ticket, self.repo, config_path=".bong/config.json", gate=True, record_fields=self._gate_fields(ticket)
        )
        issue = self.tracker.issues[ticket]
        issue["labels"] = [label for label in issue["labels"] if label["name"] not in bong_tracker.TICKET_STATE_LABELS]
        issue["labels"].append({"name": "in-review"})
        return wt

    def _write_review(self, ticket: int, verdict: str, head: str, rules: str = "Rules: none") -> None:
        path = self.repo / ".bong" / "handoffs" / f"ticket-{ticket}-review.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        checks = bong_flow._checks_record_or_none(self.repo, ticket) or {}
        context = checks.get("review_context")
        header = f"Verdict: {verdict}\nHead: {head}\n{rules}\n"
        if context is not None:
            header += f"Context: {context}\n"
        criteria = bong_flow._gated_review_criteria((checks.get("brief") or {}).get("body", ""))
        rows = "".join(f"- Criterion: {c} | Command: python3 test.py | Result: exit 0, assertions passed\n" for c in criteria)
        path.write_text(header + "Evidence:\n" + rows, encoding="utf-8")

    def _land_ready(self, ticket: int, rel: str = "src/a.py", text: str = "a = 1\n") -> Path:
        wt = self._ready(ticket, rel, text)
        self._write_review(ticket, "PASS", self._head(wt))
        return wt

    def _write_rules(self, text: str) -> None:
        path = self.repo / "docs" / "rules.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _write_checks(self, checks: dict[str, str]) -> None:
        config = json.loads(config_text(PASS_CMD))
        config["checks"] = checks
        (self.repo / ".bong" / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    def _checks_record(self, ticket: int) -> dict[str, Any]:
        return json.loads(bong_common.checks_evidence_path(self.repo, ticket).read_text(encoding="utf-8"))

    def _state_file(self) -> dict[str, Any]:
        path = self.repo / ".bong" / "state.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def _spec_files(self) -> list[str]:
        return self._git(self.repo, "ls-tree", "-r", "--name-only", "bong/spec-42").splitlines()

    def _cli(self, argv: list[str]) -> CliResult:
        return run_cli(bong_flow, argv)

    def _answer_verification(self, argv: list[str], answer: str = "approve") -> dict[str, Any]:
        refusal = self._json(self._cli(argv))
        self.assertEqual(refusal["stage"], "verification-approval")
        decision = refusal["decision"]
        parent = argv[1]
        key, revision = decision["key"], decision["revision"]
        options = ["decision-open", parent, key, revision, "--question", decision["question"]]
        current = bong_flow.current_decision(self._state_file(), int(parent), key)
        if current is not None and current["revision"] != revision:
            options += ["--replaces", current["id"]]
        opened = self._json(self._cli(options))["decision"]
        self.assertEqual(self._cli(
            ["decision-answer", parent, key, revision, "--id", opened["id"], "--answer", answer]
        ).exit_code, 0)
        return decision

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
        result = self._cli(["preflight", "--need", "2"])
        self.assertEqual(result.exit_code, 0)
        out = self._json(result)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(
            [c["name"] for c in out["checks"]], ["version", "tools", "config", "rules", "remote", "auth", "herdr"]
        )
        self.assertEqual(out["checks"][-1]["detail"], "not required in subagents mode")

    def test_uncommitted_rules_file_warns_without_failing(self) -> None:
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "rules.md").write_text("## Rules\n", encoding="utf-8")
        result = self._cli(["preflight", "--need", "2"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(out["status"], "ok")
        self.assertTrue(any(w.startswith("docs/rules.md is not committed") for w in out["warnings"]), out["warnings"])

    def test_invalid_config_fails_config_and_still_reports_version(self) -> None:
        bad = json.loads(config_text(PASS_CMD))
        bad["runtime"]["mode"] = "bogus"
        (self.repo / ".bong" / "config.json").write_text(json.dumps(bad), encoding="utf-8")
        result = self._cli(["preflight", "--need", "2"])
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
        out = self._json(self._cli(["preflight", "--need", "2"]))
        self.assertEqual(out["status"], "ok")
        self.assertIn("AGENTS.md is missing", out["warnings"])
        self.assertTrue(
            any(w.startswith(".bong/config.json is not committed") for w in out["warnings"]), out["warnings"]
        )

    def test_missing_config_skips_the_checks_that_need_it(self) -> None:
        os.remove(self.repo / ".bong" / "config.json")
        out = self._json(self._cli(["preflight", "--need", "2"]))
        by_name = {c["name"]: c for c in out["checks"]}
        self.assertEqual(by_name["config"]["status"], "fail")
        for name in ("remote", "auth", "herdr"):
            self.assertEqual(by_name[name]["status"], "skipped", name)


class TestPreflightTools(FlowRepoTestCase):
    """preflight with the real tracker and Herdr checks, nothing faked. PATH holds git and the tools a test names."""

    def setUp(self) -> None:
        _put_on_path(self)
        super().setUp()
        self._git(self.repo, "remote", "add", "origin", "https://github.com/owner/repo.git")

    def _patch_tracker(self) -> None:
        """Nothing is faked: the real auth and Herdr checks run, and PATH decides which of their commands exist."""

    def _set_config(self, section: str, key: str, value: Any) -> None:
        path = self.repo / ".bong" / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        config[section][key] = value
        path.write_text(json.dumps(config), encoding="utf-8")

    def _rows(self, result: CliResult) -> dict[str, dict[str, Any]]:
        return {c["name"]: c for c in self._json(result)["checks"]}

    def test_missing_tracker_cli_fails_tools_and_skips_auth(self) -> None:
        result = self._cli(["preflight", "--need", "2"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(self._json(result)["status"], "fail")
        rows = self._rows(result)
        self.assertEqual(rows["tools"]["status"], "fail")
        self.assertEqual(rows["tools"]["detail"], "missing: gh (GitHub CLI, https://cli.github.com)")
        self.assertEqual(rows["auth"], {"name": "auth", "status": "skipped", "detail": "needs gh"})

    def test_missing_tracker_cli_and_herdr_are_both_named(self) -> None:
        self._set_config("runtime", "mode", "herdr")
        result = self._cli(["preflight", "--need", "2"])
        rows = self._rows(result)
        self.assertEqual(
            rows["tools"]["detail"],
            "missing: gh (GitHub CLI, https://cli.github.com); herdr (https://herdr.dev)",
        )
        self.assertEqual(rows["auth"], {"name": "auth", "status": "skipped", "detail": "needs gh"})
        self.assertEqual(rows["herdr"], {"name": "herdr", "status": "skipped", "detail": "needs herdr"})

    def test_missing_git_fails_tools_and_skips_the_rows_that_need_it(self) -> None:
        _put_on_path(self, "gh", git=False)
        result = self._cli(["preflight", "--need", "2"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(result.stderr, "", "a missing git is a failed check, not an error payload")
        rows = self._rows(result)
        self.assertEqual(
            rows["tools"], {"name": "tools", "status": "fail", "detail": "missing: git (https://git-scm.com)"}
        )
        self.assertEqual(rows["remote"], {"name": "remote", "status": "skipped", "detail": "needs git"})
        self.assertEqual(rows["auth"], {"name": "auth", "status": "skipped", "detail": "needs git"})
        self.assertEqual(rows["herdr"], {"name": "herdr", "status": "ok", "detail": "not required in subagents mode"})

    def test_python_older_than_3_10_fails_tools(self) -> None:
        _put_on_path(self, "gh")
        with mock.patch.object(bong_flow, "_running_python", return_value=(3, 9)):
            rows = self._rows(self._cli(["preflight", "--need", "2"]))
        self.assertEqual(
            rows["tools"],
            {
                "name": "tools",
                "status": "fail",
                "detail": "missing: python (Python 3.10 or later, https://www.python.org, running 3.9)",
            },
        )

    def test_herdr_mode_without_herdr_fails_tools_and_skips_herdr(self) -> None:
        self._set_config("runtime", "mode", "herdr")
        _put_on_path(self, "gh")
        with mock.patch.dict(os.environ, {"HERDR_ENV": "1"}):
            rows = self._rows(self._cli(["preflight", "--need", "2"]))
        self.assertEqual(
            rows["tools"], {"name": "tools", "status": "fail", "detail": "missing: herdr (https://herdr.dev)"}
        )
        self.assertEqual(rows["herdr"], {"name": "herdr", "status": "skipped", "detail": "needs herdr"})
        self.assertEqual(rows["auth"], {"name": "auth", "status": "ok", "detail": "gh auth status ok"})

    def test_subagents_mode_without_herdr_is_ok(self) -> None:
        _put_on_path(self, "gh")
        result = self._cli(["preflight", "--need", "2"])
        self.assertEqual(result.exit_code, 0)
        rows = self._rows(result)
        self.assertEqual(rows["tools"], {"name": "tools", "status": "ok", "detail": f"{THIS_PYTHON}, git, gh"})
        self.assertEqual(rows["herdr"], {"name": "herdr", "status": "ok", "detail": "not required in subagents mode"})

    def test_context7_on_without_its_command_warns_and_stays_ok(self) -> None:
        _put_on_path(self, "gh")
        result = self._cli(["preflight", "--need", "2"])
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
        out = self._json(self._cli(["preflight", "--need", "2"]))
        self.assertFalse(any(w.startswith("Context7") for w in out["warnings"]), out["warnings"])

    def test_context7_with_its_command_on_path_gives_no_warning(self) -> None:
        _put_on_path(self, "gh", "npx")
        out = self._json(self._cli(["preflight", "--need", "2"]))
        self.assertFalse(any(w.startswith("Context7") for w in out["warnings"]), out["warnings"])

    def test_context7_cmd_of_two_quotes_names_no_command(self) -> None:
        self._set_config("context7", "cmd", '""')
        _put_on_path(self, "gh")
        result = self._cli(["preflight", "--need", "2"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(out["status"], "ok")
        self.assertIn("context7.cmd names no command", out["warnings"])
        self.assertFalse(any(w.startswith("Context7 is on but") for w in out["warnings"]), out["warnings"])

    def test_context7_cmd_that_splits_to_no_words_names_no_command(self) -> None:
        _put_on_path(self, "gh")
        with mock.patch.object(bong_flow.shlex, "split", return_value=[]):
            out = self._json(self._cli(["preflight", "--need", "2"]))
        self.assertEqual(out["status"], "ok")
        self.assertIn("context7.cmd names no command", out["warnings"])

    def test_unreadable_config_still_checks_python_and_git(self) -> None:
        os.remove(self.repo / ".bong" / "config.json")
        rows = self._rows(self._cli(["preflight", "--need", "2"]))
        self.assertEqual(rows["tools"], {"name": "tools", "status": "ok", "detail": f"{THIS_PYTHON}, git"})
        self.assertEqual(rows["config"]["status"], "fail")

    def _set_role(self, role: str, **values: Any) -> None:
        path = self.repo / ".bong" / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        config["roles"][role].update(values)
        path.write_text(json.dumps(config), encoding="utf-8")

    def test_runtime_in_herdr_mode_shows_flags_dropped_effort_and_a_missing_binary(self) -> None:
        self._set_config("runtime", "mode", "herdr")
        self._set_role("researcher", agent="opencode", model="sonnet-4", effort="medium")
        _put_on_path(self, "gh", "herdr", "claude", "opencode")  # codex, the worker's harness, is missing
        with mock.patch.dict(os.environ, {"HERDR_ENV": "1"}):
            result = self._cli(["preflight", "--need", "2"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 0, "a missing harness binary is reported, not a failed check")
        runtime = out["runtime"]
        self.assertEqual((runtime["mode"], runtime["herdr_env"], runtime["role_settings_applied"]), ("herdr", True, True))
        orchestrator = runtime["roles"]["orchestrator"]
        self.assertEqual(
            (orchestrator["flags"], orchestrator["binary_on_path"], orchestrator["route"]), (["--effort", "high"], True, "available")
        )
        researcher = runtime["roles"]["researcher"]
        self.assertEqual((researcher["flags"], researcher["dropped"]), ([], ["model", "effort"]))
        worker = runtime["roles"]["worker"]
        self.assertEqual(
            (worker["binary"], worker["binary_on_path"], worker["route"], worker["reason"], worker["applied"]),
            ("codex", False, "unavailable", "binary_missing", False),
        )
        self.assertIn("roles.worker: harness binary 'codex' is not on PATH; Herdr cannot start it", out["warnings"])
        self.assertIn(
            "roles.researcher: harness 'opencode' has no flag for effort; effort 'medium' is not applied", out["warnings"]
        )
        self.assertIn(
            "roles.researcher: harness 'opencode' has no flag for model; model 'sonnet-4' is not applied", out["warnings"]
        )

    def test_runtime_in_subagents_mode_marks_roles_not_applied_and_warns_on_differing_roles(self) -> None:
        _put_on_path(self, "gh")
        out = self._json(self._cli(["preflight", "--need", "2"]))
        runtime = out["runtime"]
        self.assertEqual((runtime["mode"], runtime["role_settings_applied"]), ("subagents", False))
        for name in ("orchestrator", "worker", "researcher"):
            self.assertEqual((runtime["roles"][name]["applied"], runtime["roles"][name]["runs_on"]), (False, "host"))
        self.assertFalse(runtime["roles"]["advisor"]["enabled"])
        warning = (
            "runtime.mode is 'subagents': every role runs on the host agent's model, so the roles' different "
            "harnesses (claude, codex) are not applied; use herdr mode to run them, or make the roles match"
        )
        self.assertEqual(runtime["warnings"], [warning])
        self.assertIn(warning, out["warnings"])
        self.assertEqual(out["status"], "ok")

    def test_unknown_harness_with_a_model_in_herdr_mode_fails_the_config_row_and_has_no_runtime(self) -> None:
        self._set_config("runtime", "mode", "herdr")
        self._set_role("worker", agent="gemini", model="gemini-3")
        _put_on_path(self, "gh", "herdr")
        with mock.patch.dict(os.environ, {"HERDR_ENV": "1"}):
            out = self._json(self._cli(["preflight", "--need", "2"]))
        rows = {c["name"]: c for c in out["checks"]}
        self.assertEqual(rows["config"]["status"], "fail")
        self.assertIn("harness 'gemini' has no verified flag mapping for model", rows["config"]["detail"])
        self.assertIsNone(out["runtime"])

    def test_unknown_harness_with_a_model_in_subagents_mode_is_a_warning(self) -> None:
        self._set_role("worker", agent="gemini", model="gemini-3")
        _put_on_path(self, "gh")
        result = self._cli(["preflight", "--need", "2"])
        out = self._json(result)
        self.assertEqual((result.exit_code, out["status"]), (0, "ok"))
        self.assertEqual({c["name"]: c for c in out["checks"]}["config"]["status"], "ok")
        warning = next(w for w in out["warnings"] if w.startswith("roles.worker: harness 'gemini'"))
        self.assertIn("no verified flag mapping for model", warning)
        self.assertIn("no effect in subagents mode, but herdr mode would refuse it", warning)
        self.assertIn(warning, out["runtime"]["warnings"])

    def test_everything_present_keeps_every_row_as_before(self) -> None:
        self._set_config("runtime", "mode", "herdr")
        _put_on_path(self, "gh", "herdr")
        with mock.patch.dict(os.environ, {"HERDR_ENV": "1"}):
            result = self._cli(["preflight", "--need", "2"])
        self.assertEqual(result.exit_code, 0)
        out = self._json(result)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(
            [c["name"] for c in out["checks"]], ["version", "tools", "config", "rules", "remote", "auth", "herdr"]
        )
        rows = self._rows(result)
        self.assertEqual(rows["tools"], {"name": "tools", "status": "ok", "detail": f"{THIS_PYTHON}, git, gh, herdr"})
        self.assertEqual(rows["remote"]["detail"], "origin matches github.com/owner/repo")
        self.assertEqual(rows["auth"], {"name": "auth", "status": "ok", "detail": "gh auth status ok"})
        self.assertEqual(rows["herdr"], {"name": "herdr", "status": "ok", "detail": "Herdr session reachable"})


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
        result = subprocess.run(
            [sys.executable, str(Path(bong_flow.__file__).resolve()), "decision-open", "42", self.KEY,
             self.REVISION, "--question", self.QUESTION],
            cwd=self.repo, text=True, capture_output=True, check=True,
        )
        pending = json.loads(result.stdout)["decision"]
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

    def test_conflicting_answers_in_separate_processes_cannot_both_pass(self) -> None:
        if bong_common.fcntl is None:
            self.skipTest("the state lock requires fcntl")
        pending = self._decision(self._open())
        script = str(Path(bong_flow.__file__).resolve())
        procs = [
            subprocess.Popen(
                [sys.executable, script, *self._answer_argv(pending, answer)],
                cwd=self.repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            for answer in ("approve", "reject")
        ]
        results = [proc.communicate(timeout=10) for proc in procs]
        self.assertEqual(sorted(proc.returncode for proc in procs), [0, 1])
        winner = next(json.loads(out)["decision"] for (out, _), proc in zip(results, procs) if proc.returncode == 0)
        self.assertEqual(self._json(self._cli(["resume", "--parent", "42"]))["decisions"], [winner])
        self.assertIn("already has answer", next(err for (_, err), proc in zip(results, procs) if proc.returncode == 1))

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


class TestResume(FlowRepoTestCase):
    def _seed_children(self) -> None:
        self.tracker.add(
            make_issue(101, ["ticket", "in-progress"], issue_body()),
            make_issue(102, ["ticket", "ready-for-agent"], issue_body(), blocked_by=(103,)),
            make_issue(103, ["ticket", "needs-human"], issue_body()),
            make_issue(104, ["ticket", "in-review"], issue_body()),
            make_issue(105, ["ticket", "ready-for-agent"], issue_body(), state="CLOSED"),
            make_issue(106, ["ticket", "ready-for-agent"], issue_body(), parent=43),
            make_issue(107, ["ticket", "ready-for-agent"], issue_body()),
        )

    def test_one_row_per_open_child_end_to_end(self) -> None:
        self._seed_children()
        self._land_ready(104)
        config = json.loads(config_text(PASS_CMD))
        bong_herdr.record_failure(config, "101", "setup failed", repo_root=self.repo)
        bong_herdr.record_failure(config, "101", "setup failed again", repo_root=self.repo)

        result = self._cli(["resume", "--parent", "42"])
        self.assertEqual(result.exit_code, 0)
        out = self._json(result)
        rows = {row["number"]: row for row in out["tickets"]}
        self.assertEqual(sorted(rows), [101, 102, 103, 104, 107])
        self.assertEqual(rows[101]["action"], "release")
        self.assertEqual(rows[101]["failures"], 2)
        self.assertEqual(rows[101]["worktree"], {"exists": False, "dirty": False, "ahead": 0, "merged": False})
        self.assertEqual(rows[102]["action"], "wait")
        self.assertEqual(rows[103]["action"], "human")
        self.assertEqual(rows[104]["action"], "land")
        self.assertEqual(rows[104]["worktree"]["ahead"], 1)
        self.assertEqual(rows[107]["action"], "dispatch")
        self.assertEqual(rows[104]["state"], "in-review")
        self.assertEqual(
            out["summary"], {"release": 1, "wait": 1, "human": 1, "land": 1, "dispatch": 1}
        )
        self.assertEqual(out["parent"], 42)

    def test_actions_from_worktree_and_review_facts(self) -> None:
        self.tracker.add(
            make_issue(111, ["ticket", "in-review"], issue_body()),
            make_issue(112, ["ticket", "in-progress"], issue_body()),
            make_issue(113, ["ticket", "in-review"], issue_body()),
            make_issue(114, ["ticket", "in-review"], issue_body()),
        )
        self._land_ready(111)
        self.assertEqual(self._cli(["land-ticket", "42", "111"]).exit_code, 0)
        self._ticket(112, "src/b.py", "b = 2\n")
        blocked_wt = self._ready(113, "src/c.py", "c = 3\n")
        self._write_review(113, "BLOCKED", self._head(blocked_wt))
        # 114 has checks at its branch head but no worktree: its review is what is missing.
        checked_wt = self._ready(114, "src/d.py", "d = 4\n")
        self._git(self.repo, "worktree", "remove", str(checked_wt))

        out = self._json(self._cli(["resume", "--parent", "42"]))
        rows = {row["number"]: row for row in out["tickets"]}
        self.assertEqual(rows[111]["worktree"]["merged"], True)
        self.assertEqual(rows[111]["action"], "close")
        self.assertEqual(rows[112]["action"], "gate")
        self.assertEqual(rows[113]["action"], "dispatch")
        self.assertEqual(rows[114]["action"], "review")
        self.assertEqual(rows[114]["worktree"]["exists"], False)

    def test_blocked_review_at_head_sends_an_in_progress_ticket_to_dispatch(self) -> None:
        self.tracker.add(make_issue(115, ["ticket", "in-progress"], issue_body()))
        wt = self._ready(115, "src/c.py", "c = 3\n")
        self.tracker.issues[115]["labels"] = [{"name": "ticket"}, {"name": "in-progress"}]
        self._write_review(115, "BLOCKED", self._head(wt))
        row = {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[115]
        self.assertEqual((row["state"], row["worktree"]["ahead"], row["action"]), ("in-progress", 1, "dispatch"))

        self._commit(wt, "src/c.py", "c = 4\n", "fix the blocker")
        row = {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[115]
        self.assertEqual((row["worktree"]["ahead"], row["action"]), (2, "gate"))

    def test_reopened_ticket_with_an_old_checks_file_is_dispatched_not_closed(self) -> None:
        self.tracker.add(make_issue(120, ["ticket", "ready-for-agent"], issue_body()))
        self._land_ready(120)
        self.assertEqual(self._cli(["land-ticket", "42", "120"]).exit_code, 0)
        row = {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[120]
        self.assertEqual((row["worktree"]["merged"], row["action"]), (True, "close"))

        self.assertTrue(bong_worktree.cleanup_ticket("120", self.repo, parent_id="42")["branch_deleted"])
        bong_worktree.create_ticket_worktree("42", "120", self.repo)
        self.tracker.issues[120]["labels"] = [{"name": "ticket"}, {"name": "ready-for-agent"}]
        row = {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[120]
        self.assertEqual((row["worktree"]["merged"], row["action"]), (False, "dispatch"))

    def _row(self, number: int) -> dict[str, Any]:
        return {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[number]

    def test_blocked_review_then_fix_then_pass_reaches_land_without_a_loop(self) -> None:
        self.tracker.add(make_issue(116, ["ticket", "in-review"], issue_body(touches="src/**")))
        wt = self._ticket(116, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "116"]).exit_code, 0)
        self._write_review(116, "BLOCKED", self._head(wt))
        self.assertEqual(self._row(116)["action"], "dispatch")

        self._commit(wt, "src/t805.py", "a = 2\n", "fix the blocker")
        head2 = self._head(wt)
        self._write_review(116, "PASS", head2)
        row = self._row(116)
        self.assertEqual((row["worktree"]["ahead"], row["action"]), (2, "gate"))

        self.assertEqual(self._cli(["gate-ticket", "42", "116"]).exit_code, 0)
        self.assertEqual(self._checks_record(116)["head_sha"], head2)
        self.assertEqual(self._row(116)["action"], "land")

    def _gated_in_review(self, ticket: int) -> Path:
        """An in-review ticket whose checks file was written by a passing gate at its head."""
        self.tracker.add(make_issue(ticket, ["ticket", "in-review"], issue_body(touches="src/**")))
        return self._ready(ticket)

    def _edit_checks(self, ticket: int, **changes: Any) -> None:
        path = bong_common.checks_evidence_path(self.repo, ticket)
        record = json.loads(path.read_text(encoding="utf-8"))
        record.update(changes)
        path.write_text(json.dumps(record), encoding="utf-8")

    def _assert_gate_then_land(self, ticket: int, rules: str = "Rules: none") -> None:
        """resume says gate; after the gate and a PASS review at the new head, resume says land."""
        self.assertEqual(self._row(ticket)["action"], "gate")
        self.assertEqual(self._cli(["gate-ticket", "42", str(ticket)]).exit_code, 0)
        self.assertEqual(self._row(ticket)["action"], "review")
        self._write_review(ticket, "PASS", self._head(self.repo / ".bong" / "worktrees" / f"ticket-{ticket}"), rules)
        self.assertEqual(self._row(ticket)["action"], "land")

    def test_checks_failed_at_head_sends_in_review_to_gate(self) -> None:
        self._gated_in_review(118)
        self._edit_checks(118, status="fail")
        self._assert_gate_then_land(118)

    def test_checks_dirty_at_head_sends_in_review_to_gate(self) -> None:
        self._gated_in_review(119)
        self._edit_checks(119, dirty=True)
        self._assert_gate_then_land(119)

    def test_checks_not_written_by_gate_at_head_sends_in_review_to_gate(self) -> None:
        self._gated_in_review(122)
        self._edit_checks(122, gate=False)
        self._assert_gate_then_land(122)

    def test_blocked_review_with_failed_checks_at_head_still_sends_to_gate(self) -> None:
        wt = self._gated_in_review(120)
        self._write_review(120, "BLOCKED", self._head(wt))
        self._edit_checks(120, status="fail")
        self.assertEqual(self._row(120)["action"], "gate")

    def test_rule_added_after_the_gate_sends_in_review_to_gate(self) -> None:
        self._gated_in_review(123)
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        self._assert_gate_then_land(123, rules="Rules: R3 ok")

    def test_checks_from_a_direct_run_at_the_spec_head_do_not_make_an_empty_ticket_merged(self) -> None:
        self.tracker.add(make_issue(126, ["ticket", "in-progress"], issue_body(touches="src/**")))
        bong_worktree.create_ticket_worktree("42", "126", self.repo)
        bong_worktree.run_checks(42, 126, self.repo, config_path=".bong/config.json")
        row = self._row(126)
        self.assertEqual((row["worktree"]["merged"], row["action"]), (False, "dispatch"))

    def test_unknown_blocker_counts_as_open(self) -> None:
        self.tracker.add(make_issue(108, ["ticket", "ready-for-agent"], issue_body(), blocked_by=(999,)))
        out = self._json(self._cli(["resume", "--parent", "42"]))
        self.assertEqual(out["tickets"][0]["action"], "wait")

    def test_bad_parent_id_is_an_error(self) -> None:
        result = self._cli(["resume", "--parent", "../42"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("invalid id", json.loads(result.stderr)["error"])


class TestStartClaims(FlowRepoTestCase):
    def test_blockers_conflicts_capacity_and_cross_spec(self) -> None:
        self.tracker.add(make_issue(750, ["ticket", "ready-for-agent"], issue_body(touches="src/a.py"), blocked_by=(999,)))
        self.assertIn("blockers", self._json(self._cli(["start-ticket", "42", "750"]))["reason"])
        self.tracker.issues[750]["blockedBy"] = []
        self.tracker.add(make_issue(751, ["ticket", "in-review"], issue_body(touches="src/a.py").replace("Parent: #42", "Parent: #99"), parent=99))
        self.assertIn("#751", self._json(self._cli(["start-ticket", "42", "750"]))["reason"])
        self.tracker.issues[751]["state"] = "CLOSED"
        for n in (752, 753, 754):
            self.tracker.add(make_issue(n, ["ticket", "in-progress"], issue_body(touches=f"other/{n}.py")))
        self.assertIn("capacity", self._json(self._cli(["start-ticket", "42", "750"]))["reason"])

    def test_simultaneous_conflicting_starts_only_one_claims(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        import threading

        for n in (755, 756):
            self.tracker.add(make_issue(n, ["ticket", "ready-for-agent"], issue_body(touches="src/a.py")))
        config = json.loads((self.repo / ".bong/config.json").read_text())
        barrier = threading.Barrier(2)
        def start(n: int) -> dict[str, Any]:
            barrier.wait()
            return bong_flow.start_ticket(config, self.repo, 42, n, ".bong/config.json")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(start, (755, 756)))
        self.assertEqual(sorted(result["status"] for result in results), ["fail", "ok"])
        self.assertIn("conflict", next(result["reason"] for result in results if result["status"] == "fail"))

    def test_simultaneous_wave_claims_for_same_ticket_dispatch_once(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        import threading

        self.tracker.add(make_issue(774, ["ticket", "ready-for-agent"], issue_body()))
        config = json.loads((self.repo / ".bong/config.json").read_text())
        barrier = threading.Barrier(2)
        def start(_: int) -> dict[str, Any]:
            barrier.wait()
            return bong_flow.start_ticket(config, self.repo, 42, 774, ".bong/config.json", from_wave=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(start, (0, 1)))
        self.assertEqual(sorted(result["status"] for result in results), ["fail", "ok"])
        self.assertIn("already claimed", next(result["reason"] for result in results if result["status"] == "fail"))
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "774"]))["status"], "ok")
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "774", "--refresh"]))["status"], "ok")
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "774", "--from-wave"]))["status"], "fail")

    def test_wave_claim_failure_keeps_ticket_reserved_for_recovery(self) -> None:
        self.tracker.add(make_issue(775, ["ticket", "ready-for-agent"], issue_body()))
        self.tracker.state_error = RuntimeError("label failed")
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "775", "--from-wave"]))["stage"], "label")
        self.tracker.state_error = None
        refusal = self._json(self._cli(["start-ticket", "42", "775", "--from-wave"]))
        self.assertIn("already claimed", refusal["reason"])
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "775"]))["status"], "ok")

    def test_simultaneous_disjoint_starts_respect_last_worker_slot(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        import threading

        for n in (766, 767):
            self.tracker.add(make_issue(n, ["ticket", "in-progress"], issue_body(touches=f"other/{n}.py")))
        for n in (768, 769):
            self.tracker.add(make_issue(n, ["ticket", "ready-for-agent"], issue_body(touches=f"src/{n}.py")))
        config = json.loads((self.repo / ".bong/config.json").read_text())
        barrier = threading.Barrier(2)
        def start(n: int) -> dict[str, Any]:
            barrier.wait()
            return bong_flow.start_ticket(config, self.repo, 42, n, ".bong/config.json")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(start, (768, 769)))
        self.assertEqual(sorted(result["status"] for result in results), ["fail", "ok"])
        self.assertIn("capacity", next(result["reason"] for result in results if result["status"] == "fail"))

    def test_old_touches_remain_reserved_until_refresh(self) -> None:
        self.tracker.add(make_issue(770, ["ticket", "ready-for-agent"], issue_body(touches="src/**")))
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "770"]))["status"], "ok")
        self.tracker.issues[770]["body"] = issue_body(touches="other/**")
        self.tracker.add(make_issue(771, ["ticket", "ready-for-agent"], issue_body(touches="src/a.py")))
        self.assertIn("#770", self._json(self._cli(["start-ticket", "42", "771"]))["reason"])
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "770"]))["stage"], "ticket-changed")
        self.assertIn("#770", self._json(self._cli(["start-ticket", "42", "771"]))["reason"])
        self.tracker.state_error = RuntimeError("label failed")
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "770", "--refresh"]))["status"], "fail")
        self.tracker.state_error = None
        self.assertIn("#770", self._json(self._cli(["start-ticket", "42", "771"]))["reason"])
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "770", "--refresh"]))["status"], "ok")
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "771"]))["status"], "ok")

    def test_release_to_ready_frees_the_claim(self) -> None:
        self.tracker.add(*(make_issue(n, ["ticket", "ready-for-agent"], issue_body()) for n in (764, 765)))
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "764"]))["status"], "ok")
        self.assertEqual(self._json(self._cli(["release-ticket", "764", "--to", "ready-for-agent"]))["status"], "ok")
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "765"]))["status"], "ok")

    def test_worktree_failure_explains_reservation_recovery(self) -> None:
        self.tracker.add(make_issue(773, ["ticket", "ready-for-agent"], issue_body()))
        with mock.patch.object(bong_worktree, "create_ticket_worktree", side_effect=RuntimeError("disk failure")):
            out = self._json(self._cli(["start-ticket", "42", "773"]))
        self.assertIn("reservation retained", out["reason"])
        self.assertIn("release-ticket 773 --to blocked", out["reason"])
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "773"]))["status"], "ok")

    def test_failed_label_claim_is_released_explicitly(self) -> None:
        self.tracker.add(*(make_issue(n, ["ticket", "ready-for-agent"], issue_body()) for n in (757, 758)))
        self.tracker.state_error = RuntimeError("failed")
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "757"]))["stage"], "label")
        self.tracker.state_error = None
        self.assertIn("#757", self._json(self._cli(["start-ticket", "42", "758"]))["reason"])
        self._cli(["release-ticket", "757", "--to", "blocked"])
        self.tracker.issues[757]["state"] = "CLOSED"
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "758"]))["status"], "ok")


class TestStartTicket(FlowRepoTestCase):
    def test_creates_worktree_sets_in_progress_and_returns_the_brief(self) -> None:
        body = issue_body(touches="src/auth/**, tests/auth/**", verification="python3 -m pytest tests/auth -q")
        self.tracker.add(make_issue(201, ["ticket", "ready-for-agent"], body))
        self._answer_verification(["start-ticket", "42", "201"])
        result = self._cli(["start-ticket", "42", "201"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        out = self._json(result)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["branch"], "bong/ticket-201")
        self.assertTrue((self.repo / ".bong" / "worktrees" / "ticket-201").is_dir())
        self.assertEqual(out["touches"], ["src/auth/**", "tests/auth/**"])
        self.assertEqual(out["verification"], "python3 -m pytest tests/auth -q")
        self.assertEqual(out["acceptance_criteria"], ["Login validates input", "Errors carry a cause"])
        self.assertEqual(out["rules"], [])
        self.assertEqual(self.tracker.state_calls, [(201, "in-progress")])
        self.assertIn({"name": "in-progress"}, self.tracker.issues[201]["labels"])

    def test_label_failure_keeps_the_worktree_and_a_rerun_is_safe(self) -> None:
        self.tracker.add(make_issue(203, ["ticket", "ready-for-agent"], issue_body()))
        self.tracker.state_error = RuntimeError("label edit refused")
        first = self._cli(["start-ticket", "42", "203"])
        self.assertEqual(first.exit_code, 1)
        failed = self._json(first)
        self.assertEqual((failed["status"], failed["stage"]), ("fail", "label"))
        self.assertIn("label edit refused", failed["error"])
        self.assertTrue((self.repo / ".bong" / "worktrees" / "ticket-203").is_dir())

        self.tracker.state_error = None
        second = self._cli(["start-ticket", "42", "203"])
        self.assertEqual(second.exit_code, 0)
        self.assertEqual(self._json(second)["worktree_path"], failed["worktree_path"])

    def test_refuses_needs_human_and_creates_nothing(self) -> None:
        self.tracker.add(make_issue(202, ["ticket", "needs-human"], issue_body()))
        result = self._cli(["start-ticket", "42", "202"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["status"], "fail")
        self.assertIn("needs-human", out["reason"])
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-202").exists())
        self.assertEqual(self.tracker.state_calls, [])
        self.assertNotIn("bong/ticket-202", self._git(self.repo, "branch", "--list"))

    def test_in_review_ticket_is_accepted_and_set_back_to_in_progress(self) -> None:
        self.tracker.add(make_issue(208, ["ticket", "in-review"], issue_body()))
        result = self._cli(["start-ticket", "42", "208"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(self._json(result)["status"], "ok")
        self.assertEqual(self.tracker.state_calls, [(208, "in-progress")])
        labels = [lbl["name"] for lbl in self.tracker.issues[208]["labels"]]
        self.assertEqual(labels, ["ticket", "in-progress"])

    def test_rerun_on_an_existing_worktree_keeps_the_commits_and_the_brief(self) -> None:
        self._write_rules(rules_doc("- R1 [must] Everywhere"))
        body = issue_body(touches="src/**", verification="python3 -m pytest -q")
        self.tracker.add(make_issue(206, ["ticket", "ready-for-agent"], body))
        self._answer_verification(["start-ticket", "42", "206"])
        first = self._json(self._cli(["start-ticket", "42", "206"]))
        wt = self._ticket(206, "src/a.py")
        head = self._head(wt)
        second = self._cli(["start-ticket", "42", "206"])
        self.assertEqual(second.exit_code, 0, second.stderr)
        out = self._json(second)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["worktree_path"], first["worktree_path"])
        self.assertEqual(out["branch"], "bong/ticket-206")
        self.assertEqual(out["touches"], ["src/**"])
        self.assertEqual(out["verification"], "python3 -m pytest -q")
        self.assertEqual(out["acceptance_criteria"], ["Login validates input", "Errors carry a cause"])
        self.assertEqual(out["rules"], [{"id": "R1", "text": "Everywhere"}])
        self.assertEqual(self._head(wt), head)

    def test_refusal_names_the_three_states_start_ticket_accepts(self) -> None:
        self.tracker.add(make_issue(209, ["ticket", "needs-human"], issue_body()))
        out = self._json(self._cli(["start-ticket", "42", "209"]))
        self.assertEqual(
            out["reason"], "ticket state is needs-human; start-ticket needs ready-for-agent, in-progress or in-review"
        )

    def test_refuses_a_ticket_without_touches(self) -> None:
        self.tracker.add(make_issue(204, ["ticket", "ready-for-agent"], "Parent: #42\n\nNo touches here.\n"))
        result = self._cli(["start-ticket", "42", "204"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("no Touches", self._json(result)["reason"])
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-204").exists())

    def test_result_carries_the_issue_body_and_a_rerun_returns_the_same(self) -> None:
        body = issue_body(touches="src/auth/**", verification="python3 -m pytest tests/auth -q")
        self.tracker.add(make_issue(214, ["ticket", "ready-for-agent"], body))
        self._answer_verification(["start-ticket", "42", "214"])
        first = self._json(self._cli(["start-ticket", "42", "214"]))
        self.assertEqual(first["body"], body)
        second = self._json(self._cli(["start-ticket", "42", "214"]))
        self.assertEqual(second["body"], body)

    def test_plain_directory_at_the_ticket_path_is_refused_and_not_set_in_progress(self) -> None:
        self.tracker.add(make_issue(810, ["ticket", "ready-for-agent"], issue_body()))
        plain = self.repo / ".bong" / "worktrees" / "ticket-810"
        plain.mkdir(parents=True)
        result = self._cli(["start-ticket", "42", "810"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["ticket"], out["parent"]), ("ticket_worktree_invalid", 810, 42))
        self.assertIn(str(plain), out["error"])
        self.assertEqual(self.tracker.state_calls, [])
        self.assertIn({"name": "ready-for-agent"}, self.tracker.issues[810]["labels"])
        self.assertTrue(plain.is_dir())

    def test_worktree_on_another_branch_at_the_ticket_path_is_refused(self) -> None:
        self.tracker.add(make_issue(811, ["ticket", "ready-for-agent"], issue_body()))
        path = self.repo / ".bong" / "worktrees" / "ticket-811"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._git(self.repo, "worktree", "add", "-b", "side-811", str(path), "bong/spec-42")
        out = self._json(self._cli(["start-ticket", "42", "811"]))
        self.assertEqual(out["status"], "ticket_worktree_invalid")
        self.assertIn("side-811", out["error"])
        self.assertEqual(self.tracker.state_calls, [])

    def test_start_result_names_the_absolute_worker_handoff_file_and_creates_its_directory(self) -> None:
        self.tracker.add(make_issue(215, ["ticket", "ready-for-agent"], issue_body()))
        out = self._json(self._cli(["start-ticket", "42", "215"]))
        expected = (self.repo / ".bong" / "handoffs" / "ticket-215-worker.md").resolve()
        self.assertEqual(out["handoff_path"], str(expected))
        self.assertTrue(expected.parent.is_dir())
        self.assertEqual(self._json(self._cli(["start-ticket", "42", "215"]))["handoff_path"], str(expected))

    def test_start_refuses_a_touches_entry_that_matches_no_path(self) -> None:
        cases = (("/", "'/'"), ("./", "'./'"), (".", "'.'"), ("``", "''"), ("src/**, /", "'/'"))
        for number, (touches, shown) in enumerate(cases, start=216):
            with self.subTest(touches=touches):
                self.tracker.add(make_issue(number, ["ticket", "ready-for-agent"], issue_body(touches=touches)))
                result = self._cli(["start-ticket", "42", str(number)])
                self.assertEqual(result.exit_code, 1)
                out = self._json(result)
                self.assertEqual(out["status"], "fail")
                self.assertIn(f"Touches entry {shown} matches no path", out["reason"])
                self.assertIn("fix the issue's Touches", out["reason"])
                self.assertFalse((self.repo / ".bong" / "worktrees" / f"ticket-{number}").exists())
                self.assertEqual(self.tracker.state_calls, [])


    def test_closed_ticket_that_still_carries_in_review_is_refused_and_writes_nothing(self) -> None:
        self.tracker.add(make_issue(701, ["ticket", "in-review"], issue_body(touches="src/**"), state="CLOSED"))
        result = self._cli(["start-ticket", "42", "701"])
        self.assertEqual(result.exit_code, 1, result.stdout)
        self.assertEqual(
            self._json(result),
            {
                "status": "fail",
                "ticket": 701,
                "parent": 42,
                "reason": "ticket #701 is closed; start-ticket works on open tickets only",
            },
        )
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-701").exists())
        self.assertEqual(self._git(self.repo, "branch", "--list", "bong/ticket-701").strip(), "")
        self.assertEqual(self.tracker.state_calls, [])
        self.assertNotIn("701", self._state_file().get("briefs", {}))

    def test_closed_ticket_with_no_state_label_gets_the_same_refusal(self) -> None:
        self.tracker.add(make_issue(702, ["ticket"], issue_body(touches="src/**"), state="CLOSED"))
        result = self._cli(["start-ticket", "42", "702"])
        self.assertEqual(result.exit_code, 1, result.stdout)
        out = self._json(result)
        self.assertEqual(
            (out["status"], out["reason"]),
            ("fail", "ticket #702 is closed; start-ticket works on open tickets only"),
        )
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-702").exists())
        self.assertEqual(self.tracker.state_calls, [])

    def test_refresh_on_a_closed_ticket_gets_the_same_refusal_and_keeps_the_record(self) -> None:
        self.tracker.add(make_issue(703, ["ticket", "in-review"], issue_body(touches="src/**"), state="CLOSED"))
        result = self._cli(["start-ticket", "42", "703", "--refresh"])
        self.assertEqual(result.exit_code, 1, result.stdout)
        out = self._json(result)
        self.assertEqual(
            (out["status"], out["reason"]),
            ("fail", "ticket #703 is closed; start-ticket works on open tickets only"),
        )
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-703").exists())
        self.assertEqual(self.tracker.state_calls, [])
        self.assertNotIn("703", self._state_file().get("briefs", {}))

    def test_open_in_review_ticket_still_starts(self) -> None:
        self.tracker.add(make_issue(704, ["ticket", "in-review"], issue_body(touches="src/**")))
        result = self._cli(["start-ticket", "42", "704"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(self._json(result)["status"], "ok")
        self.assertTrue((self.repo / ".bong" / "worktrees" / "ticket-704").is_dir())
        self.assertEqual(self.tracker.state_calls, [(704, "in-progress")])


class TestBriefRecord(FlowRepoTestCase):
    """start-ticket records the issue's Touches and Verification; gate and land compare the live issue with them."""

    def _start(self, ticket: int, touches: str = "src/**", verification: str = PASS_CMD) -> dict[str, Any]:
        self.tracker.add(
            make_issue(ticket, ["ticket", "ready-for-agent"], issue_body(touches=touches, verification=verification))
        )
        out = self._json(self._cli(["start-ticket", "42", str(ticket)]))
        self.assertEqual(out["status"], "ok", out)
        return out

    def _edit_issue(self, ticket: int, touches: str, verification: str) -> None:
        self.tracker.issues[ticket]["body"] = issue_body(touches=touches, verification=verification)

    def test_start_records_the_touches_and_verification_in_briefs(self) -> None:
        self._start(601)
        self.assertEqual(
            self._state_file()["briefs"],
            {"601": {
                "title": self.tracker.issues[601]["title"],
                "parent": 42,
                "body": self.tracker.issues[601]["body"],
                "touches": ["src/**"],
                "verification": PASS_CMD,
            }},
        )

    def test_widened_touches_fail_the_gate_as_ticket_changed_and_record_no_failure(self) -> None:
        self._start(602)
        self._ticket(602, "src/a.py")
        self._edit_issue(602, "src/**, docs/**", PASS_CMD)
        result = self._cli(["gate-ticket", "42", "602"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["ticket"], out["stage"]), ("fail", 602, "ticket-changed"))
        self.assertEqual(out["recorded"], {"touches": ["src/**"], "verification": PASS_CMD})
        self.assertEqual(out["current"], {"touches": ["src/**", "docs/**"], "verification": PASS_CMD})
        self.assertIn("start-ticket 42 602 --refresh", out["reason"])
        self.assertNotIn("failure", out)
        self.assertNotIn("602", self._state_file().get("tickets", {}))
        self.assertEqual(self.tracker.state_calls, [(602, "in-progress")])

    def test_changed_verification_fails_the_gate_the_same_way(self) -> None:
        self._start(603)
        self._ticket(603, "src/a.py")
        self._edit_issue(603, "src/**", FAIL_CMD)
        out = self._json(self._cli(["gate-ticket", "42", "603"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "ticket-changed"))
        self.assertEqual(out["recorded"], {"touches": ["src/**"], "verification": PASS_CMD})
        self.assertEqual(out["current"], {"touches": ["src/**"], "verification": FAIL_CMD})
        self.assertNotIn("603", self._state_file().get("tickets", {}))

    def test_refresh_accepts_the_change_and_the_gate_passes(self) -> None:
        self._start(604)
        self._ticket(604, "src/a.py")
        self._edit_issue(604, "src/**, docs/**", PASS_CMD)
        self.assertEqual(self._json(self._cli(["gate-ticket", "42", "604"]))["stage"], "ticket-changed")
        refreshed = self._cli(["start-ticket", "42", "604", "--refresh"])
        self.assertEqual(refreshed.exit_code, 0, refreshed.stderr)
        self.assertEqual(self._state_file()["briefs"]["604"]["touches"], ["src/**", "docs/**"])
        self.assertEqual(self._json(self._cli(["gate-ticket", "42", "604"]))["status"], "pass")

    def test_land_refuses_a_ticket_whose_issue_changed_after_start(self) -> None:
        self._start(605)
        wt = self._ticket(605, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "605"]).exit_code, 0)
        self._write_review(605, "PASS", self._head(wt))
        self._edit_issue(605, "src/**, docs/**", PASS_CMD)
        out = self._json(self._cli(["land-ticket", "42", "605"]))
        self.assertEqual(out["status"], "refused")
        self.assertTrue(
            any(
                "ticket brief changed since start-ticket" in p
                and "start-ticket 42 605 --refresh" in p
                for p in out["problems"]
            ),
            out["problems"],
        )
        self.assertNotIn("src/a.py", self._spec_files())

    def test_without_a_record_the_live_issue_is_read_as_before(self) -> None:
        self._start(606)
        self._ticket(606, "src/a.py")
        (self.repo / ".bong" / "state.json").unlink(missing_ok=True)
        self._edit_issue(606, "src/**, docs/**", PASS_CMD)
        out = self._json(self._cli(["gate-ticket", "42", "606"]))
        self.assertEqual(out["status"], "pass")

    def test_a_rerun_keeps_the_record_until_refresh(self) -> None:
        self._start(607)
        self._edit_issue(607, "src/**, docs/**", PASS_CMD)
        rerun = self._json(self._cli(["start-ticket", "42", "607"]))
        self.assertEqual(rerun["stage"], "ticket-changed")
        self.assertEqual(self._state_file()["briefs"]["607"]["touches"], ["src/**"])
        self._cli(["start-ticket", "42", "607", "--refresh"])
        self.assertEqual(self._state_file()["briefs"]["607"]["touches"], ["src/**", "docs/**"])

    def test_close_wave_removes_the_record_of_each_ticket_it_closes(self) -> None:
        self._start(608)
        wt = self._ticket(608, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "608"]).exit_code, 0)
        self._write_review(608, "PASS", self._head(wt))
        self.assertEqual(self._cli(["land-ticket", "42", "608"]).exit_code, 0)
        self.assertIn("608", self._state_file()["briefs"])
        config = json.loads(config_text(PASS_CMD))
        bong_herdr.record_failure(config, "608", "earlier failure", repo_root=self.repo)
        bong_herdr.reset_failures("608", repo_root=self.repo)
        self.assertNotIn("608", self._state_file()["tickets"])
        self.assertIn("608", self._state_file()["briefs"])
        result = self._cli(["close-wave", "42", "608"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertEqual(self._json(result)["closed"], [608])
        self.assertNotIn("608", self._state_file()["briefs"])


class TestVerificationApproval(FlowRepoTestCase):
    def test_start_stops_before_dispatch_or_tracker_writes_until_approved(self) -> None:
        self.tracker.add(make_issue(820, ["ticket", "ready-for-agent"], issue_body(verification="true")))
        argv = ["start-ticket", "42", "820"]
        self._answer_verification(argv)
        self.assertEqual(self.tracker.state_calls, [])
        self.assertFalse((self.repo / ".bong/worktrees/ticket-820").exists())
        self.assertEqual(self._json(self._cli(argv))["verification"], "true")
        self.assertEqual(self.tracker.state_calls, [(820, "in-progress")])

    def test_gate_rejects_unapproved_and_rejected_check_without_running_anything(self) -> None:
        self.tracker.add(make_issue(821, ["ticket", "in-progress"], issue_body(verification="true")))
        self._ticket(821)
        argv = ["gate-ticket", "42", "821"]
        with mock.patch.object(bong_worktree, "run_checks") as run:
            self._answer_verification(argv, answer="reject")
            self.assertEqual(self._json(self._cli(argv))["stage"], "verification-approval")
            run.assert_not_called()
        self.assertEqual(self.tracker.state_calls, [])

    def test_gate_allows_project_configured_check_without_a_second_approval(self) -> None:
        self.tracker.add(make_issue(822, ["ticket", "in-progress"], issue_body(verification=PASS_CMD)))
        self._ticket(822)
        self.assertEqual(self._json(self._cli(["gate-ticket", "42", "822"]))["status"], "pass")
        self.assertEqual(self._state_file().get("decisions", {}), {})

    def test_changed_command_needs_a_new_answer_before_refresh(self) -> None:
        row = make_issue(823, ["ticket", "ready-for-agent"], issue_body(verification="true"))
        self.tracker.add(row)
        argv = ["start-ticket", "42", "823"]
        first = self._answer_verification(argv)
        self.assertEqual(self._cli(argv).exit_code, 0)
        self.tracker.issues[823]["body"] = issue_body(verification="echo check")
        refresh = [*argv, "--refresh"]
        second = self._answer_verification(refresh)
        self.assertNotEqual(first["revision"], second["revision"])
        self.assertEqual(self._json(self._cli(refresh))["verification"], "echo check")

    def test_spec_checks_wait_then_produce_publishable_clean_evidence(self) -> None:
        self.tracker.add(make_issue(42, ["spec"], "## End-to-End Verification\n\n`true`\n"))
        argv = ["spec-checks", "42"]
        with mock.patch.object(bong_worktree, "run_checks") as run:
            self._answer_verification(argv)
            run.assert_not_called()
        out = self._json(self._cli(argv))
        self.assertEqual((out["status"], out["kind"], out["dirty"]), ("pass", "final", False))
        self.assertIn("true", [row["cmd"] for row in out["results"]])
        self.assertEqual(self.tracker.closed, [])


class TestGateTicket(FlowRepoTestCase):
    def _gate_issue(self, number: int, verification: str = PASS_CMD, touches: str = "src/**") -> None:
        body = issue_body(touches=touches, verification=verification)
        self.tracker.add(make_issue(number, ["ticket", "in-progress"], body))

    def test_takes_no_touches_argument(self) -> None:
        result = self._cli(["gate-ticket", "42", "301", "--touches", "src/**"])
        self.assertEqual(result.exit_code, 2)
        self.assertIn("unrecognized arguments", result.stderr)

    def test_pass_when_in_touches_and_checks_pass(self) -> None:
        self._gate_issue(301)
        wt = self._ticket(301, "src/a.py")
        result = self._cli(["gate-ticket", "42", "301"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        out = self._json(result)
        self.assertEqual(out["status"], "pass")
        self.assertEqual(out["head_sha"], self._head(wt))
        self.assertTrue(out["review_path"].endswith(".bong/handoffs/ticket-301-review.md"))
        evidence = json.loads(Path(out["evidence_path"]).read_text(encoding="utf-8"))
        self.assertEqual((evidence["status"], evidence["head_sha"]), ("pass", out["head_sha"]))
        self.assertEqual(self.tracker.state_calls, [(301, "in-review")])

    def test_out_of_touches_fails_with_touches_stage_and_records_the_failure(self) -> None:
        self._gate_issue(302)
        self._ticket(302, "other/x.py", "x = 1\n")
        result = self._cli(["gate-ticket", "42", "302"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["stage"], "touches")
        self.assertEqual(out["violations"], ["other/x.py"])
        self.assertEqual(out["protected_violations"], [])
        self.assertEqual(out["failure"]["consecutive_failures"], 1)
        self.assertEqual(self._state_file()["tickets"]["302"]["consecutive_failures"], 1)
        self.assertEqual(self.tracker.state_calls, [])

    def test_dirty_worktree_fails_with_uncommitted_stage(self) -> None:
        self._gate_issue(303)
        wt = self._ticket(303, "src/a.py")
        (wt / "src" / "b.py").write_text("b = 2\n", encoding="utf-8")
        result = self._cli(["gate-ticket", "42", "303"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(out["stage"], "uncommitted")
        self.assertEqual(self.tracker.state_calls, [])
        self.assertEqual(out["failure"]["consecutive_failures"], 1)

    def test_missing_worktree_fails_with_worktree_stage(self) -> None:
        self._gate_issue(305)
        result = self._cli(["gate-ticket", "42", "305"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["stage"], "worktree")
        self.assertIn("start-ticket", out["reason"])
        self.assertNotIn("failure", out)
        self.assertNotIn("305", self._state_file().get("tickets", {}))
        self.assertEqual(self.tracker.state_calls, [])

    def test_issue_without_touches_fails_with_touches_stage(self) -> None:
        self.tracker.add(make_issue(306, ["ticket", "in-progress"], "Parent: #42\n\nNo touches here.\n"))
        self._ticket(306, "src/a.py")
        out = self._json(self._cli(["gate-ticket", "42", "306"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "touches"))
        self.assertEqual(out["reason"], "the issue has no Touches")
        self.assertEqual(self.tracker.state_calls, [])

    def test_failing_check_returns_only_the_failed_result(self) -> None:
        self._gate_issue(304, verification=FAIL_CMD)
        self._answer_verification(["gate-ticket", "42", "304"])
        self._ticket(304, "src/a.py")
        result = self._cli(["gate-ticket", "42", "304"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["stage"], "checks")
        self.assertEqual([item["name"] for item in out["failed"]], ["ticket"])
        self.assertEqual(out["failed"][0]["exit"], 3)
        self.assertEqual(out["reason"], "failed check(s): ticket")
        self.assertEqual(self.tracker.state_calls, [])
        self.assertEqual(out["failure"]["consecutive_failures"], 1)

    def test_check_that_rewrites_files_fails_the_gate_uncommitted(self) -> None:
        self._gate_issue(307, verification=WRITE_FILE_CMD)
        self._answer_verification(["gate-ticket", "42", "307"])
        self._ticket(307, "src/a.py")
        result = self._cli(["gate-ticket", "42", "307"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"]), ("fail", "uncommitted"))
        self.assertIn("a check changed files in the worktree", out["reason"])
        self.assertEqual(self.tracker.state_calls, [])
        self.assertEqual((self._checks_record(307)["gate"], self._checks_record(307)["dirty"]), (True, True))

    def test_check_that_rewrites_files_leaves_the_evidence_not_landable(self) -> None:
        self._gate_issue(373, verification=WRITE_FILE_CMD)
        self._answer_verification(["gate-ticket", "42", "373"])
        wt = self._ticket(373, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "373"]).exit_code, 1)
        self.assertEqual(self._checks_record(373)["status"], "pass")
        self.assertIn(
            "checks file .bong/handoffs/ticket-373-checks.json ran on uncommitted changes; "
            "commit, then rerun gate-ticket",
            bong_common.evidence_problems(self.repo, 373, self._head(wt)),
        )

    def test_touches_of_only_backticks_matches_no_path(self) -> None:
        self.tracker.add(make_issue(371, ["ticket", "in-progress"], issue_body(touches="``")))
        self._ticket(371, "src/a.py")
        out = self._json(self._cli(["gate-ticket", "42", "371"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "touches"))
        self.assertEqual(out["violations"], ["src/a.py"])

    def test_touches_of_a_slash_matches_no_path(self) -> None:
        self.tracker.add(make_issue(372, ["ticket", "in-progress"], issue_body(touches="/")))
        self._ticket(372, "src/a.py")
        out = self._json(self._cli(["gate-ticket", "42", "372"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "touches"))
        self.assertEqual(out["violations"], ["src/a.py"])

    def test_detached_ticket_worktree_fails_the_gate_at_the_worktree_stage(self) -> None:
        self._gate_issue(308)
        wt = self._ticket(308, "src/a.py")
        self._git(wt, "checkout", "--detach")
        self._commit(wt, "src/b.py", "b = 2\n", "detached commit")
        result = self._cli(["gate-ticket", "42", "308"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"]), ("fail", "worktree"))
        branch_head = self._git(self.repo, "rev-parse", "bong/ticket-308").strip()
        self.assertIn("a detached HEAD", out["reason"])
        self.assertIn(self._head(wt)[:12], out["reason"])
        self.assertIn("bong/ticket-308", out["reason"])
        self.assertIn(branch_head[:12], out["reason"])
        self.assertEqual(self.tracker.state_calls, [])

    def test_worktree_on_another_branch_fails_the_gate_at_the_worktree_stage(self) -> None:
        self._gate_issue(309)
        wt = self._ticket(309, "src/a.py")
        self._git(wt, "checkout", "-b", "side")
        self._commit(wt, "src/b.py", "b = 2\n", "side commit")
        result = self._cli(["gate-ticket", "42", "309"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"]), ("fail", "worktree"))
        self.assertIn("branch side", out["reason"])
        self.assertIn("bong/ticket-309", out["reason"])
        self.assertEqual(self.tracker.state_calls, [])


class TestLandingState(FlowRepoTestCase):
    def test_latest_closed_or_non_review_ticket_cannot_merge(self) -> None:
        for number, state in ((760, "closed"), (761, "needs-human"), (762, "blocked"), (763, "multiple"), (772, "ready-for-agent")):
            with self.subTest(state=state):
                wt = self._ready(number, f"src/t{number}.py")
                self._write_review(number, "PASS", self._head(wt))
                issue = self.tracker.issues[number]
                original = self.tracker.ticket_view
                calls = 0
                def view(config: dict[str, Any], root: Path, ticket: str) -> dict[str, Any]:
                    nonlocal calls
                    calls += 1
                    if calls == 2:
                        if state == "closed":
                            issue["state"] = "CLOSED"
                        elif state == "multiple":
                            issue["labels"] = [{"name": "ticket"}, {"name": "in-review"}, {"name": "needs-human"}]
                        else:
                            issue["labels"] = [{"name": "ticket"}, {"name": state}]
                    return original(config, root, ticket)
                with mock.patch.object(bong_tracker, "ticket_view", side_effect=view):
                    result = self._json(self._cli(["land-ticket", "42", str(number)]))
                self.assertEqual(result["status"], "refused")
                self.assertNotIn(f"src/t{number}.py", self._spec_files())


class TestLandTicket(FlowRepoTestCase):
    def test_refuses_without_review_file_and_merges_nothing(self) -> None:
        self._ready(401)
        result = self._cli(["land-ticket", "42", "401"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["status"], "refused")
        self.assertIn("review file .bong/handoffs/ticket-401-review.md is missing", out["problems"])
        self.assertNotIn("src/a.py", self._spec_files())

    def test_refuses_blocked_review(self) -> None:
        wt = self._ready(402)
        self._write_review(402, "BLOCKED", self._head(wt))
        out = self._json(self._cli(["land-ticket", "42", "402"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn("verdict is BLOCKED", " ".join(out["problems"]))
        self.assertNotIn("src/a.py", self._spec_files())

    def test_refuses_pass_review_for_an_old_head(self) -> None:
        self.tracker.add(make_issue(403, ["ticket", "in-progress"], issue_body(touches="src/**")))
        wt = self._ticket(403, "src/a.py")
        old_head = self._head(wt)
        self._commit(wt, "src/b.py", "b = 2\n", "second commit")
        bong_worktree.run_checks(
            42, 403, self.repo, config_path=".bong/config.json", gate=True, record_fields=self._gate_fields(403)
        )
        self._write_review(403, "PASS", old_head)
        result = self._cli(["land-ticket", "42", "403"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["status"], "refused")
        self.assertIn("is stale", " ".join(out["problems"]))
        self.assertNotIn("src/a.py", self._spec_files())

    def test_valid_evidence_merges_and_never_closes(self) -> None:
        self._land_ready(404)
        result = self._cli(["land-ticket", "42", "404"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        out = self._json(result)
        self.assertEqual(out["status"], "merged")
        self.assertIn("src/a.py", self._spec_files())
        self.assertEqual(self.tracker.closed, [])

    def test_conflict_returns_status_and_file_names(self) -> None:
        self._land_ready(405, "shared.txt", "one\n")
        self._land_ready(406, "shared.txt", "two\n")
        self.assertEqual(self._cli(["land-ticket", "42", "405"]).exit_code, 0)
        result = self._cli(["land-ticket", "42", "406"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["status"], "conflict")
        self.assertEqual(out["conflict_files"], ["shared.txt"])
        self.assertEqual(self.tracker.closed, [])

    def test_gate_review_and_land_merge_the_ticket(self) -> None:
        self.tracker.add(make_issue(466, ["ticket", "in-progress"], issue_body(touches="src/**")))
        wt = self._ticket(466, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "466"]).exit_code, 0)
        self._write_review(466, "PASS", self._head(wt))
        result = self._cli(["land-ticket", "42", "466"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertEqual(self._json(result)["status"], "merged")
        self.assertIn("src/a.py", self._spec_files())

    def test_land_refuses_checks_written_by_run_checks_directly(self) -> None:
        wt = self._ticket(461, "src/a.py")
        self.assertEqual(run_cli(bong_worktree, ["run-checks", "42", "461"]).exit_code, 0)
        self._write_review(461, "PASS", self._head(wt))
        out = self._json(self._cli(["land-ticket", "42", "461"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn(_not_gate_problem(461), out["problems"])
        self.assertNotIn("src/a.py", self._spec_files())

    def test_land_refuses_only_lint_written_directly(self) -> None:
        self._write_checks({"lint": PASS_CMD, "test": PASS_CMD})
        wt = self._ticket(462, "src/a.py")
        self.assertEqual(run_cli(bong_worktree, ["run-checks", "42", "462", "--only", "lint"]).exit_code, 0)
        self._write_review(462, "PASS", self._head(wt))
        out = self._json(self._cli(["land-ticket", "42", "462"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn(_not_gate_problem(462), out["problems"])
        self.assertNotIn("src/a.py", self._spec_files())

    def test_land_refuses_checks_that_ran_on_uncommitted_changes(self) -> None:
        wt = self._ticket(463, "src/a.py")
        (wt / "src" / "a.py").write_text("a = 2\n", encoding="utf-8")
        bong_worktree.run_checks(
            42, 463, self.repo, config_path=".bong/config.json", gate=True, record_fields=self._gate_fields(463)
        )
        self._write_review(463, "PASS", self._head(wt))
        out = self._json(self._cli(["land-ticket", "42", "463"]))
        self.assertEqual(out["status"], "refused")
        self.assertEqual(
            out["problems"],
            [
                "checks file .bong/handoffs/ticket-463-checks.json ran on uncommitted changes; "
                "commit, then rerun gate-ticket"
            ],
        )
        self.assertNotIn("src/a.py", self._spec_files())

    def test_land_refuses_the_reproduced_out_of_touches_and_protected_commits(self) -> None:
        self.tracker.add(make_issue(465, ["ticket", "in-progress"], issue_body(touches="src/**")))
        wt = self._ticket(465, "src/a.py")
        self._commit(wt, "AGENTS.md", "# agents\n", "edit agents")
        self._commit(wt, "other/out.txt", "out\n", "stray file")
        bong_worktree.run_checks(
            42, 465, self.repo, config_path=".bong/config.json", gate=True, record_fields=self._gate_fields(465)
        )
        self._write_review(465, "PASS", self._head(wt))
        out = self._json(self._cli(["land-ticket", "42", "465"]))
        self.assertEqual(out["status"], "refused")
        self.assertEqual(len(out["problems"]), 1, out["problems"])
        self.assertIn("outside declared Touches (src/**): AGENTS.md, other/out.txt", out["problems"][0])
        self.assertIn("protected files not named literally in Touches: AGENTS.md", out["problems"][0])
        self.assertNotIn("src/a.py", self._spec_files())

    def test_branch_that_moves_between_the_check_and_the_merge_is_not_merged(self) -> None:
        wt = self._land_ready(467)
        real_merge = bong_worktree.merge_ticket

        def commit_then_merge(*args: Any, **kwargs: Any) -> dict[str, Any]:
            self._commit(wt, "src/a.py", "a = 2\n", "late commit")
            return real_merge(*args, **kwargs)

        with mock.patch.object(bong_worktree, "merge_ticket", side_effect=commit_then_merge):
            result = self._cli(["land-ticket", "42", "467"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["status"], "head_moved")
        self.assertNotIn("src/a.py", self._spec_files())


class TestCloseWave(FlowRepoTestCase):
    def _write_config(self, test_cmd: str) -> None:
        (self.repo / ".bong" / "config.json").write_text(config_text(test_cmd), encoding="utf-8")

    def test_failing_spec_check_closes_nothing(self) -> None:
        wt = self._land_ready(501)
        self.assertEqual(self._cli(["land-ticket", "42", "501"]).exit_code, 0)
        self._write_config(FAIL_CMD)
        result = self._cli(["close-wave", "42", "501"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"]), ("fail", "spec-checks"))
        self.assertEqual(self.tracker.closed, [])
        self.assertTrue(wt.is_dir())

    def test_passing_spec_closes_merged_skips_unmerged_and_resets_failures(self) -> None:
        self._land_ready(502)
        self.assertEqual(self._cli(["land-ticket", "42", "502"]).exit_code, 0)
        self._ready(503, "src/c.py", "c = 3\n")
        self._write_review(503, "PASS", self._head(self.repo / ".bong" / "worktrees" / "ticket-503"))
        config = json.loads(config_text(PASS_CMD))
        bong_herdr.record_failure(config, "502", "earlier failure", repo_root=self.repo)

        result = self._cli(["close-wave", "42", "502", "503"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["spec_checks"], "pass")
        self.assertEqual(out["closed"], [502])
        self.assertEqual(out["skipped"][0]["ticket"], 503)
        self.assertIn("not merged", out["skipped"][0]["reason"])
        self.assertEqual(self.tracker.closed, [502])
        self.assertIn("spec checks pass", self.tracker.close_comments[502])
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-502").exists())
        self.assertNotIn("502", self._state_file()["tickets"])

    def test_all_merged_is_ok(self) -> None:
        self._land_ready(504)
        self._land_ready(505, "src/d.py", "d = 4\n")
        self.assertEqual(self._cli(["land-ticket", "42", "504"]).exit_code, 0)
        self.assertEqual(self._cli(["land-ticket", "42", "505"]).exit_code, 0)
        result = self._cli(["close-wave", "42", "504", "505"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        out = self._json(result)
        self.assertEqual((out["status"], out["closed"], out["skipped"]), ("ok", [504, 505], []))

    def test_failed_label_edit_after_close_keeps_the_ticket_closed_and_is_partial(self) -> None:
        self._land_ready(515)
        self.assertEqual(self._cli(["land-ticket", "42", "515"]).exit_code, 0)
        config = json.loads(config_text(PASS_CMD))
        bong_herdr.record_failure(config, "515", "earlier failure", repo_root=self.repo)
        self.assertIn("515", self._state_file()["tickets"])
        self.tracker.label_errors[515] = "Command failed (1): gh issue edit 515\nlabel edit refused"
        result = self._cli(["close-wave", "42", "515"])
        self.assertEqual(result.exit_code, 1, result.stdout)
        out = self._json(result)
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["closed"], [515])
        self.assertEqual(out["skipped"], [])
        self.assertEqual(
            out["close_errors"],
            [
                {
                    "ticket": 515,
                    "error": "closed, but its state labels were not removed: "
                    "Command failed (1): gh issue edit 515 label edit refused; "
                    "remove them with: python3 .bong/scripts/bong_tracker.py ticket-label 515 --remove in-review",
                }
            ],
        )
        self.assertNotIn("warnings", out)
        self.assertEqual(self.tracker.closed, [515])
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-515").exists())
        self.assertNotIn("515", self._state_file()["tickets"])

    def test_normal_close_wave_has_no_warnings_key_and_no_close_errors(self) -> None:
        self._land_ready(516)
        self.assertEqual(self._cli(["land-ticket", "42", "516"]).exit_code, 0)
        result = self._cli(["close-wave", "42", "516"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        out = self._json(result)
        self.assertNotIn("warnings", out)
        self.assertEqual(out["close_errors"], [])

    def test_failed_close_keeps_its_worktree_and_others_still_close(self) -> None:
        self._land_ready(506)
        self._land_ready(507, "src/d.py", "d = 4\n")
        self.assertEqual(self._cli(["land-ticket", "42", "506"]).exit_code, 0)
        self.assertEqual(self._cli(["land-ticket", "42", "507"]).exit_code, 0)
        self.tracker.fail_close.add(506)
        result = self._cli(["close-wave", "42", "506", "507"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["closed"], [507])
        self.assertEqual(out["skipped"], [])
        self.assertEqual(out["close_errors"][0]["ticket"], 506)
        self.assertIn("close failed", out["close_errors"][0]["error"])
        self.assertTrue((self.repo / ".bong" / "worktrees" / "ticket-506").is_dir())
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-507").exists())

    def test_bad_ticket_id_is_refused_before_spec_checks_run(self) -> None:
        result = self._cli(["close-wave", "42", "../x"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("invalid id", json.loads(result.stderr)["error"])
        self.assertFalse((self.repo / ".bong" / "worktrees" / "spec-42").exists())
        self.assertEqual(self.tracker.closed, [])

    def test_missing_review_file_skips_the_ticket_and_names_the_file(self) -> None:
        self._land_ready(508)
        self.assertEqual(self._cli(["land-ticket", "42", "508"]).exit_code, 0)
        (self.repo / ".bong" / "handoffs" / "ticket-508-review.md").unlink()
        result = self._cli(["close-wave", "42", "508"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(out["closed"], [])
        self.assertEqual(out["skipped"][0]["ticket"], 508)
        self.assertIn("review file .bong/handoffs/ticket-508-review.md is missing", out["skipped"][0]["reason"])
        self.assertEqual(self.tracker.closed, [])

    def test_ticket_without_branch_is_skipped(self) -> None:
        result = self._cli(["close-wave", "42", "509"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(
            out["skipped"],
            [{"ticket": 509, "reason": "branch bong/ticket-509 does not exist; nothing to verify"}],
        )
        self.assertEqual(self.tracker.closed, [])

    def test_uncommitted_spec_worktree_before_the_checks_is_spec_dirty(self) -> None:
        self._land_ready(510)
        self.assertEqual(self._cli(["land-ticket", "42", "510"]).exit_code, 0)
        spec_wt = (self.repo / ".bong" / "worktrees" / "spec-42").resolve()
        (spec_wt / "scratch.txt").write_text("wip\n", encoding="utf-8")
        result = self._cli(["close-wave", "42", "510"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"]), ("fail", "spec-dirty"))
        self.assertIn(str(spec_wt), out["reason"])
        self.assertIn("commit or discard", out["reason"])
        self.assertEqual(self.tracker.closed, [])

    def test_check_that_rewrites_the_spec_worktree_is_spec_dirty(self) -> None:
        self._land_ready(511)
        self.assertEqual(self._cli(["land-ticket", "42", "511"]).exit_code, 0)
        self._write_checks({"test": WRITE_FILE_CMD})
        result = self._cli(["close-wave", "42", "511"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"]), ("fail", "spec-dirty"))
        self.assertIn(str((self.repo / ".bong" / "worktrees" / "spec-42").resolve()), out["reason"])
        self.assertIn("verify mode", out["reason"])
        self.assertEqual(self.tracker.closed, [])

    def test_ticket_merged_after_the_spec_checks_ran_is_skipped(self) -> None:
        self._land_ready(512)
        self.assertEqual(self._cli(["land-ticket", "42", "512"]).exit_code, 0)
        self._land_ready(513, "src/c.py", "c = 3\n")
        real_run_checks = bong_worktree.run_checks

        def run_checks_then_land_513(*args: Any, **kwargs: Any) -> dict[str, Any]:
            record = real_run_checks(*args, **kwargs)
            bong_worktree.merge_ticket("42", "513", self.repo)
            return record

        with mock.patch.object(bong_worktree, "run_checks", side_effect=run_checks_then_land_513):
            result = self._cli(["close-wave", "42", "512", "513"])
        out = self._json(result)
        self.assertEqual(out["closed"], [512])
        self.assertEqual(
            out["skipped"],
            [{"ticket": 513, "reason": "merged after the spec checks ran; run close-wave again"}],
        )
        self.assertEqual(self.tracker.closed, [512])


class TestEndOnlyChecks(FlowRepoTestCase):
    """e2e is a check for the end of a spec: gate-ticket and close-wave leave it out."""

    def test_gate_does_not_run_e2e(self) -> None:
        self._write_checks({"test": PASS_CMD, "e2e": "false"})
        self.tracker.add(make_issue(331, ["ticket", "in-progress"], issue_body(verification="none")))
        self._ticket(331, "src/a.py")
        result = self._cli(["gate-ticket", "42", "331"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertEqual(self._json(result)["status"], "pass")
        self.assertEqual([r["name"] for r in self._checks_record(331)["results"]], ["test"])

    def test_close_wave_does_not_run_e2e(self) -> None:
        self._land_ready(332)
        self.assertEqual(self._cli(["land-ticket", "42", "332"]).exit_code, 0)
        self._write_checks({"test": PASS_CMD, "e2e": "false"})
        result = self._cli(["close-wave", "42", "332"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        out = self._json(result)
        self.assertEqual((out["status"], out["closed"], out["spec_checks"]), ("ok", [332], "pass"))
        self.assertEqual(self.tracker.closed, [332])


class TestCloseWaveCmd(FlowRepoTestCase):
    def test_cmd_is_the_spec_check_when_every_configured_check_is_none(self) -> None:
        self._land_ready(341)
        self.assertEqual(self._cli(["land-ticket", "42", "341"]).exit_code, 0)
        self._write_checks({"lint": "none", "test": "none"})
        argv = ["close-wave", "42", "341", "--cmd", "true"]
        self._answer_verification(argv)
        result = self._cli(argv)
        self.assertEqual(result.exit_code, 0, result.stdout)
        out = self._json(result)
        self.assertEqual((out["status"], out["closed"], out["spec_checks"]), ("ok", [341], "pass"))
        self.assertEqual(self.tracker.closed, [341])

    def test_failing_cmd_stops_close_wave_and_closes_nothing(self) -> None:
        self._land_ready(342)
        self.assertEqual(self._cli(["land-ticket", "42", "342"]).exit_code, 0)
        self._write_checks({"lint": "none", "test": "none"})
        argv = ["close-wave", "42", "342", "--cmd", "false"]
        self._answer_verification(argv)
        result = self._cli(argv)
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"]), ("fail", "spec-checks"))
        self.assertEqual(self.tracker.closed, [])

    def test_argparse_accepts_cmd_after_the_ticket_numbers(self) -> None:
        args = bong_flow.build_parser().parse_args(["close-wave", "5", "11", "12", "--cmd", "sh -c 'exit 0'"])
        self.assertEqual((args.parent, args.tickets, args.cmd), ("5", ["11", "12"], ["sh -c 'exit 0'"]))


class TestNoVerificationReason(FlowRepoTestCase):
    """When no check ran, the flow command's reason says what to do; the evidence file keeps its short reason."""

    def test_close_wave_with_every_check_none_asks_for_a_cmd(self) -> None:
        self._write_checks({"lint": "none", "test": "none"})
        spec = bong_worktree._ensure_spec_worktree(self.repo, "42", ".bong/config.json")
        self._commit(spec, ".bong/config.json", (self.repo / ".bong/config.json").read_text(), "disable spec checks")
        result = self._cli(["close-wave", "42", "343"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"], out["failed"]), ("fail", "spec-checks", []))
        self.assertEqual(
            out["reason"],
            "no verification ran: every configured check is none; pass a command with --cmd",
        )
        spec_evidence = json.loads((self.repo / ".bong" / "handoffs" / "spec-42-checks.json").read_text("utf-8"))
        self.assertEqual(spec_evidence["reason"], "no verification ran")
        self.assertEqual(self.tracker.closed, [])

    def test_gate_with_every_check_none_and_no_verification_names_both_causes(self) -> None:
        self._write_checks({"lint": "none", "test": "none"})
        self.tracker.add(make_issue(344, ["ticket", "in-progress"], issue_body(verification="none")))
        self._ticket(344, "src/a.py")
        result = self._cli(["gate-ticket", "42", "344"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"]), ("fail", "checks"))
        self.assertEqual(
            out["reason"],
            "no verification ran: every configured check is none and the ticket has no Verification command",
        )
        self.assertEqual(self._checks_record(344)["reason"], "no verification ran")
        self.assertEqual(self.tracker.state_calls, [])


class TestReleaseTicket(FlowRepoTestCase):
    def test_blocked_with_reason_sets_state_and_comments(self) -> None:
        self.tracker.add(make_issue(601, ["ticket", "in-progress"], issue_body()))
        result = self._cli(["release-ticket", "601", "--to", "blocked", "--reason", "x"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        self.assertEqual(self._json(result), {"status": "ok", "ticket": 601, "state": "blocked"})
        self.assertEqual(self.tracker.state_calls, [(601, "blocked")])
        self.assertEqual(self.tracker.comments, [(601, "x")])

    def test_release_without_reason_posts_no_comment(self) -> None:
        self.tracker.add(make_issue(602, ["ticket", "in-progress"], issue_body()))
        result = self._cli(["release-ticket", "602", "--to", "ready-for-agent"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertEqual(self.tracker.state_calls, [(602, "ready-for-agent")])
        self.assertEqual(self.tracker.comments, [])

    def test_release_to_ready_of_an_in_flight_or_started_blocked_ticket_needs_no_ready_decision(self) -> None:
        # in-progress and in-review need no state file (a fresh clone after a lost worktree); blocked needs the brief.
        for number, state in ((603, "in-progress"), (604, "in-review"), (605, "blocked")):
            with self.subTest(state=state):
                self.tracker.add(make_issue(number, ["ticket", state], issue_body()))
                if state == "blocked":
                    self._started(number)
                else:
                    self.assertFalse((self.repo / ".bong" / "state.json").exists())
                result = self._cli(["release-ticket", str(number), "--to", "ready-for-agent"])
                self.assertEqual(result.exit_code, 0, result.stdout)
                self.assertEqual(self._json(result), {"status": "ok", "ticket": number, "state": "ready-for-agent"})

    def test_release_to_ready_of_an_unstarted_or_untriaged_ticket_needs_the_ready_decision(self) -> None:
        # Never started (no recorded brief), or started but now parked outside the in-flight states.
        self.tracker.add(make_issue(606, ["ticket", "blocked"], issue_body()))
        self.tracker.add(make_issue(607, ["ticket", "needs-grilling"], issue_body()))
        self._started(607)
        for number in (606, 607):
            with self.subTest(ticket=number):
                result = self._cli(["release-ticket", str(number), "--to", "ready-for-agent"])
                self.assertEqual(result.exit_code, 1, result.stdout)
                out = self._json(result)
                self.assertEqual(out["status"], "refused")
                issue = self.tracker.issues[number]
                self.assertEqual(
                    {k: out["decision"][k] for k in ("parent", "key", "revision")},
                    {
                        "parent": 42,
                        "key": f"ready-{number}",
                        "revision": bong_tracker.ticket_revision("ready", str(number), issue),
                    },
                )
                self.assertNotIn((number, "ready-for-agent"), self.tracker.state_calls)
                decision = out["decision"]
                opened = self._json(self._cli(
                    ["decision-open", "42", decision["key"], decision["revision"], "--question", decision["question"]]
                ))
                self._cli(["decision-answer", "42", decision["key"], decision["revision"],
                           "--id", opened["decision"]["id"], "--answer", "approve"])
                result = self._cli(["release-ticket", str(number), "--to", "ready-for-agent"])
                self.assertEqual(result.exit_code, 0, result.stdout)
                self.assertIn((number, "ready-for-agent"), self.tracker.state_calls)


class TestBodyParsing(unittest.TestCase):
    def test_verification_line_forms(self) -> None:
        cases = {
            "Parent: #42\nTouches: src/**\n- Verification: pytest -q\n": "pytest -q",
            "Verification: `python3 -m pytest tests/auth -q`\n": "python3 -m pytest tests/auth -q",
            "Verification:   spaced command   \n": "spaced command",
            "- Verification: none\n": "",
            "Verification: -\n": "",
            "Verification: n/a\n": "",
            "Run the Verification: step by hand\n": "",
            "Touches: src/**\n": "",
        }
        for body, expected in cases.items():
            with self.subTest(body=body):
                self.assertEqual(bong_flow.parse_verification(body), expected)

    def test_acceptance_criteria_are_the_checkbox_texts(self) -> None:
        body = (
            "**Acceptance Criteria**\n"
            "- [ ] Login validates input\n"
            "- [x] Logout clears the session\n"
            "- not a checkbox\n"
            "- [ ]   trailing spaces  \n"
            "  - [ ] Indented criterion\n"
        )
        self.assertEqual(
            bong_flow.parse_acceptance_criteria(body),
            [
                "Login validates input",
                "Logout clears the session",
                "trailing spaces",
                "Indented criterion",
            ],
        )

    def test_no_criteria_gives_empty_list(self) -> None:
        self.assertEqual(bong_flow.parse_acceptance_criteria("Parent: #42\n"), [])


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
        self.assertEqual(bong_flow.applying_rules(rules, ["docs/**"]), [])
        self.assertEqual([r["id"] for r in bong_flow.applying_rules(rules, ["src/api/users.py"])], ["R4"])
        self.assertEqual([r["id"] for r in bong_flow.applying_rules(rules, ["src/**"])], ["R4"])

    def test_rule_without_applies_applies_to_every_ticket(self) -> None:
        rules = bong_flow.parse_rules(rules_doc("- R1 [must] Everywhere"))["rules"]
        self.assertEqual(bong_flow.applying_rules(rules, ["docs/**"]), rules)

    def test_rule_on_one_lockfile_does_not_apply_to_a_sibling_lockfile(self) -> None:
        rules = bong_flow.parse_rules(rules_doc("- R6 [must] npm lock | applies: package-lock.json"))["rules"]
        self.assertEqual(bong_flow.applying_rules(rules, ["yarn.lock"]), [])
        self.assertEqual([r["id"] for r in bong_flow.applying_rules(rules, ["package-lock.json"])], ["R6"])

    def test_empty_touches_entry_applies_only_rules_without_applies(self) -> None:
        rules = bong_flow.parse_rules(
            rules_doc("- R1 [must] Everywhere", "- R2 [must] Src only | applies: src/**")
        )["rules"]
        self.assertEqual([r["id"] for r in bong_flow.applying_rules(rules, ["/"])], ["R1"])
        self.assertEqual([r["id"] for r in bong_flow.applying_rules(rules, ["./"])], ["R1"])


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
        docs = self._json(self._cli(["rules", "--touches", "docs/**"]))
        self.assertEqual([r["id"] for r in docs["rules"]], ["R1", "R2"])
        api = self._json(self._cli(["rules", "--touches", "src/api/users.py"]))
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

    def test_no_rules_file_lists_nothing_and_lints_clean(self) -> None:
        self.assertEqual(self._json(self._cli(["rules"])), {"count": 0, "rules": []})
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
        result = self._cli(["preflight", "--need", "2"])
        self.assertEqual(result.exit_code, 1)
        by_name = {c["name"]: c for c in self._json(result)["checks"]}
        self.assertEqual(by_name["rules"]["status"], "fail")
        self.assertIn("rule R1 is already defined on line 7", by_name["rules"]["detail"])

    def test_valid_rules_file_reports_the_rule_count(self) -> None:
        self._write_rules(rules_doc("- R1 [must] One", "- R2 [should] Two"))
        by_name = {c["name"]: c for c in self._json(self._cli(["preflight", "--need", "2"]))["checks"]}
        self.assertEqual(by_name["rules"], {"name": "rules", "status": "ok", "detail": "2 rules"})


class TestStartTicketRules(FlowRepoTestCase):
    def test_returns_applying_must_rules_in_file_order(self) -> None:
        self._write_rules(
            rules_doc(
                "- R1 [must] Everywhere",
                "- R2 [should] Soft everywhere",
                "- R3 [must] API only | applies: src/api/**",
                "- R4 [must] Docs only | applies: docs/**",
            )
        )
        self.tracker.add(make_issue(211, ["ticket", "ready-for-agent"], issue_body(touches="src/auth/**")))
        self.tracker.add(make_issue(212, ["ticket", "ready-for-agent"], issue_body(touches="src/api/**")))
        auth = self._json(self._cli(["start-ticket", "42", "211"]))
        self.assertEqual(auth["rules"], [{"id": "R1", "text": "Everywhere"}])
        api = self._json(self._cli(["start-ticket", "42", "212"]))
        self.assertEqual(api["rules"], [{"id": "R1", "text": "Everywhere"}, {"id": "R3", "text": "API only"}])

    def test_broken_rules_file_refuses_before_worktree_or_label(self) -> None:
        self._write_rules(rules_doc("- R1 [must] One", "- R1 [must] Two"))
        self.tracker.add(make_issue(213, ["ticket", "ready-for-agent"], issue_body()))
        result = self._cli(["start-ticket", "42", "213"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["status"], "fail")
        self.assertIn("docs/rules.md line 8", out["reason"])
        self.assertIn("R1", out["reason"])
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-213").exists())
        self.assertEqual(self.tracker.state_calls, [])


class TestGateRules(FlowRepoTestCase):
    def _gate_issue(self, number: int, touches: str = "src/**", verification: str = PASS_CMD) -> None:
        body = issue_body(touches=touches, verification=verification)
        self.tracker.add(make_issue(number, ["ticket", "in-progress"], body))

    def test_no_commits_on_the_ticket_branch_fails_before_the_checks(self) -> None:
        self._gate_issue(310)
        bong_worktree.create_ticket_worktree("42", "310", self.repo)
        result = self._cli(["gate-ticket", "42", "310"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["stage"], "no-commits")
        self.assertEqual(out["reason"], "ticket branch has no commits; nothing to review")
        self.assertFalse(bong_common.checks_evidence_path(self.repo, 310).exists())
        self.assertEqual(self.tracker.state_calls, [])

    def test_planted_violation_fails_the_gate_and_names_the_rule(self) -> None:
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        self._gate_issue(320, touches="src/**, forbidden.txt")
        self._ticket(320, "forbidden.txt", "secret\n")
        result = self._cli(["gate-ticket", "42", "320"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"]), ("fail", "checks"))
        self.assertEqual(out["failed_rules"], ["R3"])
        self.assertEqual([item["name"] for item in out["failed"]], ["rule:R3"])
        self.assertIn("rule:R3", out["reason"])
        rule_results = [r for r in self._checks_record(320)["results"] if r["name"] == "rule:R3"]
        self.assertEqual(len(rule_results), 1)
        self.assertNotEqual(rule_results[0]["exit"], 0)
        self.assertEqual(self.tracker.state_calls, [])

    def test_same_ticket_without_the_file_passes_and_lists_the_review_rules(self) -> None:
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        self._gate_issue(321)
        self._ticket(321, "src/a.py")
        result = self._cli(["gate-ticket", "42", "321"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        out = self._json(result)
        self.assertEqual((out["status"], out["review_rules"]), ("pass", ["R3"]))
        rule_results = [r for r in self._checks_record(321)["results"] if r["name"] == "rule:R3"]
        self.assertEqual([r["exit"] for r in rule_results], [0])

    def test_failing_ordinary_check_has_no_failed_rules(self) -> None:
        self._gate_issue(324, verification=FAIL_CMD)
        self._answer_verification(["gate-ticket", "42", "324"])
        self._ticket(324, "src/a.py")
        out = self._json(self._cli(["gate-ticket", "42", "324"]))
        self.assertEqual((out["stage"], out["failed_rules"]), ("checks", []))

    def test_should_rule_check_is_not_run_at_the_gate(self) -> None:
        self._write_rules(rules_doc("- R2 [should] Soft | check: test ! -e forbidden.txt"))
        self._gate_issue(325, touches="src/**, forbidden.txt")
        self._ticket(325, "forbidden.txt", "secret\n")
        out = self._json(self._cli(["gate-ticket", "42", "325"]))
        self.assertEqual((out["status"], out["review_rules"]), ("pass", []))
        self.assertEqual([r["name"] for r in self._checks_record(325)["results"]], ["test", "ticket"])

    def test_broken_rules_file_fails_the_gate_at_the_rules_stage(self) -> None:
        self._write_rules(rules_doc("- R3 [must] One", "- R3 [must] Two"))
        self._gate_issue(322)
        self._ticket(322, "src/a.py")
        out = self._json(self._cli(["gate-ticket", "42", "322"]))
        self.assertEqual(out["stage"], "rules")
        self.assertIn("rule R3 is already defined on line 7", out["reason"])
        self.assertFalse(bong_common.checks_evidence_path(self.repo, 322).exists())

    def test_worker_copy_of_the_rules_file_is_not_the_one_read(self) -> None:
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        self._gate_issue(323, touches="src/**, docs/rules.md, forbidden.txt")
        wt = self._ticket(323, "forbidden.txt", "secret\n")
        self._commit(wt, "docs/rules.md", rules_doc("- R9 [must] Nothing here"), "weaken the rules")
        self.assertEqual([rule["id"] for rule in bong_flow.load_rules(self.repo)["rules"]], ["R3"])
        self.assertNotIn("R3", (wt / "docs" / "rules.md").read_text(encoding="utf-8"))
        out = self._json(self._cli(["gate-ticket", "42", "323"]))
        self.assertEqual((out["stage"], out["failed_rules"]), ("checks", ["R3"]))


class TestRuleEvidence(FlowRepoTestCase):
    def _gated_ticket(self, number: int) -> Path:
        """A ticket with R3 in the main checkout, committed, and a passing gate (so in-review)."""
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        self.tracker.add(make_issue(number, ["ticket", "in-progress"], issue_body(touches="src/**")))
        wt = self._ticket(number, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", str(number)]).exit_code, 0)
        return wt

    def test_review_without_the_applying_rule_refuses_the_merge(self) -> None:
        wt = self._gated_ticket(411)
        self._write_review(411, "PASS", self._head(wt), "Rules: none")
        out = self._json(self._cli(["land-ticket", "42", "411"]))
        self.assertEqual(out["status"], "refused")
        self.assertTrue(any("R3" in problem for problem in out["problems"]), out["problems"])
        self.assertNotIn("src/a.py", self._spec_files())

    def test_review_marking_the_rule_fail_refuses_the_merge(self) -> None:
        wt = self._gated_ticket(412)
        self._write_review(412, "PASS", self._head(wt), "Rules: R3 fail")
        out = self._json(self._cli(["land-ticket", "42", "412"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn("marks rule R3 as fail", " ".join(out["problems"]))
        self.assertNotIn("src/a.py", self._spec_files())

    def test_review_listing_the_rule_ok_merges(self) -> None:
        wt = self._gated_ticket(413)
        self._write_review(413, "PASS", self._head(wt), "Rules: R3 ok")
        result = self._cli(["land-ticket", "42", "413"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertEqual(self._json(result)["status"], "merged")
        self.assertIn("src/a.py", self._spec_files())

    def test_rule_added_after_the_gate_refuses_until_the_gate_reruns(self) -> None:
        self.tracker.add(make_issue(414, ["ticket", "in-progress"], issue_body(touches="src/**")))
        wt = self._ticket(414, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "414"]).exit_code, 0)
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        self._write_review(414, "PASS", self._head(wt), "Rules: R3 ok")
        out = self._json(self._cli(["land-ticket", "42", "414"]))
        self.assertEqual(out["status"], "refused")
        self.assertTrue(
            any("rule:R3" in p and "rerun gate-ticket" in p for p in out["problems"]), out["problems"]
        )
        self.assertNotIn("src/a.py", self._spec_files())

    def test_same_id_rule_edits_require_a_new_gate_and_review(self) -> None:
        wt = self._gated_ticket(418)
        head = self._head(wt)
        captured = self._checks_record(418)["review_context"]
        self._write_review(418, "PASS", head, "Rules: R3 ok")
        for rule in (
            RULE_FORBIDDEN.replace("No forbidden file", "New requirement"),
            RULE_FORBIDDEN.replace(" | check:", " | applies: src/** | check:"),
            RULE_FORBIDDEN.replace("forbidden.txt", "newly-forbidden.txt"),
        ):
            with self.subTest(rule=rule):
                self._write_rules(rules_doc(rule))
                out = self._json(self._cli(["land-ticket", "42", "418"]))
                self.assertEqual(out["status"], "refused")
                self.assertIn("mandatory rule definitions changed", " ".join(out["problems"]))
                self.assertEqual(self._json(self._cli(["resume", "--parent", "42"]))["tickets"][0]["action"], "gate")

        gated = self._json(self._cli(["gate-ticket", "42", "418"]))
        self.assertEqual((gated["status"], gated["head_sha"]), ("pass", head))
        self.assertNotEqual(gated["review_context"], captured)
        out = self._json(self._cli(["land-ticket", "42", "418"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn("needs a fresh review", " ".join(out["problems"]))
        self._write_review(418, "PASS", head, "Rules: R3 ok")
        self.assertEqual(self._json(self._cli(["land-ticket", "42", "418"]))["status"], "merged")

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

    def test_planted_violation_at_the_gate_is_reported_as_a_failing_result(self) -> None:
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        self.tracker.add(make_issue(417, ["ticket", "in-progress"], issue_body(touches="src/**, forbidden.txt")))
        wt = self._ticket(417, "forbidden.txt", "secret\n")
        self.assertEqual(self._cli(["gate-ticket", "42", "417"]).exit_code, 1)
        self._write_review(417, "PASS", self._head(wt), "Rules: R3 ok")
        out = self._json(self._cli(["land-ticket", "42", "417"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn(
            "checks file .bong/handoffs/ticket-417-checks.json has a failing rule:R3 result; "
            "fix the rule break, then rerun gate-ticket",
            out["problems"],
        )
        self.assertFalse(any("rules changed after the gate ran" in p for p in out["problems"]), out["problems"])
        self.assertNotIn("forbidden.txt", self._spec_files())

    def test_file_without_a_rules_section_changes_nothing(self) -> None:
        self._write_rules("# Project Rules\n\n## 1. Overview\n\n- R1 [must] not a rule here\n")
        self.tracker.add(make_issue(443, ["ticket", "ready-for-agent"], issue_body()))
        started = self._json(self._cli(["start-ticket", "42", "443"]))
        self.assertEqual((started["status"], started["rules"]), ("ok", []))
        self._ticket(443, "src/a.py")
        gated = self._json(self._cli(["gate-ticket", "42", "443"]))
        self.assertEqual((gated["status"], gated["review_rules"]), ("pass", []))
        wt = self.repo / ".bong" / "worktrees" / "ticket-443"
        self._write_review(443, "PASS", self._head(wt), "Rules: none")
        self.assertEqual(self._json(self._cli(["land-ticket", "42", "443"]))["status"], "merged")

    def test_load_rules_without_a_file_is_empty(self) -> None:
        self.assertEqual(bong_flow.load_rules(self.repo), {"rules": [], "errors": [], "warnings": []})

    def test_close_wave_skips_a_ticket_whose_review_lost_the_rule_id(self) -> None:
        wt = self._gated_ticket(421)
        self._write_review(421, "PASS", self._head(wt), "Rules: R3 ok")
        self.assertEqual(self._cli(["land-ticket", "42", "421"]).exit_code, 0)
        self._write_review(421, "PASS", self._head(wt), "Rules: none")
        result = self._cli(["close-wave", "42", "421"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(out["closed"], [])
        self.assertEqual(out["skipped"][0]["ticket"], 421)
        self.assertIn("does not list required rule R3", out["skipped"][0]["reason"])
        self.assertEqual(self.tracker.closed, [])

    def test_close_wave_refuses_a_broken_rules_file_before_the_spec_checks(self) -> None:
        self._write_rules(rules_doc("- R1 [must] a", "- R1 [must] b"))
        out = self._json(self._cli(["close-wave", "42", "441"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "rules"))
        self.assertFalse((self.repo / ".bong" / "worktrees" / "spec-42").exists())

    def test_duplicate_rule_listed_fail_first_is_refused_through_land(self) -> None:
        wt = self._gated_ticket(422)
        self._write_review(422, "PASS", self._head(wt), "Rules: R3 fail, R3 ok")
        out = self._json(self._cli(["land-ticket", "42", "422"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn("rule id R3 listed twice on the Rules line", " ".join(out["problems"]))
        self.assertIn("marks rule R3 as fail", " ".join(out["problems"]))
        self.assertNotIn("src/a.py", self._spec_files())

    def test_resume_offers_review_until_the_rule_is_listed(self) -> None:
        wt = self._gated_ticket(431)
        self._write_review(431, "PASS", self._head(wt), "Rules: none")
        rows = {row["number"]: row for row in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}
        self.assertEqual(rows[431]["action"], "review")
        self.assertEqual(rows[431]["head_sha"], self._head(wt))
        self.assertEqual(rows[431]["review_path"], str(bong_common.review_evidence_path(self.repo, 431)))
        self.assertEqual(rows[431]["review_rules"], ["R3"])
        self.assertEqual(rows[431]["review_context"], self._checks_record(431)["review_context"])
        self._write_review(431, "PASS", self._head(wt), "Rules: R3 ok")
        rows = {row["number"]: row for row in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}
        self.assertEqual(rows[431]["action"], "land")

    def test_resume_loads_the_rules_once_for_all_tickets(self) -> None:
        self._gated_ticket(432)
        self.tracker.add(make_issue(433, ["ticket", "ready-for-agent"], issue_body()))
        with mock.patch.object(bong_flow, "load_rules", wraps=bong_flow.load_rules) as spy:
            self.assertEqual(self._cli(["resume", "--parent", "42"]).exit_code, 0)
        self.assertEqual(spy.call_count, 1)


class TestCheckedBrief(FlowRepoTestCase):
    """A gate run is evidence only for the Touches and Verification it ran under."""

    def _set_issue(self, number: int, touches: str, verification: str) -> None:
        self.tracker.issues[number]["body"] = issue_body(touches=touches, verification=verification)

    def _row(self, number: int) -> dict[str, Any]:
        return {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[number]

    def _marker_command(self) -> tuple[str, Path]:
        """A passing command that writes a marker file outside the repository, so a test can see that it ran."""
        marker_dir = Path(tempfile.mkdtemp(prefix="bong-marker-"))
        self.addCleanup(shutil.rmtree, marker_dir, ignore_errors=True)
        marker = marker_dir / "ran.txt"
        code = f"import pathlib; pathlib.Path({str(marker)!r}).write_text('ran')"
        return shlex.join([sys.executable, "-c", code]), marker

    def test_gate_records_the_brief_and_the_rule_ids_it_ran_under(self) -> None:
        self._write_rules(rules_doc("- R3 [must] No forbidden file | check: test ! -e forbidden.txt"))
        self.tracker.add(
            make_issue(630, ["ticket", "in-progress"], issue_body(touches="src/**", verification=PASS_CMD))
        )
        self._ticket(630)
        self.assertEqual(self._cli(["gate-ticket", "42", "630"]).exit_code, 0)
        record = self._checks_record(630)
        self.assertEqual(record["brief"], {
            "title": self.tracker.issues[630]["title"],
            "body": self.tracker.issues[630]["body"],
            "touches": ["src/**"],
            "verification": PASS_CMD,
            "parent": 42,
            "design_blob": "missing",
        })
        self.assertEqual(record["rules"], ["R3"])
        self.assertEqual(record["rule_definitions"], [{
            "id": "R3", "level": "must", "text": "No forbidden file",
            "applies": [], "check": "test ! -e forbidden.txt",
        }])
        self.assertRegex(record["review_context"], r"^[0-9a-f]{64}$")

    def test_verification_changed_and_accepted_after_the_gate_is_not_landed_on_the_old_checks(self) -> None:
        new_cmd, marker = self._marker_command()
        self.tracker.add(
            make_issue(601, ["ticket", "ready-for-agent"], issue_body(touches="src/**", verification=PASS_CMD))
        )
        self.assertEqual(self._cli(["start-ticket", "42", "601"]).exit_code, 0)
        wt = self._ticket(601, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "601"]).exit_code, 0)
        self._write_review(601, "PASS", self._head(wt))
        self._set_issue(601, "src/**", new_cmd)
        self._answer_verification(["start-ticket", "42", "601", "--refresh"])
        self.assertEqual(self._cli(["start-ticket", "42", "601", "--refresh"]).exit_code, 0)

        out = self._json(self._cli(["land-ticket", "42", "601"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn("checks ran under another ticket brief; rerun gate-ticket", out["problems"])
        self.assertFalse(marker.exists())
        self.assertNotIn("src/a.py", self._spec_files())

        self.assertEqual(self._cli(["gate-ticket", "42", "601"]).exit_code, 0)
        self.assertTrue(marker.exists())
        out = self._json(self._cli(["land-ticket", "42", "601"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn("needs a fresh review", " ".join(out["problems"]))
        self.assertEqual(self._row(601)["action"], "review")
        self._write_review(601, "PASS", self._head(wt))
        self.assertEqual(self._json(self._cli(["land-ticket", "42", "601"]))["status"], "merged")

    def test_changed_acceptance_and_scope_require_refresh_gate_and_review_at_same_head(self) -> None:
        self.tracker.add(
            make_issue(606, ["ticket", "ready-for-agent"], issue_body(touches="src/**", verification=PASS_CMD))
        )
        self.assertEqual(self._cli(["start-ticket", "42", "606"]).exit_code, 0)
        wt = self._ticket(606)
        first = self._json(self._cli(["gate-ticket", "42", "606"]))
        self._write_review(606, "PASS", self._head(wt))
        self.tracker.issues[606]["body"] += "- [ ] Login logs failures\n\n**Out of Scope**\nPasswords\n"

        changed = self._json(self._cli(["gate-ticket", "42", "606"]))
        self.assertEqual(changed["stage"], "ticket-changed")
        self.assertEqual(changed["changed_fields"], ["body"])
        self.assertEqual(self._json(self._cli(["land-ticket", "42", "606"]))["status"], "refused")
        self.assertEqual(self._cli(["start-ticket", "42", "606", "--refresh"]).exit_code, 0)
        second = self._json(self._cli(["gate-ticket", "42", "606"]))
        self.assertEqual((second["status"], second["head_sha"]), ("pass", first["head_sha"]))
        self.assertNotEqual(first["review_context"], second["review_context"])
        self.assertEqual(self._row(606)["action"], "review")
        refused = self._json(self._cli(["land-ticket", "42", "606"]))
        self.assertIn("needs a fresh review", " ".join(refused["problems"]))
        self._write_review(606, "PASS", self._head(wt))
        self.assertEqual(self._json(self._cli(["land-ticket", "42", "606"]))["status"], "merged")

    def test_resume_sends_a_changed_verification_to_gate_before_any_refresh(self) -> None:
        new_cmd, _ = self._marker_command()
        self.tracker.add(
            make_issue(602, ["ticket", "in-review"], issue_body(touches="src/**", verification=PASS_CMD))
        )
        wt = self._ready(602)
        self._write_review(602, "PASS", self._head(wt))
        self._set_issue(602, "src/**", new_cmd)
        self.assertEqual(self._row(602)["action"], "gate")

    def test_legacy_unlanded_evidence_requests_a_new_gate_and_review(self) -> None:
        self.tracker.add(make_issue(607, ["ticket", "in-review"], issue_body(verification=PASS_CMD)))
        wt = self._ready(607)
        path = bong_common.checks_evidence_path(self.repo, 607)
        record = self._checks_record(607)
        for key in ("rule_definitions", "review_context"):
            del record[key]
        for key in ("title", "body"):
            del record["brief"][key]
        path.write_text(json.dumps(record), encoding="utf-8")
        self._write_review(607, "PASS", self._head(wt))

        self.assertEqual(self._row(607)["action"], "gate")
        self.assertEqual(self._json(self._cli(["land-ticket", "42", "607"]))["status"], "refused")
        self.assertEqual(self._cli(["gate-ticket", "42", "607"]).exit_code, 0)
        self.assertEqual(self._row(607)["action"], "review")
        self._write_review(607, "PASS", self._head(wt))
        self.assertEqual(self._json(self._cli(["land-ticket", "42", "607"]))["status"], "merged")

    def test_touches_widened_and_accepted_after_the_gate_is_refused_at_land(self) -> None:
        self.tracker.add(make_issue(603, ["ticket", "ready-for-agent"], issue_body(touches="src/**")))
        self.assertEqual(self._cli(["start-ticket", "42", "603"]).exit_code, 0)
        wt = self._ticket(603, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "603"]).exit_code, 0)
        self._write_review(603, "PASS", self._head(wt))
        self._set_issue(603, "src/**, docs/**", PASS_CMD)
        self.assertEqual(self._cli(["start-ticket", "42", "603", "--refresh"]).exit_code, 0)
        out = self._json(self._cli(["land-ticket", "42", "603"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn("checks ran under another ticket brief; rerun gate-ticket", out["problems"])
        self.assertNotIn("src/a.py", self._spec_files())

    def test_gate_written_checks_without_a_brief_are_refused_at_land(self) -> None:
        wt = self._ready(604)
        path = bong_common.checks_evidence_path(self.repo, 604)
        record = json.loads(path.read_text(encoding="utf-8"))
        del record["brief"]
        path.write_text(json.dumps(record), encoding="utf-8")
        self._write_review(604, "PASS", self._head(wt))
        out = self._json(self._cli(["land-ticket", "42", "604"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn("checks ran under another ticket brief; rerun gate-ticket", out["problems"])


class TestRuleBindingAtClose(FlowRepoTestCase):
    """A must rule binds the tickets gated after it was added. A landed ticket closes unless such a rule binds it."""

    def _landed(self, ticket: int) -> None:
        wt = self._ready(ticket)
        self._write_review(ticket, "PASS", self._head(wt))
        self.assertEqual(self._cli(["land-ticket", "42", str(ticket)]).exit_code, 0)

    def test_rule_without_a_check_added_after_a_landing_does_not_block_close_wave(self) -> None:
        self._landed(621)
        self._write_rules(rules_doc("- R7 [must] Added later"))
        result = self._cli(["close-wave", "42", "621"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertEqual(self._json(result)["closed"], [621])

    def test_rule_with_a_check_added_after_a_landing_does_not_block_close_wave(self) -> None:
        self._landed(622)
        self._write_rules(rules_doc("- R7 [must] Added later | check: test -e nothing.txt"))
        result = self._cli(["close-wave", "42", "622"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertEqual(self._json(result)["closed"], [622])

    def test_a_landed_ticket_closes_against_its_historical_rule_and_brief(self) -> None:
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        self.tracker.add(make_issue(626, ["ticket", "in-progress"], issue_body(touches="src/**")))
        wt = self._ticket(626, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "626"]).exit_code, 0)
        self._write_review(626, "PASS", self._head(wt), "Rules: R3 ok")
        self.assertEqual(self._cli(["land-ticket", "42", "626"]).exit_code, 0)

        self.tracker.issues[626]["body"] += "- [ ] New requirement\n"
        self._write_rules(rules_doc("- R3 [must] New rule | check: test -e src/a.py"))
        self.assertEqual(self._json(self._cli(["resume", "--parent", "42"]))["tickets"][0]["action"], "close")
        result = self._cli(["close-wave", "42", "626"])
        self.assertEqual(result.exit_code, 0, result.stdout)
        self.assertEqual(self._json(result)["closed"], [626])

    def test_rule_added_between_gate_and_land_still_refuses_the_land(self) -> None:
        wt = self._ready(623)
        self._write_rules(rules_doc("- R7 [must] Added later"))
        self._write_review(623, "PASS", self._head(wt), "Rules: none")
        out = self._json(self._cli(["land-ticket", "42", "623"]))
        self.assertEqual(out["status"], "refused")
        self.assertTrue(any("does not list required rule R7" in p for p in out["problems"]), out["problems"])
        self.assertNotIn("src/a.py", self._spec_files())

    def test_checks_record_without_a_rules_list_keeps_every_applying_rule(self) -> None:
        self._landed(624)
        path = bong_common.checks_evidence_path(self.repo, 624)
        record = json.loads(path.read_text(encoding="utf-8"))
        for key in ("rules", "rule_definitions", "review_context"):
            del record[key]
        path.write_text(json.dumps(record), encoding="utf-8")
        self._write_review(624, "PASS", record["head_sha"])
        self._write_rules(rules_doc("- R7 [must] Added later"))
        out = self._json(self._cli(["close-wave", "42", "624"]))
        self.assertEqual(out["closed"], [])
        self.assertIn("does not list required rule R7", out["skipped"][0]["reason"])

    def test_rule_in_force_at_the_gate_with_a_fail_on_the_review_still_refuses_the_close(self) -> None:
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        self.tracker.add(make_issue(625, ["ticket", "in-progress"], issue_body(touches="src/**")))
        wt = self._ticket(625, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "625"]).exit_code, 0)
        self._write_review(625, "PASS", self._head(wt), "Rules: R3 ok")
        self.assertEqual(self._cli(["land-ticket", "42", "625"]).exit_code, 0)
        self._write_rules(rules_doc("- R4 [must] Replaced the old rule"))
        self._write_review(625, "PASS", self._head(wt), "Rules: R3 fail")
        result = self._cli(["close-wave", "42", "625"])
        out = self._json(result)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(out["closed"], [])
        self.assertIn("marks rule R3 as fail", out["skipped"][0]["reason"])


class TestNamedParent(FlowRepoTestCase):
    """An issue that names a parent is started, gated, landed and closed only under that parent."""

    REASON = "ticket #7 belongs to spec #1, not #2"

    def _issue(self, parent: int | None = 1) -> None:
        self.tracker.add(
            make_issue(7, ["ticket", "ready-for-agent"], issue_body(touches="src/**", parent=parent), parent=parent)
        )
        bong_worktree.prepare_spec("2", "main", ".bong/config.json", self.repo)

    def test_start_refuses_a_ticket_that_names_another_parent(self) -> None:
        self._issue()
        result = self._cli(["start-ticket", "2", "7"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["reason"]), ("fail", self.REASON))
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-7").exists())
        self.assertEqual(self.tracker.state_calls, [])

    def test_gate_refuses_with_stage_wrong_parent_and_records_no_failure(self) -> None:
        self._issue()
        self.assertEqual(self._cli(["start-ticket", "1", "7"]).exit_code, 0)
        self._ticket(7, "src/a.py")
        out = self._json(self._cli(["gate-ticket", "2", "7"]))
        self.assertEqual((out["status"], out["stage"], out["reason"]), ("fail", "wrong-parent", self.REASON))
        self.assertNotIn("failure", out)
        self.assertNotIn("7", self._state_file().get("tickets", {}))
        self.assertEqual(self.tracker.state_calls, [(7, "in-progress")])

    def test_land_and_close_wave_refuse_a_ticket_that_names_another_parent(self) -> None:
        self._issue()
        self.assertEqual(self._cli(["start-ticket", "1", "7"]).exit_code, 0)
        wt = self._ticket(7, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "1", "7"]).exit_code, 0)
        self._write_review(7, "PASS", self._head(wt))
        out = self._json(self._cli(["land-ticket", "2", "7"]))
        self.assertEqual((out["status"], out["problems"]), ("refused", [self.REASON]))
        self.assertNotIn("src/a.py", self._git(self.repo, "ls-tree", "-r", "--name-only", "bong/spec-1").splitlines())
        result = self._cli(["close-wave", "2", "7"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["closed"], out["skipped"]), ([], [{"ticket": 7, "reason": self.REASON}]))
        self.assertEqual(self.tracker.closed, [])

    def test_close_wave_passes_its_parent_to_ticket_close(self) -> None:
        self._land_ready(641)
        self.assertEqual(self._cli(["land-ticket", "42", "641"]).exit_code, 0)
        self.assertEqual(self._cli(["close-wave", "42", "641"]).exit_code, 0)
        self.assertEqual(self.tracker.close_parents, [42])

    def test_a_ticket_that_names_no_parent_starts_under_any_parent(self) -> None:
        self.tracker.add(
            make_issue(8, ["ticket", "ready-for-agent"], issue_body(touches="src/**", parent=None), parent=None)
        )
        out = self._json(self._cli(["start-ticket", "2", "8"]))
        self.assertEqual(out["status"], "ok")


class TestLandedBranch(FlowRepoTestCase):
    """A ticket that land-ticket merged into its spec branch is landed: resume closes it or asks; gate never reruns."""

    NOTE = (
        "landed, but its evidence files are missing or invalid, and a landed ticket cannot be gated again; "
        "ticket-close --verified --no-evidence refuses until the user approves the decision it names: open it, "
        "ask the user, record the answer, then rerun the close"
    )

    def _landed(self, ticket: int) -> Path:
        self.tracker.add(make_issue(ticket, ["ticket", "in-progress"], issue_body(touches="src/**")))
        wt = self._ticket(ticket, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", str(ticket)]).exit_code, 0)
        self._write_review(ticket, "PASS", self._head(wt))
        self.assertEqual(self._cli(["land-ticket", "42", str(ticket)]).exit_code, 0)
        return wt

    def _row(self, number: int) -> dict[str, Any]:
        return {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[number]

    def _assert_human_and_gate_stage_landed(self, ticket: int) -> None:
        row = self._row(ticket)
        self.assertEqual((row["action"], row.get("note")), ("human", self.NOTE))
        out = self._json(self._cli(["gate-ticket", "42", str(ticket)]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "landed"))
        self.assertEqual(
            out["reason"], f"ticket #{ticket} is already merged into bong/spec-42; close it with close-wave"
        )
        self.assertNotIn(str(ticket), self._state_file().get("tickets", {}))

    def test_landed_ticket_with_valid_evidence_is_closed_by_resume_without_a_note(self) -> None:
        self._landed(631)
        row = self._row(631)
        self.assertEqual(row["action"], "close")
        self.assertNotIn("note", row)

    def test_landed_ticket_whose_checks_were_overwritten_is_human_not_gate(self) -> None:
        self._landed(632)
        bong_worktree.run_checks(42, 632, self.repo, config_path=".bong/config.json")
        self._assert_human_and_gate_stage_landed(632)

    def test_landed_ticket_whose_checks_were_deleted_is_human_not_gate(self) -> None:
        self._landed(633)
        bong_common.checks_evidence_path(self.repo, 633).unlink()
        self._assert_human_and_gate_stage_landed(633)

    def test_ticket_with_no_work_yet_stays_dispatched_and_gate_says_no_commits(self) -> None:
        self.tracker.add(make_issue(634, ["ticket", "ready-for-agent"], issue_body(touches="src/**")))
        self.assertEqual(self._cli(["start-ticket", "42", "634"]).exit_code, 0)
        self._landed(635)
        row = self._row(634)
        self.assertEqual((row["action"], "note" in row), ("dispatch", False))
        out = self._json(self._cli(["gate-ticket", "42", "634"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "no-commits"))
        self.assertEqual(self._state_file()["tickets"]["634"]["consecutive_failures"], 1)


class TestHardeningStep5(FlowRepoTestCase):
    def test_resume_dispatches_in_progress_ticket_with_failed_gate_checks_at_head(self) -> None:
        self.tracker.add(make_issue(701, ["ticket", "in-progress"], issue_body(touches="src/**")))
        self._write_checks({"test": FAIL_CMD})
        wt = self._ticket(701, "src/a.py")
        gate = self._json(self._cli(["gate-ticket", "42", "701"]))
        self.assertEqual((gate["status"], gate["stage"]), ("fail", "checks"))

        resumed = self._json(self._cli(["resume", "--parent", "42"]))
        self.assertEqual(resumed["tickets"][0]["action"], "dispatch")

        # After a new commit, resume sends it back to gate.
        self._commit(wt, "src/a.py", "a = 2\n", "fix")
        resumed2 = self._json(self._cli(["resume", "--parent", "42"]))
        self.assertEqual(resumed2["tickets"][0]["action"], "gate")

    def test_close_wave_fails_fast_when_spec_worktree_is_already_dirty(self) -> None:
        self._land_ready(702)
        self.assertEqual(self._cli(["land-ticket", "42", "702"]).exit_code, 0)
        spec_wt = (self.repo / ".bong" / "worktrees" / "spec-42").resolve()
        (spec_wt / "scratch.txt").write_text("wip\n", encoding="utf-8")
        with mock.patch.object(bong_worktree, "run_checks") as spy:
            result = self._cli(["close-wave", "42", "702"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(self._json(result)["stage"], "spec-dirty")
        spy.assert_not_called()

    def test_close_wave_runs_bound_must_rule_check_on_merged_spec_branch(self) -> None:
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        self.tracker.add(make_issue(703, ["ticket", "in-progress"], issue_body(touches="src/**")))
        wt = self._ticket(703, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "703"]).exit_code, 0)
        self._write_review(703, "PASS", self._head(wt), "Rules: R3 ok")
        self.assertEqual(self._cli(["land-ticket", "42", "703"]).exit_code, 0)

        spec_wt = (self.repo / ".bong" / "worktrees" / "spec-42").resolve()
        self._commit(spec_wt, "forbidden.txt", "oops\n", "direct spec fix breaking R3")
        result = self._cli(["close-wave", "42", "703"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["stage"], "spec-checks")
        self.assertEqual([item["name"] for item in out["failed"]], ["rule:R3"])
        self.assertEqual(self.tracker.closed, [])

    def test_gate_ticket_reports_label_error_cleanly_without_recording_failure(self) -> None:
        self.tracker.add(make_issue(704, ["ticket", "in-progress"], issue_body(touches="src/**")))
        self._ticket(704, "src/a.py")
        self.tracker.state_error = RuntimeError("gh edit failed")
        result = self._cli(["gate-ticket", "42", "704"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual((out["status"], out["stage"]), ("fail", "label"))
        self.assertIn("gh edit failed", out["error"])
        self.assertNotIn("704", self._state_file().get("tickets", {}))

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
        body = "```markdown\n- Verification: echo fake\n- [ ] Fake box\n```\n- Verification: pytest\n- [ ] Real box\n"
        self.assertEqual(bong_flow.parse_verification(body), "pytest")
        self.assertEqual(bong_flow.parse_acceptance_criteria(body), ["Real box"])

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

        out = self._json(self._cli(["preflight", "--need", "2"]))
        self.assertEqual(out["status"], "ok")
        for expected in (
            "docs/principles.md is not committed",
            "docs/design.md is not committed",
            ".bong/refs is not committed",
            "remote.branch is empty",
        ):
            self.assertTrue(any(expected in w for w in out["warnings"]), out["warnings"])

    def test_gate_non_worker_stages_do_not_record_worker_failures(self) -> None:
        # 1. Missing worktree
        self.tracker.add(make_issue(711, ["ticket", "in-progress"], issue_body(touches="src/**")))
        out = self._json(self._cli(["gate-ticket", "42", "711"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "worktree"))
        self.assertNotIn("failure", out)

        # 2. Detached worktree
        self.tracker.add(make_issue(712, ["ticket", "in-progress"], issue_body(touches="src/**")))
        wt = self._ticket(712, "src/a.py")
        self._git(wt, "checkout", "--detach")
        self._commit(wt, "src/b.py", "b = 2\n", "detached")
        out = self._json(self._cli(["gate-ticket", "42", "712"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "worktree"))
        self.assertNotIn("failure", out)

        # 3. Empty issue Touches
        self.tracker.add(make_issue(713, ["ticket", "in-progress"], "Parent: #42\n\nNo touches here.\n"))
        self._ticket(713, "src/a.py")
        out = self._json(self._cli(["gate-ticket", "42", "713"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "touches"))
        self.assertNotIn("failure", out)

        # 4. Broken docs/rules.md
        self._write_rules(rules_doc("- R3 [must] One", "- R3 [must] Two"))
        self.tracker.add(make_issue(714, ["ticket", "in-progress"], issue_body(touches="src/**")))
        self._ticket(714, "src/a.py")
        out = self._json(self._cli(["gate-ticket", "42", "714"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "rules"))
        self.assertNotIn("failure", out)
        self._write_rules(rules_doc())

        # 5. Every configured check is none and ticket has no Verification
        self._write_checks({"lint": "none", "test": "none"})
        self.tracker.add(make_issue(715, ["ticket", "in-progress"], issue_body(verification="none")))
        self._ticket(715, "src/a.py")
        out = self._json(self._cli(["gate-ticket", "42", "715"]))
        self.assertEqual((out["status"], out["stage"]), ("fail", "checks"))
        self.assertEqual(out["reason"], bong_flow.GATE_NO_RUN_REASON)
        self.assertNotIn("failure", out)

        tickets_state = self._state_file().get("tickets", {})
        for tid in ("711", "712", "713", "714", "715"):
            self.assertNotIn(tid, tickets_state)

    def test_resume_waits_on_blocked_needs_human_ticket_and_surfaces_when_unblocked(self) -> None:
        blocker = make_issue(720, ["ticket", "in-progress"], issue_body(touches="src/a/**"))
        human_body = issue_body(touches="src/b/**").replace("Blocked by: none", "Blocked by: #720")
        human = make_issue(721, ["ticket", "needs-human"], human_body)
        self.tracker.add(blocker, human)
        rows = {row["number"]: row for row in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}
        self.assertEqual(rows[721]["action"], "wait")

        blocker["state"] = "CLOSED"
        rows = {row["number"]: row for row in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}
        self.assertEqual(rows[721]["action"], "human")

    def test_close_wave_forwards_custom_config_path_to_ticket_close(self) -> None:
        custom_cfg = ".bong/custom-config.json"
        (self.repo / custom_cfg).write_text(config_text(PASS_CMD), encoding="utf-8")
        self.tracker.add(make_issue(730, ["ticket", "in-progress"], issue_body(touches="src/**")))
        self._ticket(730, "src/a.py")
        gate = self._json(self._cli(["--config", custom_cfg, "gate-ticket", "42", "730"]))
        self.assertEqual(gate["status"], "pass")
        self._write_review(730, "PASS", gate["head_sha"])
        land = self._json(self._cli(["--config", custom_cfg, "land-ticket", "42", "730"]))
        self.assertEqual(land["status"], "merged")
        closed = self._cli(["--config", custom_cfg, "close-wave", "42", "730"])
        self.assertEqual(closed.exit_code, 0, closed.stderr)
        self.assertEqual(self.tracker.close_config_paths, [custom_cfg])


class TestCli(unittest.TestCase):
    def test_help_exits_zero_through_run_cli(self) -> None:
        self.assertEqual(run_cli(bong_flow, ["--help"]).exit_code, 0)

    def test_script_help_exits_zero_as_a_program(self) -> None:
        script = helpers.SCRIPTS_DIR / "bong_flow.py"
        proc = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("preflight", proc.stdout)


class TestStartTicketFailureCap(FlowRepoTestCase):
    """escalation.md Human escalation: start-ticket refuses past the cap until the user's answer is recorded."""

    def setUp(self) -> None:
        super().setUp()
        self.config = bong_common.load_config(".bong/config.json", repo_root=self.repo)
        self.tracker.add(make_issue(301, ["ticket", "ready-for-agent"], issue_body()))

    def fail(self, count: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for i in range(count):
            out = bong_herdr.record_failure(self.config, "301", f"checks: fail {i}", repo_root=self.repo)
        return out

    def decide(self, decision: dict[str, Any], answer: str) -> None:
        opened = self._json(self._cli(
            ["decision-open", "42", decision["key"], decision["revision"], "--question", decision["question"]]
        ))
        answered = self._cli([
            "decision-answer", "42", decision["key"], decision["revision"],
            "--id", opened["decision"]["id"], "--answer", answer,
        ])
        self.assertEqual(answered.exit_code, 0, answered.stderr)

    def start(self) -> tuple[int, dict[str, Any]]:
        result = self._cli(["start-ticket", "42", "301"])
        return result.exit_code, self._json(result)

    def test_refused_at_the_cap_before_any_write(self) -> None:
        decision = self.fail(4)["decision"]
        code, out = self.start()
        self.assertEqual((code, out["status"], out["stage"]), (1, "fail", "human-decision"))
        self.assertEqual(out["decision"], decision)
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-301").exists())
        self.assertEqual(self.tracker.state_calls, [])

    def test_release_with_a_recorded_approval_starts(self) -> None:
        self.decide(self.fail(4)["decision"], "approve")
        code, out = self.start()
        self.assertEqual((code, out["status"]), (0, "ok"), out)

    def test_abandon_rejection_keeps_refusing(self) -> None:
        self.decide(self.fail(4)["decision"], "reject")
        self.assertEqual(self.start()[1]["stage"], "human-decision")

    def test_retry_reset_needs_the_approval_then_starts(self) -> None:
        decision = self.fail(4)["decision"]
        refused = run_cli(bong_herdr, ["reset-failures", "301"])
        self.assertEqual(refused.exit_code, 1)
        self.assertEqual(json.loads(refused.stderr)["status"], "human_decision_required")
        self.decide(decision, "approve")
        self.assertEqual(run_cli(bong_herdr, ["reset-failures", "301"]).exit_code, 0)
        self.assertEqual(self.start()[1]["status"], "ok")

    def test_resume_row_carries_the_decision_at_the_cap(self) -> None:
        decision = self.fail(4)["decision"]
        [row] = [r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"] if r["number"] == 301]
        self.assertEqual(row["decision"], {**decision, "approved": False})
        self.decide(decision, "approve")
        [row] = [r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"] if r["number"] == 301]
        self.assertTrue(row["decision"]["approved"])

    def test_below_the_cap_starts(self) -> None:
        self.assertNotIn("decision", self.fail(3))
        self.assertEqual(self.start()[1]["status"], "ok")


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

    def test_the_example_in_learn_md_is_a_valid_lesson(self) -> None:
        text = LEARN_REFERENCE.read_text(encoding="utf-8")
        start = text.index("```markdown\n") + len("```markdown\n")
        example = text[start:text.index("```", start)]
        parsed = bong_flow.parse_lesson("example", example, "example.md")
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

    def _start(self, ticket: int, touches: str = "src/**", state: str = "ready-for-agent") -> dict[str, Any]:
        if ticket not in self.tracker.issues:
            body = issue_body(touches=touches, verification=PASS_CMD)
            self.tracker.add(make_issue(ticket, ["ticket", state], body))
        result = self._cli(["start-ticket", "42", str(ticket)])
        self.assertEqual(result.exit_code, 0, result.stdout + result.stderr)
        return self._json(result)


class TestLearningsCommand(LessonRepoTestCase):
    def test_lists_matching_lessons_newest_first(self) -> None:
        self._main_lesson("api-a", lesson_doc("Api older", "src/api/**", updated="2026-11-01"))
        self._main_lesson("api-b", lesson_doc("Api newer", "src/api/**", updated="2026-12-05"))
        self._main_lesson("docs", lesson_doc("Docs only", "docs/**"))
        self._main_lesson("old", lesson_doc("Retired api", "src/api/**", status="stale", updated="2026-12-08"))
        out = self._json(self._cli(["learnings", "--touches", "src/api/users.py"]))
        self.assertEqual([lesson["slug"] for lesson in out["learnings"]], ["api-b", "api-a", "old"])
        self.assertEqual(out["learnings"][2]["status"], "stale")
        self.assertEqual(self._json(self._cli(["learnings"]))["count"], 4)
        self.assertEqual(self._json(self._cli(["learnings", "--touches", "lib/**"]))["learnings"], [])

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


class TestStartTicketLearnings(LessonRepoTestCase):
    def test_no_matching_lesson_gives_an_empty_list(self) -> None:
        self._main_lesson("docs", lesson_doc("Docs only", "docs/**"))
        out = self._start(801, "src/**")
        self.assertEqual(out["learnings"], [])
        self.assertNotIn("learnings_warnings", out)

    def test_at_most_three_active_lessons_newest_first(self) -> None:
        for day in range(1, 6):
            self._main_lesson(f"l{day}", lesson_doc(f"Lesson {day}", "src/**", updated=f"2026-12-0{day}"))
        self._main_lesson("stale", lesson_doc("Stale one", "src/**", status="stale", updated="2026-12-09"))
        out = self._start(802, "src/auth/**")
        self.assertEqual([lesson["slug"] for lesson in out["learnings"]], ["l5", "l4", "l3"])
        first = out["learnings"][0]
        self.assertEqual(first["title"], "Lesson 5")
        self.assertEqual(first["fix"], "Freeze time with a fixture.")
        self.assertNotIn("status", first)

    def test_a_lesson_committed_on_the_spec_branch_reaches_the_next_ticket(self) -> None:
        self.assertEqual(self._start(803)["learnings"], [])
        self._spec_lesson("mock-the-clock", lesson_doc())
        self._main_lesson("merged-earlier", lesson_doc("From a merged spec", updated="2026-11-01"))
        self.tracker.issues[803]["state"] = "CLOSED"
        out = self._start(804)
        self.assertEqual([lesson["slug"] for lesson in out["learnings"]], ["mock-the-clock", "merged-earlier"])
        self.assertEqual(out["learnings"][0]["path"], "bong/spec-42:docs/learnings/mock-the-clock.md")

    def test_a_lesson_marked_stale_on_the_spec_branch_is_not_returned(self) -> None:
        self._main_lesson("shared", lesson_doc("Shared lesson"))
        self._spec_lesson("shared", lesson_doc("Shared lesson", status="stale"))
        self.assertEqual(self._start(805)["learnings"], [])

    def test_a_malformed_lesson_is_skipped_with_a_warning(self) -> None:
        self._main_lesson("good", lesson_doc())
        self._spec_lesson("broken", "# Broken\n\n- applies: src/**\n")
        out = self._start(806)
        self.assertEqual(out["status"], "ok")
        self.assertEqual([lesson["slug"] for lesson in out["learnings"]], ["good"])
        self.assertEqual(len(out["learnings_warnings"]), 1)
        self.assertIn("bong/spec-42:docs/learnings/broken.md", out["learnings_warnings"][0])

    def test_adding_a_lesson_changes_no_review_context_or_brief_record(self) -> None:
        self._start(807)
        wt = self._ticket(807, "src/a.py")
        first = self._json(self._cli(["gate-ticket", "42", "807"]))
        self.assertEqual(first["status"], "pass", first)
        self._write_review(807, "PASS", self._head(wt))
        brief = self._state_file()["briefs"]["807"]

        self._spec_lesson("mock-the-clock", lesson_doc())
        rerun = self._start(807)
        self.assertEqual([lesson["slug"] for lesson in rerun["learnings"]], ["mock-the-clock"])
        self.assertEqual(self._state_file()["briefs"]["807"], brief)
        second = self._json(self._cli(["gate-ticket", "42", "807"]))
        self.assertEqual(second["status"], "pass", second)
        self.assertEqual(second["review_context"], first["review_context"])
        landed = self._cli(["land-ticket", "42", "807"])
        self.assertEqual(self._json(landed)["status"], "merged", landed.stdout)


class TestCloseWaveLessonCandidates(LessonRepoTestCase):
    def _config(self) -> dict[str, Any]:
        return json.loads(config_text(PASS_CMD))

    def _land(self, ticket: int, rel: str) -> None:
        self._land_ready(ticket, rel)
        self.assertEqual(self._cli(["land-ticket", "42", str(ticket)]).exit_code, 0)

    def test_a_wave_that_passed_first_time_names_no_candidate(self) -> None:
        self._land(901, "src/a.py")
        self._land(902, "src/b.py")
        out = self._json(self._cli(["close-wave", "42", "901", "902"]))
        self.assertEqual(out["status"], "ok", out)
        self.assertEqual(out["lesson_candidates"], [])

    def test_failed_and_blocked_tickets_are_named_with_their_reasons(self) -> None:
        self._land(903, "src/a.py")
        self._land(904, "src/b.py")
        self._land(905, "src/c.py")
        bong_herdr.record_failure(self._config(), "903", "checks: failed check(s): test", repo_root=self.repo)
        bong_herdr.record_failure(self._config(), "904", "review: token expiry untested", repo_root=self.repo)
        out = self._json(self._cli(["close-wave", "42", "903", "904", "905"]))
        self.assertEqual(out["status"], "ok", out)
        self.assertEqual(
            out["lesson_candidates"],
            [
                {"ticket": 903, "failures": 1, "blocked_review": False, "reasons": ["checks: failed check(s): test"]},
                {"ticket": 904, "failures": 1, "blocked_review": True, "reasons": ["review: token expiry untested"]},
            ],
        )
        self.assertEqual(self._state_file().get("lesson_evidence"), {})

    def test_a_human_retry_reset_keeps_the_candidate(self) -> None:
        self._land(906, "src/a.py")
        bong_herdr.record_failure(self._config(), "906", "checks: failed check(s): test", repo_root=self.repo)
        bong_herdr.reset_failures("906", repo_root=self.repo)
        out = self._json(self._cli(["close-wave", "42", "906"]))
        self.assertEqual([item["ticket"] for item in out["lesson_candidates"]], [906])

    def test_a_skipped_ticket_is_not_named_and_keeps_its_evidence(self) -> None:
        self._land(907, "src/a.py")
        self._ready(908, "src/b.py")
        bong_herdr.record_failure(self._config(), "908", "checks: failed check(s): test", repo_root=self.repo)
        out = self._json(self._cli(["close-wave", "42", "907", "908"]))
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["lesson_candidates"], [])
        self.assertIn("908", self._state_file()["lesson_evidence"])

    def test_a_failed_spec_check_names_no_candidate(self) -> None:
        self._land(909, "src/a.py")
        bong_herdr.record_failure(self._config(), "909", "checks: failed check(s): test", repo_root=self.repo)
        (self.repo / ".bong" / "config.json").write_text(config_text(FAIL_CMD), encoding="utf-8")
        out = self._json(self._cli(["close-wave", "42", "909"]))
        self.assertEqual(out["status"], "fail")
        self.assertNotIn("lesson_candidates", out)
        self.assertIn("909", self._state_file()["lesson_evidence"])


class TestReviewDepth(FlowRepoTestCase):
    """Review depth: declared on the issue, raised by config review.deep_paths, bound into review_context and
    enforced by land-ticket, close-wave and ticket-close --verified through the review's Lenses line."""

    @staticmethod
    def _body(depth: str | None, touches: str = "src/**") -> str:
        body = issue_body(touches=touches, verification=PASS_CMD)
        return body if depth is None else body + f"- Review depth: {depth}\n"

    def _issue(self, ticket: int, depth: str | None, touches: str = "src/**") -> None:
        self.tracker.add(make_issue(ticket, ["ticket", "ready-for-agent"], self._body(depth, touches)))

    def _set_depth(self, ticket: int, depth: str | None) -> None:
        self.tracker.issues[ticket]["body"] = self._body(depth)

    def _set_floor(self, deep_paths: list[dict[str, Any]]) -> None:
        path = self.repo / ".bong" / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        config["review"] = {"deep_paths": deep_paths}
        path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    def _deep_review(
        self, ticket: int, verdict: str, head: str, lenses: str | None, rules: str = "Rules: none"
    ) -> None:
        self._write_review(ticket, verdict, head, rules)
        path = self.repo / ".bong" / "handoffs" / f"ticket-{ticket}-review.md"
        extra = "" if lenses is None else f"{lenses}\n"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("Evidence:\n", extra + "Evidence:\n") + "\nBlockers: none\n", encoding="utf-8")

    def _start(self, ticket: int, *extra: str) -> dict[str, Any]:
        return self._json(self._cli(["start-ticket", "42", str(ticket), *extra]))

    def _gated(self, ticket: int, depth: str | None, touches: str = "src/**", rel: str = "src/a.py") -> Path:
        self._issue(ticket, depth, touches)
        self.assertEqual(self._start(ticket)["status"], "ok")
        wt = self._ticket(ticket, rel)
        gate = self._json(self._cli(["gate-ticket", "42", str(ticket)]))
        self.assertEqual(gate["status"], "pass", gate)
        return wt

    def _land(self, ticket: int) -> dict[str, Any]:
        return self._json(self._cli(["land-ticket", "42", str(ticket)]))

    def _row(self, ticket: int) -> dict[str, Any]:
        return {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[ticket]

    def _assert_refused_despite_lenses(self, ticket: int, fragment: str, rel: str = "src/a.py") -> list[str]:
        """land-ticket refuses for the named problem, finds no fault with the lenses and merges nothing."""
        out = self._land(ticket)
        self.assertEqual(out["status"], "refused", out)
        problems = out["problems"]
        self.assertTrue(any(fragment in p for p in problems), problems)
        self.assertFalse(any("lens" in p.lower() for p in problems), problems)
        self.assertNotIn(rel, self._spec_files())
        return problems

    def test_a_ticket_without_the_field_is_standard_and_keeps_its_old_review_context(self) -> None:
        self._issue(701, None)
        start = self._start(701)
        self.assertEqual((start["review_depth"], start["review_lenses"]), ("standard", []))
        self.assertNotIn("review", self._state_file()["briefs"]["701"])
        wt = self._ticket(701)
        gate = self._json(self._cli(["gate-ticket", "42", "701"]))
        self.assertEqual((gate["review_depth"], gate["review_lenses"]), ("standard", []))
        issue = self.tracker.issues[701]
        self.assertEqual(gate["review_context"], bong_flow._gate_fields(701, bong_flow._issue_brief(issue, json.loads((self.repo / ".bong/config.json").read_text())), [], self.repo)["review_context"])
        self._write_review(701, "PASS", self._head(wt))
        self.assertEqual(self._land(701)["status"], "merged")

    def test_deep_ticket_returns_its_lenses_and_binds_them_into_the_gate(self) -> None:
        self._issue(702, "deep (data, security)")
        start = self._start(702)
        self.assertEqual((start["review_depth"], start["review_lenses"]), ("deep", ["security", "data"]))
        self._ticket(702)
        gate = self._json(self._cli(["gate-ticket", "42", "702"]))
        self.assertEqual((gate["review_depth"], gate["review_lenses"]), ("deep", ["security", "data"]))
        self.assertEqual(self._checks_record(702)["brief"]["review"], {"depth": "deep", "lenses": ["security", "data"]})
        row = {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[702]
        self.assertEqual((row["action"], row["review_lenses"]), ("review", ["security", "data"]))

    def test_land_refuses_an_incomplete_deep_review_and_merges_a_complete_one(self) -> None:
        wt = self._gated(703, "deep (security, data)")
        head = self._head(wt)
        for lenses, fragment in (
            (None, "line right after the header"),
            ("Lenses: security ok", "does not list required lens data"),
            ("Lenses: security ok, data fail", "marks lens data as fail"),
        ):
            with self.subTest(lenses=lenses):
                self._deep_review(703, "PASS", head, lenses)
                self.assertEqual(self._row(703)["action"], "review")
                out = self._land(703)
                self.assertEqual(out["status"], "refused")
                self.assertTrue(any(fragment in p for p in out["problems"]), out["problems"])
                self.assertNotIn("src/a.py", self._spec_files())
        self._deep_review(703, "PASS", head, "Lenses: security ok, data ok")
        self.assertEqual(self._row(703)["action"], "land")
        self.assertEqual(self._land(703)["status"], "merged")

    def test_changing_depth_after_the_gate_invalidates_that_gate_and_its_review(self) -> None:
        wt = self._gated(704, None)
        self._write_review(704, "PASS", self._head(wt))
        first = self._checks_record(704)["review_context"]
        self._set_depth(704, "deep (data)")
        self.assertEqual(self._land(704)["status"], "refused")
        self.assertEqual(self._start(704, "--refresh")["status"], "ok")
        out = self._land(704)
        self.assertIn("checks ran under another ticket brief; rerun gate-ticket", out["problems"])
        second = self._json(self._cli(["gate-ticket", "42", "704"]))
        self.assertNotEqual(first, second["review_context"])
        out = self._land(704)
        self.assertEqual(out["status"], "refused")
        self.assertTrue(any("needs a fresh review" in p for p in out["problems"]), out["problems"])
        self._deep_review(704, "PASS", self._head(wt), "Lenses: data ok")
        self.assertEqual(self._land(704)["status"], "merged")

    def test_refresh_cannot_lower_the_depth_without_the_users_recorded_approval(self) -> None:
        wt = self._gated(705, "deep (security, data)")
        first = self._checks_record(705)["review_context"]
        self._deep_review(705, "PASS", self._head(wt), "Lenses: security ok, data ok")
        self._set_depth(705, "deep (security)")
        changed = self._json(self._cli(["gate-ticket", "42", "705"]))
        self.assertEqual(changed["stage"], "ticket-changed")
        self.assertEqual(changed["changed_fields"], ["body", "review"])
        refused = self._start(705, "--refresh")
        self.assertEqual((refused["status"], refused["stage"]), ("fail", "review-depth"))
        self.assertIn("dropping data", refused["reason"])
        decision = refused["decision"]
        self.assertEqual(
            (decision["key"], decision["revision"]), ("review-depth-705", "lenses-security+data-to-security")
        )
        self.assertEqual(self._state_file()["briefs"]["705"]["review"]["lenses"], ["security", "data"])

        opened = self._json(self._cli(
            ["decision-open", "42", decision["key"], decision["revision"], "--question", decision["question"]]
        ))
        self.assertEqual(self._start(705, "--refresh")["stage"], "review-depth")
        self._cli(["decision-answer", "42", decision["key"], decision["revision"],
                   "--id", opened["decision"]["id"], "--answer", "approve"])
        accepted = self._start(705, "--refresh")
        self.assertEqual((accepted["status"], accepted["review_lenses"]), ("ok", ["security"]))
        self.assertEqual(self._state_file()["briefs"]["705"]["review"]["lenses"], ["security"])
        out = self._land(705)
        self.assertIn("checks ran under another ticket brief; rerun gate-ticket", out["problems"])
        second = self._json(self._cli(["gate-ticket", "42", "705"]))
        self.assertNotEqual(first, second["review_context"])
        self.assertTrue(any("needs a fresh review" in p for p in self._land(705)["problems"]))

    def test_refresh_may_raise_the_depth_without_approval(self) -> None:
        self._gated(706, "deep (api)")
        self._set_depth(706, "deep (api, money)")
        out = self._start(706, "--refresh")
        self.assertEqual((out["status"], out["review_lenses"]), ("ok", ["api", "money"]))

    def test_config_floor_raises_depth_and_adds_lenses_but_never_lowers(self) -> None:
        self._set_floor([{"paths": ["src/db/**"], "lenses": ["data"]}])
        for ticket, depth, touches, expected in (
            (707, None, "src/ui/**", []),
            (708, None, "src/db/**", ["data"]),
            (709, "standard", "src/db/**", ["data"]),
            (710, "deep (security)", "src/db/m.sql", ["security", "data"]),
            (711, "deep (data, api)", "src/ui/**", ["data", "api"]),
        ):
            with self.subTest(ticket=ticket):
                self._issue(ticket, depth, touches)
                out = self._start(ticket)
                self.assertEqual(out["review_lenses"], expected)
                self.assertEqual(out["review_depth"], "deep" if expected else "standard")
                self.tracker.issues[ticket]["state"] = "CLOSED"

    def test_removing_the_floor_after_start_is_a_lowering(self) -> None:
        self._set_floor([{"paths": ["src/db/**"], "lenses": ["data"]}])
        self._gated(712, None, "src/db/**", "src/db/m.sql")
        self._set_floor([])
        changed = self._json(self._cli(["gate-ticket", "42", "712"]))
        self.assertEqual((changed["stage"], changed["changed_fields"]), ("ticket-changed", ["review"]))
        self.assertEqual(self._start(712, "--refresh")["stage"], "review-depth")

    def test_unreadable_declaration_is_refused_before_any_worktree_is_made(self) -> None:
        self._issue(713, "deep")
        out = self._start(713)
        self.assertEqual((out["status"], out["stage"]), ("fail", "review-depth"))
        self.assertIn("names no lens", out["reason"])
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-713").exists())
        self.assertEqual(self.tracker.state_calls, [])

    def test_close_wave_and_verified_close_apply_the_same_lens_rule(self) -> None:
        wt = self._gated(714, "deep (data)")
        head = self._head(wt)
        self._deep_review(714, "PASS", head, "Lenses: data ok")
        self.assertEqual(self._land(714)["status"], "merged")
        config = json.loads((self.repo / ".bong" / "config.json").read_text(encoding="utf-8"))
        for lenses, fragment in (
            ("Lenses: security ok", "does not list required lens data"),
            ("Lenses: data fail", "marks lens data as fail"),
        ):
            with self.subTest(lenses=lenses):
                self._deep_review(714, "PASS", head, lenses)
                problems = bong_tracker._rule_evidence_problems(config, self.repo, "714", head)
                self.assertTrue(any(fragment in p for p in problems), problems)
                out = self._json(self._cli(["close-wave", "42", "714"]))
                self.assertEqual(out["closed"], [])
                self.assertIn(fragment, out["skipped"][0]["reason"])
        self._deep_review(714, "PASS", head, "Lenses: data ok")
        self.assertEqual(bong_tracker._rule_evidence_problems(config, self.repo, "714", head), [])
        self.assertEqual(self._json(self._cli(["close-wave", "42", "714"]))["closed"], [714])

    def test_legacy_evidence_of_a_landed_deep_ticket_needs_the_live_lenses(self) -> None:
        wt = self._gated(715, "deep (data)")
        head = self._head(wt)
        self._deep_review(715, "PASS", head, "Lenses: data ok")
        self.assertEqual(self._land(715)["status"], "merged")
        path = bong_common.checks_evidence_path(self.repo, 715)
        record = self._checks_record(715)
        for key in ("brief", "rule_definitions", "review_context"):
            del record[key]
        path.write_text(json.dumps(record), encoding="utf-8")
        self._write_review(715, "PASS", head)
        config = json.loads((self.repo / ".bong" / "config.json").read_text(encoding="utf-8"))
        issue = self.tracker.issues[715]
        problems = bong_tracker._rule_evidence_problems(config, self.repo, "715", head, issue)
        self.assertTrue(any("line right after the header" in p for p in problems), problems)
        out = self._json(self._cli(["close-wave", "42", "715"]))
        self.assertEqual(out["closed"], [])
        self.assertIn("line right after the header", out["skipped"][0]["reason"])
        self._deep_review(715, "PASS", head, "Lenses: data ok")
        self.assertEqual(bong_tracker._rule_evidence_problems(config, self.repo, "715", head, issue), [])
        self.assertEqual(self._json(self._cli(["close-wave", "42", "715"]))["closed"], [715])

    # Review depth never bypasses the commit-bound evidence or the scope checks: each review below is PASS
    # with every required lens ok, and land-ticket still refuses it for the ordinary problem.

    def test_complete_deep_review_of_an_older_head_is_refused(self) -> None:
        wt = self._gated(716, "deep (security, data)")
        self._deep_review(716, "PASS", self._head(wt), "Lenses: security ok, data ok")
        self._commit(wt, "src/b.py", "b = 2\n", "commit after the review")
        problems = self._assert_refused_despite_lenses(716, "ticket-716-review.md is stale: Head")
        self.assertTrue(any("ticket-716-checks.json is stale" in p for p in problems), problems)

    def test_complete_deep_review_with_another_context_is_refused(self) -> None:
        wt = self._gated(717, "deep (security, data)")
        self._deep_review(717, "PASS", self._head(wt), "Lenses: security ok, data ok")
        path = self.repo / ".bong" / "handoffs" / "ticket-717-review.md"
        context = self._checks_record(717)["review_context"]
        text = path.read_text(encoding="utf-8")
        self.assertIn(f"Context: {context}\n", text)
        path.write_text(text.replace(f"Context: {context}\n", "Context: 0000000000000000\n"), encoding="utf-8")
        self._assert_refused_despite_lenses(
            717, "needs a fresh review for the gate's brief and mandatory rule definitions"
        )

    def test_complete_deep_review_of_a_branch_outside_its_touches_is_refused(self) -> None:
        self._issue(718, "deep (security, data)")
        self.assertEqual(self._start(718)["status"], "ok")
        wt = self._ticket(718, "src/a.py")
        self._commit(wt, "other/out.txt", "out\n", "stray file")
        bong_worktree.run_checks(
            42, 718, self.repo, config_path=".bong/config.json", gate=True, record_fields=self._gate_fields(718)
        )
        self._deep_review(718, "PASS", self._head(wt), "Lenses: security ok, data ok")
        problems = self._assert_refused_despite_lenses(718, "outside declared Touches (src/**): other/out.txt")
        self.assertEqual(len(problems), 1, problems)

    def test_complete_deep_review_without_gate_written_checks_is_refused(self) -> None:
        wt = self._gated(719, "deep (security, data)")
        self._deep_review(719, "PASS", self._head(wt), "Lenses: security ok, data ok")
        path = bong_common.checks_evidence_path(self.repo, 719)
        record = self._checks_record(719)
        record["gate"] = False
        path.write_text(json.dumps(record), encoding="utf-8")
        with self.subTest(checks="not written by gate-ticket"):
            self._assert_refused_despite_lenses(719, _not_gate_problem(719))
        path.unlink()
        with self.subTest(checks="missing"):
            self._assert_refused_despite_lenses(719, "checks file .bong/handoffs/ticket-719-checks.json is missing")

    def test_complete_deep_review_that_fails_an_applying_must_rule_is_refused(self) -> None:
        self._write_rules(rules_doc(RULE_FORBIDDEN))
        wt = self._gated(720, "deep (security, data)")
        self.assertEqual(self._checks_record(720)["rules"], ["R3"])
        self._deep_review(720, "PASS", self._head(wt), "Lenses: security ok, data ok", "Rules: R3 fail")
        self._assert_refused_despite_lenses(720, "marks rule R3 as fail")

    def test_standard_review_with_a_stray_lenses_line_lands_as_a_standard_review(self) -> None:
        wt = self._gated(721, None)
        self._deep_review(721, "PASS", self._head(wt), "Lenses: data fail")
        self.assertEqual(self._row(721)["action"], "land")
        self.assertEqual(self._land(721)["status"], "merged")
        self.assertIn("src/a.py", self._spec_files())


class TestReviewerPaneAtLand(FlowRepoTestCase):
    """In herdr mode with roles.reviewer set, land-ticket needs a reviewer pane on record for the ticket's review."""

    def _mode(self, mode: str, reviewer: bool = True) -> None:
        config = json.loads(config_text(PASS_CMD))
        config["runtime"]["mode"] = mode
        if not reviewer:
            config["roles"].pop("reviewer")
        (self.repo / ".bong" / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    def _dispatch(self, ticket: int | None, ago: float = 0.0, **fields: Any) -> Path:
        """A dispatch record as spawn reviewer --name reviewer-<T> writes it, timestamped ago seconds back."""
        stamp = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=ago)
        record = {
            "run_id": uuid.uuid4().hex,
            "source": "herdr_spawn",
            "timestamp": stamp.isoformat(),
            "ticket": None if ticket is None else str(ticket),
            "agent": f"reviewer-{ticket}",
            "role": "reviewer",
            "settings_from": "roles.reviewer",
            "start": "confirmed",
            **fields,
        }
        return bong_common.write_dispatch_record(self.repo, record)

    def _land(self, ticket: int) -> dict[str, Any]:
        return self._json(self._cli(["land-ticket", "42", str(ticket)]))

    def _in_review(self, ticket: int) -> Path:
        self.tracker.add(make_issue(ticket, ["ticket", "in-review"], issue_body(touches="src/**")))
        return self._ready(ticket, f"src/t{ticket}.py")

    def _row(self, ticket: int) -> dict[str, Any]:
        return {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[ticket]

    def _assert_needs_pane(self, ticket: int) -> None:
        out = self._land(ticket)
        self.assertEqual(out["status"], "refused", out)
        self.assertTrue(any(f"spawn reviewer-{ticket}" in p for p in out["problems"]), out["problems"])
        self.assertNotIn(f"src/t{ticket}.py", self._spec_files())

    def test_a_review_after_a_reviewer_pane_started_lands(self) -> None:
        self._mode("herdr")
        wt = self._in_review(801)
        self._dispatch(801)
        self._write_review(801, "PASS", self._head(wt))
        self.assertEqual(self._row(801)["action"], "land")
        self.assertEqual(self._land(801)["status"], "merged")

    def test_a_host_review_without_a_reviewer_pane_is_refused_and_resume_sends_it_back_to_review(self) -> None:
        self._mode("herdr")
        wt = self._in_review(802)
        self._write_review(802, "PASS", self._head(wt))
        self._assert_needs_pane(802)
        self.assertEqual(self._row(802)["action"], "review")
        self._dispatch(802)
        self._write_review(802, "PASS", self._head(wt))
        self.assertEqual(self._land(802)["status"], "merged")

    def test_records_that_do_not_show_a_configured_reviewer_pane_before_the_review(self) -> None:
        self._mode("herdr")
        wt = self._in_review(803)
        handoffs = self.repo / ".bong" / "handoffs"
        for label, ticket, ago, fields in (
            ("host subagent", 803, 60, {"source": "host"}),
            ("worker pane", 803, 60, {"role": "worker"}),
            ("fallback pane with roles.worker", 803, 60, {"settings_from": "roles.worker"}),
            ("pane without a ticket (no reviewer-<T> name)", None, 60, {}),
            ("pane of another ticket", 804, 60, {}),
            ("pane started after the review file", 803, -3600, {}),
            ("unreadable timestamp", 803, 60, {"timestamp": "yesterday"}),
        ):
            with self.subTest(label):
                for path in handoffs.glob("*dispatch-*.json"):
                    path.unlink()
                self._write_review(803, "PASS", self._head(wt))
                self._dispatch(ticket, ago, **fields)
                self._assert_needs_pane(803)

    def test_a_reused_pane_started_before_the_last_fix_counts(self) -> None:
        self._mode("herdr")
        wt = self._in_review(805)
        self._dispatch(805, ago=3600)
        self._write_review(805, "BLOCKED", self._head(wt))
        self._commit(wt, "src/t805.py", "a = 2\n", "fix the blocker")
        bong_worktree.run_checks(
            42, 805, self.repo, config_path=".bong/config.json", gate=True, record_fields=self._gate_fields(805)
        )
        self._write_review(805, "PASS", self._head(wt))  # The same pane reviews again: spawn wrote no new record.
        self.assertEqual(self._land(805)["status"], "merged")

    def test_an_unconfirmed_start_counts(self) -> None:
        self._mode("herdr")
        wt = self._in_review(806)
        self._dispatch(806, start="unconfirmed")
        self._write_review(806, "PASS", self._head(wt))
        self.assertEqual(self._land(806)["status"], "merged")

    def test_no_record_is_needed_outside_herdr_mode_or_without_roles_reviewer(self) -> None:
        for ticket, mode, reviewer in ((807, "subagents", True), (808, "single", True), (809, "herdr", False)):
            with self.subTest(mode=mode, reviewer=reviewer):
                self._mode(mode, reviewer)
                wt = self._in_review(ticket)
                self._write_review(ticket, "PASS", self._head(wt))
                self.assertEqual(self._row(ticket)["action"], "land")
                self.assertEqual(self._land(ticket)["status"], "merged")

    def test_a_ticket_landed_before_the_requirement_still_closes(self) -> None:
        wt = self._in_review(810)
        head = self._head(wt)
        self._write_review(810, "PASS", head)
        self.assertEqual(self._land(810)["status"], "merged")  # subagents mode: no record.
        self._mode("herdr")
        config = json.loads((self.repo / ".bong" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(bong_tracker._rule_evidence_problems(config, self.repo, "810", head), [])
        self.assertEqual(self._json(self._cli(["close-wave", "42", "810"]))["closed"], [810])


class TestGateAtTheCap(FlowRepoTestCase):
    """Past the human-escalation point gate-ticket refuses until the user's answer is recorded, so a worker
    attempt made without the decision (a host subagent re-brief no script saw) cannot reach review."""

    def setUp(self) -> None:
        super().setUp()
        self.config = bong_common.load_config(".bong/config.json", repo_root=self.repo)
        self.wt = self._ticket(901)

    def fail(self, count: int, config: dict[str, Any] | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for i in range(count):
            out = bong_herdr.record_failure(config or self.config, "901", f"checks: fail {i}", repo_root=self.repo)
        return out

    def decide(self, decision: dict[str, Any], answer: str) -> None:
        opened = self._json(self._cli(
            ["decision-open", "42", decision["key"], decision["revision"], "--question", decision["question"]]
        ))
        self._cli(["decision-answer", "42", decision["key"], decision["revision"],
                   "--id", opened["decision"]["id"], "--answer", answer])

    def gate(self) -> tuple[int, dict[str, Any]]:
        result = self._cli(["gate-ticket", "42", "901"])
        return result.exit_code, self._json(result)

    def assert_refused(self, decision: dict[str, Any] | None = None) -> dict[str, Any]:
        before = self._state_file()["tickets"]["901"]
        code, out = self.gate()
        self.assertEqual((code, out["status"], out["stage"]), (1, "fail", "human-decision"), out)
        self.assertNotIn("failure", out)
        if decision is not None:
            self.assertEqual(out["decision"], bong_herdr.decision_fields(decision))
        self.assertEqual(self._state_file()["tickets"]["901"], before)  # No failure recorded: same revision.
        return out

    def test_refused_without_a_decision_before_any_check_runs(self) -> None:
        decision = self.fail(4)["decision"]
        out = self.assert_refused(decision)
        self.assertIn("decision-open", out["reason"])
        self.assertFalse(bong_common.checks_evidence_path(self.repo, 901).exists())
        self.assertEqual(self.tracker.state_calls, [])

    def test_retry_after_approval_and_reset_gates(self) -> None:
        decision = self.fail(4)["decision"]
        self.decide(decision, "approve")
        self.assertEqual(run_cli(bong_herdr, ["reset-failures", "901"]).exit_code, 0)
        self.assertEqual(self.gate()[1]["status"], "pass")

    def test_release_approval_gates_until_the_next_failure(self) -> None:
        decision = self.fail(4)["decision"]
        self.decide(decision, "approve")
        self.assertEqual(self.gate()[1]["status"], "pass")
        later = self.fail(1)["decision"]
        self.assert_refused(later)

    def test_abandon_keeps_refusing(self) -> None:
        decision = self.fail(4)["decision"]
        self.decide(decision, "reject")
        self.assert_refused(decision)

    def test_advisor_paths_gate_until_the_human_point(self) -> None:
        advisor = json.loads(json.dumps(self.config))
        advisor["roles"]["advisor"]["enabled"] = True
        (self.repo / ".bong" / "config.json").write_text(json.dumps(advisor), encoding="utf-8")
        self.assertTrue(self.fail(4, advisor)["advisor_required"])
        self.assertEqual(self.gate()[1]["status"], "pass")  # The Advisor is consulted; the worker goes on.

        def consulted(state: dict[str, Any]) -> None:
            state["tickets"]["901"]["advisor_consultations"] = 1

        bong_common.update_state(consulted, repo_root=self.repo)
        self.assertFalse(self.fail(1, advisor)["human_escalation_required"])
        self.assertEqual(self.gate()[1]["status"], "pass")  # One post-Advisor retry is left.
        self.assert_refused(self.fail(1, advisor)["decision"])

        def unanswered(state: dict[str, Any]) -> None:
            state["tickets"]["901"] = {"consecutive_failures": 4, "advisor_consultations": 0,
                                       "post_advisor_failures": 0, "advisor_attempts_unanswered": 2, "history": []}

        bong_common.update_state(unanswered, repo_root=self.repo)
        self.assert_refused()

    def test_below_the_cap_gates(self) -> None:
        self.fail(3)
        self.assertEqual(self.gate()[1]["status"], "pass")


class TestLandAtTheCap(FlowRepoTestCase):
    """Past the human-escalation point land-ticket refuses until the user's answer is recorded, so a PASS review
    of the same commit cannot land the ticket without the user deciding, in any runtime mode."""

    def setUp(self) -> None:
        super().setUp()
        self.config = bong_common.load_config(".bong/config.json", repo_root=self.repo)
        self.tracker.add(make_issue(951, ["ticket", "in-review"], issue_body(touches="src/**")))
        self.wt = self._land_ready(951, "src/t951.py")
        self._started(951)

    def fail(self, count: int, config: dict[str, Any] | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for i in range(count):
            out = bong_herdr.record_failure(config or self.config, "951", f"checks: fail {i}", repo_root=self.repo)
        return out

    def decide(self, decision: dict[str, Any], answer: str) -> None:
        opened = self._json(self._cli(
            ["decision-open", "42", decision["key"], decision["revision"], "--question", decision["question"]]
        ))
        answered = self._cli(["decision-answer", "42", decision["key"], decision["revision"],
                              "--id", opened["decision"]["id"], "--answer", answer])
        self.assertEqual(answered.exit_code, 0, answered.stderr)

    def land(self) -> tuple[int, dict[str, Any]]:
        result = self._cli(["land-ticket", "42", "951"])
        return result.exit_code, self._json(result)

    def row(self) -> dict[str, Any]:
        return {r["number"]: r for r in self._json(self._cli(["resume", "--parent", "42"]))["tickets"]}[951]

    def assert_landed(self) -> None:
        code, out = self.land()
        self.assertEqual((code, out["status"]), (0, "merged"), out)
        self.assertIn("src/t951.py", self._spec_files())

    def assert_refused(self, decision: dict[str, Any] | None = None) -> dict[str, Any]:
        before = self._state_file()["tickets"]["951"]
        spec_head = self._git(self.repo, "rev-parse", "bong/spec-42").strip()
        code, out = self.land()
        self.assertEqual((code, out["status"], out["stage"]), (1, "refused", "human-decision"), out)
        self.assertEqual(len(out["problems"]), 1)
        self.assertIn("decision-open", out["problems"][0])
        if decision is not None:
            self.assertEqual(out["decision"], bong_herdr.decision_fields(decision))
        self.assertNotIn("src/t951.py", self._spec_files())
        self.assertEqual(self._git(self.repo, "rev-parse", "bong/spec-42").strip(), spec_head)
        self.assertEqual(self.tracker.state_calls, [])
        self.assertEqual(self._state_file()["tickets"]["951"], before)  # Same revision: the decision still fits.
        return out

    def test_refused_without_a_decision_and_nothing_merged(self) -> None:
        self.assertEqual(self.row()["action"], "land")
        decision = self.fail(4)["decision"]
        self.assert_refused(decision)
        row = self.row()
        self.assertEqual(row["action"], "human")
        self.assertIn("decision-open", row["note"])
        self.assertEqual(row["decision"], {**bong_herdr.decision_fields(decision), "approved": False})

    def test_refused_in_every_runtime_mode(self) -> None:
        decision = self.fail(4)["decision"]
        for mode in ("subagents", "single", "herdr"):
            with self.subTest(mode=mode):
                config = json.loads(config_text(PASS_CMD))
                config["runtime"]["mode"] = mode
                (self.repo / ".bong" / "config.json").write_text(json.dumps(config), encoding="utf-8")
                self.assert_refused(decision)

    def test_retry_after_approval_and_reset_lands(self) -> None:
        decision = self.fail(4)["decision"]
        self.assertEqual(run_cli(bong_herdr, ["reset-failures", "951"]).exit_code, 1)
        self.decide(decision, "approve")
        self.assertEqual(run_cli(bong_herdr, ["reset-failures", "951"]).exit_code, 0)
        self.assertEqual(self.row()["action"], "land")
        self.assert_landed()

    def test_release_approval_lands(self) -> None:
        decision = self.fail(4)["decision"]
        # escalation.md: release to blocked, ask, approve, Release to ready-for-agent, start, gate, review, land.
        released = self._cli(["release-ticket", "951", "--to", "blocked", "--reason", "checks: fail 3"])
        self.assertEqual(released.exit_code, 0, released.stdout)
        self.assertEqual(self.row()["action"], "human")
        self.decide(decision, "approve")
        released = self._cli(["release-ticket", "951", "--to", "ready-for-agent"])
        self.assertEqual(released.exit_code, 0, released.stdout)
        started = self._cli(["start-ticket", "42", "951"])
        self.assertEqual(started.exit_code, 0, started.stdout)
        gated = self._cli(["gate-ticket", "42", "951"])
        self.assertEqual(gated.exit_code, 0, gated.stdout)
        self._write_review(951, "PASS", self._head(self.wt))
        row = self.row()
        self.assertEqual((row["action"], row["decision"]["approved"]), ("land", True))
        self.assertNotIn("note", row)
        self.assert_landed()

    def test_abandon_keeps_refusing(self) -> None:
        decision = self.fail(4)["decision"]
        self.decide(decision, "reject")
        self.assert_refused(decision)
        self.assertEqual(self.row()["action"], "human")

    def test_below_the_cap_lands(self) -> None:
        self.fail(3)
        self.assertEqual(self.row()["action"], "land")
        self.assert_landed()

    def test_advisor_required_before_the_human_point_lands(self) -> None:
        advisor = json.loads(json.dumps(self.config))
        advisor["roles"]["advisor"]["enabled"] = True
        (self.repo / ".bong" / "config.json").write_text(json.dumps(advisor), encoding="utf-8")
        out = self.fail(4, advisor)
        self.assertTrue(out["advisor_required"])
        self.assertFalse(out["human_escalation_required"])
        self.assertNotIn("decision", self.row())
        self.assert_landed()


class TestPublishedReviewDepth(FlowRepoTestCase):
    """The first start-ticket compares the issue's depth with the review-<lens> labels publish-plan set."""

    def _issue(self, ticket: int, depth: str | None, lenses: tuple[str, ...] = (), touches: str = "src/**") -> None:
        body = issue_body(touches=touches, verification=PASS_CMD)
        if depth is not None:
            body += f"- Review depth: {depth}\n"
        labels = ["ticket", "ready-for-agent", *(f"review-{lens}" for lens in lenses)]
        self.tracker.add(make_issue(ticket, labels, body))

    def _set_depth(self, ticket: int, depth: str | None) -> None:
        body = issue_body(verification=PASS_CMD)
        self.tracker.issues[ticket]["body"] = body if depth is None else body + f"- Review depth: {depth}\n"

    def _start(self, ticket: int, *extra: str) -> dict[str, Any]:
        return self._json(self._cli(["start-ticket", "42", str(ticket), *extra]))

    def _labels(self, ticket: int) -> list[str]:
        return [label["name"] for label in self.tracker.issues[ticket]["labels"]]

    def _decide(self, decision: dict[str, Any], answer: str) -> None:
        opened = self._json(self._cli(
            ["decision-open", "42", decision["key"], decision["revision"], "--question", decision["question"]]
        ))
        self._cli(["decision-answer", "42", decision["key"], decision["revision"],
                   "--id", opened["decision"]["id"], "--answer", answer])

    def test_first_start_refuses_a_dropped_lens_until_the_user_approves(self) -> None:
        self._issue(1001, "deep (security)", ("security", "data"))
        refused = self._start(1001)
        self.assertEqual((refused["status"], refused["stage"]), ("fail", "review-depth"), refused)
        self.assertIn("starting the ticket would lower", refused["reason"])
        self.assertIn("review-data", refused["reason"])
        decision = refused["decision"]
        self.assertEqual(
            (decision["key"], decision["revision"]), ("review-depth-1001", "lenses-security+data-to-security")
        )
        self.assertIn("approved with the plan", decision["question"])
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-1001").exists())
        self.assertEqual((self.tracker.state_calls, self.tracker.label_calls), ([], []))

        self._decide(decision, "reject")
        self.assertEqual(self._start(1001)["stage"], "review-depth")
        self._set_depth(1001, "deep (security, data)")  # Restoring the line is the other way out.
        self.assertEqual(self._start(1001)["review_lenses"], ["security", "data"])

    def test_an_approved_lowering_starts_and_drops_the_label(self) -> None:
        self._issue(1002, None, ("api",))
        decision = self._start(1002)["decision"]
        self.assertEqual(decision["revision"], "lenses-api-to-none")
        self._decide(decision, "approve")
        out = self._start(1002)
        self.assertEqual((out["status"], out["review_depth"]), ("ok", "standard"), out)
        self.assertEqual(self.tracker.label_calls, [(1002, [], ["review-api"])])
        self.assertNotIn("review-api", self._labels(1002))
        # The tracker now records the approved depth, so a fresh clone (no state.json) starts it too.
        (self.repo / ".bong" / "state.json").unlink()
        self.assertEqual(self._start(1002)["status"], "ok")

    def test_raising_or_keeping_the_depth_is_never_refused(self) -> None:
        self._issue(1003, "deep (api, money)", ("api",))
        out = self._start(1003)
        self.assertEqual((out["status"], out["review_lenses"]), ("ok", ["api", "money"]))
        self.assertEqual(self.tracker.label_calls, [])
        self.assertIn("review-api", self._labels(1003))

    def test_a_ticket_without_lens_labels_starts_as_before(self) -> None:
        # Published before this change, or written by bong-triage: no approval on record to compare with.
        self._issue(1004, None)
        self.assertEqual(self._start(1004)["status"], "ok")
        self.tracker.issues[1004]["state"] = "CLOSED"
        self._issue(1005, "standard")
        self.assertEqual(self._start(1005)["status"], "ok")
        self.assertEqual(self.tracker.label_calls, [])

    def test_a_lens_the_config_floor_still_adds_is_not_dropped(self) -> None:
        path = self.repo / ".bong" / "config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        config["review"] = {"deep_paths": [{"paths": ["src/db/**"], "lenses": ["data"]}]}
        path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        self._issue(1006, "standard", ("data",), touches="src/db/**")
        out = self._start(1006)
        self.assertEqual((out["status"], out["review_lenses"]), ("ok", ["data"]), out)

    def test_refresh_asks_once_for_the_published_and_recorded_lenses_together(self) -> None:
        self._issue(1007, "deep (security, data)", ("security",))
        self.assertEqual(self._start(1007)["status"], "ok")
        self._set_depth(1007, None)
        refused = self._start(1007, "--refresh")
        decision = refused["decision"]
        self.assertEqual(decision["revision"], "lenses-security+data-to-none")
        self.assertIn("the refresh would lower", refused["reason"])
        self._decide(decision, "approve")
        out = self._start(1007, "--refresh")
        self.assertEqual((out["status"], out["review_depth"]), ("ok", "standard"), out)
        self.assertEqual(self.tracker.label_calls, [(1007, [], ["review-security"])])




class TestReviewEvidenceLanding(FlowRepoTestCase):
    def test_header_only_and_missing_criterion_cannot_land(self) -> None:
        wt = self._ready(998)
        self._write_review(998, "PASS", self._head(wt))
        path = bong_common.review_evidence_path(self.repo, 998)
        complete = path.read_text()
        path.write_text(complete.split("Evidence:")[0])
        out = self._json(self._cli(["land-ticket", "42", "998"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn("Evidence:", " ".join(out["problems"]))
        path.write_text(complete.rsplit("- Criterion:", 1)[0])
        out = self._json(self._cli(["land-ticket", "42", "998"]))
        self.assertEqual(out["status"], "refused")
        self.assertIn("Errors carry a cause", " ".join(out["problems"]))
        path.write_text(complete)
        self.assertEqual(self._json(self._cli(["land-ticket", "42", "998"]))["status"], "merged")

class TestGatedReviewCriteria(unittest.TestCase):
    def test_only_acceptance_section_and_indented_continuations(self) -> None:
        body = """- [ ] Outside
**Acceptance Criteria**
- [ ] Supports punctuation: x | y
  and continuation
- [x] Second
**Scope**
- [ ] Outside too
"""
        self.assertEqual(bong_flow._gated_review_criteria(body), ["Supports punctuation: x | y and continuation", "Second"])
        self.assertEqual(bong_flow._gated_review_criteria("**Acceptance Criteria**\n- [ ] ...\n"), [])
        self.assertEqual(bong_flow._gated_review_criteria("- [ ] Outside\n"), [])

if __name__ == "__main__":
    unittest.main()


class TestDesignReviewBinding(unittest.TestCase):
    @mock.patch.dict(os.environ, GIT_IDENTITY_ENV)
    def test_review_context_tracks_design_blob_not_spec_commit(self):
        repo = make_repo()
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        subprocess.run(["git", "branch", "bong/spec-42"], cwd=repo, check=True)
        brief = {"body": "No parent line", "parent": 42, "touches": ["src/ui/**"]}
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
