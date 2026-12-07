#!/usr/bin/env python3
"""Tests for bong_flow: preflight, resume, the ticket flow commands and release, with the tracker faked."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import unittest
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
TRACKER_CALLS = (
    "ticket_view",
    "list_issues",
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


def issue_body(touches: str = "src/**", verification: str | None = None) -> str:
    """A child issue body shaped like format_ticket_issue_body output."""
    lines = ["Parent: #42", "Blocked by: none", f"Touches: {touches}", ""]
    if verification is not None:
        lines.append(f"- Verification: {verification}")
    lines += ["", "**Acceptance Criteria**", "- [ ] Login validates input", "- [ ] Errors carry a cause"]
    return "\n".join(lines) + "\n"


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
        self.state_error: Exception | None = None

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

    def ticket_state(self, config: dict[str, Any], repo_root: Path, ticket_id: str, state: str) -> dict[str, Any]:
        number = self._id(ticket_id)
        if self.state_error is not None:
            raise self.state_error
        self.state_calls.append((number, state))
        issue = self.issues[number]
        kept = [lbl for lbl in issue["labels"] if lbl["name"] not in bong_tracker.TICKET_STATE_LABELS]
        issue["labels"] = kept + [{"name": state}]
        return {"status": "ok", "issue": number, "state": state}

    def ticket_comment(self, config: dict[str, Any], repo_root: Path, ticket_id: str, body_text: str) -> dict:
        self.comments.append((self._id(ticket_id), body_text))
        return {"ticket": self._id(ticket_id), "commented": True}

    def ticket_close(
        self, config: dict[str, Any], repo_root: Path, ticket_id: str, verified: bool, comment_text: str = ""
    ) -> dict[str, Any]:
        number = self._id(ticket_id)
        if number in self.fail_close:
            raise RuntimeError(f"close of #{number} refused by the tracker")
        self.closed.append(number)
        self.close_comments[number] = comment_text
        return {"ticket": number, "closed": True, "verified": verified}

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


def _no_tracker_cli(cmd: list[str], cwd: Any = None, input_text: Any = None, check: bool = True) -> None:
    raise AssertionError(f"tests must not run a tracker or Herdr command: {cmd}")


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
        wt = Path(bong_worktree.create_ticket_worktree("42", str(ticket), self.repo)["worktree_path"])
        self._commit(wt, rel, text, f"ticket {ticket}")
        return wt

    def _ready(self, ticket: int, rel: str = "src/a.py", text: str = "a = 1\n") -> Path:
        """A committed ticket with a passing checks evidence file at its head."""
        wt = self._ticket(ticket, rel, text)
        bong_worktree.run_checks(42, ticket, self.repo, config_path=".bong/config.json")
        return wt

    def _write_review(self, ticket: int, verdict: str, head: str, rules: str = "Rules: none") -> None:
        path = self.repo / ".bong" / "handoffs" / f"ticket-{ticket}-review.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"Verdict: {verdict}\nHead: {head}\n{rules}\n", encoding="utf-8")

    def _land_ready(self, ticket: int, rel: str = "src/a.py", text: str = "a = 1\n") -> Path:
        wt = self._ready(ticket, rel, text)
        self._write_review(ticket, "PASS", self._head(wt))
        return wt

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
    def test_need_above_version_fails_and_names_the_upgrade(self) -> None:
        result = self._cli(["preflight", "--need", "3"])
        self.assertEqual(result.exit_code, 1)
        out = self._json(result)
        self.assertEqual(out["status"], "fail")
        self.assertEqual(out["need"], 3)
        version = out["checks"][0]
        self.assertEqual((version["name"], version["status"]), ("version", "fail"))
        self.assertIn("run setup-bong-skills to upgrade", result.stdout)

    def test_need_met_is_ok_with_all_checks(self) -> None:
        result = self._cli(["preflight", "--need", "2"])
        self.assertEqual(result.exit_code, 0)
        out = self._json(result)
        self.assertEqual(out["status"], "ok")
        self.assertEqual([c["name"] for c in out["checks"]], ["version", "config", "remote", "auth", "herdr"])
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


ACTION_TABLE: list[tuple[str, dict[str, Any], str]] = [
    ("needs-human", {}, "human"),
    ("needs-grilling", {}, "human"),
    ("blocked", {}, "human"),
    ("none", {}, "human"),
    ("needs-human", {"merged": True}, "human"),
    ("in-review", {"merged": True}, "close"),
    ("in-review", {"evidence_ok": True}, "land"),
    ("in-review", {"review_blocked": True}, "dispatch"),
    ("in-review", {}, "review"),
    ("in-progress", {"worktree_exists": False}, "release"),
    ("in-progress", {"worktree_exists": True, "ahead": 2}, "gate"),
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
        "worktree_exists": False,
        "dirty": False,
        "ahead": 0,
        "blockers_closed": False,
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

        out = self._json(self._cli(["resume", "--parent", "42"]))
        rows = {row["number"]: row for row in out["tickets"]}
        self.assertEqual(rows[111]["worktree"]["merged"], True)
        self.assertEqual(rows[111]["action"], "close")
        self.assertEqual(rows[112]["action"], "gate")
        self.assertEqual(rows[113]["action"], "dispatch")
        self.assertEqual(rows[114]["action"], "review")
        self.assertEqual(rows[114]["worktree"]["exists"], False)

    def test_unknown_blocker_counts_as_open(self) -> None:
        self.tracker.add(make_issue(108, ["ticket", "ready-for-agent"], issue_body(), blocked_by=(999,)))
        out = self._json(self._cli(["resume", "--parent", "42"]))
        self.assertEqual(out["tickets"][0]["action"], "wait")

    def test_bad_parent_id_is_an_error(self) -> None:
        result = self._cli(["resume", "--parent", "../42"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("invalid id", json.loads(result.stderr)["error"])


class TestStartTicket(FlowRepoTestCase):
    def test_creates_worktree_sets_in_progress_and_returns_the_brief(self) -> None:
        body = issue_body(touches="src/auth/**, tests/auth/**", verification="python3 -m pytest tests/auth -q")
        self.tracker.add(make_issue(201, ["ticket", "ready-for-agent"], body))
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

    def test_refuses_a_ticket_without_touches(self) -> None:
        self.tracker.add(make_issue(204, ["ticket", "ready-for-agent"], "Parent: #42\n\nNo touches here.\n"))
        result = self._cli(["start-ticket", "42", "204"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("no Touches", self._json(result)["reason"])
        self.assertFalse((self.repo / ".bong" / "worktrees" / "ticket-204").exists())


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
        self.assertEqual(out["failure"]["consecutive_failures"], 1)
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
        wt = self._ticket(403, "src/a.py")
        old_head = self._head(wt)
        self._commit(wt, "src/b.py", "b = 2\n", "second commit")
        bong_worktree.run_checks(42, 403, self.repo, config_path=".bong/config.json")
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
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(self.tracker.comments, [])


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


class TestCli(unittest.TestCase):
    def test_help_exits_zero_through_run_cli(self) -> None:
        self.assertEqual(run_cli(bong_flow, ["--help"]).exit_code, 0)

    def test_script_help_exits_zero_as_a_program(self) -> None:
        script = helpers.SCRIPTS_DIR / "bong_flow.py"
        proc = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("preflight", proc.stdout)


if __name__ == "__main__":
    unittest.main()
