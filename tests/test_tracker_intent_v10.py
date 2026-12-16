"""Protected tracker contracts using a real authority and synthetic providers.

These fixtures establish offline behavior only. They do not qualify a live host
or provider, and execution belongs in a separately authorized target.
"""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
import bong_authority
import bong_tracker
from test_acceptance_v10 import ProtectedAcceptanceFixture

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
            obj = {"number": payload["ticket"], "state": "closed"}
        elif kind == "create-proposal":
            obj = {**payload, "url": "https://fixture.invalid/proposals/1"}
        else:
            obj = copy.deepcopy(payload)
        self.results[operation_id] = {"complete": True, "matches": [obj]}
        if self.raise_after_submit:
            raise ConnectionError("lost response")

    def readback(self, kind, payload, operation_id):
        return copy.deepcopy(self.results.get(operation_id, {"complete": True, "matches": []}))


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
            close = bong_tracker.close_request("2", "r1", receipt)
            fixture.effect_grant("close", "close-issue", close, "close-grant")
            result = bong_tracker.ticket_close({}, fixture.repo, "2", True, parent="1", authority=fixture.auth,
                tracker=tracker, operation_id="close", grant_id="close-grant", expected_revision="r1",
                acceptance=receipt, verify_observation=fixture.verify)
            self.assertTrue(result["closed"])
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
