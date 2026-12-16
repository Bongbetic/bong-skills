"""Tests for the trusted check boundary, using only synthetic observers."""
import copy
import sys
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/setup-bong-skills/scripts"))
import bong_worktree
import bong_flow
import bong_contract
import bong_authority
from test_acceptance_v10 import ProtectedAcceptanceFixture


class CheckBoundary(unittest.TestCase):
    def test_cleanup_without_protected_settlement_keeps_worktree(self):
        with mock.patch.object(bong_worktree, "run_cmd") as git:
            with self.assertRaises(bong_worktree.WorktreeError):
                bong_worktree.cleanup_ticket("2", Path("."), parent_id="1")
            git.assert_not_called()

    def test_unmanaged_merge_cannot_execute_git_merge(self):
        with mock.patch.object(bong_worktree, "run_cmd") as git:
            with self.assertRaises(bong_worktree.WorktreeError):
                bong_worktree.merge_ticket("1", "2", Path("."), expected_head="a" * 40)
            git.assert_not_called()

    def test_legacy_start_cannot_prepare_checkout_without_protected_reservation(self):
        with mock.patch.object(bong_worktree, "prepare_spec") as prepare:
            result = bong_flow.start_ticket({}, Path("."), 1, 2, "unused")
            self.assertEqual(result["status"], "refused")
            prepare.assert_not_called()

    def test_low_level_check_does_not_execute_without_authority(self):
        with mock.patch.object(bong_worktree.subprocess, "run") as run:
            with self.assertRaises(RuntimeError):
                bong_worktree._run_one("test", "python -m unittest", Path("."), 5)
            run.assert_not_called()

    def test_check_passes_exact_arguments_to_trusted_runner(self):
        class Authority:
            project_id = "project"
            def owner_generation(self): return 1
            def load_policy(self, project):
                return {"revision": "policy-1", "rules_status": "none_approved", "rules_fingerprint": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"}
            def load_command_grant(self, *args): return "grant"
            def require_command(self, *args): return {"state": "new", "operation_id": "op"}
            def finish_operation(self, *args, **kwargs): self.finished = True
        authority = Authority()
        seen = []
        def runner(args, cwd, timeout):
            seen.append((args, cwd, timeout))
            return {"exit": 0, "tail": ["Ran 1 test"], "test_count": 1, "evidence": "observed"}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(bong_worktree, "Authority", Authority):
            result = bong_worktree._run_one("test", "python -m unittest", Path(folder), 5,
                                            authority=authority, repo_root=Path(folder), parent="1",
                                            assignment="2", runner=runner)
        self.assertEqual(seen[0][0], ["python", "-m", "unittest"])
        self.assertTrue(authority.finished)
        self.assertEqual(result["exit"], 0)

    def test_zero_test_result_is_not_a_passing_record(self):
        observation = {"name": "test", "cmd": "python -m unittest", "exit": 0,
                       "tail": ["Ran 0 tests"], "test_count": 0}
        self.assertEqual(bong_worktree._checks_record("2", "a" * 40, [observation], False)["status"], "fail")

    def test_reservation_checks_approved_intent_live_blockers_and_host(self):
        body = ("Parent: #1\nBlocked by: none\nTouches: literal:src/a.py\nVerification: python -m unittest\n"
                "Review depth: standard\n\n## Acceptance Criteria\n- [ ] AC-1: It works.\n")
        issue = {"number": 2, "title": "[T1] Example", "body": body, "state": "open",
                 "labels": ["ticket", "ready-for-agent"], "blockedBy": [], "_bong_blockers_complete": True}
        intent = bong_contract.canonical_intent(issue["title"], body, [])
        intent.update(initial_state="ready-for-agent", spec_revision="e" * 64)
        fingerprint = bong_contract.fingerprint(intent)
        condition = bong_contract.fingerprint(intent["criteria"][0])
        class Authority:
            project_id = "project"
            def owner_generation(self): return 1
            def load_intent(self, *args): return {"content": intent, "fingerprint": fingerprint, "ticket_id": "2"}
            def lookup_local_ref(self, *args): return None
            def reserve(self, *args, **kwargs):
                self.called = True
                self.options = kwargs
                return {"state": "reserved", "attempt_key": "a1"}
        class Tracker:
            project_id = "project"
            revision = "e" * 64
            parent = {"number": 1, "state": "open", "labels": ["spec"], "blockedBy": [], "_bong_blockers_complete": True}
            blocker = {"number": 6, "state": "closed"}
            def read_issue(self, number):
                return {"complete": True, "issue": self.parent if number == 1 else issue if number == 2 else self.blocker}
            def current_spec_revision(self, parent): return {"complete": True, "revision": self.revision}
        snapshot = {"condition_id": "AC-1", "condition": {"approved": condition, "current": condition},
                    "spec_revision": "e" * 64,
                    "request": {"project": "project", "revision": "a" * 40, "checkout": "/checkout", "policy_revision": "p1"}}
        report = {"report": {"checkout": "/checkout", "policy_revision": "p1"},
                  "qualification": {"direction": "native", "status": "automatic"}}
        workspace = {"checkout": "/checkout", "head": "a" * 40, "clean": True, "assurance": "witnessed",
                     "evidence": "w1", "resources_complete": True, "spec_revision": "e" * 64}
        authority = Authority()
        with (mock.patch.object(bong_flow, "Authority", Authority),
              mock.patch.object(bong_flow.bong_hosts, "evaluate_at_elevation", return_value=SimpleNamespace(decision="Allow")),
              mock.patch.object(bong_flow.bong_worktree, "_verified_policy", return_value={"revision": "p1"})):
            out = bong_flow.reserve_assignment(authority, Tracker(), Path("."), 1, 2, "a1", "test",
                                               snapshot, report, report, workspace, "work-grant-1")
            self.assertEqual(authority.options["user_capacity"], 1)
            self.assertEqual(authority.options["resource_groups"], [])
            limits = {"user_capacity": 2, "host_capacity": 2, "resource_groups": ["database:migrations"],
                      "isolation_verified": True, "evidence": "witnessed-capacity"}
            snapshot["resources"] = limits
            report["report"]["capacity"] = 2
            workspace["limits"] = limits
            bong_flow.reserve_assignment(authority, Tracker(), Path("."), 1, 2, "a1", "test",
                                         snapshot, report, report, workspace, "work-grant-1")
            self.assertEqual(authority.options["resource_groups"], ["database:migrations"])
            self.assertEqual(authority.options["host_capacity"], 2)
            report["report"]["capacity"] = 1
            with self.assertRaises(ValueError):
                bong_flow.reserve_assignment(authority, Tracker(), Path("."), 1, 2, "a1", "test",
                                             snapshot, report, report, workspace, "work-grant-1")
            report["report"]["capacity"] = 2
            authority.called = False
            for change in ("project", "parent-hold", "spec"):
                tracker = Tracker()
                if change == "project":
                    tracker.project_id = "other"
                elif change == "parent-hold":
                    tracker.parent = {**tracker.parent, "labels": ["spec", "blocked"]}
                else:
                    tracker.revision = "f" * 64
                with self.subTest(change=change), self.assertRaises(ValueError):
                    bong_flow.reserve_assignment(authority, tracker, Path("."), 1, 2, "a2", "test",
                                                 snapshot, report, report, workspace, "work-grant-1")
                self.assertFalse(authority.called)
            blocker_body = body.replace("Blocked by: none", "Blocked by: #5")
            issue.update(body=blocker_body, blockedBy=[5])
            intent = bong_contract.canonical_intent(issue["title"], blocker_body, ["#5"])
            intent.update(initial_state="ready-for-agent", spec_revision="e" * 64)
            fingerprint = bong_contract.fingerprint(intent)
            with self.assertRaises(ValueError):
                bong_flow.reserve_assignment(authority, Tracker(), Path("."), 1, 2, "a2", "test",
                                             snapshot, report, report, workspace, "work-grant-1")
            self.assertFalse(authority.called)
            issue["blockedBy"] = []
            issue["body"] = body.replace("literal:src/a.py", "glob:src/**")
            with self.assertRaises(ValueError):
                bong_flow.reserve_assignment(authority, Tracker(), Path("."), 1, 2, "a2", "test",
                                             snapshot, report, report, workspace, "work-grant-1")
            self.assertFalse(authority.called)
        self.assertEqual(out["state"], "reserved")


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, text=True, capture_output=True).stdout.strip()


