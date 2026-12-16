"""Examples of the exact-build independent acceptance boundary."""

import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/setup-bong-skills/scripts"))
import bong_acceptance
import bong_authority
import bong_contract
from test_decisions import cycle as decision_cycle, snapshot as decision_snapshot


HEAD = "a" * 40
BASE = "b" * 40
CONTEXT = {
    "project": "example", "parent": "spec-1", "spec_revision": "spec-1", "scope_fingerprint": "f" * 64,
    "head": HEAD, "base": BASE, "destination": "main", "policy_revision": "policy-1",
    "rules_fingerprint": "c" * 64, "test_fingerprint": "d" * 64,
    "implementer": "worker-1", "reviewer": "reviewer-1", "review_context": "fresh-1",
    "component_heads": [HEAD],
}

START = "2020-01-01T00:00:00+00:00"
END = "2100-01-01T00:00:00+00:00"
SPEC = "e" * 64
EMPTY_RULES = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


class AcceptanceTracker:
    project_id = "project-1"

    def __init__(self, issues):
        self.issues = issues
        for issue in issues.values():
            issue.setdefault("revision", "r1")

    def read_issue(self, number):
        issue = self.issues.get(number)
        return {"complete": issue is not None, "issue": copy.deepcopy(issue)}

    def current_spec_revision(self, parent):
        return {"complete": True, "revision": SPEC}


