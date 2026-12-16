"""Synthetic transport contracts. These fixtures do not qualify any live host."""
from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
import bong_flow
from bong_authority import Authority, AuthorityError, effect_fingerprint, intent_set_fingerprint, policy_fingerprint, work_fingerprint
from bong_contract import canonical_intent, fingerprint
from bong_hosts import (_fresh_tracker, acknowledge_handoff, finish_handoff, host_request_digest, launch_worker,
                        prepare_supervised_handoff, reconcile_worker)
from test_decisions import role


START = "2020-01-01T00:00:00+00:00"
END = "2100-01-01T00:00:00+00:00"
BASE = "a" * 40
HEAD = "b" * 40


class FakeLedger:
    def __init__(self):
        self.state = "not_found"
        self.handle = "run-1"
        self.submissions = 0
        self.invalidated = False
        self.result = None
        self.ordinal = 1

    def proof(self, kind):
        return {"independent": True, "kind": kind, "handle": self.handle}

    def verify(self, context, kind, evidence):
        if kind == "phase_grant":
            return isinstance(evidence, dict)
        if kind == "event_observation":
            return (isinstance(evidence, dict) and (evidence.get("kind") in ("red", "implementation", "green")
                    or evidence.get("proof", {}).get("independent") is True))
        return isinstance(evidence, dict) and evidence.get("independent") is True


class FakeAdapter:
    def __init__(self, request, ledger, *, direction, status="automatic"):
        self.request = request
        self.ledger = ledger
        self.direction = direction
        self.status = status
        self.counter = 0
        self.change = None
        self.timeout_after_accept = False
        self.submit_entered = None
        self.submit_release = None

    def observe(self, scope, selection):
        self.counter += 1
        now = datetime.now(timezone.utc)
        host = "codex" if self.direction == "native" else "claude_code"
        capabilities = {key: True for key in ("fresh_context", "checkout_enforced", "scoped_writes", "revocable",
            "permission_current", "test_only", "phase_scoped", "controlled_tools", "bounded_input", "bounded_output",
            "deadline_enforced", "attempt_lookup", "one_use_submission", "fixed_interface", "minimal_environment",
            "no_auth_prompts")}
        report = {"host": host, "version": "1", "session_id": "root-session", "root_host": "codex",
                  "account": self.request["account"], "policy_revision": self.request["policy_revision"],
                  "observation_id": "observation-" + str(self.counter), "identities_canonical": True,
                  "observed_at": (now - timedelta(seconds=1)).isoformat(), "expires_at": (now + timedelta(minutes=5)).isoformat(),
                  "source": "host_interface", "policy": "allowed", "checkout": self.request["checkout"],
                  "root_model": "provider/root", "effective_model": "provider/worker", "effective_effort": "high",
                  "difference_proved": True, "capabilities": capabilities, "scope": copy.deepcopy(scope),
                  "coordinator_actor": "owner", "provider_transfer_approved": True, "interface_version": "fixture-1"}
        qualification = {"host": host, "version": "1", "account": self.request["account"],
                         "policy_revision": self.request["policy_revision"], "direction": self.direction,
                         "operation": "worker_write", "status": self.status, "interface_version": "fixture-1",
                         "expires_at": (now + timedelta(hours=1)).isoformat()}
        result = {"now": now.isoformat(), "selection": copy.deepcopy(selection), "report": report, "qualification": qualification}
        if self.change is not None:
            self.change(result, self.counter)
        return result

    def submit(self, payload, *, timeout_seconds, max_output_bytes):
        self.ledger.submissions += 1
        assert json.loads(payload)["attempt_key"] == self.request["attempt_key"]
        self.ledger.state = "running"
        if self.submit_entered:
            self.submit_entered.set()
            self.submit_release.wait(5)
        if self.timeout_after_accept:
            raise TimeoutError("accepted before reply was lost")
        return json.dumps({"status": "accepted", "attempt_key": self.request["attempt_key"],
                           "handle": self.ledger.handle}).encode()

    def lookup(self, attempt, *, timeout_seconds, max_output_bytes):
        data = {"status": self.ledger.state, "attempt_key": attempt}
        if self.ledger.state in ("running", "stopped"):
            data["handle"] = self.ledger.handle
        if self.ledger.state == "stopped":
            data["result"] = self.ledger.result
        return json.dumps(data).encode()


