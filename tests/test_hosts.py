"""Synthetic host evidence only; no live host is qualified by these tests."""
from __future__ import annotations
import copy
import unittest
from types import SimpleNamespace
from unittest import mock
import helpers  # noqa: F401
import bong_hosts
from bong_hosts import assess_worker, evaluate_at_elevation


def snapshot():
    return {
        "now": "2026-12-16T12:00:00+00:00",
        "report": {
            "host": "example", "version": "1", "session_id": "root", "account": "account",
            "policy_revision": "policy-1", "observation_id": "observation-1", "identities_canonical": True,
            "observed_at": "2026-12-16T11:59:00+00:00",
            "expires_at": "2026-12-16T12:01:00+00:00", "source": "host_interface",
            "policy": "allowed", "checkout": "/worktree", "root_model": "provider/root",
            "effective_model": "provider/worker", "effective_effort": "high", "inheritance": "unconfirmed",
            "difference_proved": True,
            "capabilities": {"fresh_context": True, "checkout_enforced": True, "scoped_writes": True,
                             "revocable": True, "permission_current": True},
        },
        "qualification": {"host": "example", "version": "1", "account": "account", "policy_revision": "policy-1",
                          "direction": "native", "operation": "worker_write", "status": "automatic",
                          "expires_at": "2026-12-16T13:00:00+00:00"},
        "selection": {"mode": "exact", "model": "provider/worker", "effort": "high",
                      "different_required": True, "checkout": "/worktree"},
    }


class TestHostAssessment(unittest.TestCase):
    def test_unanswered_pairing_is_not_eligible(self):
        with mock.patch.object(bong_hosts, "_read_snapshot", return_value={}):
            result = bong_hosts.handle_host(SimpleNamespace(snapshot="-", operation="pairing"))
        self.assertEqual(result["status"], "ask")
        self.assertEqual(result["decision"]["decision"], "Ask")

    def test_external_direction_is_explicit_and_qualified(self):
        data = snapshot()
        data["report"].update(host="claude_code", root_host="codex")
        data["qualification"].update(host="claude_code", direction="codex_to_claude_code")
        self.assertEqual(assess_worker(data).decision, "Hold")
        self.assertEqual(assess_worker(data, direction="codex_to_claude_code").decision, "Allow")
        data["report"]["root_host"] = "other"
        self.assertEqual(assess_worker(data, direction="codex_to_claude_code").decision, "Hold")

    def test_recheck_before_elevation_catches_reduced_effort_and_revocation(self):
        selected = snapshot()
        current = copy.deepcopy(selected)
        current["report"].update(observation_id="observation-2", observed_at="2026-12-16T12:00:00+00:00")
        self.assertEqual(evaluate_at_elevation(selected, current).decision, "Allow")
        current["report"]["effective_effort"] = "low"
        self.assertEqual(evaluate_at_elevation(selected, current).decision, "Hold")
        current = copy.deepcopy(selected)
        current["report"]["observation_id"] = "observation-2"
        current["report"]["capabilities"]["permission_current"] = False
        self.assertEqual(evaluate_at_elevation(selected, current).decision, "Hold")
        self.assertEqual(selected, snapshot())

    def test_unknown_policy_and_untrusted_or_stale_evidence_hold(self):
        for field, value in (("policy", "unknown"), ("source", "worker"),
                             ("expires_at", "2026-12-16T12:00:00+00:00")):
            data = snapshot()
            data["report"][field] = value
            with self.subTest(field=field):
                self.assertEqual(assess_worker(data).decision, "Hold")
        data = snapshot()
        data["qualification"]["version"] = "other"
        self.assertEqual(assess_worker(data).decision, "Hold")

    def test_hidden_root_needs_proved_difference_only_if_requested(self):
        data = snapshot()
        data["report"].update(root_model=None, difference_proved=None)
        self.assertEqual(assess_worker(data).reason, "Difference unproved")
        data["selection"]["different_required"] = False
        self.assertEqual(assess_worker(data).decision, "Allow")
        data["selection"]["mode"] = "inherit"
        self.assertEqual(assess_worker(data).reason, "Selection unmet")

    def test_wrong_checkout_and_changed_session_hold(self):
        data = snapshot()
        data["report"]["checkout"] = "/wrong"
        self.assertEqual(assess_worker(data).decision, "Hold")
        old = snapshot()
        current = snapshot()
        current["report"]["observation_id"] = "observation-2"
        current["report"]["session_id"] = "other"
        self.assertEqual(evaluate_at_elevation(old, current).decision, "Hold")

    def test_conflicting_inheritance_aliases_supervision_and_stale_refresh(self):
        data = snapshot()
        data["selection"].update(mode="inherit", different_required=False)
        data["report"]["inheritance"] = "guaranteed"
        self.assertEqual(assess_worker(data).reason, "Selection unmet")
        data = snapshot()
        data["report"].update(identities_canonical=False, model_selection_guaranteed=True, difference_proved=None)
        self.assertEqual(assess_worker(data).reason, "Difference unproved")
        data["report"]["difference_proved"] = True
        self.assertEqual(assess_worker(data).decision, "Allow")
        data = snapshot()
        data["selection"]["mode"] = "inherit"
        data["report"].update(effective_model="provider/root", inheritance="guaranteed", difference_proved=True)
        self.assertEqual(assess_worker(data).reason, "Difference unproved")
        selected, current = snapshot(), snapshot()
        current["report"]["observation_id"] = "observation-2"
        current["qualification"]["status"] = "supervised"
        self.assertEqual(evaluate_at_elevation(selected, current).decision, "Hold")
        self.assertEqual(evaluate_at_elevation(selected, current, automatic=False).decision, "Allow")
        current["qualification"]["status"] = "automatic"
        current["now"] = "2026-12-16T11:59:59+00:00"
        self.assertEqual(evaluate_at_elevation(selected, current).decision, "Hold")
        current = snapshot()
        self.assertEqual(evaluate_at_elevation(selected, current).decision, "Hold")