class ProtectedAcceptanceFixture:
    """Synthetic witnessed run, recorded through a real protected Authority API."""

    def __init__(self, root: Path, *, human: bool = False, human_dependency: bool = False,
                 dependent_worker: bool = False, setup_repo=None):
        if (human_dependency and not human) or (human and dependent_worker):
            raise ValueError("dependent fixture configuration is inconsistent")
        self.repo, self.common, self.directory = root / "repo", root / "common", root / "private"
        for path in (self.repo, self.common, self.directory):
            path.mkdir(mode=0o700)
        self.base, self.head = setup_repo(self.repo) if setup_repo else (BASE, HEAD)
        self.checkout = self.repo / ".bong" / "worktrees" / "ticket-2"
        self.checkout.mkdir(parents=True, exist_ok=True)
        self.database = self.directory / "authority.db"
        self.verify = lambda *_: True
        self.auth = bong_authority.Authority.create(self.repo, self.database, "project-1", "owner", self.common,
            verify_boundary=self.verify, verify_settlement=self.verify, effect_marker=self.verify, verify_actor=self.verify)
        self.generation = self.auth.owner_generation()
        self.parent, self.ticket, self.attempt = "1", "2", "attempt-1"
        body = ("Parent: #1\nBlocked by: none\nTouches: literal:tests/example.py, literal:src/app.py\n"
                "Verification: test-reference\nReview depth: standard\n\n## Acceptance Criteria\n"
                "- [ ] AC-1: Archive is hidden after reload.\n")
        content = bong_contract.canonical_intent("fixture", body, [])
        content.update(initial_state="ready-for-agent", spec_revision=SPEC)
        self.selectors = content["touches"]
        issues = {1: {"number": 1, "state": "open", "labels": ["spec"], "blockedBy": [], "_bong_blockers_complete": True},
                  2: {"number": 2, "title": "fixture", "body": body, "state": "open", "labels": ["ticket", "ready-for-agent"],
                      "blockedBy": [], "_bong_blockers_complete": True}}
        self.intents = {"T1": {"content": content, "fingerprint": bong_contract.fingerprint(content)}}
        if human:
            human_body = (f"Parent: #1\nBlocked by: {'#2' if human_dependency else 'none'}\n"
                          "Touches: none\nVerification: manual\nReview depth: standard\n"
                          "\n## Acceptance Criteria\n- [ ] AC-2: Owner approves the screen.\n")
            human_content = bong_contract.canonical_intent("Confirm screen", human_body, ["T1"] if human_dependency else [])
            human_content.update(initial_state="needs-human", spec_revision=SPEC)
            self.intents["T2"] = {"content": human_content, "fingerprint": bong_contract.fingerprint(human_content)}
            issues[3] = {"number": 3, "title": "Confirm screen", "body": human_body, "state": "open",
                         "labels": ["ticket", "in-review"], "blockedBy": [2] if human_dependency else [],
                         "_bong_blockers_complete": True}
        elif dependent_worker:
            worker_body = ("Parent: #1\nBlocked by: #2\nTouches: literal:tests/second.py, literal:src/second.py\n"
                           "Verification: test-reference\n"
                           "Review depth: standard\n\n## Acceptance Criteria\n- [ ] AC-2: The dependent change works.\n")
            worker_content = bong_contract.canonical_intent("Dependent work", worker_body, ["T1"])
            worker_content.update(initial_state="ready-for-agent", spec_revision=SPEC)
            self.intents["T2"] = {"content": worker_content, "fingerprint": bong_contract.fingerprint(worker_content)}
            issues[3] = {"number": 3, "title": "Dependent work", "body": worker_body, "state": "open",
                         "labels": ["ticket", "ready-for-agent"], "blockedBy": [2], "_bong_blockers_complete": True}
        self.tracker = AcceptanceTracker(issues)
        self.approve("intent", bong_authority.intent_set_fingerprint(self.intents))
        self.auth.save_intents("project-1", self.parent, self.intents, self.generation, approval="intent")
        for reference, number in (("T1", "2"), *(([("T2", "3")] if human or dependent_worker else []))):
            self.auth.bind_ticket("project-1", self.parent, reference, number,
                                  self.intents[reference]["fingerprint"], self.generation)
        self.approve("policy", bong_authority.policy_fingerprint("project-1", "policy-1", "none_approved", EMPTY_RULES))
        self.auth.record_policy("project-1", self.parent, "policy-1", "none_approved", EMPTY_RULES, "policy", self.generation)
        data = decision_snapshot()
        data["condition_id"], data["spec_revision"] = "AC-1", SPEC
        data["rules_fingerprint"] = EMPTY_RULES
        data["tracker_observation"] = {"source": "tracker_adapter", "project": "project-1", "parent": self.parent,
            "assignment": self.ticket, "spec_revision": SPEC, "approved_fingerprint": self.intents["T1"]["fingerprint"],
            "state": "ready-for-agent", "issue_state": "open", "parent_state": "open", "parent_holds": False,
            "blockers": [], "parent_blockers": [], "dependency_refs": []}
        data["owner"].update(expected=self.generation, supplied=self.generation)
        data["host_request_digest"] = "d" * 64
        for key in ("request", "grant"):
            data[key].update(checkout=str(self.checkout), revision=self.base)
        condition_fp = bong_contract.fingerprint(content["criteria"][0])
        data["condition"] = {"approved": condition_fp, "current": condition_fp}
        self.work_grant("test", ["edit_test"], ["tests/example.py"], "test")
        reservation = self.auth.reserve("project-1", self.parent, self.ticket, self.attempt, self.generation,
            self.intents["T1"]["fingerprint"], str(self.checkout), self.base, "test", ["edit_test"], selectors=self.selectors,
            resource_groups=[], user_capacity=1, host_capacity=1, isolation_verified=True, resources_complete=True,
            decision_snapshot=data, work_grant_id="test", host_request_digest=data["host_request_digest"])
        self.effect_grant(reservation["operation_id"], "launch", reservation["launch_payload"], "launch")
        self.auth.begin_operation("project-1", self.parent, reservation["operation_id"], "launch",
                                  reservation["launch_payload"], self.generation, grant_id="launch",
                                  decision_snapshot=data, work_grant_id="test")
        self.auth.finish_operation("project-1", self.parent, reservation["operation_id"], "completed", self.generation,
                                   proof={"synthetic_handle": "worker"})
        red = {"kind": "red", "ordinal": 1, "condition_fingerprint": condition_fp, "attempt": self.attempt,
               "baseline": self.base, "source_revision": self.base, "sequence": "valid", "observation": "intended_failure",
               "assurance": "witnessed", "test_fingerprint": "test-v1", "fixture_fingerprint": "fixture-v1",
               "runner_id": "runner", "selected_case": "case", "execution_count": 1,
               "actor": "witness", "observed_reason": "wrong value", "expected": "absent", "actual": "present"}
        self.auth.record_event("project-1", self.ticket, self.attempt, "red", red, self.generation)
        data["request"]["files"] = data["grant"]["files"] = ["src/app.py"]
        data["cycle"] = decision_cycle()
        data["cycle"].update(condition_fingerprint=condition_fp, attempt=self.attempt, baseline=self.base,
                             candidate_revision=self.head)
        data["cycle"]["evidence"].update(condition_fingerprint=condition_fp, attempt=self.attempt, baseline=self.base,
                                         event_id="red")
        self.work_grant("implementation", ["implement"], ["src/app.py"], "implementation")
        self.auth.advance_phase("project-1", self.parent, self.ticket, self.attempt, self.generation,
                                "implementation", ["implement"], data, work_grant_id="implementation")
        implementation = {"kind": "implementation", "ordinal": 2, "red_event_id": "red", "condition_fingerprint": condition_fp,
                          "attempt": self.attempt, "baseline": self.base, "source_revision": self.head,
                          "actor": "worker", "assurance": "witnessed"}
        self.auth.record_event("project-1", self.ticket, self.attempt, "implementation", implementation, self.generation)
        green = {**red, "kind": "green", "ordinal": 3, "red_event_id": "red", "implementation_event_id": "implementation", "observation": "passed",
                 "candidate_revision": self.head, "source_revision": self.head, "regressions": "passed",
                 "failures": 0, "errors": 0, "skipped": 0}
        self.auth.record_event("project-1", self.ticket, self.attempt, "green", green, self.generation)
        self.auth.settle("project-1", self.parent, self.ticket, self.attempt, self.generation, proof={"writer_stopped": True})
        result = {"kind": "host_result", "ordinal": 4, "attempt": self.attempt, "generation": self.generation,
                  "recipient": "worker", "handle": "worker-1", "request_digest": "d" * 64, "proof": {"witnessed": True},
                  "result": {"recipient": "worker", "attempt_key": self.attempt, "owner_generation": self.generation,
                             "handle": "worker-1", "phase": "implementation", "base": self.base,
                             "checkout": str(self.checkout), "revision": self.head}}
        data["event"] = {"project": "project-1", "assignment": self.ticket, "attempt": self.attempt,
                         "event_id": "host-result:" + self.attempt, "payload_fingerprint": bong_contract.fingerprint(result),
                         "recorded": []}
        self.auth.record_event("project-1", self.ticket, self.attempt, "host-result:" + self.attempt, result,
                               self.generation, decision_snapshot=data, work_grant_id="implementation", writer_phase="implementation")
        data["cycle"].update(green=True, verified_revision=self.head, regressions="passed", green_event_id="green",
                             implementation_event_id="implementation")
        self.work_grant("review", ["request_review"], ["src/app.py"], "review")
        self.auth.advance_phase("project-1", self.parent, self.ticket, self.attempt, self.generation,
                                "review", ["request_review"], data, work_grant_id="review")
        review_cycle = {"trust": "witnessed", "condition": "AC-1", "spec_revision": SPEC, "attempt": self.attempt,
                        "red_event_id": "red", "implementation_event_id": "implementation", "green_event_id": "green",
                        "baseline": self.base, "source_revision": self.head, "observer": "witness", "actor": "worker",
                        "red": {"sequence": 1, "outcome": "fail", "executed": 1, "reason": "wrong value",
                                "reason_kind": "behavior", "expected": "absent", "actual": "present",
                                "source_revision": self.base, "case": "case", "test_fingerprint": "test-v1",
                                "fixture_fingerprint": "fixture-v1", "runner": "runner"},
                        "implementation": {"sequence": 2, "source_revision": self.head},
                        "green": {"sequence": 3, "outcome": "pass", "executed": 1, "source_revision": self.head,
                                  "case": "case", "test_fingerprint": "test-v1", "fixture_fingerprint": "fixture-v1",
                                  "runner": "runner"}}
        review = {"project": "project-1", "parent": self.parent, "assignment": self.ticket, "attempt": self.attempt,
                  "scope_fingerprint": self.intents["T1"]["fingerprint"], "baseline": self.base, "head": self.head,
                  "integration_base": self.base, "spec_revision": SPEC, "policy_revision": "policy-1",
                  "rules_fingerprint": EMPTY_RULES, "reviewer": "reviewer", "implementer": "worker",
                  "review_context": "review-context", "verdict": "pass", "independent": True,
                  "host_result_event_id": "host-result:" + self.attempt, "evidence": "review-proof", "cycles": [review_cycle]}
        self.review = review
        self.tracker.issues[2]["labels"] = ["ticket", "in-review"]
        bong_acceptance.record_review(self.auth, self.parent, self.ticket, self.attempt, review,
                                      tracker=self.tracker, verify_observation=self.verify, event_id="review-event", ordinal=5)
        self.bindings = [{"ticket": self.ticket, "attempt": self.attempt, "review_event": "review-event"}]
        self.current = {**CONTEXT, "project": "project-1", "parent": self.parent, "spec_revision": SPEC,
                        "scope_fingerprint": bong_authority.intent_set_fingerprint(self.intents),
                        "policy_revision": "policy-1", "rules_fingerprint": EMPTY_RULES,
                        "implementer": "worker", "reviewer": "reviewer", "review_context": "review-context",
                        "head": self.head, "base": self.base, "component_heads": [self.head]}
        self.record = {**evidence(), **self.current,
                       "component_reviews": [{"head": self.head, "reviewer": "reviewer", "independent": True,
                                              "verdict": "pass", "evidence": "review-proof"}]}
        self.record["checks"][0]["head"] = self.head
        self.record["cases"][0]["head"] = self.head
        if human:
            self.human_observation = {"project": "project-1", "parent": self.parent, "ticket": "3", "spec_revision": SPEC,
                "scope_fingerprint": self.intents["T2"]["fingerprint"], "owner": "person", "actor": "person",
                "screen": "archive", "revision": self.head, "evidence": "decision", "cases": [
                    {"id": "AC-2", "status": "passed", "expected": "approved", "actual": "approved", "evidence": "decision-case"}]}
            self.effect_grant("human-op", "human-observation", self.human_observation, "human")
            if not human_dependency:
                self.record_human()
            self.bindings.append({"ticket": "3", "human_operation": "human-op"})
            self.record["cases"].append({"id": "AC-2", "head": self.head, "status": "passed", "steps": "review",
                "expected": "approved", "actual": "approved", "matches_expected": True, "evidence": "decision-case"})

    def approve(self, name, fingerprint):
        self.auth.record_approval("project-1", self.parent, name, fingerprint, "human", self.generation)

    def record_human(self):
        return bong_acceptance.record_human_observation(self.auth, self.parent, "3", self.human_observation,
            operation_id="human-op", grant_id="human", tracker=self.tracker, verify_observation=self.verify)

    def work_grant(self, phase, actions, files, name):
        fingerprint = bong_authority.work_fingerprint("project-1", self.parent, self.ticket, self.attempt, str(self.checkout),
                                                      self.base, phase, actions, self.selectors, files)
        self.approve("approval-" + name, fingerprint)
        self.auth.record_work_grant("project-1", self.parent, self.ticket, self.attempt, str(self.checkout), self.base,
            phase, actions, self.selectors, files, name, self.generation, approval_id="approval-" + name,
            starts_at=START, expires_at=END)

    def effect_grant(self, operation_id, kind, payload, name):
        fingerprint = bong_authority.effect_fingerprint("project-1", self.parent, operation_id, kind, payload)
        self.approve("approval-" + name, fingerprint)
        self.auth.record_effect_grant("project-1", self.parent, operation_id, kind, payload, name, self.generation,
                                     approval_id="approval-" + name, starts_at=START, expires_at=END)

    def accept(self, *, record=None, current=None, event_id="build-event", ordinal=6, verify=None):
        return bong_acceptance.record_build_acceptance(self.auth, self.parent, self.bindings,
            self.record if record is None else record, self.current if current is None else current,
            tracker=self.tracker, verify_observation=self.verify if verify is None else verify, event_id=event_id, ordinal=ordinal)


