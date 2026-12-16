"""Contract tests for the offline decision function.

The inputs are synthetic snapshots, not assertions about any live host or
observer. Run with unittest only when package execution is authorized.
"""
from __future__ import annotations

import copy
import unittest

import helpers  # noqa: F401  # Places the scripts directory on sys.path.
from bong_decisions import Decision, decide


NOW = "2026-12-16T12:00:00+00:00"


def role():
    return {
        "route": {"policy": "allowed", "capability": "current"},
        "selection": {
            "model": "satisfied", "effort": "satisfied", "inheritance": "not_required",
            "different_required": False, "difference": "not_required",
        },
    }


def snapshot():
    return {
        "condition": {"approved": "condition-1", "current": "condition-1"},
        "readiness": {"approval": "approved", "ready": True, "dependencies_resolved": True, "hold": False},
        "owner": {"expected": 3, "supplied": 3},
        "observed_at": NOW,
        "request": {
            "actor": "worker", "project": "project-1", "revision": "revision-1", "checkout": "/repo",
            "files": ["tests/example.py"], "tools": ["python"], "policy_revision": "policy-1",
        },
        "grant": {
            "actor": "worker", "project": "project-1", "revision": "revision-1", "checkout": "/repo",
            "files": ["tests/example.py"], "tools": ["python"], "policy_revision": "policy-1",
            "actions": ["edit_test", "implement", "refactor", "request_review", "check_event"],
            "starts_at": "2026-12-16T11:00:00+00:00", "expires_at": "2026-12-16T13:00:00+00:00",
            "revoked": False,
        },
        "role_assessment": role(),
        "cycle": None,
    }


def cycle():
    return {
        "condition_fingerprint": "condition-1", "attempt": "attempt-1", "baseline": "base-1",
        "implementation_present": False,
        "evidence": {
            "condition_fingerprint": "condition-1", "attempt": "attempt-1", "baseline": "base-1",
            "sequence": "valid", "observation": "intended_failure", "assurance": "witnessed",
        },
        "green": False, "candidate_revision": "candidate-1", "verified_revision": None,
        "regressions": "unknown",
    }


def event():
    return {"project": "project-1", "assignment": "assignment-1", "attempt": "attempt-1",
            "event_id": "event-1", "payload_fingerprint": "payload-1", "recorded": []}


