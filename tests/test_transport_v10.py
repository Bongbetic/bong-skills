"""Synthetic transport contracts. These fixtures do not qualify any live host."""
from __future__ import annotations

import copy
import hashlib
import json
import multiprocessing
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TypedDict
from unittest import mock

import helpers  # noqa: F401
import bong_flow
from bong_authority import Authority, AuthorityError, effect_fingerprint, intent_set_fingerprint, policy_fingerprint, work_fingerprint
from bong_contract import canonical_intent, fingerprint
from bong_hosts import (_fresh_tracker, _parse_reply, acknowledge_handoff, finish_handoff, host_request_digest, launch_worker,
                        prepare_supervised_handoff, reconcile_worker)
from test_decisions import role


START = "2020-01-01T00:00:00+00:00"
END = "2100-01-01T00:00:00+00:00"
BASE = "a" * 40
HEAD = "b" * 40


class RequestSelection(TypedDict):
    mode: str
    model: str
    effort: str
    different_required: bool
    checkout: str


class RequestIdentity(TypedDict):
    model: str
    effort: str


class RequestBrief(TypedDict):
    condition_id: str
    condition_text: str
    check_refs: list[str]


class RequestLimits(TypedDict):
    max_input_bytes: int
    max_output_bytes: int
    timeout_seconds: int
    max_turns: int


class HostRequest(TypedDict):
    version: int
    direction: str
    transport: str
    project: str
    parent: str
    assignment: str
    attempt_key: str
    owner_generation: int
    recipient: str
    account: str
    policy_revision: str
    rules_fingerprint: str
    checkout: str
    base: str
    actions: list[str]
    files: list[str]
    tools: list[str]
    selection: RequestSelection
    effective_identity: RequestIdentity
    brief: RequestBrief
    limits: RequestLimits


class FakeLedger:
    def __init__(self):
        self.state = "not_found"
        self.handle = "run-1"
        self.submissions = 0
        self.invalidated = False
        self.result = None
        self.ordinal = 1
        self.submitted_payload: bytes | None = None
        self.submit_limits = None
        self.lookup_limits = []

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

    def submit(self, payload: bytes, *, timeout_seconds, max_output_bytes):
        self.ledger.submissions += 1
        self.ledger.submitted_payload = payload
        self.ledger.submit_limits = (timeout_seconds, max_output_bytes)
        assert json.loads(payload)["attempt_key"] == self.request["attempt_key"]
        self.ledger.state = "running"
        if self.submit_entered:
            self.submit_entered.set()
            assert self.submit_release is not None
            self.submit_release.wait(5)
        if self.timeout_after_accept:
            raise TimeoutError("accepted before reply was lost")
        return json.dumps({"status": "accepted", "attempt_key": self.request["attempt_key"],
                           "handle": self.ledger.handle}).encode()

    def lookup(self, attempt, *, timeout_seconds, max_output_bytes):
        self.ledger.lookup_limits.append((timeout_seconds, max_output_bytes))
        data = {"status": self.ledger.state, "attempt_key": attempt}
        if self.ledger.state in ("running", "stopped"):
            data["handle"] = self.ledger.handle
        if self.ledger.state == "stopped":
            data["result"] = self.ledger.result
        return json.dumps(data).encode()


