"""Portable runtime decisions: no launcher, provider, or host is invoked."""

from __future__ import annotations

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import helpers  # noqa: F401
import bong_common
import bong_runtime


class RuntimeStateTests(unittest.TestCase):
    def test_read_only_command_classification_is_narrow(self) -> None:
        read_only = bong_runtime._read_only_entrypoint
        self.assertTrue(read_only("bong_runtime.py", ["host", "pairing", "--snapshot", "facts.json"]))
        self.assertTrue(read_only("bong_flow.py", ["preflight", "--need", "10"]))
        self.assertTrue(read_only("bong_tracker.py", ["lint-plan", "draft.md", "--strict"]))
        self.assertTrue(read_only("bong_worktree.py", ["status"]))
        self.assertFalse(read_only("bong_runtime.py", ["host", "assess"]))
        self.assertFalse(read_only("bong_flow.py", ["start-ticket", "7"]))
        self.assertFalse(read_only("bong_tracker.py", ["lint-plan", "draft.md", "--unknown"]))

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = {"roles": {"advisor": {"enabled": True, "model": "advisor-A"}}}

    def failure(self, attempt: str, event: str, category: str = "delivery") -> dict:
        return bong_runtime.record_failure(
            self.config, 7, "check failed", repo_root=self.root, attempt_id=attempt,
            event_id=event, category=category, scope="12", revision="scope-v1",
        )

    def test_only_distinct_delivery_failures_trigger_the_fourth_escalation(self) -> None:
        for index in range(3):
            result = self.failure(f"attempt-{index}", f"event-{index}")
            self.assertFalse(result["advisor_required"])
        duplicate = self.failure("attempt-2", "event-2")
        self.assertEqual(duplicate["consecutive_failures"], 3)
        self.assertEqual(self.failure("red", "red", "expected_red")["consecutive_failures"], 3)
        self.assertEqual(self.failure("infra", "infra", "infrastructure")["consecutive_failures"], 3)
        self.assertTrue(self.failure("attempt-3", "event-3")["advisor_required"])

    def test_red_and_infrastructure_do_not_hide_later_delivery_and_conflicts_are_rejected(self) -> None:
        self.failure("one", "red", "expected_red")
        self.failure("one", "network", "infrastructure")
        result = self.failure("one", "delivery")
        self.assertEqual(result["consecutive_failures"], 1)
        self.assertEqual(result["authority"], "advisory projection only")
        self.assertEqual(self.failure("one", "delivery")["status"], "duplicate")
        self.assertEqual(self.failure("one", "second-delivery")["consecutive_failures"], 1)
        with self.assertRaises(ValueError):
            self.failure("one", "red", "delivery")
        with self.assertRaises(ValueError):
            bong_runtime.record_failure(self.config, 7, "different reason", repo_root=self.root,
                attempt_id="one", event_id="delivery", scope="12", revision="scope-v1")

    def test_pending_and_stale_advisor_answers_do_not_authorize_retry(self) -> None:
        for index in range(4):
            self.failure(str(index), str(index))
        question = bong_runtime.prepare_advisor(
            self.config, 7, scope="12", revision="scope-v1", request_id="req-1", repo_root=self.root
        )
        self.assertEqual(question["status"], "pending")
        with self.assertRaises(ValueError):
            bong_runtime.record_advisor_reply(
                7, scope="12", revision="old", request_id="req-1", advisor="advisor-A",
                answer="Change the boundary", decision="Keep the boundary", repo_root=self.root,
            )
        state = bong_common.load_state(repo_root=self.root)
        self.assertEqual(state["tickets"]["7"]["advisor_consultations"], 0)
        answer = bong_runtime.record_advisor_reply(
            7, scope="12", revision="scope-v1", request_id="req-1", advisor="advisor-A",
            answer="Change the boundary", decision="Keep the boundary", repo_root=self.root,
        )
        self.assertEqual(answer["status"], "answered")
        self.assertFalse(self.failure("post-1", "post-1")["human_escalation_required"])
        self.assertTrue(self.failure("post-2", "post-2")["human_escalation_required"])

    def test_approval_is_bound_to_the_exact_scope(self) -> None:
        state = {"decisions": {"12": {"escalation-7": {"current": {"revision": "r", "answer": "approve"}}}}}
        self.assertTrue(bong_runtime._approved(state, "escalation-7", "r", scope="12"))
        self.assertFalse(bong_runtime._approved(state, "escalation-7", "r", scope="13"))
        self.assertFalse(bong_runtime._approved(state, "escalation-7", "r"))

    def test_generic_approval_cannot_choose_retry_release_or_abandon(self) -> None:
        for index in range(4):
            self.failure(str(index), str(index))
        bong_runtime.prepare_advisor(self.config, 7, scope="12", revision="scope-v1",
                                     request_id="req", repo_root=self.root)
        bong_runtime.record_advisor_reply(7, scope="12", revision="scope-v1", request_id="req",
                                          advisor="advisor-A", answer="a", decision="d", repo_root=self.root)
        self.failure("post-1", "post-1")
        self.failure("post-2", "post-2")
        state = bong_common.load_state(repo_root=self.root)
        pending = bong_runtime.human_decision(self.config, state, 7, scope="12")
        assert pending is not None
        state["decisions"] = {"12": {pending["key"]: {"current": {"revision": pending["revision"],
                                                                 "answer": "approve"}}}}
        for choice in ("retry", "release", "abandon"):
            decision = bong_runtime.human_decision(self.config, state, 7, scope="12", action=choice)
            assert decision is not None
            self.assertFalse(decision["approved"])

    def test_history_is_bounded_and_integer_and_string_ticket_ids_agree(self) -> None:
        for index in range(7):
            self.failure(str(index), str(index))
        state = bong_common.load_state(repo_root=self.root)
        self.assertEqual(state["tickets"]["7"]["consecutive_failures"], 7)
        self.assertEqual(len(state["tickets"]["7"]["history"]), bong_runtime.FAILURE_HISTORY_LIMIT)

    def test_concurrent_distinct_delivery_failures_are_not_lost(self) -> None:
        if bong_common.fcntl is None:
            self.skipTest("portable interprocess lock is unavailable")
        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(lambda i: self.failure(f"attempt-{i}", f"event-{i}"), range(8)))
        state = bong_common.load_state(repo_root=self.root)
        self.assertEqual(state["tickets"]["7"]["consecutive_failures"], 8)

    def test_unidentified_attempt_is_unverified_and_writes_no_state(self) -> None:
        result = bong_runtime.record_failure(self.config, 7, "unidentified", repo_root=self.root)
        self.assertEqual(result["status"], "unverified")
        self.assertFalse((self.root / ".bong" / "state.json").exists())

    def test_recovery_requires_matching_attempt_and_independent_settlement(self) -> None:
        record = {"attempt_id": "a", "attempt_key": "k", "owner_generation": 3}
        absent = bong_runtime.recover_attempt(record, {"status": "timeout"})
        self.assertEqual(absent["status"], "unresolved")
        good = {"attempt_id": "a", "attempt_key": "k", "owner_generation": 3,
                "status": "stopped", "source": "host", "evidence": "event-4", "independent": True}
        self.assertEqual(bong_runtime.recover_attempt(record, good)["status"], "stopped")
        self.assertEqual(bong_runtime.recover_attempt(record, {**good, "attempt_key": "other"})["status"], "unresolved")
        self.assertEqual(bong_runtime.recover_attempt(record, {**good, "independent": False})["status"], "unresolved")

    def test_malformed_attempts_and_observations_remain_unresolved(self) -> None:
        record = {"attempt_id": "a", "attempt_key": "k", "owner_generation": 1}
        good = {**record, "status": "stopped", "source": "host", "evidence": "event-4", "independent": True}
        for bad in (None, [], "text", 1, True):
            with self.subTest(bad=bad):
                self.assertEqual(bong_runtime.recover_attempt(record, bad)["status"], "unresolved")
                self.assertEqual(bong_runtime.recover_attempt(bad, good)["status"], "unresolved")
        for field, bad in (("attempt_id", ""), ("attempt_id", "\n"), ("attempt_id", []),
                           ("attempt_key", "  "), ("attempt_key", "\x00"), ("attempt_key", "x" * 257),
                           ("owner_generation", True), ("owner_generation", 1.0),
                           ("owner_generation", 0), ("owner_generation", -1)):
            with self.subTest(field=field, bad=bad):
                self.assertEqual(bong_runtime.recover_attempt({**record, field: bad}, {**good, field: bad})["status"],
                                 "unresolved")
        for field, bad in (("owner_generation", True), ("owner_generation", 1.0), ("status", []),
                           ("source", " \n"), ("source", "bad\x00source"), ("evidence", ""),
                           ("evidence", "x" * 4097), ("independent", 1)):
            with self.subTest(field=field, bad=bad):
                self.assertEqual(bong_runtime.recover_attempt(record, {**good, field: bad})["status"], "unresolved")
        for status in ("stopped", "refused", "isolated"):
            self.assertEqual(bong_runtime.recover_attempt(record, {**good, "status": status})["status"], status)

    def test_null_cli_observation_is_structured_and_never_authorizes_retry(self) -> None:
        record = {"attempt_id": "a", "attempt_key": "k", "owner_generation": 1}
        result = helpers.run_cli(bong_runtime, ["--repo", str(self.root), "recover-attempt", json.dumps(record), "null"])
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(json.loads(result.stdout)["status"], "unresolved")
        for action in ("retry", "release"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                bong_runtime.resolve_failure(self.config, 7, action, scope="12", record=record,
                                             observation=None, repo_root=self.root)
        self.assertFalse((self.root / ".bong" / "state.json").exists())

    def test_release_resolution_needs_its_own_approval_and_settlement(self) -> None:
        for index in range(4):
            self.failure(str(index), str(index))
        bong_runtime.prepare_advisor(self.config, 7, scope="12", revision="scope-v1",
                                     request_id="req", repo_root=self.root)
        bong_runtime.record_advisor_reply(7, scope="12", revision="scope-v1", request_id="req",
                                          advisor="advisor-A", answer="a", decision="d", repo_root=self.root)
        self.failure("post-1", "post-1")
        self.failure("post-2", "post-2")
        state = bong_common.load_state(repo_root=self.root)
        decision = bong_runtime.human_decision(self.config, state, 7, scope="12", action="release")
        assert decision is not None
        state["decisions"] = {"12": {decision["key"]: {"current": {"revision": decision["revision"],
                                                                  "answer": "approve"}}}}
        bong_common.save_state(state, repo_root=self.root)
        record = {"attempt_id": "a", "attempt_key": "k", "owner_generation": 3}
        with self.assertRaises(ValueError):
            bong_runtime.resolve_failure(self.config, 7, "release", scope="12", record=record,
                                         observation={"status": "timeout"}, repo_root=self.root)
        observation = {**record, "status": "stopped", "source": "host", "evidence": "event-4",
                       "independent": True}
        result = bong_runtime.resolve_failure(self.config, 7, "release", scope="12", record=record,
                                              observation=observation, repo_root=self.root)
        self.assertEqual(result["status"], "release")


if __name__ == "__main__":
    unittest.main()
