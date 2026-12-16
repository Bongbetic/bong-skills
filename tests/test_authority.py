"""Inert-source contract tests; fixture callbacks are not live qualification."""
from __future__ import annotations
import copy
import tempfile
import unittest
from pathlib import Path
import helpers  # noqa: F401
from bong_authority import (Authority, AuthorityError, effect_fingerprint, intent_set_fingerprint,
                            policy_fingerprint, work_fingerprint)
from bong_contract import fingerprint as intent_fingerprint
from test_decisions import snapshot, cycle


START = "2020-01-01T00:00:00+00:00"
END = "2100-01-01T00:00:00+00:00"


class TestProtectedAuthority(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.repo, self.common, self.store = root / "repo", root / "common", root / "protected"
        for path in (self.repo, self.common, self.store):
            path.mkdir(mode=0o700)
        self.db = self.store / "state ?#%.sqlite"
        self.boundary = lambda *args: True
        self.verify = lambda *args: True
        self.actor = lambda *args: True
        self.mark = lambda *args: True
        self.auth = Authority.create(self.repo, self.db, "project-1", "owner-1", self.common,
            verify_boundary=self.boundary, verify_settlement=self.verify, verify_actor=self.actor, effect_marker=self.mark)
        self.generation = self.auth.owner_generation()

    def approve(self, approval, parent, digest):
        self.auth.record_approval("project-1", parent, approval, digest, "human", self.generation)

    def effect_grant(self, parent, operation_id, kind, payload, grant_id):
        digest = effect_fingerprint("project-1", parent, operation_id, kind, payload)
        self.approve("approval-" + grant_id, parent, digest)
        self.auth.record_effect_grant("project-1", parent, operation_id, kind, payload, grant_id, self.generation,
                                      approval_id="approval-" + grant_id, starts_at=START, expires_at=END)

    def test_pending_receipt_replay_settlement_and_conflicting_payload(self):
        payload = {"title": "approved fixture"}
        self.effect_grant("parent", "operation-1", "issue", payload, "grant-1")
        args = ("project-1", "parent", "operation-1", "issue", payload, self.generation)
        self.assertEqual(self.auth.begin_operation(*args, grant_id="grant-1")["state"], "new")
        self.assertEqual(self.auth.begin_operation(*args, grant_id="grant-1")["state"], "pending")
        self.assertEqual(self.auth.require_effect(*args, grant_id="grant-1")["state"], "pending")
        with self.assertRaises(AuthorityError):
            self.auth.require_effect("project-1", "other-parent", "operation-1", "issue", payload,
                                     self.generation, grant_id="grant-1")
        with self.assertRaises(AuthorityError):
            self.auth.begin_operation("project-1", "parent", "operation-1", "issue", {"title": "changed"}, self.generation, grant_id="grant-1")
        proof = {"readback": "issue-1"}
        self.assertEqual(self.auth.finish_operation("project-1", "parent", "operation-1", "completed", self.generation, proof=proof)["state"], "completed")
        self.assertEqual(self.auth.finish_operation("project-1", "parent", "operation-1", "completed", self.generation, proof=proof)["state"], "completed")
        self.assertEqual(self.auth.begin_operation(*args, grant_id="grant-1")["state"], "completed")
        with self.assertRaises(AuthorityError):
            self.auth.finish_operation("project-1", "parent", "operation-1", "completed", self.generation, proof={"readback": "other"})

    def test_pending_effect_cannot_outlive_its_grant(self):
        payload = {"title": "fixture"}
        self.effect_grant("parent", "operation-1", "issue", payload, "grant-1")
        args = ("project-1", "parent", "operation-1", "issue", payload, self.generation)
        self.auth.begin_operation(*args, grant_id="grant-1")
        self.auth.revoke_approval("project-1", "approval-grant-1", self.generation)
        with self.assertRaises(AuthorityError):
            self.auth.require_effect(*args, grant_id="grant-1")
        self.assertEqual(self.auth.begin_operation(*args, grant_id="grant-1")["state"], "pending")

    def test_create_identity_blocks_new_ids_until_confirmed_absent(self):
        for kind, parent, body in (("create-parent", "plan", "parent"),
                                   ("create-assignment", "parent", "<!-- bong-v10-assignment: T1 -->\n<!-- bong-operation: first -->\n")):
            payload = {"body": body}
            for op in ("first", "second", "third"):
                self.effect_grant(parent, op, kind, payload, kind + op)
            def args(op):
                return ("project-1", parent, op, kind, payload, self.generation)
            self.auth.begin_operation(*args("first"), grant_id=kind + "first")
            with self.assertRaises(AuthorityError):
                self.auth.begin_operation(*args("second"), grant_id=kind + "second")
            self.auth.finish_operation("project-1", parent, "first", "confirmed_absent", self.generation, proof={"absent": True})
            self.assertEqual(self.auth.begin_operation(*args("second"), grant_id=kind + "second")["state"], "new")
            self.auth.finish_operation("project-1", parent, "second", "completed", self.generation, proof={"created": True})
            self.assertEqual(self.auth.begin_operation(*args("second"), grant_id=kind + "second")["state"], "completed")
            with self.assertRaises(AuthorityError):
                self.auth.begin_operation(*args("third"), grant_id=kind + "third")

    def test_create_identity_survives_parent_binding_and_distinguishes_assignments(self):
        parent_payload = {"body": "plan"}
        self.effect_grant("plan", "parent-op", "create-parent", parent_payload, "parent-op")
        self.auth.begin_operation("project-1", "plan", "parent-op", "create-parent", parent_payload,
                                  self.generation, grant_id="parent-op")
        self.auth.finish_operation("project-1", "plan", "parent-op", "completed", self.generation, proof={"created": True})
        self.auth.bind_parent("project-1", "plan", "101", self.generation)
        self.effect_grant("101", "parent-other", "create-parent", parent_payload, "parent-other")
        with self.assertRaises(AuthorityError):
            self.auth.begin_operation("project-1", "plan", "parent-other", "create-parent", parent_payload,
                                      self.generation, grant_id="parent-other")
        for ref in ("T1", "T2"):
            payload = {"body": f"<!-- bong-v10-assignment: {ref} -->\n<!-- bong-operation: {ref} -->\n"}
            self.effect_grant("101", ref, "create-assignment", payload, ref)
            self.assertEqual(self.auth.begin_operation("project-1", "101", ref, "create-assignment", payload,
                                                      self.generation, grant_id=ref)["state"], "new")

    def test_proposal_identity_ignores_title_and_draft(self):
        first = {"head": "a", "base": "b", "destination": "main", "title": "one", "draft": True}
        second = {**first, "title": "two", "draft": False}
        self.effect_grant("p", "one", "create-proposal", first, "one")
        self.effect_grant("p", "two", "create-proposal", second, "two")
        self.auth.begin_operation("project-1", "p", "one", "create-proposal", first, self.generation, grant_id="one")
        with self.assertRaises(AuthorityError):
            self.auth.begin_operation("project-1", "p", "two", "create-proposal", second, self.generation, grant_id="two")
        self.auth.finish_operation("project-1", "p", "one", "confirmed_absent", self.generation, proof={})
        self.assertEqual(self.auth.begin_operation("project-1", "p", "two", "create-proposal", second, self.generation, grant_id="two")["state"], "new")

    def test_pending_proposal_blocks_changed_build_until_settled(self):
        first = {"head": "a", "base": "b", "destination": "main"}
        second = {**first, "head": "new-tip"}
        self.effect_grant("p", "one", "create-proposal", first, "one")
        self.effect_grant("p", "two", "create-proposal", second, "two")
        self.auth.begin_operation("project-1", "p", "one", "create-proposal", first, self.generation, grant_id="one")
        with self.assertRaises(AuthorityError):
            self.auth.begin_operation("project-1", "p", "two", "create-proposal", second, self.generation, grant_id="two")
        self.auth.finish_operation("project-1", "p", "one", "completed", self.generation, proof={})
        self.assertEqual(self.auth.begin_operation("project-1", "p", "two", "create-proposal", second, self.generation, grant_id="two")["state"], "new")

    def test_launch_progress_fences_reissue_and_settlement(self):
        import json
        digest = "d" * 64
        with self.auth._transaction(self.generation) as db:
            for op in ("accepted", "issued"):
                db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?,?)", ("project-1", "p", op, "launch", json.dumps({"host_request_digest": digest}), "hash", self.generation, "pending", None, None))
        def mark(op, stage, handle=None):
            return self.auth.mark_launch_progress("project-1", "p", op, self.generation, digest, stage, handle=handle)
        self.assertTrue(mark("accepted", "accepted", "handle-1"))
        self.assertFalse(mark("accepted", "accepted", "handle-1"))
        for outcome, proof in (("confirmed_absent", {}), ("completed", {"handle": "other"})):
            with self.assertRaises(AuthorityError):
                self.auth.finish_operation("project-1", "p", "accepted", outcome, self.generation, proof=proof)
        self.auth.finish_operation("project-1", "p", "accepted", "completed", self.generation, proof={"handle": "handle-1"})
        self.assertTrue(mark("issued", "issued"))
        self.assertFalse(mark("issued", "issued"))
        with self.assertRaises(AuthorityError):
            self.auth.finish_operation("project-1", "p", "issued", "completed", self.generation, proof={})
        self.assertTrue(mark("issued", "claiming"))
        self.assertFalse(mark("issued", "claiming"))

    def test_cross_parent_resource_claim_and_release_leave_other_reservation_intact(self):
        rules = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        self.approve("policy-reservations", "parent-a", policy_fingerprint("project-1", "policy-1", "none_approved", rules))
        self.auth.record_policy("project-1", "parent-a", "policy-1", "none_approved", rules, "policy-reservations", self.generation)
        def reserve(parent, assignment, attempt, filename, groups):
            checkout = self.repo / assignment
            checkout.mkdir(exist_ok=True)
            selectors = ["literal:" + filename]
            criterion = {"id": "AC-1", "text": "The result works."}
            content = {"touches": selectors, "criteria": [criterion], "spec_revision": "f" * 64,
                       "dependencies": [], "initial_state": "ready-for-agent"}
            intents = {assignment: {"content": content, "fingerprint": intent_fingerprint(content)}}
            self.approve("intent-" + assignment, parent, intent_set_fingerprint(intents))
            self.auth.save_intents("project-1", parent, intents, self.generation, approval="intent-" + assignment)
            ticket = "11" if assignment == "a" else "12"
            self.auth.bind_ticket("project-1", parent, assignment, ticket, intents[assignment]["fingerprint"], self.generation)
            data = snapshot()
            data["host_request_digest"] = "d" * 64
            data["condition_id"], data["spec_revision"], data["rules_fingerprint"] = "AC-1", "f" * 64, rules
            data["condition"] = {"approved": intent_fingerprint(criterion), "current": intent_fingerprint(criterion)}
            data["tracker_observation"] = {"source": "tracker_adapter", "project": "project-1", "parent": parent,
                "assignment": ticket, "spec_revision": "f" * 64, "approved_fingerprint": intents[assignment]["fingerprint"],
                "state": "ready-for-agent", "issue_state": "open", "parent_state": "open", "parent_holds": False,
                "blockers": [], "parent_blockers": [], "dependency_refs": []}
            data["owner"].update(expected=self.generation, supplied=self.generation)
            for key in ("request", "grant"):
                data[key].update(checkout=str(checkout), files=[filename])
            work = work_fingerprint("project-1", parent, assignment, attempt, str(checkout), "revision-1",
                                    "test", ["edit_test"], selectors, [filename])
            self.approve("work-approval-" + assignment, parent, work)
            self.auth.record_work_grant("project-1", parent, assignment, attempt, str(checkout), "revision-1",
                "test", ["edit_test"], selectors, [filename], "work-" + assignment, self.generation,
                approval_id="work-approval-" + assignment, starts_at=START, expires_at=END)
            return (parent, assignment, attempt, intents[assignment]["fingerprint"], str(checkout), selectors, data, groups)
        first = reserve("parent-a", "a", "attempt-a", "src/a.py", ["database"])
        second = reserve("parent-b", "b", "attempt-b", "src/b.py", ["database"])
        def request(item, groups):
            parent, assignment, attempt, fingerprint, checkout, selectors, data, _ = item
            return self.auth.reserve("project-1", parent, assignment, attempt, self.generation, fingerprint,
                checkout, "revision-1", "test", ["edit_test"], selectors=selectors, resource_groups=groups,
                user_capacity=2, host_capacity=2, isolation_verified=True, resources_complete=True,
                decision_snapshot=data, work_grant_id="work-" + assignment, host_request_digest="d" * 64)
        receipt = request(first, first[-1])
        with self.assertRaises(AuthorityError):
            request(second, second[-1])
        request(second, ["independent"])
        self.auth.finish_operation("project-1", "parent-a", receipt["operation_id"], "confirmed_absent",
                                   self.generation, proof={"not_submitted": True})
        self.auth.settle("project-1", "parent-a", "a", "attempt-a", self.generation, proof={"writer_stopped": True})
        payload = {"parent": "parent-a", "ticket": "a", "attempt": "attempt-a", "disposition": "reconciled-release",
                   "to": "blocked", "reason": "witnessed refusal"}
        self.effect_grant("parent-a", "release-a", "release-claim", payload, "release-a")
        self.auth.begin_operation("project-1", "parent-a", "release-a", "release-claim", payload,
                                  self.generation, grant_id="release-a")
        self.auth.finish_operation("project-1", "parent-a", "release-a", "completed", self.generation,
                                   proof={"release": payload})
        with self.assertRaises(AuthorityError):
            self.auth.release("project-1", "parent-b", "a", "attempt-a", self.generation,
                              operation_id="release-a", grant_id="release-a", payload=payload)
        self.assertEqual(self.auth.release("project-1", "parent-a", "a", "attempt-a", self.generation,
                                           operation_id="release-a", grant_id="release-a", payload=payload)["state"], "released")
        self.assertEqual(self.auth.get_reservation("project-1", "parent-b", "b", "attempt-b")["state"], "reserved")

    def test_transfer_blocks_pending_invalidates_grants_and_rejects_old_handle(self):
        payload = {"title": "fixture"}
        self.effect_grant("parent", "operation-1", "issue", payload, "grant-1")
        self.effect_grant("parent", "operation-2", "issue", payload, "grant-2")
        self.auth.begin_operation("project-1", "parent", "operation-1", "issue", payload, self.generation, grant_id="grant-1")
        details = {"version": 1, "parent": "parent", "scope_revision": "rev-1", "assignment": None, "attempt": None,
                   "checkout": str(self.repo), "base": "base-1", "permission_limits": "test",
                   "expected_return": "review", "claim_location": "protected"}
        self.approve("scope-approval", "parent", "scope")
        transfer_payload = {"recipient": "owner-2", "scope_fingerprint": "scope", "details": details}
        self.effect_grant("parent", "transfer:transfer-1", "owner-transfer", transfer_payload, "transfer-grant")
        self.auth.prepare_transfer("project-1", "transfer-1", "owner-2", self.generation, scope_fingerprint="scope", details=details, grant_id="transfer-grant")
        self.auth.ack_transfer("project-1", "transfer-1", "owner-2", "scope", self.generation, proof={"identity": "observed"})
        with self.assertRaises(AuthorityError):
            self.auth.commit_transfer("project-1", "transfer-1", self.generation)
        self.auth.finish_operation("project-1", "parent", "operation-1", "confirmed_absent", self.generation, proof={"settled": True})
        self.auth.commit_transfer("project-1", "transfer-1", self.generation)
        new_generation = self.auth.owner_generation()
        with self.assertRaises(AuthorityError):
            self.auth.require_owner(new_generation)
        new_owner = Authority.open_existing(self.repo, authority_path=self.db, verify_boundary=self.boundary,
            verify_settlement=self.verify, verify_actor=self.actor, actor_id="owner-2", effect_marker=self.mark)
        self.assertEqual(new_owner.require_owner(new_generation)["owner_generation"], new_generation)
        with self.assertRaises(AuthorityError):
            new_owner.commit_transfer("project-1", "transfer-1", new_generation)
        with self.assertRaises(AuthorityError):
            new_owner.begin_operation("project-1", "parent", "operation-2", "issue", payload, new_generation, grant_id="grant-2")
        with self.assertRaises(AuthorityError):
            self.auth.record_event("project-1", "assignment", "attempt", "late", {"ordinal": 1}, new_generation)
        quarantined = new_owner.quarantine_event("project-1", "assignment", "attempt", "late", {"ordinal": 1},
                                                 self.generation, new_generation, proof={"source": "host"})
        self.assertEqual(quarantined["state"], "quarantined")

    def test_refuses_missing_boundary_or_migration_marker(self):
        with self.assertRaises(AuthorityError):
            Authority.open_existing(self.repo)
        without_marker = Authority.open_existing(self.repo, authority_path=self.db, verify_boundary=self.boundary,
            verify_settlement=self.verify, verify_actor=self.actor, actor_id="owner-1")
        with self.assertRaises(AuthorityError):
            without_marker.record_approval("project-1", "parent", "id", "hash", "human", self.generation)

    def _work_grant(self, phase, actions, selectors, files, grant_id):
        digest = work_fingerprint("project-1", "parent", "local-1", "attempt-1", str(self.repo), "revision-1",
                                  phase, actions, selectors, files)
        self.approve("approval-" + grant_id, "parent", digest)
        self.auth.record_work_grant("project-1", "parent", "local-1", "attempt-1", str(self.repo), "revision-1",
            phase, actions, selectors, files, grant_id, self.generation,
            approval_id="approval-" + grant_id, starts_at=START, expires_at=END)

    def test_human_only_intent_cannot_reserve_a_worker_after_relabeling(self):
        rules = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        self.approve("human-policy", "human-parent", policy_fingerprint("project-1", "policy-1", "none_approved", rules))
        self.auth.record_policy("project-1", "human-parent", "policy-1", "none_approved", rules,
                                "human-policy", self.generation)
        for index, initial in enumerate(("needs-human", "needs-grilling")):
            parent, assignment, attempt = "human-parent-" + str(index), "3", "human-attempt-" + str(index)
            criterion = {"id": "AC-1", "text": "A person decides."}
            selectors, files = ["literal:tests/example.py"], ["tests/example.py"]
            content = {"touches": selectors, "criteria": [criterion], "spec_revision": "f" * 64,
                       "dependencies": [], "initial_state": initial}
            intents = {"H1": {"content": content, "fingerprint": intent_fingerprint(content)}}
            self.approve("human-intent-" + str(index), parent, intent_set_fingerprint(intents))
            self.auth.save_intents("project-1", parent, intents, self.generation, approval="human-intent-" + str(index))
            self.auth.bind_ticket("project-1", parent, "H1", assignment, intents["H1"]["fingerprint"], self.generation)
            data = snapshot()
            data.update(host_request_digest="d" * 64, condition_id="AC-1", spec_revision="f" * 64,
                        rules_fingerprint=rules, condition={"approved": intent_fingerprint(criterion),
                                                            "current": intent_fingerprint(criterion)})
            data["owner"].update(expected=self.generation, supplied=self.generation)
            for part in ("request", "grant"):
                data[part].update(checkout=str(self.repo), files=files)
            data["tracker_observation"] = {"source": "tracker_adapter", "project": "project-1", "parent": parent,
                "assignment": assignment, "spec_revision": "f" * 64, "approved_fingerprint": intents["H1"]["fingerprint"],
                "state": "ready-for-agent", "issue_state": "open", "parent_state": "open", "parent_holds": False,
                "blockers": [], "parent_blockers": [], "dependency_refs": []}
            digest = work_fingerprint("project-1", parent, assignment, attempt, str(self.repo), "revision-1",
                                      "test", ["edit_test"], selectors, files)
            grant = "human-work-" + str(index)
            self.approve("approval-" + grant, parent, digest)
            self.auth.record_work_grant("project-1", parent, assignment, attempt, str(self.repo), "revision-1",
                "test", ["edit_test"], selectors, files, grant, self.generation,
                approval_id="approval-" + grant, starts_at=START, expires_at=END)
            with self.subTest(initial=initial), self.assertRaisesRegex(AuthorityError, "human-only"):
                self.auth.reserve("project-1", parent, assignment, attempt, self.generation, intents["H1"]["fingerprint"],
                    str(self.repo), "revision-1", "test", ["edit_test"], selectors=selectors, resource_groups=[],
                    user_capacity=1, host_capacity=1, isolation_verified=True, resources_complete=True,
                    decision_snapshot=data, work_grant_id=grant, host_request_digest="d" * 64)
            self.assertIsNone(self.auth.get_reservation("project-1", parent, assignment, attempt))

    def test_witnessed_red_implementation_and_green_review(self):
        selectors = ["literal:tests/example.py", "literal:src/app.py"]
        criterion = {"id": "AC-1", "text": "The result works."}
        condition = intent_fingerprint(criterion)
        content = {"touches": selectors, "title": "fixture", "criteria": [criterion], "spec_revision": "f" * 64,
                   "initial_state": "ready-for-agent"}
        intents = {"local-1": {"fingerprint": intent_fingerprint(content), "content": content}}
        self.approve("intent-approval", "parent", intent_set_fingerprint(intents))
        self.auth.save_intents("project-1", "parent", intents, self.generation, approval="intent-approval")
        self.auth.bind_ticket("project-1", "parent", "local-1", "2", intents["local-1"]["fingerprint"], self.generation)
        data = snapshot()
        data["host_request_digest"] = "d" * 64
        data["condition_id"], data["spec_revision"] = "AC-1", "f" * 64
        data["rules_fingerprint"] = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        data["tracker_observation"] = {"source": "tracker_adapter", "project": "project-1", "parent": "parent",
            "assignment": "2", "spec_revision": "f" * 64, "approved_fingerprint": intents["local-1"]["fingerprint"],
            "state": "ready-for-agent", "issue_state": "open", "parent_state": "open", "parent_holds": False,
            "blockers": [], "parent_blockers": [], "dependency_refs": []}
        data["condition"] = {"approved": condition, "current": condition}
        data["owner"].update(expected=self.generation, supplied=self.generation)
        data["request"].update(checkout=str(self.repo))
        data["grant"].update(checkout=str(self.repo))
        self._work_grant("test", ["edit_test"], selectors, ["tests/example.py"], "test-grant")
        rules = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        self.approve("policy-approval", "parent", policy_fingerprint("project-1", "policy-1", "none_approved", rules))
        self.auth.record_policy("project-1", "parent", "policy-1", "none_approved", rules, "policy-approval", self.generation)
        kwargs = dict(selectors=selectors, resource_groups=[], user_capacity=1, host_capacity=1,
                      isolation_verified=True, resources_complete=True, decision_snapshot=data, work_grant_id="test-grant",
                      host_request_digest="d" * 64)
        bad = copy.deepcopy(kwargs)
        bad["decision_snapshot"]["request"]["files"] = ["other.py"]
        bad["decision_snapshot"]["grant"]["files"] = ["other.py"]
        with self.assertRaises(AuthorityError):
            self.auth.reserve("project-1", "parent", "local-1", "attempt-1", self.generation,
                              intents["local-1"]["fingerprint"], str(self.repo), "revision-1", "test", ["edit_test"], **bad)
        reserved = self.auth.reserve("project-1", "parent", "local-1", "attempt-1", self.generation,
                    intents["local-1"]["fingerprint"], str(self.repo), "revision-1", "test", ["edit_test"], **kwargs)
        self.effect_grant("parent", reserved["operation_id"], "launch", reserved["launch_payload"], "launch-grant")
        self.auth.begin_operation("project-1", "parent", reserved["operation_id"], "launch", reserved["launch_payload"], self.generation, grant_id="launch-grant", decision_snapshot=data, work_grant_id="test-grant")
        stale = copy.deepcopy(data)
        stale["host_request_digest"] = "e" * 64
        with self.assertRaises(AuthorityError):
            self.auth.require_effect("project-1", "parent", reserved["operation_id"], "launch",
                                     reserved["launch_payload"], self.generation, grant_id="launch-grant",
                                     decision_snapshot=stale, work_grant_id="test-grant")
        self.auth.require_effect("project-1", "parent", reserved["operation_id"], "launch",
                                 reserved["launch_payload"], self.generation, grant_id="launch-grant",
                                 decision_snapshot=data, work_grant_id="test-grant")
        red = {"kind": "red", "ordinal": 1, "condition_fingerprint": condition, "attempt": "attempt-1",
               "baseline": "revision-1", "source_revision": "revision-1", "sequence": "valid", "observation": "intended_failure",
               "assurance": "witnessed", "test_fingerprint": "test-v1", "fixture_fingerprint": "fixture-v1",
               "runner_id": "runner-1", "selected_case": "case-1", "execution_count": 1, "actor": "witness",
               "observed_reason": "assertion", "expected": "present", "actual": "missing"}
        self.auth.record_event("project-1", "local-1", "attempt-1", "red-1", red, self.generation)
        self.assertEqual(self.auth.record_event("project-1", "local-1", "attempt-1", "red-1", red, self.generation)["state"], "already_recorded")
        with self.assertRaises(AuthorityError):
            self.auth.record_event("project-1", "local-1", "attempt-1", "red-1", {**red, "observation": "skipped"}, self.generation)
        data["request"]["files"] = ["src/app.py"]
        data["grant"]["files"] = ["src/app.py"]
        data["cycle"] = cycle()
        data["cycle"]["condition_fingerprint"] = condition
        data["cycle"]["evidence"]["condition_fingerprint"] = condition
        data["cycle"]["baseline"] = "revision-1"
        data["cycle"]["evidence"]["baseline"] = "revision-1"
        data["cycle"]["evidence"]["event_id"] = "red-1"
        data["cycle"]["candidate_revision"] = "c" * 40
        self._work_grant("implementation", ["implement"], selectors, ["src/app.py"], "impl-grant")
        with self.assertRaises(AuthorityError):
            self.auth.advance_phase("project-1", "parent", "local-1", "attempt-1", self.generation,
                                    "implementation", ["implement"], data, work_grant_id="impl-grant")
        self.auth.finish_operation("project-1", "parent", reserved["operation_id"], "completed", self.generation, proof={"handle": "worker-1"})
        altered = copy.deepcopy(data)
        altered["cycle"]["evidence"]["sequence"] = "changed_expectation"
        with self.assertRaises(AuthorityError):
            self.auth.advance_phase("project-1", "parent", "local-1", "attempt-1", self.generation,
                                    "implementation", ["implement"], altered, work_grant_id="impl-grant")
        self.assertEqual(self.auth.advance_phase("project-1", "parent", "local-1", "attempt-1", self.generation,
            "implementation", ["implement"], data, work_grant_id="impl-grant")["state"], "implementation")
        implementation = {"kind": "implementation", "ordinal": 2, "red_event_id": "red-1", "condition_fingerprint": condition,
                          "attempt": "attempt-1", "baseline": "revision-1", "source_revision": "c" * 40,
                          "actor": "worker", "assurance": "witnessed"}
        self.auth.record_event("project-1", "local-1", "attempt-1", "implementation-1", implementation, self.generation)
        green = {**red, "kind": "green", "ordinal": 3, "red_event_id": "red-1", "implementation_event_id": "implementation-1", "observation": "passed",
                 "candidate_revision": "c" * 40, "source_revision": "c" * 40, "regressions": "passed",
                 "failures": 0, "errors": 0, "skipped": 0}
        changed_green = {**green, "test_fingerprint": "changed-test"}
        self.auth.record_event("project-1", "local-1", "attempt-1", "changed-green", changed_green, self.generation)
        self.auth.settle("project-1", "parent", "local-1", "attempt-1", self.generation, proof={"writer_inactive": True})
        data["cycle"].update(green=True, verified_revision="c" * 40, regressions="passed", green_event_id="changed-green",
                             implementation_event_id="implementation-1")
        self._work_grant("review", ["request_review"], selectors, ["src/app.py"], "review-grant")
        with self.assertRaises(AuthorityError):
            self.auth.advance_phase("project-1", "parent", "local-1", "attempt-1", self.generation,
                                    "review", ["request_review"], data, work_grant_id="review-grant")
        green["ordinal"] = 4
        self.auth.record_event("project-1", "local-1", "attempt-1", "green-1", green, self.generation)
        data["cycle"]["green_event_id"] = "green-1"
        with self.assertRaises(AuthorityError):
            self.auth.advance_phase("project-1", "parent", "local-1", "attempt-1", self.generation,
                                    "review", ["request_review"], data, work_grant_id="review-grant")
        result = {"kind": "host_result", "ordinal": 5, "attempt": "attempt-1", "generation": self.generation,
                  "recipient": "worker", "handle": "worker-1", "request_digest": "d" * 64, "proof": {"witnessed": True},
                  "result": {"recipient": "worker", "attempt_key": "attempt-1", "owner_generation": self.generation,
                             "handle": "worker-1", "phase": "implementation", "base": "revision-1",
                             "checkout": str(self.repo), "revision": "c" * 40}}
        data["event"] = {"project": "project-1", "assignment": "local-1", "attempt": "attempt-1",
                         "event_id": "host-result:attempt-1", "payload_fingerprint": intent_fingerprint(result), "recorded": []}
        self.auth.record_event("project-1", "local-1", "attempt-1", "host-result:attempt-1", result, self.generation,
                               decision_snapshot=data, work_grant_id="impl-grant", writer_phase="implementation")
        self.assertEqual(self.auth.advance_phase("project-1", "parent", "local-1", "attempt-1", self.generation,
            "review", ["request_review"], data, work_grant_id="review-grant")["state"], "review")