class FakeWitness:
    def __init__(self, request, ledger, adapter):
        self.request, self.ledger, self.adapter = request, ledger, adapter
        self.acknowledgements = 0

    def observe(self, scope, selection):
        return self.adapter.observe(scope, selection)

    def acknowledge(self, record):
        self.acknowledgements += 1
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
        self.repo, self.checkout, self.common, protected = root / "repo", root / "worker", root / "common", root / "protected"
        for path in (self.repo, self.checkout, self.common, protected):
            path.mkdir(mode=0o700)
        self.config_path = self.repo / ".bong" / "config.json"
        self.config_path.parent.mkdir()
        self.config_path.write_text(json.dumps({"remote": {"platform": "github"}, "runtime": {}}), encoding="utf-8")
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
        digest = work_fingerprint("project", "1", "2", "attempt", str(self.checkout), BASE,
                                  phase, actions, self.selectors, files)
        self.approve("approval-" + grant, digest)
        self.auth.record_work_grant("project", "1", "2", "attempt", str(self.checkout), BASE,
            phase, actions, self.selectors, files, grant, 1, approval_id="approval-" + grant,
            starts_at=START, expires_at=END)

    def prepare(self, direction="native", transport="automatic", *, timeout_seconds=30):
        verification = hashlib.sha256(self.content["verification"].encode()).hexdigest()
        self.request: HostRequest = {"version": 1, "direction": direction, "transport": transport, "project": "project",
            "parent": "1", "assignment": "2", "attempt_key": "attempt", "owner_generation": 1,
            "recipient": "worker", "account": "account", "policy_revision": "policy", "rules_fingerprint": "rules-hash",
            "checkout": str(self.checkout), "base": BASE, "actions": ["edit_test"], "files": ["tests/example.py"],
            "tools": ["read_file", "edit_test"], "selection": {"mode": "exact", "model": "provider/worker",
                "effort": "high", "different_required": True, "checkout": str(self.checkout)},
            "effective_identity": {"model": "provider/worker", "effort": "high"},
            "brief": {"condition_id": "AC-1", "condition_text": self.condition["text"], "check_refs": [verification]},
            "limits": {"max_input_bytes": 16384, "max_output_bytes": 16384, "timeout_seconds": timeout_seconds, "max_turns": 4}}
        scope = {"actor": "worker", "project": "project", "revision": BASE, "checkout": str(self.checkout),
                 "files": ["tests/example.py"], "tools": ["read_file", "edit_test"], "policy_revision": "policy"}
        self.snapshot: dict[str, Any] = {"condition": {"approved": fingerprint(self.condition), "current": fingerprint(self.condition)},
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
        request_fields = dict(self.request)
        scope = {key: request_fields[key] for key in ("transport", "project", "parent", "assignment", "attempt_key",
            "owner_generation", "recipient", "policy_revision", "rules_fingerprint", "checkout", "base", "actions", "files", "tools")}
        scope["phase"] = "test"
        self.selected = self.adapter.observe(scope, self.request["selection"])
        current = self.adapter.observe(scope, self.request["selection"])
        workspace = {"checkout": str(self.checkout), "head": BASE, "clean": True, "assurance": "witnessed",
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
            "handle": self.ledger.handle, "effective_identity": self.request["effective_identity"], "checkout": str(self.checkout),
            "base": BASE, "phase": phase, "revision": HEAD, "changed_paths": paths or ["tests/example.py"],
            "check_refs": self.request["brief"]["check_refs"]}

    def set_timeout(self, value):
        self.config_path.write_text(json.dumps({"remote": {"platform": "github"},
                                                "runtime": {"worker_timeout_ms": value}}), encoding="utf-8")

    def launch_state(self):
        return self.auth.load_operation("project", "1", self.reservation["operation_id"])["state"]

    def reopen_authority(self):
        self.auth = Authority.open_existing(self.repo, authority_path=self.auth.authority_path,
            verify_boundary=lambda *args: True, verify_actor=lambda *args: True, actor_id="owner",
            effect_marker=lambda *args: True, verify_settlement=self.ledger.verify)

    def test_exact_timeout_uses_authoritative_project_not_worker_checkout(self):
        self.prepare()
        self.set_timeout(30000)
        worker_config = self.checkout / ".bong" / "config.json"
        worker_config.parent.mkdir()
        worker_config.write_text(json.dumps({"runtime": {"worker_timeout_ms": 1}}), encoding="utf-8")
        self.assertEqual(self.launch()["state"], "running")
        self.assertEqual(self.ledger.submissions, 1)
        self.assertEqual(self.ledger.submit_limits, (30, 16384))
        payload = self.ledger.submitted_payload
        self.assertIsInstance(payload, bytes)
        assert isinstance(payload, bytes)
        self.assertEqual(hashlib.sha256(payload).hexdigest(),
                         self.reservation["launch_payload"]["host_request_digest"])

    def test_too_short_missing_and_malformed_timeout_refuse_before_pending(self):
        self.prepare()
        worker_config = self.checkout / ".bong" / "config.json"
        worker_config.parent.mkdir()
        worker_config.write_text(json.dumps({"runtime": {"worker_timeout_ms": 1800000}}), encoding="utf-8")
        for value in (29999, 999, 0, -1, True, False, 1.5, "30000", None, [], {}):
            self.set_timeout(value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.launch()
            self.assertEqual(self.launch_state(), "prepared")
            self.assertEqual(self.ledger.submissions, 0)
        for raw in ("{", "[]", '{"remote":{"platform":"github"},"runtime":null}',
                    '{"remote":{"platform":"github"},"runtime":true}',
                    '{"remote":{"platform":"github"},"runtime":{"mode":"invalid"}}'):
            self.config_path.write_text(raw, encoding="utf-8")
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.launch()
            self.assertEqual(self.launch_state(), "prepared")
        self.config_path.unlink()
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(self.launch_state(), "prepared")
        self.set_timeout(30000)
        self.assertEqual(self.launch()["state"], "running")
        self.assertEqual(self.ledger.submissions, 1)

    def test_duplicate_configuration_keys_are_refused_before_pending(self):
        self.prepare()
        configs = (
            '{"remote":{"platform":"github"},"runtime":{"worker_timeout_ms":29999},'
            '"runtime":{"worker_timeout_ms":30000}}',
            '{"remote":{"platform":"github"},"runtime":{"worker_timeout_ms":29999,'
            '"worker_timeout_ms":30000}}',
            '{"remote":{"platform":"github","platform":"github"},"runtime":{"worker_timeout_ms":30000}}',
        )
        for raw in configs:
            self.config_path.write_text(raw, encoding="utf-8")
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.launch()
            self.assertEqual(self.launch_state(), "prepared")
            self.assertEqual(self.ledger.submissions, 0)
        self.set_timeout(30000)
        self.assertEqual(self.launch()["state"], "running")

    @unittest.skipUnless(hasattr(os, "mkfifo") and "fork" in multiprocessing.get_all_start_methods(),
                         "requires POSIX FIFO and fork")
    def test_fifo_configuration_is_refused_without_blocking(self):
        self.prepare()
        self.config_path.unlink()
        os.mkfifo(self.config_path)
        context = multiprocessing.get_context("fork")
        result = context.Queue()
        self.addCleanup(result.close)
        def attempt():
            try:
                self.launch()
            except ValueError:
                result.put("refused")
            except Exception as exc:
                result.put(type(exc).__name__)
            else:
                result.put("submitted")
        process = context.Process(target=attempt)
        process.start()
        process.join(3)
        if process.is_alive():
            process.terminate()
            process.join(3)
            self.fail("FIFO configuration read blocked")
        self.assertEqual(process.exitcode, 0)
        self.assertEqual(result.get(timeout=1), "refused")
        self.assertEqual(self.launch_state(), "prepared")

    def test_nonregular_configuration_directory_is_refused(self):
        self.prepare()
        self.config_path.unlink()
        self.config_path.mkdir()
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(self.launch_state(), "prepared")
        self.assertEqual(self.ledger.submissions, 0)

    def test_duplicate_configuration_after_dispatch_does_not_block_recovery(self):
        self.prepare()
        self.assertEqual(self.launch()["state"], "running")
        self.config_path.write_text('{"remote":{"platform":"github"},"runtime":{"worker_timeout_ms":1},'
                                    '"runtime":{"worker_timeout_ms":30000}}', encoding="utf-8")
        self.assertEqual(self.launch()["state"], "running")
        self.stop()
        self.assertEqual(self.recover()["state"], "result_recorded")
        self.assertEqual(self.ledger.submissions, 1)

    def test_omitted_timeout_uses_default_and_keeps_hard_request_cap(self):
        self.prepare(timeout_seconds=600)
        self.config_path.write_text(json.dumps({"remote": {"platform": "github"}, "runtime": {}}), encoding="utf-8")
        self.assertEqual(self.launch()["state"], "running")
        self.assertEqual(self.ledger.submissions, 1)
        self.assertEqual(self.ledger.submit_limits, (600, 16384))
        self.assertEqual(self.ledger.lookup_limits[-1], (30, 16384))
        invalid = copy.deepcopy(self.request)
        invalid["limits"]["timeout_seconds"] = 601
        with self.assertRaises(ValueError):
            host_request_digest(invalid)

    def test_omitted_runtime_uses_the_default(self):
        self.prepare(timeout_seconds=600)
        self.config_path.write_text(json.dumps({"remote": {"platform": "github"}}), encoding="utf-8")
        self.assertEqual(self.launch()["state"], "running")
        self.assertEqual(self.ledger.submit_limits, (600, 16384))

    def test_one_second_request_does_not_round_a_subsecond_timeout_up(self):
        self.prepare(timeout_seconds=1)
        self.set_timeout(999)
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(self.launch_state(), "prepared")
        self.set_timeout(1000)
        self.assertEqual(self.launch()["state"], "running")
        self.assertEqual(self.ledger.submit_limits, (1, 16384))

    def test_tightened_timeout_after_pending_never_submits_or_retries(self):
        self.prepare()
        self.set_timeout(30000)
        initial_reports = self.adapter.counter
        self.adapter.change = lambda _, count: self.set_timeout(29999) if count >= initial_reports + 2 else None
        self.assertEqual(self.launch()["state"], "hold")
        self.assertEqual(self.launch_state(), "pending")
        self.assertEqual(self.ledger.submissions, 0)
        self.adapter.change = None
        self.set_timeout(30000)
        self.assertEqual(self.launch()["state"], "hold")
        self.assertEqual(self.ledger.submissions, 0)

    def test_tightened_timeout_during_first_refresh_never_creates_pending(self):
        self.prepare()
        self.set_timeout(30000)
        initial_reports = self.adapter.counter
        self.adapter.change = lambda _, count: self.set_timeout(29999) if count >= initial_reports + 1 else None
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(self.launch_state(), "prepared")
        self.assertEqual(self.ledger.submissions, 0)
        self.adapter.change = None
        self.set_timeout(30000)
        self.assertEqual(self.launch()["state"], "running")
        self.assertEqual(self.ledger.submissions, 1)

    def test_request_changed_during_refresh_cannot_be_submitted(self):
        self.prepare()
        self.set_timeout(30000)
        initial_reports = self.adapter.counter
        def mutate(_, count):
            if count >= initial_reports + 2:
                self.request["limits"]["timeout_seconds"] = 1
        self.adapter.change = mutate
        self.assertEqual(self.launch()["state"], "hold")
        self.assertEqual(self.launch_state(), "pending")
        self.assertEqual(self.ledger.submissions, 0)

    def test_request_changed_in_final_grant_callback_cannot_be_submitted(self):
        self.prepare()
        self.set_timeout(30000)
        calls = []
        def verify(context, kind, evidence):
            if kind == "phase_grant":
                calls.append(kind)
                if len(calls) == 2:
                    self.request["brief"]["condition_text"] = "changed after approval"
            return self.ledger.verify(context, kind, evidence)
        self.auth._settlement_verifier = verify
        self.assertEqual(self.launch()["state"], "hold")
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.launch_state(), "pending")
        self.assertEqual(self.ledger.submissions, 0)

    def test_config_changes_do_not_block_recovery_or_cause_a_second_launch(self):
        self.prepare()
        self.set_timeout(30000)
        self.assertEqual(self.launch()["state"], "running")
        self.set_timeout(1)
        self.assertEqual(self.launch()["state"], "running")
        self.config_path.write_text("{", encoding="utf-8")
        self.assertEqual(self.launch()["state"], "running")
        self.stop()
        self.assertEqual(self.recover()["state"], "result_recorded")
        self.assertEqual(self.launch()["state"], "already_recorded")
        self.assertEqual(self.ledger.submissions, 1)
        self.assertTrue(self.ledger.lookup_limits)
        self.assertTrue(all(1 <= timeout <= 30 and limit == 16384 for timeout, limit in self.ledger.lookup_limits))

    def test_supervised_timeout_is_checked_before_issue_and_claim(self):
        self.prepare(transport="supervised")
        self.set_timeout(29999)
        with self.assertRaises(ValueError):
            prepare_supervised_handoff(self.auth, self.witness, self.request, self.reservation, self.selected,
                self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        self.assertEqual(self.launch_state(), "prepared")
        self.set_timeout(30000)
        issued = prepare_supervised_handoff(self.auth, self.witness, self.request, self.reservation, self.selected,
            self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        args = (self.auth, self.witness, self.request, self.reservation, issued["record"], self.selected, self.snapshot)
        initial_reports = self.adapter.counter
        self.adapter.change = lambda _, count: self.set_timeout(29999) if count >= initial_reports + 1 else None
        with self.assertRaises(ValueError):
            acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        self.assertEqual(self.witness.acknowledgements, 0)
        self.adapter.change = None
        self.set_timeout(30000)
        self.assertEqual(acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant",
                                             work_grant_id="test-grant")["state"], "claimed")
        self.config_path.unlink()
        self.assertEqual(acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant",
                                             work_grant_id="test-grant")["state"], "already_consumed")
        self.assertEqual(self.witness.acknowledgements, 1)
        self.stop(ordinal=2)
        self.assertEqual(finish_handoff(*args, self.ledger.result, self.ledger.handle, tracker=self.tracker,
                                       work_grant_id="test-grant")["state"], "result_recorded")

    def test_supervised_payload_mutation_during_refresh_is_refused(self):
        self.prepare(transport="supervised")
        self.set_timeout(30000)
        initial_reports = self.adapter.counter
        def mutate(_, count):
            if count >= initial_reports + 2:
                self.request["limits"]["timeout_seconds"] = 1
        self.adapter.change = mutate
        with self.assertRaises(ValueError):
            prepare_supervised_handoff(self.auth, self.witness, self.request, self.reservation, self.selected,
                self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        self.assertEqual(self.launch_state(), "pending")
        self.assertEqual(self.witness.acknowledgements, 0)

    def test_supervised_final_refresh_timeout_keeps_the_pending_claim(self):
        self.prepare(transport="supervised")
        self.set_timeout(30000)
        initial_reports = self.adapter.counter
        self.adapter.change = lambda _, count: self.set_timeout(29999) if count >= initial_reports + 2 else None
        with self.assertRaises(ValueError):
            prepare_supervised_handoff(self.auth, self.witness, self.request, self.reservation, self.selected,
                self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        self.assertEqual(self.launch_state(), "pending")
        self.assertEqual(self.witness.acknowledgements, 0)

    def test_supervised_claim_rejects_request_mutation_during_refresh(self):
        self.prepare(transport="supervised")
        self.set_timeout(30000)
        issued = prepare_supervised_handoff(self.auth, self.witness, self.request, self.reservation, self.selected,
            self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        args = (self.auth, self.witness, self.request, self.reservation, issued["record"], self.selected, self.snapshot)
        initial_reports = self.adapter.counter
        def mutate(_, count):
            if count >= initial_reports + 1:
                self.request["limits"]["timeout_seconds"] = 1
        self.adapter.change = mutate
        with self.assertRaises(ValueError):
            acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        self.assertEqual(self.witness.acknowledgements, 0)
        self.request["limits"]["timeout_seconds"] = 30
        self.adapter.change = None
        self.assertEqual(acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant",
                                             work_grant_id="test-grant")["state"], "claimed")

    def test_authoritative_config_cannot_be_redirected_to_worker_checkout(self):
        self.prepare()
        worker_config = self.checkout / ".bong" / "config.json"
        worker_config.parent.mkdir()
        worker_config.write_text(json.dumps({"remote": {"platform": "github"}, "runtime": {}}), encoding="utf-8")
        self.config_path.unlink()
        self.config_path.symlink_to(worker_config)
        with self.assertRaises(ValueError):
            self.launch()
        self.assertEqual(self.launch_state(), "prepared")
        self.assertEqual(self.ledger.submissions, 0)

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

    def test_report_scope_generation_must_be_an_integer(self):
        self.prepare()
        for value in (True, 1.0):
            def change(report, _count):
                report["report"]["scope"]["owner_generation"] = value
            self.adapter.change = change
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.launch()
            self.assertEqual(self.launch_state(), "prepared")
        self.adapter.change = None
        self.assertEqual(self.launch()["state"], "running")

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

    def test_structured_reply_rejects_ambiguous_or_non_json_values(self):
        for raw in (b'{"status":"rejected","status":"accepted"}',
                    b'{"result":{"handle":"wrong","handle":"run-1"}}',
                    b'{"value":NaN}', b'{"value":Infinity}', b'{"value":-Infinity}', b'{"value":1e999}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                _parse_reply(raw, 16384)

    def test_duplicate_acknowledgement_is_recovered_without_a_second_submission(self):
        self.prepare()
        submit = self.adapter.submit
        def ambiguous_acknowledgement(*args, **kwargs):
            submit(*args, **kwargs)
            return b'{"status":"rejected","status":"accepted","attempt_key":"attempt","handle":"run-1"}'
        self.adapter.submit = ambiguous_acknowledgement
        self.assertEqual(self.launch()["state"], "hold")
        self.assertEqual(self.launch_state(), "pending")
        self.assertEqual(self.recover()["state"], "running")
        self.assertEqual(self.ledger.submissions, 1)

    def test_duplicate_nested_lookup_result_is_not_accepted(self):
        self.prepare()
        self.assertEqual(self.launch()["state"], "running")
        self.stop()
        lookup = self.adapter.lookup
        def ambiguous_result(*args, **kwargs):
            return lookup(*args, **kwargs).replace(
                b'"model": "provider/worker"',
                b'"model": "provider/other", "model": "provider/worker"',
            )
        self.adapter.lookup = ambiguous_result
        self.assertEqual(self.recover()["state"], "hold")
        self.assertIsNone(self.auth.load_event("project", "1", "2", "attempt", "host-result:attempt"))
        self.adapter.lookup = lookup
        self.assertEqual(self.recover()["state"], "result_recorded")
        self.assertEqual(self.ledger.submissions, 1)

    def test_accepted_acknowledgement_conflicting_with_absence_holds(self):
        self.prepare()
        submit = self.adapter.submit
        def contradictory_submission(*args, **kwargs):
            acknowledgement = submit(*args, **kwargs)
            self.ledger.state, self.ledger.invalidated = "not_found", True
            return acknowledgement
        self.adapter.submit = contradictory_submission
        self.assertEqual(self.launch()["state"], "hold")
        self.assertEqual(self.launch_state(), "pending")
        operation = self.auth.load_operation("project", "1", self.reservation["operation_id"])
        self.assertEqual(operation["proof"], {"stage": "accepted", "handle": "run-1"})
        self.reopen_authority()
        self.assertEqual(self.recover()["state"], "hold")
        self.assertEqual(self.launch()["state"], "hold")
        self.ledger.state, self.ledger.invalidated = "running", False
        self.assertEqual(self.recover()["state"], "running")
        self.assertEqual(self.ledger.submissions, 1)

    def test_recovery_rejects_handle_changes_after_acceptance_and_completion(self):
        self.prepare()
        lookup = self.adapter.lookup
        self.adapter.lookup = lambda *args, **kwargs: b'{"status":"unknown","attempt_key":"attempt"}'
        self.assertEqual(self.launch()["state"], "hold")
        self.reopen_authority()
        self.adapter.lookup = lookup
        self.ledger.handle = "different-run"
        self.assertEqual(self.recover()["state"], "hold")
        self.ledger.handle = "run-1"
        self.assertEqual(self.recover()["state"], "running")
        self.reopen_authority()
        self.ledger.handle = "different-run"
        self.assertEqual(self.recover()["state"], "hold")
        self.ledger.handle = "run-1"
        self.assertEqual(self.recover()["state"], "running")
        self.assertEqual(self.ledger.submissions, 1)

    def test_completed_launch_without_verified_handle_cannot_resume(self):
        self.prepare()
        self.assertEqual(self.launch()["state"], "running")
        load_operation = self.auth.load_operation
        def legacy_completion(*args, **kwargs):
            result = load_operation(*args, **kwargs)
            result["proof"].pop("handle", None)
            return result
        with mock.patch.object(self.auth, "load_operation", side_effect=legacy_completion):
            self.assertEqual(self.recover()["state"], "hold")
        self.assertEqual(self.ledger.submissions, 1)

    def test_independent_binding_generation_must_be_an_integer(self):
        self.prepare()
        self.assertEqual(self.launch()["state"], "running")
        observe = self.witness.observe_attempt
        for value in (True, 1.0):
            def malformed_binding(*args, **kwargs):
                result = observe(*args, **kwargs)
                result["binding"]["owner_generation"] = value
                return result
            self.witness.observe_attempt = malformed_binding
            with self.subTest(value=value):
                self.assertEqual(self.recover()["state"], "hold")
        self.witness.observe_attempt = observe
        self.assertEqual(self.recover()["state"], "running")

    def test_result_version_and_generation_must_be_integers(self):
        self.prepare()
        self.assertEqual(self.launch()["state"], "running")
        self.stop()
        result = self.ledger.result
        assert result is not None
        for field in ("version", "owner_generation"):
            for value in (True, 1.0):
                result[field] = value
                with self.subTest(field=field, value=value):
                    self.assertEqual(self.recover()["state"], "hold")
                    self.assertIsNone(self.auth.load_event("project", "1", "2", "attempt", "host-result:attempt"))
                result[field] = 1
        self.assertEqual(self.recover()["state"], "result_recorded")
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

    def test_interrupted_supervised_claim_recovers_recorded_proof_without_reacknowledging(self):
        self.prepare(transport="supervised")
        issued = prepare_supervised_handoff(self.auth, self.witness, self.request, self.reservation, self.selected,
            self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        args = (self.auth, self.witness, self.request, self.reservation, issued["record"], self.selected, self.snapshot)
        with mock.patch.object(self.auth, "finish_operation", side_effect=OSError("interrupted after claim")):
            with self.assertRaises(OSError):
                acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        self.assertEqual(self.launch_state(), "pending")
        self.assertEqual(self.witness.acknowledgements, 1)
        with mock.patch.object(self.witness, "acknowledge", side_effect=AssertionError("must not claim again")):
            recovered = acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        self.assertEqual(recovered["state"], "already_consumed")
        self.assertEqual(self.launch_state(), "completed")
        self.assertEqual(self.witness.acknowledgements, 1)

    def test_lost_supervised_claim_response_holds_replays_after_restart(self):
        self.prepare(transport="supervised")
        issued = prepare_supervised_handoff(self.auth, self.witness, self.request, self.reservation, self.selected,
            self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        acknowledge = self.witness.acknowledge
        def response_lost(record):
            acknowledge(record)
            raise TimeoutError("claim may have succeeded")
        self.witness.acknowledge = response_lost
        args = (self.auth, self.witness, self.request, self.reservation, issued["record"], self.selected, self.snapshot)
        self.assertEqual(acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant",
                                             work_grant_id="test-grant")["state"], "hold")
        operation = self.auth.load_operation("project", "1", self.reservation["operation_id"])
        self.assertEqual(operation["proof"], {"stage": "claiming", "handle": None})
        self.reopen_authority()
        args = (self.auth, self.witness, self.request, self.reservation, issued["record"], self.selected, self.snapshot)
        with mock.patch.object(self.witness, "acknowledge", side_effect=AssertionError("must not claim again")):
            self.assertEqual(acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant",
                                                 work_grant_id="test-grant")["state"], "hold")
        self.assertEqual(self.witness.acknowledgements, 1)

    def test_supervised_record_version_and_generation_must_be_integers(self):
        self.prepare(transport="supervised")
        issued = prepare_supervised_handoff(self.auth, self.witness, self.request, self.reservation, self.selected,
            self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        for field in ("version", "owner_generation"):
            for value in (True, 1.0):
                record = copy.deepcopy(issued["record"])
                record[field] = value
                args = (self.auth, self.witness, self.request, self.reservation, record, self.selected, self.snapshot)
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
                self.assertEqual(self.witness.acknowledgements, 0)
        args = (self.auth, self.witness, self.request, self.reservation, issued["record"], self.selected, self.snapshot)
        self.assertEqual(acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant",
                                             work_grant_id="test-grant")["state"], "claimed")

    def test_concurrent_supervised_claims_acknowledge_only_once(self):
        self.prepare(transport="supervised")
        issued = prepare_supervised_handoff(self.auth, self.witness, self.request, self.reservation, self.selected,
            self.snapshot, tracker=self.tracker, launch_grant_id="launch-grant", work_grant_id="test-grant")
        args = (self.auth, self.witness, self.request, self.reservation, issued["record"], self.selected, self.snapshot)
        entered, release = threading.Event(), threading.Event()
        acknowledge = self.witness.acknowledge
        def pause_acknowledgement(record):
            entered.set()
            release.wait(5)
            return acknowledge(record)
        self.witness.acknowledge = pause_acknowledgement
        outcomes = []
        def claim():
            outcomes.append(acknowledge_handoff(*args, tracker=self.tracker, launch_grant_id="launch-grant",
                                                work_grant_id="test-grant"))
        first = threading.Thread(target=claim)
        first.start()
        self.assertTrue(entered.wait(5))
        try:
            claim()
        finally:
            release.set()
            first.join(5)
        self.assertFalse(first.is_alive())
        self.assertEqual(sorted(outcome["state"] for outcome in outcomes), ["claimed", "hold"])
        self.assertEqual(self.witness.acknowledgements, 1)

    def test_request_refuses_project_launcher_and_unbounded_input(self):
        self.prepare()
        for field, value in (("launcher", "/tmp/project-program"), ("environment", {"TOKEN": "secret"})):
            altered = copy.deepcopy(dict(self.request))
            altered[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                host_request_digest(altered)
        altered_timeout = copy.deepcopy(self.request)
        altered_timeout["limits"]["timeout_seconds"] = 100000
        with self.assertRaises(ValueError):
            host_request_digest(altered_timeout)

        for field in ("version", "owner_generation"):
            for value in (True, 1.0):
                altered = copy.deepcopy(dict(self.request))
                altered[field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    host_request_digest(altered)
