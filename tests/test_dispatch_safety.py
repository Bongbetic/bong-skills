"""Regression coverage for dispatch holds and last-moment tracker changes."""
import copy
import unittest
from unittest import mock

import helpers
import bong_flow
import bong_tracker
from tests.test_flow import FlowRepoTestCase, make_issue, issue_body, PASS_CMD


class DispatchRaceTests(FlowRepoTestCase):
    def _start(self, ticket):
        self.tracker.add(make_issue(ticket, ["ready-for-agent"], issue_body(verification=PASS_CMD)))
        self.assertEqual(self._json(self._cli(["start-ticket", "42", str(ticket)]))["status"], "ok")

    def test_gate_does_not_clear_human_hold_added_during_checks(self):
        self._start(881)
        self._ticket(881, "src/a.py")
        original = bong_flow.bong_worktree.run_checks

        def checks(*args, **kwargs):
            result = original(*args, **kwargs)
            self.tracker.issues[881]["labels"] = [{"name": "needs-human"}]
            return result

        with mock.patch.object(bong_flow.bong_worktree, "run_checks", side_effect=checks):
            result = self._json(self._cli(["gate-ticket", "42", "881"]))
        self.assertEqual(result["stage"], "state")
        self.assertNotIn((881, "in-review"), self.tracker.state_calls)

    def test_land_refuses_native_blocker_added_after_evidence_read(self):
        self._start(882)
        wt = self._ticket(882, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "882"]).exit_code, 0)
        self._write_review(882, "PASS", self._head(wt))
        self.tracker.add(make_issue(883, ["ready-for-agent"], issue_body(touches="other/**")))
        view = self.tracker.ticket_view
        calls = 0

        def racing_view(config, root, ticket):
            nonlocal calls
            issue = copy.deepcopy(view(config, root, ticket))
            if ticket == "882":
                calls += 1
                if calls == 2:
                    issue["blockedBy"] = [{"number": 883}]
            return issue

        with mock.patch.object(bong_tracker, "ticket_view", side_effect=racing_view):
            result = self._json(self._cli(["land-ticket", "42", "882"]))
        self.assertEqual(result["status"], "refused")
        self.assertIn("blockers", " ".join(result["problems"]))
        self.assertNotIn("src/a.py", self._spec_files())

    def test_land_refuses_parent_changed_on_final_read(self):
        self._start(885)
        wt = self._ticket(885, "src/a.py")
        self.assertEqual(self._cli(["gate-ticket", "42", "885"]).exit_code, 0)
        self._write_review(885, "PASS", self._head(wt))
        view = self.tracker.ticket_view
        calls = 0

        def racing_view(config, root, ticket):
            nonlocal calls
            issue = copy.deepcopy(view(config, root, ticket))
            if ticket == "885":
                calls += 1
                if calls == 2:
                    issue["parent"] = {"number": 99}
            return issue

        with mock.patch.object(bong_tracker, "ticket_view", side_effect=racing_view):
            result = self._json(self._cli(["land-ticket", "42", "885"]))
        self.assertEqual(result["status"], "refused")
        self.assertIn("#99", " ".join(result["problems"]))

    def test_land_refuses_late_brief_and_triage_changes(self):
        for ticket, change in ((886, "brief"), (887, "triage")):
            with self.subTest(change=change):
                self._start(ticket)
                wt = self._ticket(ticket, f"src/{ticket}.py")
                self.assertEqual(self._cli(["gate-ticket", "42", str(ticket)]).exit_code, 0)
                self._write_review(ticket, "PASS", self._head(wt))
                view = self.tracker.ticket_view
                calls = 0

                def racing_view(config, root, number):
                    nonlocal calls
                    issue = copy.deepcopy(view(config, root, number))
                    if number == str(ticket):
                        calls += 1
                        if calls == 2:
                            if change == "brief":
                                issue["body"] += "\nNew acceptance criterion\n"
                            else:
                                issue["labels"].append({"name": "needs-triage"})
                    return issue

                with mock.patch.object(bong_tracker, "ticket_view", side_effect=racing_view):
                    result = self._json(self._cli(["land-ticket", "42", str(ticket)]))
                self.assertEqual(result["status"], "refused")
                # Release the first ticket's path hold before starting the second.
                self.tracker.issues[ticket]["state"] = "CLOSED"

    def test_resume_waits_on_native_blockers_and_routes_ambiguous_labels(self):
        self._start(888)
        self.tracker.add(make_issue(889, ["ready-for-agent"], issue_body(touches="other/**")))
        self.tracker.issues[888]["blockedBy"] = [{"number": 889}]
        self.tracker.add(make_issue(890, ["ready-for-agent", "needs-human"], issue_body(touches="third/**")))
        output = self._json(self._cli(["resume", "--parent", "42"]))
        rows = {row["number"]: row for row in output["tickets"]}
        self.assertEqual(rows[888]["action"], "wait")
        self.assertEqual(rows[890]["action"], "human")
        self.assertIn("workflow labels", rows[890]["note"])

    def test_start_rejects_ambiguous_human_hold(self):
        self.tracker.add(make_issue(884, ["ready-for-agent", "needs-human"], issue_body()))
        result = self._json(self._cli(["start-ticket", "42", "884"]))
        self.assertEqual(result["status"], "fail")
        self.assertEqual(self.tracker.state_calls, [])


