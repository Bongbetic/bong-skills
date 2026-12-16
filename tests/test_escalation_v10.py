"""Synthetic protected escalation examples; verifier callbacks do not qualify a live host."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from bong_authority import Authority, AuthorityError, effect_fingerprint, intent_set_fingerprint, policy_fingerprint, work_fingerprint
from bong_contract import fingerprint
from test_acceptance_v10 import ProtectedAcceptanceFixture
from test_decisions import snapshot


START, END = "2020-01-01T00:00:00+00:00", "2100-01-01T00:00:00+00:00"
RULES = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
REVISION = "f" * 64


class EscalationFixture:
    def __init__(self, root):
        self.repo, common, protected = (root / name for name in ("repo", "common", "protected"))
        for directory in (self.repo, common, protected):
            directory.mkdir(mode=0o700)
        self.verify = lambda *args: not (isinstance(args[-1], dict) and args[-1].get("trusted") is False)
        self.auth = Authority.create(self.repo, protected / "state.db", "project-1", "owner", common,
            verify_boundary=self.verify, verify_settlement=self.verify, effect_marker=self.verify, verify_actor=self.verify)
        self.gen = self.auth.owner_generation()
        self.selectors = ["literal:tests/example.py"]
        self.condition = {"id": "AC-1", "text": "The change works."}
        content = {"touches": self.selectors, "criteria": [self.condition], "spec_revision": REVISION,
                   "dependencies": [], "initial_state": "ready-for-agent"}
        self.scope = fingerprint(content)
        intents = {"T1": {"content": content, "fingerprint": self.scope}}
        self.approve("intent", intent_set_fingerprint(intents))
        self.auth.save_intents("project-1", "parent", intents, self.gen, approval="intent")
        self.auth.bind_ticket("project-1", "parent", "T1", "2", self.scope, self.gen)
        self.approve("policy", policy_fingerprint("project-1", "policy-1", "none_approved", RULES))
        self.auth.record_policy("project-1", "parent", "policy-1", "none_approved", RULES, "policy", self.gen)
        self.data = snapshot()
        self.data.update(host_request_digest="d" * 64, condition_id="AC-1", spec_revision=REVISION,
                         rules_fingerprint=RULES,
                         condition={"approved": fingerprint(self.condition), "current": fingerprint(self.condition)})
        self.data["tracker_observation"] = {"source": "tracker_adapter", "project": "project-1", "parent": "parent",
            "assignment": "2", "spec_revision": REVISION, "approved_fingerprint": self.scope,
            "state": "ready-for-agent", "issue_state": "open", "parent_state": "open", "parent_holds": False,
            "blockers": [], "parent_blockers": [], "dependency_refs": []}
        self.data["owner"].update(expected=self.gen, supplied=self.gen)
        for part in ("request", "grant"):
            self.data[part]["checkout"] = str(self.repo)

    def approve(self, name, digest):
        self.auth.record_approval("project-1", "parent", name, digest, "human", self.gen)

    def effect(self, operation, kind, payload, name):
        digest = effect_fingerprint("project-1", "parent", operation, kind, payload)
        self.approve("approval-" + name, digest)
        self.auth.record_effect_grant("project-1", "parent", operation, kind, payload, name, self.gen,
                                      approval_id="approval-" + name, starts_at=START, expires_at=END)

    def reserve(self, key, assignment="2"):
        name = "work-" + key
        digest = work_fingerprint("project-1", "parent", assignment, key, str(self.repo), "revision-1",
                                  "test", ["edit_test"], self.selectors, ["tests/example.py"])
        self.approve("approval-" + name, digest)
        self.auth.record_work_grant("project-1", "parent", assignment, key, str(self.repo), "revision-1",
            "test", ["edit_test"], self.selectors, ["tests/example.py"], name, self.gen,
            approval_id="approval-" + name, starts_at=START, expires_at=END)
        receipt = self.auth.reserve("project-1", "parent", assignment, key, self.gen, self.scope,
            str(self.repo), "revision-1", "test", ["edit_test"], selectors=self.selectors, resource_groups=[],
            user_capacity=1, host_capacity=1, isolation_verified=True, resources_complete=True,
            decision_snapshot=self.data, work_grant_id=name, host_request_digest="d" * 64)
        return receipt, name

    def launch(self, key, receipt, work):
        name = "launch-" + key
        self.effect(receipt["operation_id"], "launch", receipt["launch_payload"], name)
        self.auth.begin_operation("project-1", "parent", receipt["operation_id"], "launch", receipt["launch_payload"],
                                  self.gen, grant_id=name, decision_snapshot=self.data, work_grant_id=work)
        self.auth.finish_operation("project-1", "parent", receipt["operation_id"], "completed",
                                   self.gen, proof={"handle": key})

    def stop(self, key, assignment="2", outcome="failed"):
        self.auth.settle("project-1", "parent", assignment, key, self.gen, proof={"stopped": True})
        if outcome is not None:
            self.auth.record_delivery_outcome("project-1", "parent", assignment, key, self.gen,
                                              outcome=outcome, proof={"observed": outcome})

    def release(self, key, assignment="2"):
        operation, name = "release-" + key, "release-grant-" + key
        payload = {"parent": "parent", "ticket": assignment, "attempt": key,
                   "disposition": "reconciled-release", "to": "ready-for-agent", "reason": "settled"}
        self.effect(operation, "release-claim", payload, name)
        self.auth.begin_operation("project-1", "parent", operation, "release-claim", payload, self.gen, grant_id=name)
        self.auth.finish_operation("project-1", "parent", operation, "completed", self.gen, proof={"release": payload})
        self.auth.release("project-1", "parent", assignment, key, self.gen,
                          operation_id=operation, grant_id=name, payload=payload)

    def failure(self, key, assignment="2"):
        receipt, work = self.reserve(key, assignment)
        self.launch(key, receipt, work)
        self.stop(key, assignment)
        self.release(key, assignment)

    def status(self):
        return self.auth.escalation_status("project-1", "parent", "2", self.scope, REVISION, self.gen)

    def advice(self):
        args = ("project-1", "parent", "2", self.scope, REVISION, self.gen)
        self.auth.prepare_escalation_advice(*args, request_id="request", advisor="advisor-A",
                                            question="How should the work continue?", proof={"selected": True})
        self.auth.record_escalation_advice(*args, request_id="request", advisor="advisor-A",
                                           answer="Revise the boundary", decision="Try the revision",
                                           proof={"reply": "witnessed"})

    def resolution(self, action, retry_attempt=None):
        args = ("project-1", "parent", "2", self.scope, REVISION, self.gen)
        prepared = self.auth.prepare_escalation_resolution(*args, action=action, retry_attempt=retry_attempt)
        self.approve("choice-" + action, prepared["approval_fingerprint"])
        self.auth.resolve_escalation(*args, proposal=prepared["proposal"], approval_id="choice-" + action,
                                     proof={"human": "witnessed"})
        return prepared


class TestEscalationV10(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fixture = EscalationFixture(Path(self.temp.name))

    def test_distinct_settled_outcomes_exclude_red_and_infrastructure(self):
        f = self.fixture
        receipt, work = f.reserve("one")
        f.launch("one", receipt, work)
        f.auth.record_event("project-1", "2", "one", "red", {"ordinal": 1, "kind": "red"}, f.gen)
        f.stop("one", outcome="infrastructure")
        args = ("project-1", "parent", "2", "one", f.gen)
        self.assertEqual(f.auth.record_delivery_outcome(*args, outcome="failed", proof={"observed": "failed"})["state"],
                         "recorded")
        self.assertEqual(f.auth.record_delivery_outcome(*args, outcome="failed", proof={"observed": "failed"})["state"],
                         "already_recorded")
        with self.assertRaises(AuthorityError):
            f.auth.record_delivery_outcome(*args, outcome="failed", proof={"observed": "different"})
        f.release("one")
        self.assertEqual(f.status()["failed_attempts"], ["one"])

    def test_fourth_failure_holds_for_fresh_advice_and_human_retry_is_one_use(self):
        f = self.fixture
        for number in range(4):
            f.failure(f"failure-{number}")
        with self.assertRaises(AuthorityError):
            f.reserve("before-advice")
        args = ("project-1", "parent", "2", f.scope, REVISION, f.gen)
        f.auth.prepare_escalation_advice(*args, request_id="request", advisor="advisor-A",
                                         question="What next?", proof={"selected": True})
        for changes in ({"advisor": "old-advisor"}, {"request_id": "old-request"}, {"proof": {"trusted": False}}):
            answer = {"request_id": "request", "advisor": "advisor-A", "answer": "Revise",
                      "decision": "Try", "proof": {"reply": "witnessed"}}
            answer.update(changes)
            with self.assertRaises(AuthorityError):
                f.auth.record_escalation_advice(*args, **answer)
        with self.assertRaises(AuthorityError):
            f.auth.record_escalation_advice("project-1", "parent", "2", f.scope, "stale", f.gen,
                request_id="request", advisor="advisor-A", answer="Revise", decision="Try", proof={"reply": True})
        f.auth.record_escalation_advice(*args, request_id="request", advisor="advisor-A",
                                       answer="Revise", decision="Try", proof={"reply": "witnessed"})
        absent, _ = f.reserve("post-absent")
        f.auth.finish_operation("project-1", "parent", absent["operation_id"], "confirmed_absent", f.gen,
                                proof={"not_submitted": True})
        f.stop("post-absent", outcome=None)
        f.release("post-absent")
        self.assertEqual(f.status()["post_advice_attempts"], [])
        f.failure("post-one")
        f.failure("post-two")
        self.assertEqual(f.auth.record_escalation_advice(*args, request_id="request", advisor="advisor-A",
            answer="Revise", decision="Try", proof={"reply": "witnessed"})["state"], "already_recorded")
        with self.assertRaises(AuthorityError):
            f.auth.record_escalation_advice(*args, request_id="request", advisor="advisor-A",
                                            answer="Changed", decision="Try", proof={"reply": "witnessed"})
        with self.assertRaises(AuthorityError):
            f.reserve("third-unapproved", assignment="T1")
        f.resolution("retry", "bounded")
        with self.assertRaises(AuthorityError):
            f.reserve("different-attempt")
        f.failure("bounded")
        with self.assertRaises(AuthorityError):
            f.reserve("another-retry")
        with self.assertRaises(AuthorityError):
            f.auth.prepare_escalation_resolution(*args, action="retry", retry_attempt="second-bounded")
        self.assertTrue(f.status()["unresolved"])

    def test_release_after_settlement_is_a_visible_choice_without_a_retry(self):
        f = self.fixture
        for number in range(4):
            f.failure(f"failure-{number}")
        f.advice()
        f.failure("post-one")
        f.failure("post-two")
        prepared = f.resolution("release")
        args = ("project-1", "parent", "2", f.scope, REVISION, f.gen)
        self.assertEqual(f.auth.resolve_escalation(*args, proposal=prepared["proposal"], approval_id="choice-release",
            proof={"human": "witnessed"})["state"], "already_recorded")
        self.assertEqual(f.status()["resolution"], "release")
        self.assertTrue(f.status()["unresolved"])
        with self.assertRaises(AuthorityError):
            f.reserve("after-release")

    def test_launch_rechecks_revoked_retry_and_unresolved_writer_stays_held(self):
        f = self.fixture
        for number in range(4):
            f.failure(f"failure-{number}")
        f.advice()
        f.failure("post-one")
        f.failure("post-two")
        f.resolution("retry", "bounded")
        receipt, work = f.reserve("bounded")
        f.auth.revoke_approval("project-1", "choice-retry", f.gen)
        f.effect(receipt["operation_id"], "launch", receipt["launch_payload"], "launch-bounded")
        with self.assertRaises(AuthorityError):
            f.auth.begin_operation("project-1", "parent", receipt["operation_id"], "launch",
                receipt["launch_payload"], f.gen, grant_id="launch-bounded", decision_snapshot=f.data, work_grant_id=work)
        with self.assertRaises(AuthorityError):
            f.reserve("unresolved")

    def test_confirmed_absence_and_success_do_not_count_as_failures(self):
        f = self.fixture
        receipt, _ = f.reserve("absent")
        f.auth.finish_operation("project-1", "parent", receipt["operation_id"], "confirmed_absent",
                                 f.gen, proof={"not_submitted": True})
        f.stop("absent", outcome=None)
        f.release("absent")
        self.assertEqual(f.status()["failed_attempts"], [])
        f.failure("first")
        receipt, work = f.reserve("success")
        f.launch("success", receipt, work)
        f.stop("success", outcome="succeeded")
        f.release("success")
        self.assertEqual(f.status()["failed_attempts"], [])
        f.reserve("after-success")

    def test_late_success_from_an_older_attempt_does_not_erase_newer_failures(self):
        f = self.fixture
        receipt, work = f.reserve("older")
        f.launch("older", receipt, work)
        f.stop("older", outcome="infrastructure")
        f.release("older")
        f.failure("newer-one")
        f.failure("newer-two")
        f.auth.record_delivery_outcome("project-1", "parent", "2", "older", f.gen,
                                       outcome="succeeded", proof={"observed": "succeeded"})
        self.assertEqual(f.status()["failed_attempts"], ["newer-one", "newer-two"])

    def test_late_delivery_failure_requires_a_new_advisor_answer(self):
        f = self.fixture
        receipt, work = f.reserve("older")
        f.launch("older", receipt, work)
        f.stop("older", outcome="infrastructure")
        f.release("older")
        for number in range(4):
            f.failure(f"failure-{number}")
        f.advice()
        f.auth.record_delivery_outcome("project-1", "parent", "2", "older", f.gen,
                                       outcome="failed", proof={"observed": "failed"})
        with self.assertRaises(AuthorityError):
            f.reserve("stale-advice")
        args = ("project-1", "parent", "2", f.scope, REVISION, f.gen)
        f.auth.prepare_escalation_advice(*args, request_id="fresh", advisor="advisor-A",
                                        question="Does the new evidence change the plan?", proof={"selected": True})
        f.auth.record_escalation_advice(*args, request_id="fresh", advisor="advisor-A",
                                       answer="Revise", decision="Try", proof={"reply": "witnessed"})
        f.reserve("fresh-advice")

    def test_independently_accepted_build_and_integrated_release_remain_retryable(self):
        with tempfile.TemporaryDirectory() as folder:
            f = ProtectedAcceptanceFixture(Path(folder))
            f.accept()
            payload = {"parent": f.parent, "ticket": f.ticket, "attempt": f.attempt,
                       "disposition": "integrated", "to": "ready-for-agent", "reason": "accepted"}
            f.effect_grant("release-op", "release-claim", payload, "release")
            f.auth.begin_operation("project-1", f.parent, "release-op", "release-claim", payload,
                                   f.generation, grant_id="release")
            f.auth.finish_operation("project-1", f.parent, "release-op", "completed", f.generation,
                                    proof={"release": payload})
            f.auth.release("project-1", f.parent, f.ticket, f.attempt, f.generation,
                           operation_id="release-op", grant_id="release", payload=payload)
            scope = f.intents["T1"]["fingerprint"]
            revision = f.intents["T1"]["content"]["spec_revision"]
            f.auth._settlement_verifier = lambda context, kind, proof: kind != "delivery_outcome"
            with self.assertRaises(AuthorityError):
                f.auth.escalation_status("project-1", f.parent, f.ticket, scope, revision, f.generation)
            f.auth._settlement_verifier = f.verify
            self.assertEqual(f.auth.escalation_status("project-1", f.parent, f.ticket, scope, revision,
                                                      f.generation)["failed_attempts"], [])
            data = snapshot()
            condition = fingerprint(f.intents["T1"]["content"]["criteria"][0])
            data.update(host_request_digest="d" * 64, condition_id="AC-1", spec_revision=revision,
                        rules_fingerprint=RULES, condition={"approved": condition, "current": condition})
            data["tracker_observation"] = {"source": "tracker_adapter", "project": "project-1", "parent": f.parent,
                "assignment": f.ticket, "spec_revision": revision, "approved_fingerprint": scope,
                "state": "ready-for-agent", "issue_state": "open", "parent_state": "open", "parent_holds": False,
                "blockers": [], "parent_blockers": [], "dependency_refs": []}
            data["owner"].update(expected=f.generation, supplied=f.generation)
            for part in ("request", "grant"):
                data[part].update(checkout=str(f.checkout), revision=f.base)
            f.attempt = "next-attempt"
            f.work_grant("test", ["edit_test"], ["tests/example.py"], "next-work")
            f.auth.reserve("project-1", f.parent, f.ticket, f.attempt, f.generation, scope,
                str(f.checkout), f.base, "test", ["edit_test"], selectors=f.selectors, resource_groups=[],
                user_capacity=1, host_capacity=1, isolation_verified=True, resources_complete=True,
                decision_snapshot=data, work_grant_id="next-work", host_request_digest="d" * 64)

    def test_build_parent_mismatch_cannot_clear_a_delivery_outcome(self):
        for changed in ("outer", "current", "record"):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as folder:
                f = ProtectedAcceptanceFixture(Path(folder))
                record, current = dict(f.record), dict(f.current)
                if changed == "record":
                    record["parent"] = "other-parent"
                elif changed == "current":
                    current["parent"] = "other-parent"
                event = {"kind": "build-acceptance", "ordinal": 6,
                         "parent": "other-parent" if changed == "outer" else f.parent,
                         "bindings": f.bindings, "record": record, "current": current, "conditions": ["AC-1"]}
                f.auth.record_event("project-1", f.ticket, f.attempt, "mismatched-build", event, f.generation)
                payload = {"parent": f.parent, "ticket": f.ticket, "attempt": f.attempt,
                           "disposition": "integrated", "to": "ready-for-agent", "reason": "fixture"}
                f.effect_grant("release-op", "release-claim", payload, "release")
                f.auth.begin_operation("project-1", f.parent, "release-op", "release-claim", payload,
                                       f.generation, grant_id="release")
                f.auth.finish_operation("project-1", f.parent, "release-op", "completed", f.generation,
                                        proof={"release": payload})
                f.auth.release("project-1", f.parent, f.ticket, f.attempt, f.generation,
                               operation_id="release-op", grant_id="release", payload=payload)
                with self.assertRaises(AuthorityError):
                    f.auth.escalation_status("project-1", f.parent, f.ticket, f.intents["T1"]["fingerprint"],
                                              f.intents["T1"]["content"]["spec_revision"], f.generation)

    def test_settled_unknown_outcome_still_holds_and_choices_are_visible(self):
        f = self.fixture
        receipt, work = f.reserve("unknown")
        f.launch("unknown", receipt, work)
        f.stop("unknown", outcome=None)
        f.release("unknown")
        with self.assertRaises(AuthorityError):
            f.reserve("too-soon")
        f.auth.record_delivery_outcome("project-1", "parent", "2", "unknown", f.gen,
                                       outcome="failed", proof={"observed": "failed"})
        for number in range(3):
            f.failure(f"failure-{number}")
        f.advice()
        f.failure("post-one")
        f.failure("post-two")
        f.resolution("abandon")
        self.assertEqual(f.status()["resolution"], "abandon")
        self.assertTrue(f.status()["unresolved"])
        with self.assertRaises(AuthorityError):
            f.reserve("after-abandon")


if __name__ == "__main__":
    unittest.main()
