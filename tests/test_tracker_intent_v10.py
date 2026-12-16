"""Protected tracker contracts using a real authority and synthetic providers.

These fixtures establish offline behavior only. They do not qualify a live host
or provider, and execution belongs in a separately authorized target.
"""
import copy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
import bong_authority
import bong_contract
import bong_flow
import bong_hosts
import bong_tracker
import bong_worktree
from test_acceptance_v10 import ProtectedAcceptanceFixture
from test_execution_v10 import setup_git_candidate
from test_decisions import snapshot as decision_snapshot

START = "2020-01-01T00:00:00+00:00"
END = "2100-01-01T00:00:00+00:00"
SPEC_REVISION = "a" * 64
BODY = """Labels: ticket, ready-for-agent
Blocked by: none
Touches: literal:src/page.py
Verification: python -m unittest tests.test_page
Review depth: standard

## Scope
Render the page.
## Out of Scope
Change other pages.
## Acceptance Criteria
- [ ] AC-1: The saved page renders.
"""


def ticket(ident="T1", dependency=None):
    return {"id": ident, "title": "Render page", "blocked_by": [dependency] if dependency else [],
            "raw_body": BODY.replace("Blocked by: none", "Blocked by: " + (dependency or "none")),
            "labels": ["ticket", "ready-for-agent"], "touches": ["literal:src/page.py"]}


class SyntheticTracker:
    def __init__(self):
        self.effects = []
        self.results = {}
        self.raise_after_submit = False
        self.current = {}

    def current_issue(self, number):
        return copy.deepcopy(self.current.get(number))

    def current_spec_revision(self, parent):
        return {"complete": True, "revision": SPEC_REVISION}

    def submit(self, kind, payload, operation_id):
        self.effects.append((kind, copy.deepcopy(payload), operation_id))
        if kind == "create-parent":
            obj = {"number": 100 + len(self.effects), "title": payload["title"], "body": payload["body"],
                   "state": "open", "labels": ["spec"]}
        elif kind == "create-assignment":
            obj = {"number": 100 + len(self.effects), "title": payload["title"], "body": payload["body"],
                   "state": "open", "labels": payload["labels"], "blockedBy": payload["blocked_by"],
                   "_bong_blockers_complete": True}
        elif kind == "create-label":
            obj = {k: payload[k] for k in ("name", "color", "description")}
        elif kind == "edit-labels":
            obj = {"number": payload["ticket"], "labels": sorted((set(payload["before_labels"]) | set(payload["add"])) - set(payload["remove"]))}
        elif kind == "edit-issue":
            obj = {"number": payload["ticket"], **{k: payload[k] for k in ("title", "body") if payload[k] is not None}}
        elif kind == "comment":
            obj = {"id": "comment-1", "ticket": payload["ticket"], "body": payload["body"]}
        elif kind == "close-issue":
            obj = {"number": payload["ticket"], "state": "closed", "revision": "r2"}
        elif kind == "create-proposal":
            obj = {**payload, "url": "https://fixture.invalid/proposals/1"}
        else:
            obj = copy.deepcopy(payload)
        self.results[operation_id] = {"complete": True, "matches": [obj]}
        if self.raise_after_submit:
            raise ConnectionError("lost response")

    def readback(self, kind, payload, operation_id):
        return copy.deepcopy(self.results.get(operation_id, {"complete": True, "matches": []}))


class ConnectedCloseTracker(SyntheticTracker):
    """A synthetic provider with one revisioned view for reads, effects and lookup."""

    def __init__(self, source):
        super().__init__()
        self.source = source
        self.project_id = source.project_id
        for issue in source.issues.values():
            issue.setdefault("revision", "r1")

    def read_issue(self, number):
        return self.source.read_issue(number)

    def current_issue(self, number):
        return self.read_issue(number)

    def current_spec_revision(self, parent):
        return self.source.current_spec_revision(parent)

    def submit(self, kind, payload, operation_id):
        if kind != "close-issue":
            return super().submit(kind, payload, operation_id)
        issue = self.source.issues[payload["ticket"]]
        if issue["state"] != "open" or issue["revision"] != payload["expected_revision"]:
            raise ValueError("synthetic provider revision precondition failed")
        self.effects.append((kind, copy.deepcopy(payload), operation_id))
        issue["state"], issue["revision"] = "closed", "r2"
        self.results[operation_id] = {"complete": True, "matches": [
            {"number": payload["ticket"], "state": "closed", "revision": "r2"}]}
        if self.raise_after_submit:
            raise ConnectionError("synthetic lost close response")


class ProtectedTrackerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.repo, common, protected = root / "repo", root / "common", root / "protected"
        for directory in (self.repo, common, protected):
            directory.mkdir(mode=0o700)
        self.authority = bong_authority.Authority.create(
            self.repo, protected / "state.sqlite", "project", "coordinator", common,
            verify_boundary=lambda *_: True, verify_actor=lambda *_: True,
            effect_marker=lambda *_: True, verify_settlement=lambda row, outcome, proof: proof.get("complete") is True)
        self.generation = self.authority.owner_generation()
        self.tracker = SyntheticTracker()

    def approve_intents(self, parent, tickets):
        intents = bong_tracker.approved_plan_intents(tickets, SPEC_REVISION)
        self.authority.record_approval("project", parent, "intent-approval", bong_authority.intent_set_fingerprint(intents),
                                       "human", self.generation)
        bong_tracker.prepare_approved_plan(self.authority, parent, tickets, "intent-approval", SPEC_REVISION)
        return intents

    def grant(self, parent, op, kind, payload):
        digest = bong_authority.effect_fingerprint("project", parent, op, kind, payload)
        self.authority.record_approval("project", parent, "approval-" + op, digest, "human", self.generation)
        self.authority.record_effect_grant("project", parent, op, kind, payload, "grant-" + op, self.generation,
            approval_id="approval-" + op, starts_at=START, expires_at=END)
        return "grant-" + op

    def test_complete_plan_is_approved_once_and_dependencies_are_bound(self):
        first, second = ticket(), ticket("T2", "T1")
        intents = self.approve_intents("1", [first, second])
        req1 = bong_tracker.publication_request("1", first, {}, "op1")
        grant1 = self.grant("1", "op1", "create-assignment", req1)
        result = bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", first, {},
                                                          "intent-approval", grant1, "op1", SPEC_REVISION)
        self.assertEqual(result["ticket"], 101)
        self.assertEqual(self.authority.load_intent_by_ref("project", "1", "T2")["fingerprint"], intents["T2"]["fingerprint"])
        req2 = bong_tracker.publication_request("1", second, {"T1": 101}, "op2")
        grant2 = self.grant("1", "op2", "create-assignment", req2)
        result = bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", second, {"T1": 101},
                                                          "intent-approval", grant2, "op2", SPEC_REVISION)
        self.assertEqual(result["ticket"], 102)
        self.assertEqual(self.authority.lookup_ticket_id("project", "1", "T1"), "101")
        with self.assertRaises((ValueError, RuntimeError)):
            bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", second, {"T1": 999},
                                                      "intent-approval", grant2, "op2", SPEC_REVISION)

    def test_external_numeric_blocker_keeps_its_separate_closed_issue_policy(self):
        item = ticket("T1", "#99")
        intents = self.approve_intents("1", [item])
        self.authority.bind_ticket("project", "1", "T1", "2", intents["T1"]["fingerprint"], self.generation)
        rules = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        digest = bong_authority.policy_fingerprint("project", "policy-1", "none_approved", rules)
        self.authority.record_approval("project", "1", "policy", digest, "human", self.generation)
        self.authority.record_policy("project", "1", "policy-1", "none_approved", rules, "policy", self.generation)
        class ExternalTracker:
            project_id = "project"
            def read_issue(self, number):
                issues = {
                    1: {"number": 1, "state": "open", "labels": ["spec"], "blockedBy": [], "_bong_blockers_complete": True},
                    2: {"number": 2, "state": "open", "title": "[T1] Render page", "body": "Parent: #1\n" + item["raw_body"],
                        "labels": ["ticket", "ready-for-agent"], "blockedBy": [99], "_bong_blockers_complete": True},
                    99: {"number": 99, "state": "closed"},
                }
                return {"complete": number in issues, "issue": issues.get(number)}
            def current_spec_revision(self, parent):
                return {"complete": True, "revision": SPEC_REVISION}
        observation = bong_hosts._fresh_tracker(ExternalTracker(), self.authority,
                                                {"project": "project", "parent": "1", "assignment": "2"})
        self.assertEqual(observation["dependency_refs"], ["#99"])
        self.assertEqual(observation["managed_predecessors"], [])
        criterion = bong_contract.fingerprint(intents["T1"]["content"]["criteria"][0])
        snapshot = {"condition_id": "AC-1", "condition": {"approved": criterion, "current": criterion},
                    "spec_revision": SPEC_REVISION, "rules_fingerprint": rules,
                    "request": {"policy_revision": "policy-1"}, "tracker_observation": observation}
        self.assertEqual(self.authority.require_tracker_context("project", "1", "2", self.generation,
                                                                intents["T1"]["fingerprint"], snapshot)["state"], "verified")

    def test_provisional_parent_is_bound_before_its_children(self):
        item = ticket()
        self.approve_intents("pending-plan", [item])
        payload = bong_tracker.parent_publication_request("Spec", "Approved scope", ["T1"], SPEC_REVISION, "parent-op")
        grant = self.grant("pending-plan", "parent-op", "create-parent", payload)
        parent = bong_tracker.publish_approved_parent(self.authority, self.tracker, "pending-plan", [item],
            "Spec", "Approved scope", "intent-approval", grant, "parent-op", SPEC_REVISION)
        self.assertEqual(parent["parent"], "101")
        self.assertIsNotNone(self.authority.load_intent_by_ref("project", "101", "T1"))
        request = bong_tracker.publication_request("101", item, {}, "child-op")
        child_grant = self.grant("101", "child-op", "create-assignment", request)
        child = bong_tracker.publish_approved_assignment(self.authority, self.tracker, "101", item, {},
            "intent-approval", child_grant, "child-op", SPEC_REVISION)
        self.assertEqual(child["ticket"], 102)

    def test_interrupted_submission_is_reconciled_without_a_second_create(self):
        item = ticket()
        self.approve_intents("1", [item])
        request = bong_tracker.publication_request("1", item, {}, "op1")
        grant = self.grant("1", "op1", "create-assignment", request)
        self.tracker.raise_after_submit = True
        with self.assertRaises(ConnectionError):
            bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {}, "intent-approval", grant, "op1", SPEC_REVISION)
        self.tracker.raise_after_submit = False
        out = bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {}, "intent-approval", grant, "op1", SPEC_REVISION)
        self.assertEqual(out["ticket"], 101)
        self.assertEqual(len(self.tracker.effects), 1)

    def test_interrupted_assignment_rejects_other_operation_marker(self):
        item = ticket()
        self.approve_intents("1", [item])
        request = bong_tracker.publication_request("1", item, {}, "op1")
        grant = self.grant("1", "op1", "create-assignment", request)
        self.tracker.raise_after_submit = True
        with self.assertRaises(ConnectionError):
            bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {}, "intent-approval", grant, "op1", SPEC_REVISION)
        self.tracker.results["op1"]["matches"][0]["body"] += "\n<!-- bong-operation: other -->\n"
        with self.assertRaises(RuntimeError):
            bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {}, "intent-approval", grant, "op1", SPEC_REVISION)
        self.assertEqual(len(self.tracker.effects), 1)

    def test_proposal_body_rejects_reserved_operation_marker(self):
        proposal = {"head": "h", "base": "b", "destination": "d", "title": "t",
                    "body": "Review\n<!-- bong-operation: other -->", "draft": True}
        with self.assertRaises(ValueError):
            bong_tracker.proposal_request("1", proposal, {}, "op1")

    def test_absent_or_duplicate_readback_holds_without_retry(self):
        item = ticket()
        self.approve_intents("1", [item])
        request = bong_tracker.publication_request("1", item, {}, "op1")
        grant = self.grant("1", "op1", "create-assignment", request)
        self.tracker.raise_after_submit = True
        with self.assertRaises(ConnectionError):
            bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {}, "intent-approval", grant, "op1", SPEC_REVISION)
        saved = self.tracker.results["op1"]["matches"][0]
        for matches in ([], [saved, saved]):
            self.tracker.results["op1"] = {"complete": True, "matches": matches}
            with self.assertRaises(RuntimeError):
                bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {}, "intent-approval", grant, "op1", SPEC_REVISION)
        self.assertEqual(len(self.tracker.effects), 1)

    def test_completed_replay_requires_reconciliation_for_bad_readback(self):
        item = ticket()
        self.approve_intents("1", [item])
        request = bong_tracker.publication_request("1", item, {}, "op1")
        grant = self.grant("1", "op1", "create-assignment", request)
        def publish():
            return bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {}, "intent-approval", grant, "op1", SPEC_REVISION)
        publish()
        saved = self.tracker.results["op1"]["matches"][0]
        different = {**saved, "title": "changed"}
        for result in ({"complete": False, "matches": []},
                       {"complete": True, "matches": [different]},
                       {"complete": True, "matches": [saved, saved]}):
            with self.subTest(result=result):
                self.tracker.results["op1"] = result
                with self.assertRaisesRegex(RuntimeError, "completed.*reconcil"):
                    publish()
        self.assertEqual(len(self.tracker.effects), 1)

    def test_mismatched_scope_and_missing_grant_never_submit(self):
        item = ticket()
        self.approve_intents("1", [item])
        changed = copy.deepcopy(item)
        changed["raw_body"] = changed["raw_body"].replace("literal:src/page.py", "glob:src/**")
        with self.assertRaises((ValueError, RuntimeError)):
            bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", changed, {}, "intent-approval", "missing", "op1", SPEC_REVISION)
        with self.assertRaises((ValueError, RuntimeError)):
            bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {}, "intent-approval", "missing", "op1", SPEC_REVISION)
        self.assertEqual(self.tracker.effects, [])

    def test_revoked_or_superseded_revision_cannot_reuse_identical_text(self):
        item = ticket()
        intents = self.approve_intents("1", [item])
        request = bong_tracker.publication_request("1", item, {}, "op1")
        grant = self.grant("1", "op1", "create-assignment", request)
        self.authority.revoke_approval("project", "intent-approval", self.generation)
        with self.assertRaises((ValueError, RuntimeError)):
            bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {},
                                                       "intent-approval", grant, "op1", SPEC_REVISION)
        self.authority.record_approval("project", "1", "replacement", bong_authority.intent_set_fingerprint(intents),
                                       "human", self.generation)
        bong_tracker.prepare_approved_plan(self.authority, "1", [item], "replacement", SPEC_REVISION)
        with self.assertRaises((ValueError, RuntimeError)):
            bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {},
                                                       "intent-approval", grant, "op1", SPEC_REVISION)
        with self.assertRaises((ValueError, RuntimeError)):
            bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {},
                                                       "replacement", grant, "op1", "b" * 64)
        out = bong_tracker.publish_approved_assignment(self.authority, self.tracker, "1", item, {},
                                                        "replacement", grant, "op1", SPEC_REVISION)
        self.assertEqual(out["ticket"], 101)

    def test_bad_graph_never_saves(self):
        for items in ([ticket(), ticket()], [ticket("T1", "T2"), ticket("T2", "T1")], [ticket("T1", "missing")]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                bong_tracker.approved_plan_intents(items, SPEC_REVISION)

    def test_legacy_mutations_have_no_unprotected_effect(self):
        with self.assertRaises(RuntimeError):
            bong_tracker.ticket_label({}, self.repo, "1", ["ready-for-agent"], [])
        with self.assertRaises(RuntimeError):
            bong_tracker.ticket_edit({}, self.repo, "1", title="New")
        with self.assertRaises(RuntimeError):
            bong_tracker.ticket_comment({}, self.repo, "1", "text")
        with self.assertRaises(RuntimeError):
            bong_tracker.ticket_close({}, self.repo, "1", True)
        self.assertEqual(self.tracker.effects, [])

    def test_each_label_edit_and_comment_needs_its_own_exact_grant_and_readback(self):
        self.tracker.current[2] = {"complete": True, "issue": {"number": 2, "state": "open", "revision": "r1",
                                  "labels": ["ticket", "ready-for-agent"], "body": "Parent: #1"}}
        label_payload = bong_tracker.label_edit_request("2", ["in-progress"], ["ready-for-agent"],
                                                        ["ticket", "ready-for-agent"], "r1")
        grant = self.grant("1", "labels", "edit-labels", label_payload)
        out = bong_tracker.ticket_label({}, self.repo, "2", ["in-progress"], ["ready-for-agent"],
            authority=self.authority, tracker=self.tracker, parent="1", operation_id="labels", grant_id=grant,
            before_labels=["ticket", "ready-for-agent"], expected_revision="r1")
        self.assertTrue(out["edited"])
        comment = bong_tracker.comment_request("2", "Reviewed", "comment")
        grant = self.grant("1", "comment", "comment", comment)
        out = bong_tracker.ticket_comment({}, self.repo, "2", "Reviewed", authority=self.authority,
            tracker=self.tracker, parent="1", operation_id="comment", grant_id=grant)
        self.assertTrue(out["commented"])
        self.assertEqual(len(self.tracker.effects), 2)

    def test_label_creation_and_issue_edit_are_individually_granted(self):
        label = ("fixture", "112233", "Fixture label")
        payload = {"name": label[0], "color": label[1], "description": label[2]}
        grant = self.grant("1", "label", "create-label", payload)
        with mock.patch.object(bong_tracker, "STANDARD_LABELS", [label]):
            names = bong_tracker.ensure_labels({}, self.repo, authority=self.authority, tracker=self.tracker,
                parent="1", operations={"fixture": {"operation_id": "label", "grant_id": grant}})
        self.assertEqual(names, ["fixture"])
        self.tracker.current[2] = {"complete": True, "issue": {"number": 2, "state": "open", "revision": "r1",
                                  "labels": ["ticket"], "body": "Parent: #1"}}
        edit = bong_tracker.issue_edit_request("2", "Edited", None, "r1")
        edit_grant = self.grant("1", "edit", "edit-issue", edit)
        result = bong_tracker.ticket_edit({}, self.repo, "2", title="Edited", authority=self.authority,
            tracker=self.tracker, parent="1", operation_id="edit", grant_id=edit_grant, expected_revision="r1")
        self.assertTrue(result["edited"])

    def test_stale_issue_revision_and_ungranted_write_never_submit(self):
        self.tracker.current[2] = {"complete": True, "issue": {"number": 2, "state": "open", "revision": "r2",
                                  "labels": ["ticket"], "body": "Parent: #1"}}
        request = bong_tracker.issue_edit_request("2", "Edited", None, "r1")
        grant = self.grant("1", "edit", "edit-issue", request)
        with self.assertRaises((ValueError, RuntimeError)):
            bong_tracker.ticket_edit({}, self.repo, "2", title="Edited", authority=self.authority,
                tracker=self.tracker, parent="1", operation_id="edit", grant_id=grant, expected_revision="r1")
        self.assertEqual(self.tracker.effects, [])


class ProviderSnapshotTests(unittest.TestCase):
    def test_all_providers_consume_later_blocker_pages_and_refuse_incomplete(self):
        class Provider:
            def __init__(self, platform, blocked=True, incomplete=False):
                self.platform, self.blocked, self.incomplete = platform, blocked, incomplete
            def snapshot_scope(self):
                return {"platform": self.platform, "project": "fixture/project", "states": "all"}
            def issues_page(self, cursor):
                return {"items": [{"number": 1}, {"number": 2}], "next": None, "complete": True}
            def issue_detail(self, number):
                if number == 1:
                    return {"number": 1, "title": "Spec", "state": "open", "revision": "r1",
                            "body": "Approved fixture spec", "labels": ["spec"], "project": "fixture/project"}
                return {"number": number, "title": "[T2] Render", "state": "open", "revision": "r1", "project": "fixture/project",
                        "body": BODY.replace("Blocked by: none", "Parent: #1\nBlocked by: none"),
                        "labels": ["ticket", "ready-for-agent"]}
            def blockers_page(self, number, cursor):
                if number == 1:
                    return {"items": [], "next": None, "complete": True}
                if cursor is None:
                    return {"items": [], "next": "page2", "complete": False}
                if self.incomplete:
                    raise OSError("provider page missing")
                return {"items": [{"number": 3, "project": "fixture/project"}] if self.blocked else [], "next": None, "complete": True}
        for platform in ("github", "gitea", "gitlab"):
            with self.subTest(platform=platform):
                snapshot = bong_tracker.collect_provider_snapshot(Provider(platform))
                result = bong_tracker.compute_ready_wave(snapshot, 1,
                    lookup=lambda n: snapshot[1] if n == 2 else {"number": n, "state": "open", "project": "fixture/project"}, complete=True)
                self.assertEqual(result["waiting_on_blockers"][0]["number"], 2)
                released = bong_tracker.compute_ready_wave(snapshot, 1,
                    lookup=lambda n: snapshot[1] if n == 2 else {"number": n, "state": "closed", "project": "fixture/project"}, complete=True)
                self.assertEqual(released["wave"][0]["number"], 2)
                unknown = bong_tracker.compute_ready_wave(snapshot, 1,
                    lookup=lambda n: snapshot[1] if n == 2 else {"number": n, "project": "fixture/project"}, complete=True)
                self.assertEqual(unknown["unresolved_blockers"], [3])
                self.assertEqual(unknown["wave"], [])
                cleared = bong_tracker.collect_provider_snapshot(Provider(platform, blocked=False))
                result = bong_tracker.compute_ready_wave(cleared, 1, lookup=lambda n: cleared[1], complete=True)
                self.assertEqual(result["wave"][0]["number"], 2)
                with self.assertRaises((ValueError, RuntimeError, OSError)):
                    bong_tracker.collect_provider_snapshot(Provider(platform, incomplete=True))


class ProtectedDeliveryTests(unittest.TestCase):
    def tracker_for(self, fixture):
        tracker = SyntheticTracker()
        tracker.project_id = fixture.tracker.project_id
        tracker.read_issue = fixture.tracker.read_issue
        tracker.current_spec_revision = fixture.tracker.current_spec_revision
        return tracker

    def test_forged_component_review_cannot_authorize_publication(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder))
            fixture.accept()
            review = copy.deepcopy(fixture.review)
            review["implementer"] = review["cycles"][0]["actor"] = "other-worker"
            fixture.auth.record_event("project-1", fixture.ticket, fixture.attempt, "forged-review",
                {"ordinal": 7, "kind": "independent-review", "record": review}, fixture.generation)
            build = copy.deepcopy(fixture.auth.load_event("project-1", "1", "2", fixture.attempt, "build-event")["payload"])
            build["ordinal"] = 8
            build["bindings"][0]["review_event"] = "forged-review"
            fixture.auth.record_event("project-1", fixture.ticket, fixture.attempt, "forged-build", build, fixture.generation)
            tracker = self.tracker_for(fixture)
            tracker.current_build_context = lambda parent: {"complete": True, "current": fixture.current}
            receipt = {"ticket": fixture.ticket, "attempt": fixture.attempt, "event_id": "forged-build"}
            with self.assertRaises(bong_authority.AuthorityError):
                bong_tracker._verified_build(fixture.auth, tracker, "1", receipt, fixture.verify, "proposal")
            self.assertEqual(tracker.effects, [])