class ReservationProjectionTests(unittest.TestCase):
    def test_closed_claim_and_review_hold_have_distinct_capacity(self):
        closed = make_issue(1, ["in-progress"], issue_body(touches="closed/**"), state="CLOSED")
        review = make_issue(2, ["in-review"], issue_body(touches="review/**"))
        ready = make_issue(3, ["ready-for-agent"], issue_body(touches="free/**"))
        claims = {"1": {"touches": ["closed/**"]}, "2": {"touches": ["old/**"]}}
        wave = bong_tracker.compute_ready_wave([closed, review, ready], 42, max_workers=1, claims=claims)
        self.assertEqual([row["number"] for row in wave["wave"]], [3])
        active = bong_tracker.active_reservations([closed, review], claims)
        self.assertNotIn("1", active)
        self.assertFalse(active["2"]["working"])
        self.assertIn("old/**", active["2"]["touches"])

    def test_other_parent_pending_claim_holds_capacity(self):
        ready = make_issue(3, ["ready-for-agent"], issue_body(touches="free/**"))
        wave = bong_tracker.compute_ready_wave([ready], 42, max_workers=1, claims={"90": {"touches": ["else/**"]}})
        self.assertEqual(wave["wave"], [])
        self.assertEqual(wave["deferred_capacity"][0]["number"], 3)


class WaveCliTests(unittest.TestCase):
    def test_cli_fetches_native_blockers_missing_from_list(self):
        from tests.test_tracker import FakeTracker, make_spec, make_issue as tracker_issue, run_tracker, tracker_config
        candidate = tracker_issue(50, ["ready-for-agent"], "src/**", parent=1)
        detailed = dict(candidate, blocked_by=[{"number": 99}])
        blocker = {"number": 99, "state": "OPEN", "labels": [], "body": ""}
        fake = FakeTracker(make_spec([candidate]), views={50: detailed, 99: blocker})
        result = run_tracker(tracker_config("gitea"), fake, ["ready-wave", "--parent", "1"])
        self.assertEqual(result.exit_code, 0, result.stderr)
        import json
        output = json.loads(result.stdout)
        self.assertEqual(output["wave"], [])
        self.assertEqual(output["waiting_on_blockers"][0]["open_blockers"], [99])


class GitLabNativeLinksTests(unittest.TestCase):
    def test_issue_view_fetches_same_and_cross_project_blockers(self):
        import json
        import subprocess
        from pathlib import Path
        from tests.test_tracker import tracker_config
        issue = {"iid": 7, "project_id": 10, "state": "opened", "description": "Parent: #1\nTouches: src/**"}
        links = [
            {"iid": 8, "project_id": 10, "state": "opened", "link_type": "is_blocked_by"},
            {"iid": 9, "project_id": 20, "state": "opened", "link_type": "is_blocked_by", "web_url": "https://gitlab.example/other/proj/-/issues/9"},
            {"iid": 10, "project_id": 20, "state": "closed", "link_type": "is_blocked_by"},
            {"iid": 11, "project_id": 10, "state": "opened", "link_type": "blocks"},
        ]
        calls = []
        def run(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(links if cmd[1] == "api" else issue), stderr="")
        with mock.patch.object(bong_tracker, "run_cmd", side_effect=run):
            result = bong_tracker.ticket_view(tracker_config("gitlab"), Path("."), "7")
        self.assertEqual(bong_tracker._extract_blockers_from_issue(result), [8])
        self.assertEqual(len(result["_bong_external_blockers"]), 1)
        self.assertIn("projects/10/issues/7/links?per_page=100&page=1", calls[1])
        self.assertFalse(bong_flow._blockers_closed(result, {}, {}, Path(".")))
        wave = bong_tracker.compute_ready_wave([dict(result, labels=["ready-for-agent"])], 1)
        self.assertEqual(wave["wave"], [])
        self.assertEqual(wave["waiting_on_blockers"][0]["external_blockers"], result["_bong_external_blockers"])

    def test_project_id_works_without_configured_repo_and_duplicate_pages_stop(self):
        import json
        import subprocess
        from pathlib import Path
        from tests.test_tracker import tracker_config
        config = tracker_config("gitlab")
        config["remote"]["repo"] = ""
        issue = {"iid": 7, "project_id": 10, "state": "opened"}
        link = {"issue_link_id": 4, "iid": 8, "project_id": 10, "state": "opened", "link_type": "is_blocked_by"}
        calls = []
        def run(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps([link] if cmd[1] == "api" else issue), stderr="")
        with mock.patch.object(bong_tracker, "run_cmd", side_effect=run):
            result = bong_tracker.ticket_view(config, Path("."), "7")
        self.assertEqual(result["blocked_by"], [8])
        self.assertEqual(len(calls), 3)
        self.assertIn("projects/10/issues/7/links?per_page=100&page=2", calls[2])
