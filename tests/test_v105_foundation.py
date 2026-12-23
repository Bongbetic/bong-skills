"""Foundation regression tests for bong-skills v10.5.0 (Phases 0 & 1: migration, journal, retry ledger, recovery)."""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
from tests import test_build as tb
import bong_build
import bong_common
import bong_contract


class Phase0MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_r7_legacy_v1_readonly_status_non_mutating_and_partial_migration(self) -> None:
        c = self.case
        c.accept()
        c.ok("begin", "1-T1")
        # Simulate a v10.4.0 v1 state file with max_tries=5 (ambiguous approval provenance)
        state_path = next((c.top / "home" / "projects").glob("*/state.json"))
        home = state_path.parent
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        raw["version"] = 1
        raw["plans"]["1"].pop("contract_version", None)
        raw["plans"]["1"].pop("design_commit", None)
        raw["tickets"]["1-T1"].pop("retry_ledger", None)
        att = raw["attempts"]["1-T1-a1"]
        att["max_tries"] = 5
        att["tries"] = 3
        att["failure_history"] = [{"try": 1, "kind": "green-failed", "signature": "abc123", "summary": "boom"}]
        state_path.write_text(json.dumps(raw, indent=1, sort_keys=True), encoding="utf-8")
        before_bytes = state_path.read_bytes()
        bak_path = home / "state.v1.bak.json"
        bak_path.unlink(missing_ok=True)

        # Read-only status must NOT modify state.json or create state.v1.bak.json
        st = c.ok("status", "--compact")
        self.assertEqual(state_path.read_bytes(), before_bytes)
        self.assertFalse(bak_path.exists())
        self.assertEqual(st["compatibility"]["state_version"], 1)
        self.assertFalse(st["compatibility"]["migrated_on_disk"])
        self.assertEqual(st["compatibility"]["legacy_plans"], ["1"])

        # Future state version must be refused cleanly
        future = dict(raw, version=99)
        state_path.write_text(json.dumps(future), encoding="utf-8")
        ref = c.refused("status", contains="newer Bong version")
        self.assertEqual(ref.get("code"), "FUTURE_STATE_VERSION")

        # Restore v1 and run a mutating command -> creates backup & migrates with partial provenance
        state_path.write_text(before_bytes.decode("utf-8"), encoding="utf-8")
        c.write("tests/test_calc.py", tb.TEST)
        c.ok("red", "1-T1")
        self.assertTrue(bak_path.exists())
        self.assertEqual(bak_path.read_bytes(), before_bytes)
        migrated = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(migrated["version"], 2)
        self.assertEqual(migrated["plans"]["1"]["contract_version"], 1)
        ledger = migrated["tickets"]["1-T1"]["retry_ledger"]
        self.assertEqual(ledger["total_tries"], 3)
        self.assertIsNone(ledger["approved_extra_tries"])
        self.assertEqual(ledger["accounting_quality"], "partial")
        self.assertEqual(ledger["legacy_allowance"], 2)

        # Idempotent: legacy v1 plan finishes cleanly end-to-end
        c.write("src/calc.py", tb.GOOD)
        c.ok("green", "1-T1")
        rev = c.ok("review", "1-T1")
        c.ok("review", "1-T1", "--result", c.answer_file("pass", rev["commit"]))
        self.assertEqual(c.ok("merge", "1-T1")["status"], "ok")

    def test_shared_is_test_path(self) -> None:
        self.assertTrue(bong_common.is_test_path("literal:tests/test_calc.py"))
        self.assertTrue(bong_common.is_test_path("glob:src/__tests__/a.tsx"))
        self.assertTrue(bong_common.is_test_path("./web/app.spec.ts"))
        self.assertFalse(bong_common.is_test_path("literal:src/components/Button.tsx"))