class FakeWitness:
    def __init__(self, request, ledger, adapter):
        self.request, self.ledger, self.adapter = request, ledger, adapter

    def observe(self, scope, selection):
        return self.adapter.observe(scope, selection)

    def acknowledge(self, record):
        return {"source": "independent", "recipient": record["recipient"], "transfer_id": record["transfer_id"],
                "proof": self.ledger.proof("ack")}

    def observe_attempt(self, scope, handle):
        state = "confirmed_absent" if self.ledger.state == "not_found" and self.ledger.invalidated else self.ledger.state
        binding = {**scope, "account": self.request["account"], "effective_identity": self.request["effective_identity"], "handle": handle}
        result = {"source": "independent", "binding": binding, "state": state,
                  "launch_proof": self.ledger.proof("launch"), "settlement_proof": self.ledger.proof("settled"),
                  "submission_invalidated": self.ledger.invalidated, "ordinal": self.ledger.ordinal,
                  "result_proof": self.ledger.proof("result")}
        if self.ledger.result is not None:
            result["workspace"] = {key: self.ledger.result[key] for key in ("revision", "changed_paths", "check_refs")}
        return result


class FakeTracker:
    project_id = "project"

    def __init__(self, issue, revision):
        self.issue = issue
        self.revision = revision
        self.change = None
        self.counter = 0

    def read_issue(self, number):
        self.counter += 1
        issue = {"number": 1, "state": "open", "labels": ["spec"], "blockedBy": [],
                 "_bong_blockers_complete": True} if number == 1 else copy.deepcopy(self.issue)
        observed = {"complete": True, "issue": issue}
        if self.change is not None:
            self.change(number, observed, self.counter)
        return observed

    def current_spec_revision(self, parent):
        return {"complete": True, "revision": self.revision}