class TestOfflineDecisions(unittest.TestCase):
    def test_paired_grant_expiry(self):
        # Only the expiration changes; a constant Allow or Hold cannot pass both.
        data = snapshot()
        expired = copy.deepcopy(data)
        expired["grant"]["expires_at"] = NOW
        valid = copy.deepcopy(data)
        valid["grant"]["expires_at"] = "2026-12-16T12:00:01+00:00"
        self.assertEqual(decide("edit_test", expired), Decision("Hold", "Expired grant", "Renew permission"))
        self.assertEqual(decide("edit_test", valid), Decision("Allow", "Test edit authorized", "Edit scoped test"))

    def test_pairing_is_read_only_and_asks_only_for_missing_roles(self):
        cases = [
            ({}, Decision("Ask", "Both roles missing", "Ask the two role questions")),
            ({"orchestrator": "root"}, Decision("Ask", "One role missing", "Ask only for the other role")),
            ({"worker": "worker"}, Decision("Ask", "One role missing", "Ask only for the other role")),
            ({"orchestrator": "root", "worker": "worker", "grant": None},
             Decision("Allow", "Pairing complete", "Display choices without changing the root")),
        ]
        for data, expected in cases:
            with self.subTest(data=data):
                before = copy.deepcopy(data)
                self.assertEqual(decide("show_pairing", data), expected)
                self.assertEqual(data, before)

    def test_worker_assessment_in_order(self):
        good = role()
        cases = []
        for policy in ("denied", "unknown"):
            item = copy.deepcopy(good)
            item["route"]["policy"] = policy
            item["selection"]["model"] = "unmet"
            cases.append((item, Decision("Hold", "Route unavailable", "Report the unavailable operation")))
        for capability in ("missing", "stale", "revoked"):
            item = copy.deepcopy(good)
            item["route"]["capability"] = capability
            cases.append((item, Decision("Hold", "Route unavailable", "Report the unavailable operation")))
        for field in ("model", "effort", "inheritance"):
            for status in ("unmet", "unconfirmed"):
                item = copy.deepcopy(good)
                item["selection"][field] = status
                cases.append((item, Decision("Hold", "Selection unmet", "Request a supported choice")))
        for difference in ("same", "unknown"):
            item = copy.deepcopy(good)
            item["selection"].update(different_required=True, difference=difference)
            cases.append((item, Decision("Hold", "Difference unproved", "Obtain independent evidence or a new choice")))
        item = copy.deepcopy(good)
        item["selection"].update(different_required=True, difference="different")
        cases.append((item, Decision("Allow", "Selection satisfied", "Display eligible route only")))
        cases.append((good, Decision("Allow", "Selection satisfied", "Display eligible route only")))
        for data, expected in cases:
            with self.subTest(data=data):
                self.assertEqual(decide("assess_worker", data), expected)

    def test_incomplete_facts_and_unsupported_action_hold(self):
        expected = Decision("Hold", "Incomplete input", "Identify the missing or invalid fact")
        self.assertEqual(decide("unsupported", snapshot()), expected)
        for key in ("condition", "readiness", "owner", "observed_at", "request", "grant", "role_assessment", "cycle"):
            data = snapshot()
            del data[key]
            with self.subTest(key=key):
                self.assertEqual(decide("edit_test", data), expected)
        for value in ("not-a-date", "2026-12-16T12:00:00", None):
            data = snapshot()
            data["observed_at"] = value
            with self.subTest(value=value):
                self.assertEqual(decide("edit_test", data), expected)
        data = role()
        del data["route"]["policy"]
        self.assertEqual(decide("assess_worker", data), expected)

    def test_common_precedence_and_positive_boundaries(self):
        cases = []
        data = snapshot()
        data["condition"]["current"] = "changed"
        data["readiness"]["approval"] = "withdrawn"
        cases.append((data, Decision("Hold", "Specification changed", "Reopen affected work and dependents")))
        for approval in ("pending", "denied", "withdrawn", "invalidated", "unconfirmed"):
            data = snapshot()
            data["readiness"]["approval"] = approval
            data["owner"]["supplied"] = 2
            cases.append((data, Decision("Hold", "Work not ready", "Resolve the specific blocker")))
        for field, value in (("ready", False), ("ready", None), ("dependencies_resolved", False),
                             ("dependencies_resolved", None), ("hold", True), ("hold", None)):
            data = snapshot()
            data["readiness"][field] = value
            cases.append((data, Decision("Hold", "Work not ready", "Resolve the specific blocker")))
        data = snapshot()
        data["owner"]["supplied"] = 2
        data["grant"] = None
        cases.append((data, Decision("Hold", "Stale owner", "Reconcile ownership")))
        data = snapshot()
        data["grant"] = None
        cases.append((data, Decision("Hold", "No current grant", "Obtain current permission")))
        data = snapshot()
        data["grant"].update(revoked=True, expires_at=NOW)
        cases.append((data, Decision("Hold", "No current grant", "Obtain current permission")))
        data = snapshot()
        data["grant"]["starts_at"] = "2026-12-16T12:00:01+00:00"
        cases.append((data, Decision("Hold", "No current grant", "Obtain current permission")))
        data = snapshot()
        data["grant"].update(expires_at=NOW, revision="old")
        cases.append((data, Decision("Hold", "Expired grant", "Renew permission")))
        for field, value in (("actor", "other"), ("project", "other"), ("revision", "old"),
                             ("checkout", "/other"), ("policy_revision", "old"),
                             ("files", []), ("tools", []), ("actions", [])):
            data = snapshot()
            data["grant"][field] = value
            cases.append((data, Decision("Hold", "Outside grant", "Request the scoped permission")))
        data = snapshot()
        data["role_assessment"]["route"]["policy"] = "unknown"
        cases.append((data, Decision("Hold", "Route unavailable", "Reassess the selected route")))
        data = snapshot()
        data["role_assessment"]["selection"]["model"] = "unmet"
        cases.append((data, Decision("Hold", "Route unavailable", "Reassess the selected route")))
        cases.append((snapshot(), Decision("Allow", "Test edit authorized", "Edit scoped test")))
        for data, expected in cases:
            with self.subTest(data=data):
                before = copy.deepcopy(data)
                self.assertEqual(decide("edit_test", data), expected)
                self.assertEqual(data, before)
                self.assertEqual(decide("edit_test", data), expected)

    def test_events_compare_complete_key_and_payload(self):
        data = snapshot()
        data["event"] = event()
        self.assertEqual(decide("check_event", data), Decision("Allow", "New event", "Validate the payload independently"))
        recorded = {key: value for key, value in data["event"].items() if key != "recorded"}
        data["event"]["recorded"] = [recorded]
        self.assertEqual(decide("check_event", data), Decision("Already recorded", "Duplicate event", "Leave state unchanged"))
        data["event"]["payload_fingerprint"] = "different"
        self.assertEqual(decide("check_event", data), Decision("Hold", "Event conflict", "Reconcile the event"))
        data["event"]["attempt"] = "attempt-2"
        self.assertEqual(decide("check_event", data), Decision("Allow", "New event", "Validate the payload independently"))
        data["owner"]["supplied"] = 2
        self.assertEqual(decide("check_event", data), Decision("Hold", "Stale owner", "Reconcile ownership"))
        data["owner"]["supplied"] = 3
        data["event"]["project"] = "other"
        self.assertEqual(decide("check_event", data), Decision("Hold", "Outside grant", "Request the scoped permission"))

    def test_edit_test_blocks_only_current_active_implementation(self):
        data = snapshot()
        data["cycle"] = cycle()
        data["cycle"]["implementation_present"] = True
        self.assertEqual(decide("edit_test", data), Decision("Hold", "Existing implementation", "Preserve the attempt and review the change"))
        data["cycle"]["condition_fingerprint"] = "independent-condition"
        self.assertEqual(decide("edit_test", data), Decision("Allow", "Test edit authorized", "Edit scoped test"))

    def test_history_is_bound_to_condition_attempt_and_baseline(self):
        for field in ("condition_fingerprint", "attempt", "baseline"):
            data = snapshot()
            data["cycle"] = cycle()
            data["cycle"]["evidence"][field] = "old"
            data["cycle"]["evidence"]["sequence"] = "reordered"
            with self.subTest(field=field):
                self.assertEqual(decide("implement", data), Decision("Hold", "Stale evidence", "Begin a fresh affected cycle"))
        data = snapshot()
        data["condition"].update(approved="new", current="new")
        data["cycle"] = cycle()
        self.assertEqual(decide("implement", data), Decision("Hold", "Stale evidence", "Begin a fresh affected cycle"))
        data = snapshot()
        data["cycle"] = cycle()
        self.assertEqual(decide("implement", data), Decision("Allow", "Implementation authorized", "Make the smallest scoped fix"))

    def test_history_failures_and_sequence_precedence(self):
        cases = []
        for sequence in ("test_after_fix", "reordered", "changed_expectation"):
            data = snapshot()
            data["cycle"] = cycle()
            data["cycle"]["evidence"].update(sequence=sequence, observation="environment_error")
            cases.append((data, Decision("Hold", "Sequence invalid", "Preserve work and restart a witnessed cycle")))
        for observation in ("environment_error", "wrong_failure", "skipped", "no_tests"):
            data = snapshot()
            data["cycle"] = cycle()
            data["cycle"]["evidence"]["observation"] = observation
            cases.append((data, Decision("Hold", "Invalid observation", "Correct the setup and rerun")))
        data = snapshot()
        data["cycle"] = cycle()
        data["cycle"]["evidence"]["observation"] = "already_passing"
        cases.append((data, Decision("Hold", "Behavior already present", "Inspect for characterization")))
        for change in ("missing_evidence", "missing_observation", "unverified", "unknown_sequence"):
            data = snapshot()
            data["cycle"] = cycle()
            if change == "missing_evidence":
                data["cycle"]["evidence"] = None
            elif change == "missing_observation":
                data["cycle"]["evidence"]["observation"] = "missing"
            elif change == "unknown_sequence":
                data["cycle"]["evidence"]["sequence"] = "unknown"
            else:
                data["cycle"]["evidence"]["assurance"] = "unverified"
            cases.append((data, Decision("Hold", "Red required", "Observe the intended failure")))
        for data, expected in cases:
            for action in ("implement", "refactor", "request_review"):
                with self.subTest(action=action, data=data):
                    self.assertEqual(decide(action, data), expected)

    def test_implementation_green_and_review_gates(self):
        data = snapshot()
        data["cycle"] = cycle()
        data["grant"]["actions"] = ["edit_test"]
        self.assertEqual(decide("implement", data), Decision("Hold", "Outside grant", "Request the scoped permission"))
        data["grant"]["actions"].append("implement")
        self.assertEqual(decide("implement", data), Decision("Allow", "Implementation authorized", "Make the smallest scoped fix"))
        data["grant"]["actions"].extend(["refactor", "request_review"])
        self.assertEqual(decide("refactor", data), Decision("Hold", "Current pass required", "Run the relevant checks and resolve failures"))
        data["cycle"].update(green=True, verified_revision="candidate-1", regressions="passed")
        self.assertEqual(decide("implement", data), Decision("Hold", "Cycle already green", "Refactor or request review"))
        self.assertEqual(decide("refactor", data), Decision("Allow", "Refactoring eligible", "Refactor within scope and retest"))
        self.assertEqual(decide("request_review", data), Decision("Allow", "Review eligible", "Seek independent review"))
        data["cycle"]["candidate_revision"] = "candidate-2"
        self.assertEqual(decide("request_review", data), Decision("Hold", "Current pass required", "Run the relevant checks and resolve failures"))
        data["cycle"].update(verified_revision="candidate-2", regressions="failed")
        self.assertEqual(decide("request_review", data), Decision("Hold", "Current pass required", "Run the relevant checks and resolve failures"))


if __name__ == "__main__":
    unittest.main()