def evidence():
    return {
        **CONTEXT,
        "independent": True,
        "component_reviews": [{"head": HEAD, "reviewer": "reviewer-1", "independent": True,
                               "verdict": "pass", "evidence": "review-1"}],
        "checks": [{"head": HEAD, "name": "project acceptance", "exit": 0, "executed": 1,
                    "skipped": 0, "evidence": "run-1"}],
        "cases": [{"id": "AC-1", "head": HEAD, "status": "passed", "steps": "reload",
                   "expected": "archived item absent", "actual": "archived item absent", "matches_expected": True,
                   "evidence": "obs-1"}],
    }


class AcceptanceExamples(unittest.TestCase):
    def test_integrated_check_rejects_contradictory_or_malformed_counts(self):
        clean = evidence()
        clean["checks"][0].update(failures=0, errors=0, failed=0, test_count=1, status="passed", outcome="pass")
        self.assertTrue(bong_acceptance.evaluate(clean, CONTEXT, ["AC-1"])["eligible"])
        for field, value in (("failures", 1), ("errors", 1), ("failed", 1), ("failures", -1),
                             ("errors", None), ("errors", False), ("failures", "0"),
                             ("test_count", 0), ("test_count", 2), ("test_count", True),
                             ("status", "failed"), ("outcome", "skipped")):
            record = copy.deepcopy(clean)
            record["checks"][0][field] = value
            with self.subTest(field=field, value=value):
                self.assertFalse(bong_acceptance.evaluate(record, CONTEXT, ["AC-1"])["eligible"])

    def test_record_parent_must_match_current_parent(self):
        record = evidence()
        record["parent"] = "other-parent"
        self.assertFalse(bong_acceptance.evaluate(record, CONTEXT, ["AC-1"])["eligible"])
        del record["parent"]
        self.assertFalse(bong_acceptance.evaluate(record, CONTEXT, ["AC-1"])["eligible"])

    def test_combined_failure_cannot_be_hidden_by_passing_components(self):
        record = evidence()
        record["cases"][0].update(status="failed", actual="archived item still listed")
        result = bong_acceptance.evaluate(record, CONTEXT, ["AC-1"])
        self.assertFalse(result["eligible"])
        self.assertIn("AC-1", " ".join(result["problems"]))
        self.assertTrue(bong_acceptance.evaluate(evidence(), CONTEXT, ["AC-1"])["eligible"])

    def test_self_review_zero_checks_and_stale_build_are_rejected(self):
        for change in ("reviewer", "executed", "head", "independent-string", "bool-exit", "bool-skipped", "unrelated-review", "contradiction"):
            record = copy.deepcopy(evidence())
            if change == "reviewer":
                record["reviewer"] = record["implementer"]
            elif change == "executed":
                record["checks"][0]["executed"] = 0
            elif change == "head":
                record["head"] = "c" * 40
            elif change == "independent-string":
                record["independent"] = "false"
            elif change == "bool-exit":
                record["checks"][0]["exit"] = False
            elif change == "bool-skipped":
                record["checks"][0]["skipped"] = False
            elif change == "unrelated-review":
                record["component_reviews"][0]["head"] = "d" * 40
            else:
                record["cases"][0]["actual"] = "archived item still listed"
            with self.subTest(change=change):
                self.assertFalse(bong_acceptance.evaluate(record, CONTEXT, ["AC-1"])["eligible"])

    def test_resume_starts_at_first_unresolved_and_keeps_history(self):
        cases = [{"id": "AC-1", "status": "passed"}, {"id": "AC-2", "status": "failed"},
                 {"id": "AC-3", "status": "awaiting-human"}]
        self.assertEqual(bong_acceptance.next_unresolved(cases), "AC-2")
        self.assertEqual(cases[1]["status"], "failed")
        self.assertEqual(bong_acceptance.next_unresolved([None], ["AC-1"], HEAD), "AC-1")
        self.assertEqual(bong_acceptance.next_unresolved([{"id": "AC-1", "status": "passed", "head": BASE}], ["AC-1"], HEAD), "AC-1")
        record = evidence()
        record["component_heads"] = [{}]
        self.assertFalse(bong_acceptance.evaluate(record, {**CONTEXT, "component_heads": [{}]}, ["AC-1"])["eligible"])

    def test_test_first_requires_observed_red_then_same_green(self):
        cycle = {
            "trust": "witnessed", "condition": "AC-1", "spec_revision": "spec-1", "attempt": "attempt-1",
            "baseline": BASE, "source_revision": HEAD, "observer": "observer-1", "actor": "worker-1",
            "red": {"sequence": 1, "outcome": "fail", "executed": 1, "reason": "wrong value", "reason_kind": "behavior",
                    "expected": "absent", "actual": "present", "source_revision": BASE,
                    "case": "test_reload", "test_fingerprint": "test-1", "fixture_fingerprint": "fixture-1",
                    "runner": "runner-1"},
            "implementation": {"sequence": 2, "source_revision": HEAD},
            "green": {"sequence": 3, "outcome": "pass", "executed": 1, "case": "test_reload", "source_revision": HEAD,
                      "test_fingerprint": "test-1", "fixture_fingerprint": "fixture-1", "runner": "runner-1"},
        }
        self.assertEqual(bong_acceptance.tdd_problems(cycle), [])
        cycle["green"]["test_fingerprint"] = "changed"
        self.assertTrue(bong_acceptance.tdd_problems(cycle))

    def test_repair_links_failure_and_preserves_history(self):
        failed = {"id": "AC-1", "event_id": "event-1", "head": HEAD, "status": "failed",
                  "steps": "reload", "expected": "absent", "actual": "present", "evidence": "observation-1"}
        repaired = {"id": "AC-1", "event_id": "event-2", "head": "c" * 40, "status": "passed",
                    "steps": "reload", "expected": "absent", "actual": "absent", "matches_expected": True,
                    "evidence": "observation-2"}
        with self.assertRaises(ValueError):
            bong_acceptance.record_case([failed], repaired)
        updated = bong_acceptance.record_case([failed], {**repaired, "repair_of": "event-1", "repair_evidence": "cycle-2"})
        self.assertEqual(updated[0], failed)
        self.assertEqual(bong_acceptance.current_cases(updated)[0]["event_id"], "event-2")