def setup_git_candidate(repo):
    """Create a disposable repository when this test is separately authorized to run."""
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "fixture@example.invalid")
    for filename in ("tests/example.py", "src/app.py"):
        path = repo / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("before\n", encoding="utf-8")
    git(repo, "add", "tests/example.py", "src/app.py")
    git(repo, "commit", "-q", "-m", "baseline")
    base = git(repo, "rev-parse", "HEAD")
    worktrees = repo / ".bong" / "worktrees"
    worktrees.mkdir(parents=True)
    git(repo, "worktree", "add", "-q", "-b", "bong/spec-1", str(worktrees / "spec-1"), base)
    git(repo, "worktree", "add", "-q", "-b", "bong/ticket-2", str(worktrees / "ticket-2"), base)
    ticket = worktrees / "ticket-2"
    (ticket / "src/app.py").write_text("after\n", encoding="utf-8")
    git(ticket, "add", "src/app.py")
    git(ticket, "commit", "-q", "-m", "candidate")
    return base, git(ticket, "rev-parse", "HEAD")


class ProtectedGitDelivery(unittest.TestCase):
    def test_integration_rechecks_the_review_against_the_accepted_writer(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), setup_repo=setup_git_candidate)
            review = copy.deepcopy(fixture.review)
            review["implementer"] = review["cycles"][0]["actor"] = "other-worker"
            fixture.auth.record_event("project-1", fixture.ticket, fixture.attempt, "forged-review",
                {"ordinal": 6, "kind": "independent-review", "record": review}, fixture.generation)
            payload = bong_worktree.merge_payload("1", "2", fixture.attempt, fixture.head, fixture.base, "forged-review")
            fixture.effect_grant("merge-op", "integrate-ticket", payload, "merge")
            with self.assertRaises(bong_authority.AuthorityError):
                bong_worktree.merge_ticket("1", "2", fixture.repo, authority=fixture.auth,
                    attempt_key=fixture.attempt, expected_head=fixture.head, expected_base=fixture.base,
                    review_event="forged-review", operation_id="merge-op", grant_id="merge",
                    verify_observation=fixture.verify)
            self.assertEqual(git(fixture.repo, "rev-parse", "bong/spec-1"), fixture.base)

    def test_authorized_checkout_creation_refuses_wrong_base(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), setup_repo=setup_git_candidate)
            def grant(parent, operation, kind, payload, name):
                digest = bong_authority.effect_fingerprint("project-1", parent, operation, kind, payload)
                fixture.auth.record_approval("project-1", parent, "approval-" + name, digest, "human", fixture.generation)
                fixture.auth.record_effect_grant("project-1", parent, operation, kind, payload, name, fixture.generation,
                    approval_id="approval-" + name, starts_at="2020-01-01T00:00:00+00:00", expires_at="2100-01-01T00:00:00+00:00")
            with self.assertRaises(bong_worktree.WorktreeError):
                bong_worktree.prepare_spec("9", fixture.base, "unused", fixture.repo)
            spec = bong_worktree.preparation_payload("9", fixture.repo, fixture.base)
            grant("9", "spec-op", "prepare-spec", spec, "spec")
            bong_worktree.prepare_spec("9", fixture.base, "unused", fixture.repo, authority=fixture.auth,
                expected_base=fixture.base, operation_id="spec-op", grant_id="spec", verify_observation=fixture.verify)
            content = {"title": "another assignment", "touches": ["literal:src/app.py"],
                       "criteria": [{"id": "AC-3", "text": "works"}], "spec_revision": "e" * 64,
                       "initial_state": "ready-for-agent"}
            intents = {"T3": {"content": content, "fingerprint": bong_contract.fingerprint(content)}}
            fixture.auth.record_approval("project-1", "9", "intent-9", bong_authority.intent_set_fingerprint(intents),
                                         "human", fixture.generation)
            fixture.auth.save_intents("project-1", "9", intents, fixture.generation, approval="intent-9")
            fixture.auth.bind_ticket("project-1", "9", "T3", "3", intents["T3"]["fingerprint"], fixture.generation)
            request = bong_worktree.preparation_payload("9", fixture.repo, fixture.base, ticket_id="3",
                                                        scope_fingerprint=intents["T3"]["fingerprint"])
            grant("9", "ticket-op", "create-ticket-worktree", request, "ticket")
            with self.assertRaises(bong_worktree.WorktreeError):
                bong_worktree.create_ticket_worktree("9", "3", fixture.repo, authority=fixture.auth,
                    expected_base=fixture.head, operation_id="ticket-op", grant_id="ticket", verify_observation=fixture.verify)
            created = bong_worktree.create_ticket_worktree("9", "3", fixture.repo, authority=fixture.auth,
                expected_base=fixture.base, operation_id="ticket-op", grant_id="ticket", verify_observation=fixture.verify)
            self.assertEqual(created["status"], "created")
            self.assertEqual(git(Path(created["worktree"]), "rev-parse", "HEAD"), fixture.base)

    def test_interrupted_integration_reconciles_once_then_cleanup_and_release(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), setup_repo=setup_git_candidate)
            payload = bong_worktree.merge_payload("1", "2", fixture.attempt, fixture.head, fixture.base, "review-event")
            fixture.effect_grant("merge-op", "integrate-ticket", payload, "merge")
            original = bong_worktree.run_cmd
            calls = []
            def interrupted(args, *other, **options):
                result = original(args, *other, **options)
                if args[:2] == ["git", "merge"]:
                    calls.append(args)
                    raise ConnectionError("synthetic interruption after git completed")
                return result
            options = {"authority": fixture.auth, "attempt_key": fixture.attempt, "expected_head": fixture.head,
                       "expected_base": fixture.base, "review_event": "review-event", "operation_id": "merge-op",
                       "grant_id": "merge", "verify_observation": fixture.verify}
            with mock.patch.object(bong_worktree, "run_cmd", side_effect=interrupted):
                with self.assertRaises(ConnectionError):
                    bong_worktree.merge_ticket("1", "2", fixture.repo, **options)
            self.assertEqual(len(calls), 1)
            merged = bong_worktree.merge_ticket("1", "2", fixture.repo, **options)
            self.assertEqual(merged["status"], "merged")
            self.assertEqual(git(fixture.repo, "rev-parse", "bong/spec-1"), merged["merged_head"])
            self.assertEqual(len(calls), 1)

            checkout = fixture.checkout
            cleanup = {"ticket": "2", "parent": "1", "attempt": fixture.attempt, "head": fixture.head,
                       "worktree": str(checkout.resolve()), "branch": "bong/ticket-2"}
            fixture.effect_grant("cleanup-op", "cleanup-ticket", cleanup, "cleanup")
            with self.assertRaises(bong_worktree.WorktreeError):
                bong_worktree.cleanup_ticket("2", fixture.repo, parent_id="9", authority=fixture.auth,
                    attempt_key=fixture.attempt, expected_head=fixture.head, operation_id="cleanup-op", grant_id="cleanup",
                    verify_observation=fixture.verify)
            self.assertTrue(checkout.is_dir())
            bong_worktree.cleanup_ticket("2", fixture.repo, parent_id="1", authority=fixture.auth,
                attempt_key=fixture.attempt, expected_head=fixture.head, operation_id="cleanup-op", grant_id="cleanup",
                verify_observation=fixture.verify)
            self.assertFalse(checkout.exists())
            release = bong_flow.release_payload("1", "2", fixture.attempt, "integrated", "ready-for-agent", "merged")
            fixture.effect_grant("release-op", "release-claim", release, "release")
            result = bong_flow.release_ticket({}, fixture.repo, 2, "ready-for-agent", "merged", authority=fixture.auth,
                parent=1, attempt_key=fixture.attempt, disposition="integrated", operation_id="release-op",
                grant_id="release", verify_observation=fixture.verify)
            self.assertEqual(result["status"], "released")

    def test_revoked_integration_grant_and_dirty_checkout_do_not_merge(self):
        for problem in ("revoked", "dirty"):
            with self.subTest(problem=problem), tempfile.TemporaryDirectory() as folder:
                fixture = ProtectedAcceptanceFixture(Path(folder), setup_repo=setup_git_candidate)
                payload = bong_worktree.merge_payload("1", "2", fixture.attempt, fixture.head, fixture.base, "review-event")
                fixture.effect_grant("merge-op", "integrate-ticket", payload, "merge")
                if problem == "revoked":
                    fixture.auth.revoke_approval("project-1", "approval-merge", fixture.generation)
                else:
                    (fixture.checkout / "src/app.py").write_text("dirty\n", encoding="utf-8")
                with self.assertRaises((RuntimeError, ValueError)):
                    bong_worktree.merge_ticket("1", "2", fixture.repo, authority=fixture.auth,
                        attempt_key=fixture.attempt, expected_head=fixture.head, expected_base=fixture.base,
                        review_event="review-event", operation_id="merge-op", grant_id="merge",
                        verify_observation=fixture.verify)
                self.assertEqual(git(fixture.repo, "rev-parse", "bong/spec-1"), fixture.base)