class ProtectedChildCloseTests(unittest.TestCase):
    def integrated_fixture(self, folder, **options):
        fixture = ProtectedAcceptanceFixture(Path(folder), setup_repo=setup_git_candidate, **options)
        component = {"attempt": fixture.attempt, "review_event": "review-event", "integration_operation": "integrate-a"}
        integration = bong_worktree.merge_payload("1", "2", fixture.attempt, fixture.head, fixture.base, "review-event")
        fixture.effect_grant("integrate-a", "integrate-ticket", integration, "integrate-a")
        bong_worktree.merge_ticket("1", "2", fixture.repo, authority=fixture.auth, attempt_key=fixture.attempt,
            expected_head=fixture.head, expected_base=fixture.base, review_event="review-event",
            operation_id="integrate-a", grant_id="integrate-a", verify_observation=fixture.verify)
        return fixture, component, ConnectedCloseTracker(fixture.tracker)

    def observe(self, fixture):
        def verify(kind, value):
            if kind != "integration":
                return True
            result = subprocess.run(["git", "merge-base", "--is-ancestor", value["merged_head"],
                                     "refs/heads/" + value["target_branch"]], cwd=fixture.repo,
                                    check=False, capture_output=True)
            return result.returncode == 0
        return verify

    def close(self, fixture, tracker, ticket, component, operation, *, verify=None, revision="r1"):
        payload = bong_tracker.component_close_request(ticket, revision, component)
        fixture.effect_grant(operation, "close-issue", payload, operation)
        return bong_tracker.ticket_close({}, fixture.repo, ticket, True, parent="1", authority=fixture.auth,
            tracker=tracker, operation_id=operation, grant_id=operation, expected_revision=revision,
            component=component, verify_observation=verify or self.observe(fixture))

    def test_integrated_child_close_unblocks_dependent_before_final_acceptance(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture, component, tracker = self.integrated_fixture(folder, dependent_worker=True)
            request = {"project": "project-1", "parent": "1", "assignment": "3"}
            with self.assertRaises(ValueError):
                bong_hosts._fresh_tracker(tracker, fixture.auth, request)
            with self.assertRaises(ValueError):
                fixture.accept()
            self.assertIsNone(fixture.auth.load_event("project-1", "1", "2", fixture.attempt, "build-event"))
            self.assertTrue(self.close(fixture, tracker, "2", component, "close-a")["closed"])
            observation = bong_hosts._fresh_tracker(tracker, fixture.auth, request)
            self.assertEqual(observation["state"], "ready-for-agent")
            self.assertEqual(observation["blockers"], [2])
            merged_head = fixture.auth.load_operation("project-1", "1", "integrate-a")["proof"]["merged_head"]
            child = fixture.intents["T2"]
            checkout_request = bong_worktree.preparation_payload("1", fixture.repo, merged_head, ticket_id="3",
                                                                scope_fingerprint=child["fingerprint"])
            fixture.effect_grant("prepare-b", "create-ticket-worktree", checkout_request, "prepare-b")
            checkout = bong_worktree.create_ticket_worktree("1", "3", fixture.repo, authority=fixture.auth,
                expected_base=merged_head, operation_id="prepare-b", grant_id="prepare-b", verify_observation=fixture.verify)
            path = checkout["worktree"]
            files = ["tests/second.py"]
            actions = ["edit_test"]
            digest = bong_authority.work_fingerprint("project-1", "1", "3", "attempt-b", path, merged_head,
                                                     "test", actions, child["content"]["touches"], files)
            fixture.approve("work-b-approval", digest)
            fixture.auth.record_work_grant("project-1", "1", "3", "attempt-b", path, merged_head, "test", actions,
                child["content"]["touches"], files, "work-b", fixture.generation,
                approval_id="work-b-approval", starts_at=START, expires_at=END)
            snapshot = decision_snapshot()
            condition = bong_contract.fingerprint(child["content"]["criteria"][0])
            snapshot.update(condition_id="AC-2", condition={"approved": condition, "current": condition},
                            spec_revision=child["content"]["spec_revision"],
                            rules_fingerprint=fixture.current["rules_fingerprint"], tracker_observation=observation,
                            host_request_digest="f" * 64)
            snapshot["owner"].update(expected=fixture.generation, supplied=fixture.generation)
            for key in ("request", "grant"):
                snapshot[key].update(checkout=path, revision=merged_head, files=files)
            def reserve():
                return fixture.auth.reserve("project-1", "1", "3", "attempt-b", fixture.generation,
                    child["fingerprint"], path, merged_head, "test", actions, selectors=child["content"]["touches"],
                    resource_groups=[], user_capacity=1, host_capacity=1, isolation_verified=True, resources_complete=True,
                    decision_snapshot=snapshot, work_grant_id="work-b", host_request_digest="f" * 64)
            with self.assertRaises(bong_authority.AuthorityError):
                reserve()
            release = bong_flow.release_payload("1", "2", fixture.attempt, "integrated", "ready-for-agent", "integrated")
            fixture.effect_grant("release-a", "release-claim", release, "release-a")
            bong_flow.release_ticket({}, fixture.repo, 2, "ready-for-agent", "integrated", authority=fixture.auth,
                parent=1, attempt_key=fixture.attempt, disposition="integrated", operation_id="release-a",
                grant_id="release-a", verify_observation=fixture.verify)
            self.assertEqual(reserve()["state"], "reserved")
            self.assertIsNone(fixture.auth.load_event("project-1", "1", "2", fixture.attempt, "build-event"))

    def test_resolved_human_child_closes_without_a_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture, component, tracker = self.integrated_fixture(folder, human=True, human_dependency=True)
            request = {"project": "project-1", "parent": "1", "assignment": "3"}
            with self.assertRaises(ValueError):
                bong_hosts._fresh_tracker(tracker, fixture.auth, request, accepting=True)
            self.assertTrue(self.close(fixture, tracker, "2", component, "close-a")["closed"])
            fixture.record_human()
            self.assertIsNone(fixture.auth.get_reservation("project-1", "1", "3", "human-op"))
            self.assertTrue(self.close(fixture, tracker, "3", {"human_operation": "human-op"}, "close-human")["closed"])
            self.assertEqual(tracker.source.issues[3]["state"], "closed")
            self.assertTrue(fixture.accept()["state"] in {"recorded", "already_recorded"})
            fact = {"ticket": 3, "local_ref": "T2", "revision": "r2", "state": "closed",
                    "labels": ["in-review", "ticket"], "approved_fingerprint": fixture.intents["T2"]["fingerprint"],
                    "spec_revision": fixture.current["spec_revision"]}
            self.assertEqual(fixture.auth.require_managed_predecessor("project-1", "1", fact,
                                                                      fixture.current["spec_revision"])["state"], "verified")
            fact["labels"] = ["needs-human", "ticket"]
            with self.assertRaises(bong_authority.AuthorityError):
                fixture.auth.require_managed_predecessor("project-1", "1", fact, fixture.current["spec_revision"])

    def test_out_of_band_close_cannot_be_forged_at_the_authority_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture, _, tracker = self.integrated_fixture(folder, dependent_worker=True)
            tracker.source.issues[2].update(state="closed", revision="r2")
            request = {"project": "project-1", "parent": "1", "assignment": "3"}
            with self.assertRaises((ValueError, bong_authority.AuthorityError)):
                bong_hosts._fresh_tracker(tracker, fixture.auth, request)
            child = fixture.intents["T2"]
            criterion = bong_contract.fingerprint(child["content"]["criteria"][0])
            fact = {"ticket": 2, "local_ref": "T1", "revision": "r2", "state": "closed",
                    "labels": ["in-review", "ticket"], "approved_fingerprint": fixture.intents["T1"]["fingerprint"],
                    "spec_revision": child["content"]["spec_revision"]}
            snapshot = {"condition_id": "AC-2", "condition": {"approved": criterion, "current": criterion},
                "spec_revision": child["content"]["spec_revision"], "rules_fingerprint": fixture.current["rules_fingerprint"],
                "request": {"policy_revision": "policy-1"}, "tracker_observation": {
                    "source": "tracker_adapter", "project": "project-1", "parent": "1", "assignment": "3",
                    "spec_revision": child["content"]["spec_revision"], "approved_fingerprint": child["fingerprint"],
                    "state": "ready-for-agent", "issue_state": "open", "parent_state": "open", "parent_holds": False,
                    "blockers": [2], "parent_blockers": [], "dependency_refs": ["T1"], "managed_predecessors": [fact]}}
            with self.assertRaises(bong_authority.AuthorityError):
                fixture.auth.require_tracker_context("project-1", "1", "3", fixture.generation, child["fingerprint"], snapshot)

    def test_pending_managed_close_holds_until_reconciled(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture, component, tracker = self.integrated_fixture(folder, dependent_worker=True)
            request = bong_tracker.component_close_request("2", "r1", component)
            fixture.effect_grant("close-a", "close-issue", request, "close-a")
            options = {"parent": "1", "authority": fixture.auth, "tracker": tracker, "operation_id": "close-a",
                       "grant_id": "close-a", "expected_revision": "r1", "component": component,
                       "verify_observation": self.observe(fixture)}
            tracker.raise_after_submit = True
            with self.assertRaises(ConnectionError):
                bong_tracker.ticket_close({}, fixture.repo, "2", True, **options)
            dependent = {"project": "project-1", "parent": "1", "assignment": "3"}
            with self.assertRaises(bong_authority.AuthorityError):
                bong_hosts._fresh_tracker(tracker, fixture.auth, dependent)
            tracker.raise_after_submit = False
            bong_tracker.ticket_close({}, fixture.repo, "2", True, **options)
            self.assertEqual(bong_hosts._fresh_tracker(tracker, fixture.auth, dependent)["blockers"], [2])
            self.assertEqual([effect[0] for effect in tracker.effects], ["close-issue"])

    def test_reopened_reclosed_or_held_predecessor_cannot_reuse_a_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture, component, tracker = self.integrated_fixture(folder, dependent_worker=True)
            self.close(fixture, tracker, "2", component, "close-a")
            request = {"project": "project-1", "parent": "1", "assignment": "3"}
            predecessor = tracker.source.issues[2]
            predecessor.update(state="open", revision="r3")
            with self.assertRaises(ValueError):
                bong_hosts._fresh_tracker(tracker, fixture.auth, request)
            predecessor.update(state="closed", revision="r4")
            with self.assertRaises(bong_authority.AuthorityError):
                bong_hosts._fresh_tracker(tracker, fixture.auth, request)
            tracker.results["close-a"]["matches"][0]["revision"] = "r4"
            with self.assertRaises(RuntimeError):
                bong_tracker.ticket_close({}, fixture.repo, "2", True, parent="1", authority=fixture.auth,
                    tracker=tracker, operation_id="close-a", grant_id="close-a", expected_revision="r1",
                    component=component, verify_observation=self.observe(fixture))
            predecessor.update(revision="r2", labels=["ticket", "needs-human"])
            with self.assertRaises(ValueError):
                bong_hosts._fresh_tracker(tracker, fixture.auth, request)
            predecessor["labels"] = ["ticket", "in-review"]
            predecessor.pop("revision")
            with self.assertRaises(ValueError):
                bong_hosts._fresh_tracker(tracker, fixture.auth, request)

    def test_revision_bound_whole_build_close_is_also_a_valid_predecessor_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), human=True)
            fixture.accept()
            tracker = ConnectedCloseTracker(fixture.tracker)
            tracker.current_build_context = lambda parent: {"complete": True, "current": fixture.current}
            receipt = {"ticket": fixture.ticket, "attempt": fixture.attempt, "event_id": "build-event"}
            payload = bong_tracker.close_request("2", "r1", receipt)
            fixture.effect_grant("close-full", "close-issue", payload, "close-full")
            bong_tracker.ticket_close({}, fixture.repo, "2", True, parent="1", authority=fixture.auth,
                tracker=tracker, operation_id="close-full", grant_id="close-full", expected_revision="r1",
                acceptance=receipt, verify_observation=fixture.verify)
            fact = {"ticket": 2, "local_ref": "T1", "revision": "r2", "state": "closed",
                    "labels": ["in-review", "ticket"], "approved_fingerprint": fixture.intents["T1"]["fingerprint"],
                    "spec_revision": fixture.current["spec_revision"]}
            self.assertEqual(fixture.auth.require_managed_predecessor("project-1", "1", fact,
                                                                      fixture.current["spec_revision"])["state"], "verified")
            fact["revision"] = "r3"
            with self.assertRaises(bong_authority.AuthorityError):
                fixture.auth.require_managed_predecessor("project-1", "1", fact, fixture.current["spec_revision"])

    def test_interrupted_close_reconciles_without_a_second_submission(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture, component, tracker = self.integrated_fixture(folder)
            request = bong_tracker.component_close_request("2", "r1", component)
            fixture.effect_grant("close-a", "close-issue", request, "close-a")
            options = {"parent": "1", "authority": fixture.auth, "tracker": tracker, "operation_id": "close-a",
                       "grant_id": "close-a", "expected_revision": "r1", "component": component,
                       "verify_observation": self.observe(fixture)}
            tracker.raise_after_submit = True
            with self.assertRaises(ConnectionError):
                bong_tracker.ticket_close({}, fixture.repo, "2", True, **options)
            tracker.raise_after_submit = False
            self.assertTrue(bong_tracker.ticket_close({}, fixture.repo, "2", True, **options)["closed"])
            self.assertEqual([entry[0] for entry in tracker.effects], ["close-issue"])

    def test_stale_or_unverified_child_evidence_never_submits(self):
        for failure in ("missing-integration", "missing-review", "wrong-parent", "hold", "stale-revision",
                        "revoked-policy", "untrusted-integration"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                fixture, component, tracker = self.integrated_fixture(folder)
                parent, revision, observer = "1", "r1", self.observe(fixture)
                if failure == "missing-integration":
                    component["integration_operation"] = "unknown"
                elif failure == "missing-review":
                    component["review_event"] = "unknown"
                elif failure == "wrong-parent":
                    parent = "9"
                elif failure == "hold":
                    tracker.source.issues[2]["labels"] = ["ticket", "blocked"]
                elif failure == "stale-revision":
                    revision = "stale"
                elif failure == "revoked-policy":
                    fixture.auth.revoke_approval("project-1", "policy", fixture.generation)
                else:
                    def observer(kind, value):
                        return kind != "integration"
                payload = bong_tracker.component_close_request("2", revision, component)
                if parent == "1":
                    fixture.effect_grant("close-a", "close-issue", payload, "close-a")
                else:
                    digest = bong_authority.effect_fingerprint("project-1", parent, "close-a", "close-issue", payload)
                    fixture.auth.record_approval("project-1", parent, "wrong-parent-approval", digest, "human", fixture.generation)
                    fixture.auth.record_effect_grant("project-1", parent, "close-a", "close-issue", payload, "close-a",
                        fixture.generation, approval_id="wrong-parent-approval", starts_at=START, expires_at=END)
                with self.assertRaises((ValueError, RuntimeError)):
                    bong_tracker.ticket_close({}, fixture.repo, "2", True, parent=parent, authority=fixture.auth,
                        tracker=tracker, operation_id="close-a", grant_id="close-a", expected_revision=revision,
                        component=component, verify_observation=observer)
                self.assertEqual(tracker.effects, [])

    def test_human_close_requires_current_decision_and_no_hold(self):
        for failure in ("missing-decision", "human-hold", "untrusted-decision"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                fixture, _, tracker = self.integrated_fixture(folder, human=True)
                component = {"human_operation": "human-op"}
                observer = self.observe(fixture)
                if failure == "missing-decision":
                    component["human_operation"] = "unknown"
                elif failure == "human-hold":
                    tracker.source.issues[3]["labels"] = ["ticket", "needs-human"]
                else:
                    def observer(kind, value):
                        return kind != "human"
                payload = bong_tracker.component_close_request("3", "r1", component)
                fixture.effect_grant("close-human", "close-issue", payload, "close-human")
                with self.assertRaises((ValueError, RuntimeError)):
                    bong_tracker.ticket_close({}, fixture.repo, "3", True, parent="1", authority=fixture.auth,
                        tracker=tracker, operation_id="close-human", grant_id="close-human", expected_revision="r1",
                        component=component, verify_observation=observer)
                self.assertEqual(tracker.effects, [])



class ProtectedPublicationTests(unittest.TestCase):
    tracker_for = ProtectedDeliveryTests.tracker_for

    def test_publication_rechecks_new_tracker_holds(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), human=True)
            fixture.accept()
            tracker = self.tracker_for(fixture)
            tracker.current_build_context = lambda parent: {"complete": True, "current": fixture.current}
            receipt = {"ticket": fixture.ticket, "attempt": fixture.attempt, "event_id": "build-event"}
            for number in (1, 2, 3):
                issue = fixture.tracker.issues[number]
                previous = issue["labels"]
                issue["labels"] = ["spec", "blocked"] if number == 1 else ["ticket", "blocked"]
                with self.subTest(number=number), self.assertRaises(ValueError):
                    bong_tracker._verified_build(fixture.auth, tracker, "1", receipt, fixture.verify, "proposal")
                issue["labels"] = previous
            fixture.tracker.issues[2]["state"] = "closed"
            self.assertEqual(bong_tracker._verified_build(fixture.auth, tracker, "1", receipt,
                                                         fixture.verify, "proposal"), fixture.current)

    def test_close_and_interrupted_proposal_use_protected_acceptance(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), human=True)
            fixture.accept()
            receipt = {"ticket": fixture.ticket, "attempt": fixture.attempt, "event_id": "build-event"}
            tracker = self.tracker_for(fixture)
            tracker.current_build_context = lambda parent: {"complete": True, "current": fixture.current}
            tracker.publication_readiness = lambda parent: {"complete": True, "ready": True,
                **{key: fixture.current[key] for key in ("head", "base", "destination")}}
            tracker.current[2] = {"complete": True, "issue": {"number": 2, "state": "open", "revision": "r1",
                                  "labels": ["ticket"], "body": "Parent: #1"}}
            submit = tracker.submit
            def close_and_sync(kind, payload, operation_id):
                result = submit(kind, payload, operation_id)
                if kind == "close-issue":
                    tracker.current[2]["issue"]["state"] = "closed"
                    tracker.current[2]["issue"]["revision"] = "r2"
                    fixture.tracker.issues[2]["state"] = "closed"
                    fixture.tracker.issues[2]["revision"] = "r2"
                return result
            tracker.submit = close_and_sync
            close = bong_tracker.close_request("2", "r1", receipt)
            fixture.effect_grant("close", "close-issue", close, "close-grant")
            result = bong_tracker.ticket_close({}, fixture.repo, "2", True, parent="1", authority=fixture.auth,
                tracker=tracker, operation_id="close", grant_id="close-grant", expected_revision="r1",
                acceptance=receipt, verify_observation=fixture.verify)
            self.assertTrue(result["closed"])
            tracker.current[2]["issue"]["state"] = "open"
            fixture.tracker.issues[2]["state"] = "open"
            with self.assertRaises(ValueError):
                bong_tracker.ticket_close({}, fixture.repo, "2", True, parent="1", authority=fixture.auth,
                    tracker=tracker, operation_id="close", grant_id="close-grant", expected_revision="r1",
                    acceptance=receipt, verify_observation=fixture.verify)
            self.assertEqual([effect[0] for effect in tracker.effects], ["close-issue"])
            tracker.current[2]["issue"]["state"] = "closed"
            fixture.tracker.issues[2]["state"] = "closed"
            proposal = {**{key: fixture.current[key] for key in ("head", "base", "destination")},
                        "title": "Review build", "body": "Please review.", "draft": True}
            payload = bong_tracker.proposal_request("1", proposal, receipt, "proposal")
            fixture.effect_grant("proposal", "create-proposal", payload, "proposal-grant")
            tracker.raise_after_submit = True
            with self.assertRaises(ConnectionError):
                bong_tracker.publish_accepted_proposal(fixture.auth, tracker, "1", proposal, receipt,
                                                       fixture.verify, "proposal", "proposal-grant")
            tracker.raise_after_submit = False
            out = bong_tracker.publish_accepted_proposal(fixture.auth, tracker, "1", proposal, receipt,
                                                          fixture.verify, "proposal", "proposal-grant")
            self.assertEqual(out["url"], "https://fixture.invalid/proposals/1")
            self.assertEqual([effect[0] for effect in tracker.effects], ["close-issue", "create-proposal"])

    def test_stale_build_context_holds_before_proposal_submission(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder))
            fixture.accept()
            receipt = {"ticket": fixture.ticket, "attempt": fixture.attempt, "event_id": "build-event"}
            tracker = self.tracker_for(fixture)
            tracker.current_build_context = lambda parent: {"complete": True,
                "current": {**fixture.current, "head": "c" * 40}}
            proposal = {**{key: fixture.current[key] for key in ("head", "base", "destination")},
                        "title": "Review build", "body": "Please review.", "draft": True}
            payload = bong_tracker.proposal_request("1", proposal, receipt, "proposal")
            fixture.effect_grant("proposal", "create-proposal", payload, "proposal-grant")
            with self.assertRaises((ValueError, RuntimeError)):
                bong_tracker.publish_accepted_proposal(fixture.auth, tracker, "1", proposal, receipt,
                                                       fixture.verify, "proposal", "proposal-grant")
            self.assertEqual(tracker.effects, [])