class TestTransport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.repo, self.common, protected = root / "repo", root / "common", root / "protected"
        for path in (self.repo, self.common, protected):
            path.mkdir(mode=0o700)
        self.ledger = FakeLedger()
        self.auth = Authority.create(self.repo, protected / "state.sqlite", "project", "owner", self.common,
            verify_boundary=lambda *args: True, verify_actor=lambda *args: True, effect_marker=lambda *args: True,
            verify_settlement=self.ledger.verify)
        self.selectors = ["literal:src/app.py", "literal:tests/example.py"]
        self.condition = {"id": "AC-1", "text": "The active item is returned."}
        body = ("Parent: #1\nBlocked by: none\nTouches: literal:tests/example.py, literal:src/app.py\n"
                "Verification: test-reference\nReview depth: standard\n\n## Acceptance Criteria\n"
                "- [ ] AC-1: The active item is returned.\n")
        self.content = canonical_intent("Example", body, [])
        self.content.update(initial_state="ready-for-agent", spec_revision="c" * 64)
        issue = {"number": 2, "title": "Example", "body": body, "state": "open", "labels": ["ticket", "ready-for-agent"],
                 "blockedBy": [], "_bong_blockers_complete": True}
        self.tracker = FakeTracker(issue, "c" * 64)
        intents = {"assignment": {"fingerprint": fingerprint(self.content), "content": self.content}}
        self.approve("intent-approval", intent_set_fingerprint(intents))
        self.auth.save_intents("project", "1", intents, 1, approval="intent-approval")
        self.auth.bind_ticket("project", "1", "assignment", "2", fingerprint(self.content), 1)
        policy = policy_fingerprint("project", "policy", "none_approved", "rules-hash")
        self.approve("policy-approval", policy)
        self.auth.record_policy("project", "1", "policy", "none_approved", "rules-hash", "policy-approval", 1)

    def approve(self, approval, digest):
        self.auth.record_approval("project", "1", approval, digest, "human", 1)

    def work_grant(self, phase, actions, files, grant):
        digest = work_fingerprint("project", "1", "2", "attempt", str(self.repo), BASE,
                                  phase, actions, self.selectors, files)
        self.approve("approval-" + grant, digest)
        self.auth.record_work_grant("project", "1", "2", "attempt", str(self.repo), BASE,
            phase, actions, self.selectors, files, grant, 1, approval_id="approval-" + grant,
            starts_at=START, expires_at=END)

    def prepare(self, direction="native", transport="automatic"):
        verification = hashlib.sha256(self.content["verification"].encode()).hexdigest()
        self.request = {"version": 1, "direction": direction, "transport": transport, "project": "project",
            "parent": "1", "assignment": "2", "attempt_key": "attempt", "owner_generation": 1,
            "recipient": "worker", "account": "account", "policy_revision": "policy", "rules_fingerprint": "rules-hash",
            "checkout": str(self.repo), "base": BASE, "actions": ["edit_test"], "files": ["tests/example.py"],
            "tools": ["read_file", "edit_test"], "selection": {"mode": "exact", "model": "provider/worker",
                "effort": "high", "different_required": True, "checkout": str(self.repo)},
            "effective_identity": {"model": "provider/worker", "effort": "high"},
            "brief": {"condition_id": "AC-1", "condition_text": self.condition["text"], "check_refs": [verification]},
            "limits": {"max_input_bytes": 16384, "max_output_bytes": 16384, "timeout_seconds": 30, "max_turns": 4}}
        scope = {"actor": "worker", "project": "project", "revision": BASE, "checkout": str(self.repo),
                 "files": ["tests/example.py"], "tools": ["read_file", "edit_test"], "policy_revision": "policy"}
        self.snapshot = {"condition": {"approved": fingerprint(self.condition), "current": fingerprint(self.condition)},
            "condition_id": "AC-1", "spec_revision": "c" * 64,
            "rules_fingerprint": "rules-hash",
            "readiness": {"approval": "approved", "ready": True, "dependencies_resolved": True, "hold": False},
            "owner": {"expected": 1, "supplied": 1}, "observed_at": datetime.now(timezone.utc).isoformat(),
            "request": scope, "grant": {**copy.deepcopy(scope), "actions": ["edit_test", "check_event"],
                "starts_at": START, "expires_at": END, "revoked": False},
            "role_assessment": role(), "cycle": None, "host_request_digest": host_request_digest(self.request)}
        self.work_grant("test", ["edit_test"], ["tests/example.py"], "test-grant")
        self.adapter = FakeAdapter(self.request, self.ledger, direction=direction, status=transport)
        self.witness = FakeWitness(self.request, self.ledger, self.adapter)
        scope = {key: self.request[key] for key in ("transport", "project", "parent", "assignment", "attempt_key",
            "owner_generation", "recipient", "policy_revision", "rules_fingerprint", "checkout", "base", "actions", "files", "tools")}
        scope["phase"] = "test"
        self.selected = self.adapter.observe(scope, self.request["selection"])
        current = self.adapter.observe(scope, self.request["selection"])
        workspace = {"checkout": str(self.repo), "head": BASE, "clean": True, "assurance": "witnessed",
                     "evidence": "workspace-fixture", "resources_complete": True, "spec_revision": "c" * 64}
        with mock.patch.object(bong_flow.bong_worktree, "_verified_policy", return_value={"revision": "policy"}):
            self.reservation = bong_flow.reserve_assignment(self.auth, self.tracker, self.repo, 1, 2, "attempt", "test",
                self.snapshot, self.selected, current, workspace, "test-grant", host_request_digest=self.snapshot["host_request_digest"])
        operation, payload = self.reservation["operation_id"], self.reservation["launch_payload"]
        self.approve("launch-approval", effect_fingerprint("project", "1", operation, "launch", payload))
        self.auth.record_effect_grant("project", "1", operation, "launch", payload, "launch-grant", 1,
                                     approval_id="launch-approval", starts_at=START, expires_at=END)

    def launch(self):
        return launch_worker(self.auth, self.adapter, self.witness, self.request, self.reservation,
            self.selected, self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")

    def recover(self, snapshot=None, phase="test", grant="test-grant"):
        return reconcile_worker(self.auth, self.adapter, self.witness, self.request, self.reservation, self.selected,
            snapshot or self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id=grant, writer_phase=phase)

    def stop(self, *, phase="test", paths=None, ordinal=1):
        self.ledger.state, self.ledger.ordinal = "stopped", ordinal
        self.ledger.result = {"version": 1, "attempt_key": "attempt", "owner_generation": 1, "recipient": "worker",
            "handle": self.ledger.handle, "effective_identity": self.request["effective_identity"], "checkout": str(self.repo),
            "base": BASE, "phase": phase, "revision": HEAD, "changed_paths": paths or ["tests/example.py"],
            "check_refs": self.request["brief"]["check_refs"]}

    def successful_delivery(self, direction):
        self.prepare(direction)
        self.assertEqual(self.launch()["state"], "running")
        self.assertEqual(self.ledger.submissions, 1)
        self.stop()
        self.assertEqual(self.recover()["state"], "result_recorded")
        self.assertEqual(self.recover()["state"], "already_recorded")
        self.assertEqual(self.ledger.submissions, 1)

    def test_native_reaches_adapter_then_records_one_witnessed_result(self):
        self.successful_delivery("native")

    def test_external_reaches_adapter_then_records_one_witnessed_result(self):
        self.successful_delivery("codex_to_claude_code")

    def test_wrong_account_revoked_access_and_supervised_qualification_never_submit(self):
        self.prepare("codex_to_claude_code")
        self.adapter.change = lambda report, _: report["report"].update(account="wrong-account")
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(self.ledger.submissions, 0)
        self.adapter.change = lambda report, _: report["report"]["capabilities"].update(permission_current=False)
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(self.ledger.submissions, 0)
        self.adapter.change = None
        self.adapter.status = "supervised"
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(self.ledger.submissions, 0)

    def test_last_refresh_catches_effort_change_and_keeps_claim(self):
        self.prepare()
        initial_reports = self.adapter.counter
        def change(report, count):
            if count >= initial_reports + 2:
                report["report"]["effective_effort"] = "low"
        self.adapter.change = change
        self.assertEqual(self.launch()["state"], "hold")
        self.assertEqual(self.ledger.submissions, 0)
        self.assertEqual(self.recover()["state"], "hold")
        self.assertEqual(self.auth.get_reservation("project", "1", "2", "attempt")["state"], "reserved")

    def test_new_tracker_hold_immediately_before_submit_stops_the_launch(self):
        self.prepare()
        initial_reads = self.tracker.counter
        self.tracker.change = lambda number, observation, count: observation["issue"].update(labels=["ticket", "blocked"]) if number == 2 and count >= initial_reads + 4 else None
        self.assertEqual(self.launch()["state"], "hold")
        self.assertEqual(self.ledger.submissions, 0)
        self.assertEqual(self.auth.get_reservation("project", "1", "2", "attempt")["state"], "reserved")

    def test_current_tracker_identity_and_spec_are_required(self):
        self.prepare()
        for field, value in (("number", 3), ("state", "closed"), ("_bong_blockers_complete", False)):
            self.tracker.change = lambda number, observation, _, key=field, new=value: observation["issue"].update({key: new}) if number == 2 else None
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.launch()
        self.tracker.change = None
        self.tracker.revision = "d" * 64
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(self.ledger.submissions, 0)

    def test_independent_readiness_holds_are_not_cleared_by_tracker_refresh(self):
        self.prepare()
        for field, value in (("hold", True), ("ready", False), ("dependencies_resolved", False),
                             ("approval", "withdrawn")):
            snapshot = copy.deepcopy(self.snapshot)
            snapshot["readiness"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                launch_worker(self.auth, self.adapter, self.witness, self.request, self.reservation,
                    self.selected, snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
            self.assertEqual(self.ledger.submissions, 0)

    def test_withdrawn_or_replaced_intent_approval_cannot_reuse_reservation(self):
        self.prepare()
        self.auth.revoke_approval("project", "intent-approval", 1)
        with self.assertRaises((ValueError, AuthorityError)):
            self.launch()
        intents = {"assignment": {"fingerprint": fingerprint(self.content), "content": self.content}}
        self.approve("replacement-intent", intent_set_fingerprint(intents))
        self.auth.save_intents("project", "1", intents, 1, approval="replacement-intent")
        with self.assertRaises(AuthorityError):
            self.launch()
        self.assertEqual(self.ledger.submissions, 0)

    def test_replaced_policy_approval_cannot_reuse_reservation(self):
        self.prepare()
        self.auth.revoke_approval("project", "policy-approval", 1)
        self.approve("replacement-policy", policy_fingerprint("project", "policy", "none_approved", "rules-hash"))
        self.auth.record_policy("project", "1", "policy", "none_approved", "rules-hash", "replacement-policy", 1)
        with self.assertRaises(AuthorityError):
            self.launch()
        self.assertEqual(self.ledger.submissions, 0)

    def test_timeout_and_competing_recovery_never_submit_twice(self):
        self.prepare()
        self.adapter.timeout_after_accept = True
        self.assertEqual(self.launch()["state"], "hold")
        self.assertEqual(self.recover()["state"], "running")
        self.assertEqual(self.launch()["state"], "running")
        self.assertEqual(self.ledger.submissions, 1)

    def test_oversized_lookup_and_out_of_scope_return_hold(self):
        self.prepare()
        self.assertEqual(self.launch()["state"], "running")
        lookup = self.adapter.lookup
        self.adapter.lookup = lambda *args, **kwargs: b"x" * 16385
        self.assertEqual(self.recover()["state"], "hold")
        self.adapter.lookup = lookup
        self.stop(paths=["elsewhere.py"])
        self.assertEqual(self.recover()["state"], "hold")
        self.assertIsNone(self.auth.load_event("project", "1", "2", "attempt", "host-result:attempt"))
        self.assertEqual(self.ledger.submissions, 1)

    def test_concurrent_dispatch_keeps_one_actual_submission(self):
        self.prepare()
        self.adapter.submit_entered, self.adapter.submit_release = threading.Event(), threading.Event()
        outcomes = []
        first = threading.Thread(target=lambda: outcomes.append(self.launch()))
        first.start()
        self.assertTrue(self.adapter.submit_entered.wait(5))
        outcomes.append(self.launch())
        self.adapter.submit_release.set()
        first.join(5)
        self.assertFalse(first.is_alive())
        self.assertEqual(self.ledger.submissions, 1)
        self.assertEqual(len(outcomes), 2)

    def test_missing_lookup_is_not_settlement_without_invalidating_submission(self):
        self.prepare()
        initial_reports = self.adapter.counter
        self.adapter.change = lambda report, count: report["report"].update(effective_effort="low") if count >= initial_reports + 2 else None
        self.assertEqual(self.launch()["state"], "hold")
        self.assertEqual(self.recover()["state"], "hold")
        self.ledger.invalidated = True
        self.assertEqual(self.recover()["state"], "confirmed_absent")
        self.assertEqual(self.ledger.submissions, 0)

    def test_recovery_after_settlement_before_result_records_without_relaunch(self):
        self.prepare()
        self.assertEqual(self.launch()["state"], "running")
        self.stop()
        self.auth.settle("project", "1", "2", "attempt", 1, proof=self.ledger.proof("settled"))
        self.assertEqual(self.recover()["state"], "result_recorded")
        self.assertEqual(self.ledger.submissions, 1)

    def advance_to_implementation(self, *, advance=True):
        condition = fingerprint(self.condition)
        red = {"kind": "red", "ordinal": 1, "condition_fingerprint": condition, "attempt": "attempt",
               "baseline": BASE, "source_revision": BASE, "sequence": "valid", "observation": "intended_failure",
               "assurance": "witnessed", "test_fingerprint": "test-v1", "fixture_fingerprint": "fixture-v1",
               "runner_id": "runner-1", "selected_case": "case-1", "execution_count": 1,
               "actor": "independent-witness", "observed_reason": "assertion", "expected": "active", "actual": "missing"}
        self.auth.record_event("project", "2", "attempt", "red-1", red, 1)
        data = copy.deepcopy(self.snapshot)
        data["tracker_observation"] = _fresh_tracker(self.tracker, self.auth, self.request, accepting=True)
        data["request"].update(files=["src/app.py"], tools=["read_file", "edit_source"])
        data["grant"].update(files=["src/app.py"], tools=["read_file", "edit_source"], actions=["implement", "check_event"])
        evidence = {key: red[key] for key in ("condition_fingerprint", "attempt", "baseline", "sequence", "observation", "assurance")}
        evidence["event_id"] = "red-1"
        data["cycle"] = {"condition_fingerprint": condition, "attempt": "attempt", "baseline": BASE,
                         "implementation_present": False, "evidence": evidence, "green": False,
                         "candidate_revision": HEAD, "verified_revision": None, "regressions": "unknown"}
        self.work_grant("implementation", ["implement"], ["src/app.py"], "impl-grant")
        if advance:
            self.auth.advance_phase("project", "1", "2", "attempt", 1, "implementation", ["implement"],
                                    data, work_grant_id="impl-grant")
        return data, red

    def test_confirmed_absent_launch_cannot_authorize_implementation(self):
        self.prepare()
        self.auth.finish_operation("project", "1", self.reservation["operation_id"], "confirmed_absent", 1,
                                   proof=self.ledger.proof("absence"))
        data, _ = self.advance_to_implementation(advance=False)
        with self.assertRaises(AuthorityError):
            self.auth.advance_phase("project", "1", "2", "attempt", 1, "implementation", ["implement"],
                                    data, work_grant_id="impl-grant")

    def test_phase_rechecks_tracker_spec_rules_and_actor(self):
        self.prepare()
        self.assertEqual(self.launch()["state"], "running")
        data, _ = self.advance_to_implementation(advance=False)
        for change in ("tracker", "parent-hold", "blocker", "spec", "condition", "rules", "actor"):
            bad = copy.deepcopy(data)
            if change == "tracker":
                del bad["tracker_observation"]
            elif change == "parent-hold":
                bad["tracker_observation"]["parent_holds"] = True
            elif change == "blocker":
                bad["tracker_observation"]["blockers"] = [99]
            elif change == "spec":
                bad["spec_revision"] = bad["tracker_observation"]["spec_revision"] = "f" * 64
            elif change == "condition":
                bad["condition"] = {"approved": "f" * 64, "current": "f" * 64}
                bad["cycle"]["condition_fingerprint"] = bad["cycle"]["evidence"]["condition_fingerprint"] = "f" * 64
            elif change == "rules":
                bad["rules_fingerprint"] = "changed"
            else:
                bad["request"]["actor"] = bad["grant"]["actor"] = "other-worker"
            with self.subTest(change=change), self.assertRaises(AuthorityError):
                self.auth.advance_phase("project", "1", "2", "attempt", 1, "implementation", ["implement"],
                                        bad, work_grant_id="impl-grant")
        self.assertEqual(self.auth.advance_phase("project", "1", "2", "attempt", 1, "implementation", ["implement"],
                                                data, work_grant_id="impl-grant")["state"], "implementation")

    def test_implementation_return_uses_phase_grant_and_preserves_prior_test_files(self):
        self.prepare()
        self.assertEqual(self.launch()["state"], "running")
        data, _ = self.advance_to_implementation()
        self.stop(phase="implementation", paths=["tests/example.py", "src/app.py"], ordinal=2)
        self.assertEqual(self.recover(data, "implementation", "impl-grant")["state"], "result_recorded")
        self.assertEqual(self.ledger.submissions, 1)

    def test_settlement_without_accepted_result_cannot_advance_to_review(self):
        self.prepare()
        self.assertEqual(self.launch()["state"], "running")
        data, red = self.advance_to_implementation()
        implementation = {"kind": "implementation", "ordinal": 2, "red_event_id": "red-1",
                          "condition_fingerprint": fingerprint(self.condition), "attempt": "attempt", "baseline": BASE,
                          "source_revision": HEAD, "actor": "worker", "assurance": "witnessed"}
        self.auth.record_event("project", "2", "attempt", "implementation-1", implementation, 1)
        green = {**red, "kind": "green", "ordinal": 3, "red_event_id": "red-1", "implementation_event_id": "implementation-1", "observation": "passed",
                 "candidate_revision": HEAD, "source_revision": HEAD, "regressions": "passed", "failures": 0,
                 "errors": 0, "skipped": 0}
        self.auth.record_event("project", "2", "attempt", "green-1", green, 1)
        self.auth.settle("project", "1", "2", "attempt", 1, proof=self.ledger.proof("settled"))
        review = copy.deepcopy(data)
        review["grant"]["actions"] = ["request_review", "check_event"]
        review["cycle"].update(green=True, verified_revision=HEAD, regressions="passed", green_event_id="green-1",
                               implementation_event_id="implementation-1")
        self.work_grant("review", ["request_review"], ["src/app.py"], "review-grant")
        with self.assertRaises(AuthorityError):
            self.auth.advance_phase("project", "1", "2", "attempt", 1, "review", ["request_review"],
                                    review, work_grant_id="review-grant")
        self.stop(phase="implementation", paths=["tests/example.py", "src/app.py"], ordinal=4)
        self.assertEqual(self.recover(data, "implementation", "impl-grant")["state"], "result_recorded")
        review["tracker_observation"] = _fresh_tracker(self.tracker, self.auth, self.request, accepting=True)
        self.auth.advance_phase("project", "1", "2", "attempt", 1, "review", ["request_review"],
                                review, work_grant_id="review-grant")
        self.assertEqual(self.ledger.submissions, 1)

    def test_supervised_record_is_one_use_and_return_is_independently_witnessed(self):
        self.prepare(transport="supervised")
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(self.ledger.submissions, 0)
        issued = prepare_supervised_handoff(self.auth, self.witness, self.request, self.reservation, self.selected,
            self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        record = issued["record"]
        args = (self.auth, self.witness, self.request, self.reservation, record, self.selected, self.snapshot)
        self.assertEqual(acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")["state"], "claimed")
        self.assertEqual(acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")["state"], "already_consumed")
        self.stop(ordinal=2)
        result = finish_handoff(*args, self.ledger.result, self.ledger.handle, tracker=self.tracker, work_grant_id="test-grant")
        self.assertEqual(result["state"], "result_recorded")
        self.assertEqual(self.ledger.submissions, 0)

    def test_request_refuses_project_launcher_and_unbounded_input(self):
        self.prepare()
        for field, value in (("launcher", "/tmp/project-program"), ("environment", {"TOKEN": "secret"})):
            altered = copy.deepcopy(self.request)
            altered[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                host_request_digest(altered)
        altered = copy.deepcopy(self.request)
        altered["limits"]["timeout_seconds"] = 100000
        with self.assertRaises(ValueError):
            host_request_digest(altered)
