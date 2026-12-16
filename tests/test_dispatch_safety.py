"""Dispatch safety with complete provider reads and protected host evidence."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  # Adds the scripts directory before the product imports.
import bong_flow
import bong_tracker
from tests.test_tracker import make_issue, make_spec, tracker_config, verified_wave
from tests import test_transport_v10


class BlockerCompletenessTests(unittest.TestCase):
    def test_only_complete_error_free_native_detail_can_clear_blockers(self):
        issue = make_issue(2, ["ready-for-agent"], "glob:src/**", parent=1)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertTrue(bong_flow._blockers_closed(issue, {}, {}, root))
            for change in ({"_bong_blockers_complete": False}, {"_bong_blockers_complete": None},
                           {"_bong_blocker_error": "detail unavailable"},
                           {"_bong_external_blockers": ["other/project#1"]}):
                with self.subTest(change=change):
                    self.assertFalse(bong_flow._blockers_closed({**issue, **change}, {}, {}, root))
            missing_list = dict(issue)
            del missing_list["blockedBy"]
            self.assertFalse(bong_flow._blockers_closed(missing_list, {}, {}, root))

    def test_resume_refreshes_incomplete_details_and_waits_on_hidden_blocker(self):
        candidate = make_issue(2, ["ready-for-agent"], "glob:src/**", parent=1)
        candidate.pop("_bong_blockers_complete")
        blocker = {"number": 3, "state": "OPEN", "labels": [], "body": "blocker"}
        detail = {**candidate, "_bong_blockers_complete": True, "blockedBy": [{"number": 3}]}
        issues = make_spec([candidate], number=1) + [blocker]
        worktree = {"exists": False, "dirty": False, "ahead": 0, "merged": False}
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(bong_tracker, "list_issues", return_value=issues),
            mock.patch.object(bong_tracker, "ticket_view", return_value=detail) as view,
            mock.patch.object(bong_flow, "_worktree_facts", return_value=worktree),
            mock.patch.object(bong_flow, "_landed_in_spec", return_value=False),
        ):
            result = bong_flow.resume(tracker_config("github"), Path(folder), 1, ".bong/state.json")
        view.assert_called_once()
        self.assertEqual(result["tickets"][0]["action"], "wait")

    def test_resume_holds_on_failed_or_still_incomplete_detail_and_allows_complete_clear(self):
        candidate = make_issue(2, ["ready-for-agent"], "glob:src/**", parent=1)
        candidate.pop("_bong_blockers_complete")
        issues = make_spec([candidate], number=1)
        worktree = {"exists": False, "dirty": False, "ahead": 0, "merged": False}
        for detail, expected in ((RuntimeError("unavailable"), "wait"),
                                 (candidate, "wait"),
                                 ({**candidate, "_bong_blockers_complete": True}, "dispatch")):
            with (
                self.subTest(detail=detail),
                tempfile.TemporaryDirectory() as folder,
                mock.patch.object(bong_tracker, "list_issues", return_value=issues),
                mock.patch.object(bong_tracker, "ticket_view", side_effect=detail if isinstance(detail, Exception) else None,
                                  return_value=detail),
                mock.patch.object(bong_flow, "_worktree_facts", return_value=worktree),
                mock.patch.object(bong_flow, "_landed_in_spec", return_value=False),
            ):
                result = bong_flow.resume(tracker_config("github"), Path(folder), 1, ".bong/state.json")
            self.assertEqual(result["tickets"][0]["action"], expected)


class ProtectedDispatchRaceTests(unittest.TestCase):
    """Use the protected authority and independent synthetic host from the v10 transport fixture."""

    def setUp(self):
        self.fixture = test_transport_v10.TestTransport(methodName="runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.prepare()

    def test_late_hold_changed_brief_blocker_or_wrong_parent_never_submits(self):
        for change in ("hold", "brief", "blocker", "parent"):
            for refresh in ("initial", "final"):
                with self.subTest(change=change, refresh=refresh):
                    self.fixture.doCleanups()
                    self.fixture = test_transport_v10.TestTransport(methodName="runTest")
                    self.fixture.setUp()
                    self.addCleanup(self.fixture.doCleanups)
                    self.fixture.prepare()
                    threshold = 4 if refresh == "initial" else 6

                    def mutate(number, observation, count):
                        if number != 2 or count < threshold:
                            return
                        issue = observation["issue"]
                        if change == "hold":
                            issue["labels"] = ["ticket", "blocked"]
                        elif change == "parent":
                            issue["body"] = issue["body"].replace("Parent: #1", "Parent: #9")
                        elif change == "blocker":
                            issue["blockedBy"] = [{"number": 99}]
                        else:
                            issue["body"] = issue["body"].replace("literal:src/app.py", "glob:src/**")

                    self.fixture.tracker.change = mutate
                    if refresh == "initial":
                        with self.assertRaises(ValueError):
                            self.fixture.launch()
                    else:
                        self.assertEqual(self.fixture.launch()["state"], "hold")
                    self.assertEqual(self.fixture.ledger.submissions, 0)
                    reservation = self.fixture.auth.get_reservation("project", "1", "2", "attempt")
                    self.assertEqual(reservation["state"], "reserved")


class ReservationProjectionTests(unittest.TestCase):
    def test_closed_claim_and_review_hold_have_distinct_capacity(self):
        closed = make_issue(2, ["in-progress"], "glob:closed/**", state="CLOSED")
        review = make_issue(3, ["in-review"], "glob:review/**")
        ready = make_issue(4, ["ready-for-agent"], "literal:free/item.py")
        claims = {"2": {"touches": ["glob:closed/**"]}, "3": {"touches": ["glob:old/**"]}}
        issues = make_spec([closed, review, ready])
        wave = verified_wave(issues, 1, max_workers=1, claims=claims)
        self.assertEqual([row["number"] for row in wave["wave"]], [4])
        active = bong_tracker.active_reservations(issues, claims)
        self.assertNotIn("2", active)
        self.assertFalse(active["3"]["working"])
        self.assertIn("glob:old/**", active["3"]["touches"])

    def test_other_parent_pending_claim_holds_capacity(self):
        ready = make_issue(3, ["ready-for-agent"], "literal:free/item.py")
        wave = verified_wave(make_spec([ready]), 1, max_workers=1,
                             claims={"90": {"touches": ["glob:else/**"]}})
        self.assertEqual(wave["wave"], [])
        self.assertEqual(wave["deferred_capacity"][0]["number"], 3)

    def test_complete_detail_with_native_blocker_holds_the_wave(self):
        candidate = make_issue(50, ["ready-for-agent"], "glob:src/**")
        candidate["blockedBy"] = [{"number": 99}]
        blocker = {"number": 99, "state": "OPEN", "labels": [], "body": ""}
        wave = verified_wave(make_spec([candidate]), 1, lookup=lambda n: blocker if n == 99 else None)
        self.assertEqual(wave["wave"], [])
        self.assertEqual(wave["waiting_on_blockers"][0]["open_blockers"], [99])


class GitLabNativeLinksTests(unittest.TestCase):
    def test_issue_view_reads_all_links_and_keeps_cross_project_blockers(self):
        issue = {"iid": 7, "project_id": 10, "state": "opened", "description": "Parent: #1\nTouches: glob:src/**"}
        links = [
            {"iid": 8, "project_id": 10, "state": "opened", "link_type": "is_blocked_by"},
            {"iid": 9, "project_id": 20, "state": "opened", "link_type": "is_blocked_by", "web_url": "https://gitlab.example/other/proj/-/issues/9"},
            {"iid": 10, "project_id": 20, "state": "closed", "link_type": "is_blocked_by"},
            {"iid": 11, "project_id": 10, "state": "opened", "link_type": "blocks"},
            {"iid": 12, "project_id": 10, "state": "opened", "link_type": "is_blocked_by"},
        ]
        calls = []
        def run(cmd, **kwargs):
            calls.append(cmd)
            pages = {"1": links[:2], "2": links[2:], "3": []}
            data = issue if cmd[1] != "api" else pages[cmd[2].rsplit("page=", 1)[-1]]
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(data), stderr="")
        with mock.patch.object(bong_tracker, "run_cmd", side_effect=run):
            result = bong_tracker.ticket_view(tracker_config("gitlab"), Path("."), "7")
        self.assertEqual(bong_tracker._extract_blockers_from_issue(result), [8, 12])
        self.assertIs(result["_bong_blockers_complete"], True)
        self.assertEqual(len(result["_bong_external_blockers"]), 1)
        self.assertIn("projects/10/issues/7/links?per_page=100&page=1", calls[1])
        self.assertIn("projects/10/issues/7/links?per_page=100&page=2", calls[2])
        self.assertIn("projects/10/issues/7/links?per_page=100&page=3", calls[3])
        self.assertFalse(bong_flow._blockers_closed(result, {}, {}, Path(".")))

    def test_duplicate_link_pages_do_not_claim_completeness(self):
        config = tracker_config("gitlab")
        config["remote"]["repo"] = ""
        issue = {"iid": 7, "project_id": 10, "state": "opened"}
        link = {"issue_link_id": 4, "iid": 8, "project_id": 10, "state": "opened", "link_type": "is_blocked_by"}
        calls = []
        def run(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps([link] if cmd[1] == "api" else issue), stderr="")
        with mock.patch.object(bong_tracker, "run_cmd", side_effect=run):
            with self.assertRaisesRegex(ValueError, "repeated"):
                bong_tracker.ticket_view(config, Path("."), "7")
        self.assertIn("projects/10/issues/7/links?per_page=100&page=2", calls[2])