class ProtectedAcceptanceExamples(unittest.TestCase):
    def test_manually_closed_predecessor_does_not_authorize_dependent_human(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), human=True, human_dependency=True)
            with self.assertRaises(ValueError):
                fixture.record_human()
            with self.assertRaises(ValueError):
                fixture.accept()
            fixture.tracker.issues[2].update(state="closed", labels=[], revision="r2")
            with self.assertRaises((ValueError, bong_authority.AuthorityError)):
                fixture.record_human()
            with self.assertRaises((ValueError, bong_authority.AuthorityError)):
                fixture.accept()
            self.assertIsNone(fixture.auth.load_operation("project-1", "1", "human-op"))
            self.assertIsNone(fixture.auth.load_event("project-1", "1", "2", fixture.attempt, "build-event"))

    def test_closed_components_still_require_labels_and_block_on_holds(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), human=True)
            fixture.tracker.issues[2]["state"] = fixture.tracker.issues[3]["state"] = "closed"
            for number in (2, 3):
                issue = fixture.tracker.issues[number]
                for labels in (["blocked"], ["needs-human"], ["needs-grilling"], ["needs-triage"]):
                    issue["labels"] = labels
                    with self.subTest(number=number, labels=labels), self.assertRaises(ValueError):
                        fixture.accept()
                del issue["labels"]
                with self.subTest(number=number, labels="missing"), self.assertRaises(ValueError):
                    fixture.accept()
                issue["labels"] = []
            self.assertEqual(fixture.accept()["state"], "recorded")

    def test_human_binding_requires_a_resolved_state(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), human=True)
            for state in ("needs-human", "needs-grilling", "needs-triage", "blocked", "ready-for-agent", "in-progress"):
                fixture.tracker.issues[3]["labels"] = ["ticket", state]
                with self.subTest(state=state), self.assertRaises(ValueError):
                    fixture.accept()
            fixture.tracker.issues[3]["labels"] = ["ticket", "in-review"]
            self.assertEqual(fixture.accept()["state"], "recorded")

    def test_build_rejects_wrong_record_parent_and_failing_check(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder))
            bad_parent = copy.deepcopy(fixture.record)
            bad_parent["parent"] = "different-parent"
            with self.assertRaises(ValueError):
                fixture.accept(record=bad_parent)
            bad_check = copy.deepcopy(fixture.record)
            bad_check["checks"][0]["failures"] = 1
            with self.assertRaises(ValueError):
                fixture.accept(record=bad_check)
            self.assertIsNone(fixture.auth.load_event("project-1", "1", "2", fixture.attempt, "build-event"))
            self.assertEqual(fixture.accept()["state"], "recorded")

    def test_worker_intent_cannot_be_recast_as_a_human_binding(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), human=True)
            approved = fixture.auth.load_intent("project-1", fixture.parent, fixture.ticket)
            observation = copy.deepcopy(fixture.human_observation)
            observation.update(ticket=fixture.ticket, scope_fingerprint=approved["fingerprint"], cases=[
                {"id": "AC-1", "status": "passed", "expected": "approved", "actual": "approved", "evidence": "decision"}])
            fixture.effect_grant("forged-human", "human-observation", observation, "forged-human")
            fixture.auth.begin_operation("project-1", fixture.parent, "forged-human", "human-observation", observation,
                                         fixture.generation, grant_id="forged-human")
            fixture.auth.finish_operation("project-1", fixture.parent, "forged-human", "completed", fixture.generation,
                                          proof={"kind": "human-observation", "observation": observation})
            with self.assertRaises(ValueError):
                bong_acceptance._human_observation(fixture.auth, fixture.parent, fixture.ticket, "forged-human", approved)

    def test_new_parent_or_child_holds_block_review_and_build(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), human=True)
            for number in (1, 2, 3):
                issue = fixture.tracker.issues[number]
                previous = issue["labels"]
                issue["labels"] = ["spec", "blocked"] if number == 1 else ["ticket", "blocked"]
                if number in (1, 2):
                    with self.subTest(number=number, stage="review"), self.assertRaises(ValueError):
                        bong_acceptance.record_review(fixture.auth, fixture.parent, fixture.ticket, fixture.attempt,
                            fixture.review, tracker=fixture.tracker, verify_observation=fixture.verify,
                            event_id="late-review", ordinal=6)
                with self.subTest(number=number, stage="build"), self.assertRaises(ValueError):
                    fixture.accept()
                issue["labels"] = previous
            self.assertEqual(fixture.accept()["state"], "recorded")

    def test_review_must_match_the_accepted_actor_result_and_ordered_observations(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder))
            for change in ("actor", "head", "host-reference", "red-reference", "green-reference", "red-assertion"):
                review = copy.deepcopy(fixture.review)
                cycle = review["cycles"][0]
                if change == "actor":
                    review["implementer"] = cycle["actor"] = "other-worker"
                elif change == "head":
                    review["head"] = cycle["source_revision"] = "c" * 40
                    cycle["implementation"]["source_revision"] = cycle["green"]["source_revision"] = "c" * 40
                elif change == "host-reference":
                    review["host_result_event_id"] = "host-result:other"
                elif change == "red-reference":
                    cycle["red_event_id"] = "missing"
                elif change == "green-reference":
                    cycle["green_event_id"] = "red"
                else:
                    cycle["red"]["expected"] = "different expectation"
                with self.subTest(change=change), self.assertRaises((ValueError, bong_authority.AuthorityError)):
                    bong_acceptance.record_review(fixture.auth, fixture.parent, fixture.ticket, fixture.attempt, review,
                        tracker=fixture.tracker, verify_observation=fixture.verify, event_id="forged-review", ordinal=6)
                self.assertIsNone(fixture.auth.load_event("project-1", "1", "2", "attempt-1", "forged-review"))

    def test_forged_component_review_cannot_authorize_a_build(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder))
            review = copy.deepcopy(fixture.review)
            review["implementer"] = review["cycles"][0]["actor"] = "other-worker"
            fixture.auth.record_event("project-1", fixture.ticket, fixture.attempt, "forged-review",
                {"ordinal": 6, "kind": "independent-review", "record": review}, fixture.generation)
            fixture.bindings[0]["review_event"] = "forged-review"
            with self.assertRaises(bong_authority.AuthorityError):
                fixture.accept(ordinal=7)

    def test_real_authority_archive_reload_blocks_then_accepts_and_recovers(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder))
            failed = copy.deepcopy(fixture.record)
            failed["cases"][0].update(status="failed", actual="archived item still listed")
            with self.assertRaisesRegex(ValueError, "AC-1"):
                fixture.accept(record=failed)
            self.assertIsNone(fixture.auth.load_event("project-1", "1", "2", "attempt-1", "build-event"))
            result = fixture.accept()
            self.assertEqual(result["state"], "recorded")
            reopened = bong_authority.Authority.open_existing(fixture.repo, authority_path=fixture.database,
                verify_boundary=fixture.verify, verify_settlement=fixture.verify, effect_marker=fixture.verify,
                actor_id="owner", verify_actor=fixture.verify)
            event = reopened.load_event("project-1", "1", "2", "attempt-1", "build-event")
            self.assertEqual(event["payload"]["record"]["cases"][0]["actual"], "archived item absent")
            self.assertIsNone(reopened.load_event("project-1", "other-parent", "2", "attempt-1", "build-event"))
            self.assertEqual(fixture.accept()["state"], "already_recorded")

    def test_stale_build_untrusted_observer_and_withdrawn_scope_hold(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder))
            for changed in ({**fixture.current, "base": "c" * 40},
                            {**fixture.current, "spec_revision": "f" * 64}):
                with self.assertRaises(ValueError):
                    fixture.accept(current=changed)
            with self.assertRaises(ValueError):
                fixture.accept(verify=lambda *_: False)
            fixture.auth.revoke_approval("project-1", "intent", fixture.generation)
            with self.assertRaises((ValueError, bong_authority.AuthorityError)):
                fixture.accept()
            self.assertIsNone(fixture.auth.load_event("project-1", "1", "2", "attempt-1", "build-event"))

    def test_human_decision_needs_no_worker_and_late_hold_blocks_build(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = ProtectedAcceptanceFixture(Path(folder), human=True)
            self.assertIsNone(fixture.auth.get_reservation("project-1", "1", "3", "human-op"))
            with self.assertRaises(ValueError):
                fixture.accept(verify=lambda kind, _: kind != "human")
            self.assertIsNone(fixture.auth.load_event("project-1", "1", "2", "attempt-1", "build-event"))
            self.assertEqual(fixture.accept()["conditions"], ["AC-1", "AC-2"])


if __name__ == "__main__":
    unittest.main()