class GitHubCreationReadbackTests(unittest.TestCase):
    def test_parent_pages_exclude_pull_requests_and_check_detail(self):
        payload = {"title": "Spec", "body": "Scope\n\n<!-- bong-operation: op -->\n"}
        issue = {"id": 4, "number": 7, "title": "Spec", "body": payload["body"],
                 "state": "open", "repository_url": "https://api.github.com/repos/acme/repo"}
        paths = {"/repos/acme/repo/issues?state=all&sort=created&direction=asc&per_page=100&page=1": [issue, {**issue, "pull_request": {}}],
                 "/repos/acme/repo/issues/7": issue}
        result = bong_tracker.github_creation_readback("github.com/acme/repo", "create-parent", payload, "op", paths.__getitem__)
        self.assertTrue(result["complete"])
        self.assertEqual(result["matches"][0]["number"], 7)
        paths["/repos/acme/repo/issues/7"] = {**issue, "id": 5}
        self.assertFalse(bong_tracker.github_creation_readback("github.com/acme/repo", "create-parent", payload, "op", paths.__getitem__)["complete"])

    def test_proposal_checks_refs_and_duplicate_candidates(self):
        proposal = {"head": "a" * 40, "base": "b" * 40, "destination": "main", "title": "Review", "body": "Review it", "draft": True}
        payload = bong_tracker.proposal_request("1", proposal, {}, "op")
        repo = {"id": 42, "full_name": "acme/repo"}
        pr = {"id": 8, "number": 9, "html_url": "https://github.com/acme/repo/pull/9", "title": "Review", "body": payload["body"], "draft": True, "state": "open", "head": {"sha": proposal["head"], "ref": "feature", "repo": repo}, "base": {"sha": proposal["base"], "ref": "main", "repo": repo}}
        paths = {"/repos/acme/repo/pulls?state=all&sort=created&direction=asc&per_page=100&page=1": [pr], "/repos/acme/repo/pulls/9": pr,
                 "/repos/acme/repo/git/ref/heads/feature": {"ref": "refs/heads/feature", "object": {"type": "commit", "sha": proposal["head"]}},
                 "/repos/acme/repo/git/ref/heads/main": {"ref": "refs/heads/main", "object": {"type": "commit", "sha": proposal["base"]}}}
        def read():
            return bong_tracker.github_creation_readback("https://github.com/acme/repo", "create-proposal", payload, "op", paths.__getitem__)
        self.assertEqual(read()["matches"][0]["parent"], 1)
        detail_path = "/repos/acme/repo/pulls/9"
        paths[detail_path] = {**pr, "head": {**pr["head"], "repo": {**repo, "updated_at": "later"}}}
        self.assertEqual(read()["matches"][0]["parent"], 1)
        paths[detail_path] = pr
        listing = "/repos/acme/repo/pulls?state=all&sort=created&direction=asc&per_page=100&page=1"
        paths[listing] = []
        self.assertFalse(read()["complete"])
        paths[listing] = [pr]
        detail = "/repos/acme/repo/pulls/9"
        for bad_head in ({**pr["head"], "sha": ""}, {**pr["head"], "ref": "../main"},
                         {**pr["head"], "sha": "c" * 40}):
            paths[detail] = {**pr, "head": bad_head}
            self.assertFalse(read()["complete"])
        paths[detail] = pr
        ref = "/repos/acme/repo/git/ref/heads/feature"
        saved_ref = paths[ref]
        paths[ref] = {"ref": "refs/heads/other", "object": {"type": "commit", "sha": proposal["head"]}}
        self.assertFalse(read()["complete"])
        paths[ref] = saved_ref
        paths["/repos/acme/repo/git/ref/heads/main"] = {"object": {"sha": "c" * 40}}
        self.assertFalse(read()["complete"])
        paths["/repos/acme/repo/pulls?state=all&sort=created&direction=asc&per_page=100&page=1"] = [pr, {**pr, "number": 10}]
        self.assertEqual(len(read()["matches"]), 2)

    def test_parent_rejects_partial_or_conflicting_marker_evidence(self):
        payload = {"title": "Spec", "body": "<!-- bong-operation: op -->\n"}
        issue = {"id": 4, "number": 7, "title": "Spec", "body": payload["body"],
                 "state": "open", "repository_url": "https://api.github.com/repos/acme/repo"}
        listing = "/repos/acme/repo/issues?state=all&sort=created&direction=asc&per_page=100&page=1"
        detail = "/repos/acme/repo/issues/7"
        paths = {listing: [issue], detail: issue}
        def read():
            return bong_tracker.github_creation_readback("github.com/acme/repo", "create-parent", payload, "op", paths.__getitem__)
        paths[listing] = [{k: v for k, v in issue.items() if k != "body"}]
        self.assertFalse(read()["complete"])
        paths[listing] = [issue]
        paths[detail] = {**issue, "id": True}
        self.assertFalse(read()["complete"])
        paths[detail] = {**issue, "body": payload["body"] + "<!-- bong-operation: other -->\n"}
        self.assertFalse(read()["complete"])