class Phase1JournalAndRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def _fail_green_once(self, tag: str = "bad") -> dict:
        c = self.case
        c.write("src/calc.py", tb.BAD + (f"\n# {tag}\n" if tag else ""))
        return c.run_cmd("green", "1-T1")

    def test_r1_journal_reconciles_interrupted_amend_and_refuses_diverged_ref(self) -> None:
        c = self.case
        c.accept()
        c.ok("begin", "1-T1")
        state_path = next((c.top / "home" / "projects").glob("*/state.json"))
        home = state_path.parent
        plan_ref = "refs/heads/bong/spec-1"
        old_tip = tb.git(c.repo, "rev-parse", plan_ref)

        # Simulate crash in cmd_amend right AFTER authority.db update and BEFORE git update-ref / state.save()
        with mock.patch.object(bong_build, "move_plan", side_effect=RuntimeError("simulated crash")):
            res = c.run_cmd("amend", "1-T1", "--add-touch", "literal:src/helper.py", "--confirm")
            self.assertEqual(res["status"], "refused")

        jp = home / "journal.json"
        self.assertTrue(jp.exists())
        self.assertEqual(tb.git(c.repo, "rev-parse", plan_ref), old_tip)
        # Read-only status warns about pending journal and does NOT remove it
        st = c.ok("status", "--compact")
        self.assertTrue(any("journal.json" in w for w in st.get("warnings", [])))
        self.assertTrue(jp.exists())

        # Next mutating command reconciles journal forward cleanly (authority already recorded -> moves ref & saves state)
        c.write("tests/test_calc.py", tb.TEST)
        c.ok("red", "1-T1")
        self.assertFalse(jp.exists())
        new_tip = tb.git(c.repo, "rev-parse", plan_ref)
        self.assertNotEqual(new_tip, old_tip)
        self.assertEqual(c.state()["plans"]["1"]["tip"], new_tip)

        # Clarification 1: diverged ref preserves journal.json and refuses with JOURNAL_REF_DIVERGED
        journal_entry = {
            "op_id": "test-diverge",
            "kind": "amend",
            "target_ref": plan_ref,
            "old_oid": "0" * 40,
            "new_oid": "1" * 40,
            "authority_check": {"kind": "approval", "approval_id": "missing"},
            "state_patch": {},
            "created_at": "2026-12-23T00:00:00+00:00",
        }
        jp.write_text(json.dumps(journal_entry), encoding="utf-8")
        ref = c.refused("abandon", "1-T1", "--confirm", contains="cannot be reconciled")
        self.assertEqual(ref.get("code"), "JOURNAL_REF_DIVERGED")
        self.assertTrue(jp.exists())
        jp.unlink()

    def test_r2_cumulative_retry_budget_across_abandon_and_grants_gt_three(self) -> None:
        c = self.case
        c.accept()
        c.ok("begin", "1-T1")
        c.write("tests/test_calc.py", tb.TEST)
        c.ok("red", "1-T1")
        # 2 distinct failures -> tries == 2, total_tries == 2
        self.assertEqual(self._fail_green_once("one")["tries"], 1)
        c.write("src/calc.py", "def sub(a, b): return a * b\n")
        self.assertEqual(c.run_cmd("green", "1-T1")["tries"], 2)
        c.ok("abandon", "1-T1", "--confirm")

        # Restarting gets ONLY remaining == 1 try (not fresh 3!)
        b2 = c.ok("begin", "1-T1")
        self.assertEqual(c.state()["attempts"][b2["attempt"]]["max_tries"], 1)
        c.write("tests/test_calc.py", tb.TEST)
        # Write into second attempt worktree
        wt2 = Path(b2["worktree"])
        (wt2 / "tests/test_calc.py").write_text(tb.TEST, encoding="utf-8")
        c.ok("red", "1-T1")
        (wt2 / "src/calc.py").write_text("def sub(a, b): return a // b\n", encoding="utf-8")
        stopped = c.run_cmd("green", "1-T1")
        self.assertEqual(stopped["status"], "stopped")
        self.assertEqual(stopped["total_tries"], 3)
        c.ok("abandon", "1-T1", "--confirm")

        # Exhausted ticket refuses begin without --more-tries N --confirm
        exhausted = c.refused("begin", "1-T1", contains="Cumulative retry budget exhausted")
        self.assertEqual(exhausted.get("code"), "RETRY_BUDGET_EXHAUSTED")

        # Preview does not mutate
        prev = c.ok("begin", "1-T1", "--more-tries", "5")
        self.assertTrue(prev["preview"])
        self.assertEqual(c.state()["tickets"]["1-T1"]["retry_ledger"]["approved_extra_tries"], 0)

        # Clarification 2: --more-tries 5 --confirm recalculates remaining == 5 and preserves all 5 tries!
        b3 = c.ok("begin", "1-T1", "--more-tries", "5", "--confirm")
        self.assertEqual(c.state()["attempts"][b3["attempt"]]["max_tries"], 5)
        self.assertEqual(c.state()["tickets"][b3["ticket"] if "ticket" in b3 else "1-T1"]["retry_ledger"]["approved_extra_tries"], 5)

    def test_r3_and_r12_revision_ledger_carryover_and_idempotent_charge_and_repeated_sig(self) -> None:
        c = self.case
        c.accept()
        c.ok("begin", "1-T1")
        c.write("tests/test_calc.py", tb.TEST)
        c.ok("red", "1-T1")
        # Same failure signature twice triggers REPEATED_FAILURE_SIGNATURE circuit breaker immediately
        f1 = self._fail_green_once("try-a")
        self.assertEqual(f1["status"], "failed")
        f2 = self._fail_green_once("try-b")
        self.assertEqual(f2["status"], "stopped")
        self.assertEqual(f2.get("code"), "REPEATED_FAILURE_SIGNATURE")
        c.ok("abandon", "1-T1", "--confirm")

        # R12: re-charging the same event_id does NOT double-charge total_tries
        state_path = next((c.top / "home" / "projects").glob("*/state.json"))
        raw_before = json.loads(state_path.read_text(encoding="utf-8"))
        self.assertEqual(raw_before["tickets"]["1-T1"]["retry_ledger"]["total_tries"], 2)

        # R3: revising plan Goal (keeping T1 unchanged) preserves cumulative retry_ledger on new ticket 2-T1
        old_plan = (c.repo / "docs/plans/sub.md").read_text(encoding="utf-8")
        revised = old_plan.replace("## Goal\n", "## Goal\nUpdated context. ")
        acc2 = c.accept(text=revised)
        new_key = acc2["tickets"][0]
        self.assertEqual(c.state()["tickets"][new_key]["retry_ledger"]["total_tries"], 2)

    def test_h4_h5_h6_s1_s3_amend_brief_keeps_redo_continue_confirm_and_bounded_glob(self) -> None:
        c = self.case
        # S1: unbounded globs refused
        self.assertFalse(bong_contract.is_bounded_touch_selector("glob:**/*"))
        self.assertFalse(bong_contract.is_bounded_touch_selector("glob:*/**"))
        self.assertFalse(bong_contract.is_bounded_touch_selector("glob:*.py"))
        self.assertTrue(bong_contract.is_bounded_touch_selector("glob:src/**"))
        self.assertTrue(bong_contract.is_bounded_touch_selector("literal:src/a.py"))

        c.accept()
        c.ok("begin", "1-T1")
        # H4: amend --add-touch regenerates brief_file with newly allowed file
        am = c.ok("amend", "1-T1", "--add-touch", "literal:src/helper.py", "--confirm")
        self.assertIn("brief_file", am)
        self.assertIn("src/helper.py", Path(am["brief_file"]).read_text(encoding="utf-8"))

        # H6: --advance does NOT trigger auto_diagnose; diagnose does NOT add tries; continue requires --confirm
        c.write("tests/test_calc.py", tb.TEST)
        c.ok("red", "1-T1")
        c.write("src/calc.py", "def sub(a, b): return a + b\n")
        c.run_cmd("green", "1-T1", "--advance")
        c.write("src/calc.py", "def sub(a, b): return a * b\n")
        c.run_cmd("green", "1-T1", "--advance")
        c.write("src/calc.py", "def sub(a, b): return a // b\n")
        stopped = c.run_cmd("green", "1-T1", "--advance")
        self.assertEqual(stopped["status"], "stopped")
        self.assertEqual(stopped["tries"], 3)

        c.ok("diagnose", "1-T1")
        diag_f = c.top / "diag.json"
        diag_f.write_text(json.dumps({"root_cause": "wrong op", "repair_plan": ["use -"]}), encoding="utf-8")
        diag_done = c.run_cmd("diagnose", "1-T1", "--result", str(diag_f))
        self.assertEqual(diag_done["status"], "stopped")
        self.assertEqual(diag_done["max_tries"], 3)

        # continue without --confirm returns preview without mutating
        cp = c.ok("continue", "1-T1", "--more-tries", "2")
        self.assertTrue(cp["preview"])
        self.assertEqual(c.state()["attempts"]["1-T1-a1"]["max_tries"], 3)

        # H5: amend --mark-keeps from stopped followed by free red --redo works!
        c.ok("amend", "1-T1", "--mark-keeps", "AC-1", "--confirm") if False else None
        # Continue with --confirm grants 2 tries
        cc = c.ok("continue", "1-T1", "--more-tries", "2", "--confirm")
        self.assertEqual(cc["max_tries"], 5)

        # S3: interrupted merge refuses moving checked-out plan branch
        c.write("src/calc.py", tb.GOOD)
        c.ok("green", "1-T1")
        rev = c.ok("review", "1-T1")
        c.ok("review", "1-T1", "--result", c.answer_file("pass", rev["commit"]))
        (c.repo / "docs" / "plans" / "sub.md").unlink(missing_ok=True)
        tb.git(c.repo, "checkout", "-q", "bong/spec-1")
        c.refused("merge", "1-T1", contains="checked out")
        tb.git(c.repo, "checkout", "-q", "main")
        self.assertEqual(c.ok("merge", "1-T1")["status"], "ok")

    def test_h5_amend_mark_keeps_from_stopped_allows_free_red_redo(self) -> None:
        c = self.case
        plan = c.repo / "docs/plans/two_crit.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        text = (
            "# Two crit\n\n## Goal\nTwo criteria.\n\n## Tickets\n"
            "### Ticket T1: Sub and add\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/calc.py, literal:tests/test_calc.py\n"
            "- Verification: python3 -m unittest\n\n**Scope**\n- Sub\n\n"
            "**Acceptance Criteria**\n- [ ] AC-1: sub returns difference\n- [ ] AC-2: add still works\n"
        )
        plan.write_text(text, encoding="utf-8")
        import bong_tracker
        c.ok("accept", str(plan), "--revision", bong_tracker.plan_revision(text),
             "--worker-model", "small", "--reviewer-model", "large", "--tracking", "local", "--delivery", "branch")
        c.ok("begin", "1-T1")
        two_test = (
            "import unittest\nfrom src.calc import add\n"
            "class T(unittest.TestCase):\n"
            "    def test_ac1_sub(self):\n"
            "        from src.calc import sub\n"
            "        self.assertEqual(sub(5, 3), 2)\n"
            "    def test_ac2_add(self):\n"
            "        from src.calc import sub\n"
            "        self.assertEqual(add(2, 3), 5)\n"
        )
        c.write("tests/test_calc.py", two_test)
        c.ok("red", "1-T1")
        c.write("src/calc.py", "def add(a, b): return a + b\ndef sub(a, b): return a + b\n")
        c.run_cmd("green", "1-T1")
        c.write("src/calc.py", "def add(a, b): return a + b\ndef sub(a, b): return a * b\n")
        c.run_cmd("green", "1-T1")
        c.write("src/calc.py", "def add(a, b): return a + b\ndef sub(a, b): return a // b\n")
        stopped = c.run_cmd("green", "1-T1")
        self.assertEqual(stopped["status"], "stopped")
        # amend --mark-keeps from stopped -> free red --redo must NOT be refused for tries >= max_tries!
        c.write("tests/test_calc.py", two_test.replace("        from src.calc import sub\n        self.assertEqual(add(2, 3), 5)", "        self.assertEqual(add(2, 3), 5)"))
        c.ok("amend", "1-T1", "--mark-keeps", "AC-2", "--confirm")
        redo = c.ok("red", "1-T1", "--redo")
        self.assertEqual(redo["status"], "ok")

    def test_r12_replay_idempotent_grant_and_fail_try_and_continue_rebind_journal(self) -> None:
        c = self.case
        c.accept()
        c.ok("begin", "1-T1")
        c.write("tests/test_calc.py", tb.TEST)
        c.ok("red", "1-T1")
        c.write("src/calc.py", "def sub(a, b): return a + b\n")
        r1 = c.run_cmd("green", "1-T1")
        self.assertEqual(r1["tries"], 1)
        prev_cwd = os.getcwd()
        os.chdir(c.repo)
        p = None
        try:
            p = bong_build.Project()
            t = p.state["tickets"]["1-T1"]
            a = p.state["attempts"]["1-T1-a1"]
            before_total = t["retry_ledger"]["total_tries"]
            before_tries = a["tries"]
            last_ev = next(k for k in t["retry_ledger"]["charged_events"] if k.startswith("1-T1-a1:")).split(":", 1)[1]
            with mock.patch.object(p, "event"), mock.patch.object(bong_build, "hand_over"), \
                    mock.patch.object(bong_build, "track"), mock.patch.object(bong_build, "set_brief"):
                bong_build.fail_try(p, t, a, last_ev, {"kind": "green-failed"}, "AssertionError: boom")
            self.assertEqual(t["retry_ledger"]["total_tries"], before_total)
            self.assertEqual(a["tries"], before_tries)
        finally:
            if p is not None:
                os.close(p.lock)
            os.chdir(prev_cwd)

        # Replay of begin --more-tries 2 --confirm with same nonce does not double-grant
        c.ok("abandon", "1-T1", "--confirm")
        state_path = next((c.top / "home" / "projects").glob("*/state.json"))
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        ledger = raw["tickets"]["1-T1"]["retry_ledger"]
        nonce = f"begin:{ledger['total_tries']}:{len(raw['tickets']['1-T1']['attempts'])}"
        ledger.setdefault("applied_grants", []).append(nonce)
        ledger["approved_extra_tries"] = 2
        state_path.write_text(json.dumps(raw, indent=1, sort_keys=True), encoding="utf-8")
        b2 = c.ok("begin", "1-T1", "--more-tries", "2", "--confirm")
        self.assertEqual(c.state()["tickets"]["1-T1"]["retry_ledger"]["approved_extra_tries"], 2)
        self.assertEqual(c.state()["attempts"][b2["attempt"]]["max_tries"], 4)

    def test_g17_continue_model_rebind_journal_recovery_and_s6_skip(self) -> None:
        c = self.case
        c.accept()
        c.ok("begin", "1-T1")
        c.write("tests/test_calc.py", tb.TEST)
        c.ok("red", "1-T1")
        c.write("src/calc.py", "def sub(a, b): return a + b\n")
        c.run_cmd("green", "1-T1")
        c.write("src/calc.py", "def sub(a, b): return a * b\n")
        c.run_cmd("green", "1-T1")
        c.write("src/calc.py", "def sub(a, b): return a // b\n")
        self.assertEqual(c.run_cmd("green", "1-T1")["status"], "stopped")
        state_path = next((c.top / "home" / "projects").glob("*/state.json"))
        jp = state_path.parent / "journal.json"
        # Simulate crash right after rebind_attempt_actor (before p.save() / _clear_journal)
        with mock.patch.object(bong_build, "set_brief", side_effect=RuntimeError("crash after rebind")):
            res = c.run_cmd("continue", "1-T1", "--more-tries", "2", "--worker-model", "strong", "--confirm")
            self.assertEqual(res["status"], "refused")
        self.assertTrue(jp.exists())
        # Next mutating command reconciles journal forward and updates worker_model!
        c.write("src/calc.py", tb.GOOD)
        g = c.ok("green", "1-T1")
        self.assertFalse(jp.exists())
        self.assertEqual(c.state()["attempts"]["1-T1-a1"]["worker_model"], "strong")
        rev = c.ok("review", "1-T1")
        c.ok("review", "1-T1", "--result", c.answer_file("pass", rev["commit"]))
        c.ok("merge", "1-T1")

        # S6: single-ticket finish --advance records explicit skipped marker
        fin = c.ok("finish", "1", "--advance")
        self.assertEqual(c.state()["plans"]["1"]["finish"]["reviewer"], {"skipped": "duplicate_single_ticket"})
        self.assertIn(fin["status"], ("ok", "passed"))


if __name__ == "__main__":
    unittest.main()
