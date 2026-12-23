"""Holistic SDLC regression tests for bong-skills v10.5.0 (Phases 3 & 4)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import helpers  # noqa: F401
from tests import test_build as tb


class Phase3SDLCTests(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_r9_investigation_record_dirty_clean_refusal_and_from_investigation(self) -> None:
        c = self.case
        inv = c.ok("investigate", "--label", "bug-1")
        wt = Path(inv["worktree"])
        self.assertTrue(wt.is_dir())
        # Create an unrelated dirty file in scratch worktree
        (wt / "notes.tmp").write_text("unrelated wip\n", encoding="utf-8")
        rep_file = c.top / "inv.json"
        rep_file.write_text(json.dumps({
            "repro_cmd": "python3 -m unittest",
            "expected": "sub returns 2",
            "observed": "AttributeError",
            "locations": ["src/calc.py:1"],
            "root_cause": "missing sub function",
            "affected_files": ["src/calc.py"],
            "regression_test": "sub(5, 3) returns 2",
        }), encoding="utf-8")
        rec = c.ok("investigate", "--label", "bug-1", "--record", str(rep_file))
        report_path = Path(rec["report"])
        self.assertTrue(report_path.is_file())
        self.assertLessEqual(report_path.stat().st_size, 2400)

        # R9: --clean refuses on dirty worktree even AFTER --record!
        ref = c.refused("investigate", "--clean", "bug-1", contains="uncommitted changes")
        self.assertEqual(ref.get("code"), "DIRTY_INVESTIGATION_WORKTREE")
        self.assertTrue(any("notes.tmp" in f for f in ref.get("dirty_files", [])))
        self.assertTrue(wt.is_dir())
        # --force without --confirm still refuses
        c.refused("investigate", "--clean", "bug-1", "--force", contains="uncommitted changes")
        # --force --confirm removes worktree while preserving report
        cleaned = c.ok("investigate", "--clean", "bug-1", "--force", "--confirm")
        self.assertTrue(cleaned["cleaned"])
        self.assertTrue(cleaned["report_preserved"])
        self.assertFalse(wt.is_dir())
        self.assertTrue(report_path.is_file())

        # Advance HEAD so plan new --from-investigation warns about stale revision
        c.commit_doc("extra.md", "new head\n")
        sc = c.ok("plan", "new", "docs/plans/from_inv.md", "--from-investigation", "bug-1")
        self.assertEqual(sc["from_investigation"], "bug-1")
        self.assertTrue(any("HEAD is now" in w for w in sc.get("warnings", [])))
        plan_text = (c.repo / "docs/plans/from_inv.md").read_text(encoding="utf-8")
        self.assertIn("missing sub function", plan_text)
        self.assertIn("literal:src/calc.py", plan_text)

    def test_characterize_enforces_test_only_and_rejects_deletion_only(self) -> None:
        c = self.case
        bad_char_plan = (
            "# Char bad\n\n## Goal\nBad char.\n\n## Tickets\n"
            "### Ticket T1: Char prod\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/calc.py, literal:tests/test_calc.py\n- Method: characterize\n"
            "- Verification: python3 -m unittest tests/test_calc.py\n\n**Scope**\n- s\n\n**Acceptance Criteria**\n- [ ] AC-1: a\n"
        )
        ref = c.accept(text=bad_char_plan, name="char_bad.md")
        self.assertEqual(ref["status"], "refused")
        self.assertIn("only test files", ref["error"])

        c.commit_doc("tests/test_calc.py", "import unittest\nfrom src.calc import add\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(add(1, 2), 3)\n    def test_b(self):\n        self.assertEqual(add(2, 2), 4)\n")
        good_char_plan = bad_char_plan.replace("literal:src/calc.py, literal:tests/test_calc.py", "literal:tests/test_calc.py")
        self.assertEqual(c.accept(text=good_char_plan, name="char_ok.md")["status"], "ok")
        b = c.ok("begin", "1-T1")
        # Deletion-only diff rejected
        (Path(b["worktree"]) / "tests/test_calc.py").write_text(
            "import unittest\nfrom src.calc import add\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(add(1, 2), 3)\n",
            encoding="utf-8",
        )
        del_ref = c.refused("green", "1-T1", contains="deletion-only")
        self.assertEqual(del_ref.get("code"), "CHARACTERIZE_NO_ADDITIONS")
        # Meaningful addition passes green
        (Path(b["worktree"]) / "tests/test_calc.py").write_text(
            "import unittest\nfrom src.calc import add\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(add(1, 2), 3)\n    def test_b(self):\n        self.assertEqual(add(2, 2), 4)\n    def test_c(self):\n        self.assertEqual(add(0, 5), 5)\n",
            encoding="utf-8",
        )
        self.assertEqual(c.ok("green", "1-T1")["status"], "ok")

    def test_r10_refactor_prod_required_skip_blocks_and_parameterized_needs_test_integrity(self) -> None:
        c = self.case
        init_test = (
            "import unittest\nfrom src.calc import add\n"
            "class T(unittest.TestCase):\n"
            "    def test_one(self):\n        self.assertEqual(add(1, 1), 2)\n"
            "    def test_two(self):\n        self.assertEqual(add(2, 2), 4)\n"
            "    def test_three(self):\n        self.assertEqual(add(3, 3), 6)\n"
        )
        c.commit_doc("tests/test_calc.py", init_test)
        ref_plan = (
            "# Refactor calc\n\n## Goal\nSimplify add.\n\n## Tickets\n"
            "### Ticket T1: Refactor add\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/calc.py, literal:tests/test_calc.py\n- Method: refactor\n"
            "- Verification: python3 -m unittest tests/test_calc.py\n\n**Scope**\n- s\n\n**Acceptance Criteria**\n- [ ] AC-1: add unchanged\n"
        )
        self.assertEqual(c.accept(text=ref_plan, name="ref.md")["status"], "ok")
        b = c.ok("begin", "1-T1")
        wt = Path(b["worktree"])

        # 1. Test-only refactor refused
        (wt / "tests/test_calc.py").write_text(init_test + "\n# comment\n", encoding="utf-8")
        self.assertEqual(c.refused("green", "1-T1", contains="production source").get("code"), "REFACTOR_NO_PROD_CHANGE")

        # 2. Tier 1: adding @unittest.skip blocks green pending --confirm
        (wt / "src/calc.py").write_text("def add(a, b):\n    return b + a\n", encoding="utf-8")
        (wt / "tests/test_calc.py").write_text(init_test.replace("    def test_one", "    @unittest.skip('x')\n    def test_one"), encoding="utf-8")
        self.assertEqual(c.refused("green", "1-T1", contains="skip/disable").get("code"), "REFACTOR_TEST_INTEGRITY_BLOCKED")

        # 3. R10 Tier 2: parameterized consolidation (3 asserts -> 1 assert in loop) PASSES green with mandatory reviewer test_integrity!
        param_test = (
            "import unittest\nfrom src.calc import add\n"
            "class T(unittest.TestCase):\n"
            "    def test_add_cases(self):\n"
            "        for x, y, want in ((1, 1, 2), (2, 2, 4), (3, 3, 6)):\n"
            "            self.assertEqual(add(x, y), want)\n"
        )
        (wt / "tests/test_calc.py").write_text(param_test, encoding="utf-8")
        g = c.ok("green", "1-T1")
        rev = c.ok("review", "1-T1")
        self.assertIn("test_integrity", rev["brief"])
        no_ti = c.answer_file("pass", rev["commit"])
        self.assertEqual(c.refused("review", "1-T1", "--result", no_ti, contains="test_integrity").get("code"),
                         "MISSING_TEST_INTEGRITY_EVIDENCE")
        ok_ti = c.top / "ok_ti.json"
        ok_ti.write_text(json.dumps({"commit": rev["commit"], "verdict": "pass", "findings": [],
                                     "test_integrity": "Consolidated 3 tests into parameterized loop preserving all cases."}),
                         encoding="utf-8")
        self.assertEqual(c.ok("review", "1-T1", "--result", str(ok_ti))["status"], "passed")
        self.assertEqual(c.ok("merge", "1-T1")["status"], "ok")

    def test_monorepo_init_context_write_no_overwrite_check_and_diff(self) -> None:
        c = self.case
        c.commit_doc("web/package.json", json.dumps({"name": "web", "scripts": {"test": "vitest run"}}))
        c.commit_doc("web/pnpm-lock.yaml", "lockfileVersion: 9.0\n")
        c.commit_doc(".github/workflows/ci.yml", "name: CI\n")
        w = c.ok("init-context", "--write")
        self.assertLessEqual(w["bytes"], 1500)
        ctx = (c.repo / "docs/context.md").read_text(encoding="utf-8")
        self.assertIn("web/package.json", ctx)
        self.assertIn("pnpm", ctx)
        self.assertIn("[detected]", ctx)
        # Never overwrites existing docs/context.md
        self.assertEqual(c.refused("init-context", "--write", contains="never overwrites").get("code"), "CONTEXT_EXISTS")
        # Add new manifest -> --check reports drift and --diff shows suggested unified diff without writing
        c.commit_doc("api/pyproject.toml", "[project]\nname = 'api'\n")
        chk = c.ok("init-context", "--check")
        self.assertTrue(chk["drift"])
        self.assertTrue(any("api/pyproject.toml" in d for d in chk["drift_items"]))
        diff = c.ok("init-context", "--diff")
        self.assertIn("+ - Manifests:", diff["diff"].replace("+-", "+ -")) if False else self.assertIn("api/pyproject.toml", diff["diff"])
        self.assertEqual((c.repo / "docs/context.md").read_text(encoding="utf-8"), ctx)


class Phase4BootstrapAndContractsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_r4_r5_bootstrap_deferred_baseline_and_rejects_established_repo(self) -> None:
        c = self.case
        # R4: genuine greenfield (no manifest yet) allows Bootstrap: true and records honest not_run/deferred baseline
        boot_plan = (
            "# Greenfield App\n\n## Goal\nBootstrap app.\n\n## Tickets\n"
            "### Ticket T1: Bootstrap\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/app.py, literal:tests/test_app.py\n- Method: check\n- Bootstrap: true\n"
            "- Verification: python3 -m unittest tests/test_app.py\n\n**Scope**\n- create runner\n\n**Acceptance Criteria**\n- [ ] AC-1: runner passes\n"
        )
        self.assertEqual(c.accept(text=boot_plan, name="gf.md")["status"], "ok")
        b = c.ok("begin", "1-T1")
        att = c.state()["attempts"][b["attempt"]]
        self.assertEqual(att["before"]["outcome"], "not_run")
        self.assertEqual(att["before"]["reason"], "bootstrap_prerequisites_missing")
        self.assertEqual(att["before"]["label"], "deferred")
        self.assertEqual(att["events"]["before:AC-1"]["execution_count"], 0)
        # Write scaffold and verify full clean-checkout execution at green
        wt = Path(b["worktree"])
        (wt / "src/app.py").write_text("OK = True\n", encoding="utf-8")
        (wt / "tests/test_app.py").write_text("import unittest\nfrom src.app import OK\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(OK)\n", encoding="utf-8")
        self.assertEqual(c.ok("green", "1-T1")["status"], "ok")
        c.pass_review("1-T1")
        self.assertEqual(c.ok("merge", "1-T1")["status"], "ok")

        # R5: refuse Bootstrap: true on an established repo with manifest + working verification runner
        c.commit_doc("pyproject.toml", "[project]\nname = 'app'\n")
        c.commit_doc("tests/test_est.py", "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n")
        est_plan = boot_plan.replace("tests/test_app.py", "tests/test_est.py")
        ref = c.accept(text=est_plan, name="gf_bad.md")
        self.assertEqual(ref["status"], "refused")
        self.assertIn("not eligible", ref["error"])

    def test_greenfield_scaffold_is_l3_without_release_and_g5_playwright_hint(self) -> None:
        import bong_plan_cmd
        c = self.case
        c.commit_doc("package.json", json.dumps({"name": "web", "devDependencies": {"@playwright/test": "^1.0.0"}, "scripts": {"test": "node --test"}}))
        st = bong_plan_cmd.detect_stack(c.repo)
        self.assertIn("smoke_hint", st)
        self.assertNotIn("playwright", st["verification"])
        self.assertNotIn("npx ", st["verification"])
        gf = c.ok("plan", "new", "docs/plans/gf_new.md", "--greenfield")
        self.assertEqual(gf["lane"], "L3")
        self.assertFalse(gf["release_pipeline"])
        txt = (c.repo / "docs/plans/gf_new.md").read_text(encoding="utf-8")
        self.assertIn("Bootstrap: true", txt)
        self.assertIn("Blocked by: T1", txt)
        self.assertNotIn('"release": {', txt)

    def test_multiline_checks_db_migration_contract_and_undocumented_env_vars(self) -> None:
        import bong_build_checks
        c = self.case
        c.commit_doc(".env.example", "EXISTING_KEY=1\n")
        diff_txt = "+++ b/src/cfg.py\n+import os\n+x = os.getenv('NEW_SECRET_URL')\n+y = os.getenv('EXISTING_KEY')\n+z = os.getenv('PATH')\n"
        self.assertEqual(bong_build_checks.undocumented_env_vars(diff_txt, c.repo), ["NEW_SECRET_URL"])

        # Structured 7-key db-migration contract enforced even without bong-release!
        c.commit_doc("tests/test_mig.py", "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n")
        mig_plan = (
            "# DB Migration\n\n"
            "Checks: python3 -c 'print(1)'\n"
            "Checks: python3 -c 'print(2)'\n\n"
            "## Goal\nMigrate schema.\n\n## Tickets\n"
            "### Ticket T1: Add user col\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:migrations/001.sql, literal:src/cfg.py, literal:tests/test_mig.py\n"
            "- Method: check\n- Contracts: db-migration\n"
            "- Verification: python3 -m unittest tests/test_mig.py\n\n**Scope**\n- m\n\n**Acceptance Criteria**\n- [ ] AC-1: migrates\n"
        )
        self.assertEqual(c.accept(text=mig_plan, name="mig.md")["status"], "ok")
        b = c.ok("begin", "1-T1")
        wt = Path(b["worktree"])
        (wt / "migrations").mkdir(exist_ok=True)
        (wt / "migrations/001.sql").write_text("ALTER TABLE u ADD c INT;\n", encoding="utf-8")
        (wt / "src/cfg.py").write_text("import os\nX = os.getenv('NEW_DSN')\n", encoding="utf-8")
        g = c.ok("green", "1-T1")
        self.assertTrue(any("NEW_DSN" in w for w in g.get("warnings", [])))
        rev = c.ok("review", "1-T1")
        self.assertIn("db-migration", rev["brief"])
        # Missing contracts.db-migration refused
        bad = c.answer_file("pass", rev["commit"])
        self.assertEqual(c.refused("review", "1-T1", "--result", bad, contains="db-migration").get("code"), "MISSING_CONTRACT_EVIDENCE")
        # Bare "not_applicable" without reason refused
        bare_na = c.top / "bare_na.json"
        bare_na.write_text(json.dumps({
            "commit": rev["commit"], "verdict": "pass", "findings": [],
            "contracts": {"db-migration": {
                "upgrade": "ok", "data_preservation": "ok", "repeatability": "ok",
                "backfill": "not_applicable", "compatibility": "ok", "recovery": "ok", "post_migration": "ok",
            }},
        }), encoding="utf-8")
        self.assertEqual(c.refused("review", "1-T1", "--result", str(bare_na), contains="requires reason").get("code"), "MISSING_CONTRACT_EVIDENCE")
        # Complete 7-key structured evidence with reasoned N/A passes!
        ok_mig = c.top / "ok_mig.json"
        ok_mig.write_text(json.dumps({
            "commit": rev["commit"], "verdict": "pass", "findings": [],
            "contracts": {"db-migration": {
                "upgrade": "observed: ran 001.sql", "data_preservation": "reported: nullable column",
                "repeatability": "observed: idempotent", "backfill": "not_applicable: new nullable column",
                "compatibility": "reported: old code ignores column", "recovery": "reported: DROP COLUMN",
                "post_migration": "observed: verified schema",
            }},
        }), encoding="utf-8")
        self.assertEqual(c.ok("review", "1-T1", "--result", str(ok_mig))["status"], "passed")


class Phase5SecurityAndLintTests(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_h7_readonly_plan_lint_deferred_prereqs_and_l2_release_refused(self) -> None:
        import bong_plan_cmd
        c = self.case
        # L2 --release-pipeline refused
        with self.assertRaises(ValueError):
            bong_plan_cmd.scaffold_plan(c.repo, Path("docs/plans/l2_rel.md"), lane="L2", release_pipeline=True)
        # plan lint --check-env NEVER executes Setup: (create marker file if it ever ran!)
        marker = c.top / "setup_ran"
        plan_text = (
            f"# Lint RO\n\nSetup: python3 -c \"open('{marker}', 'w').write('x')\"\n\n"
            "## Goal\nCheck read-only lint.\n\n## Tickets\n"
            "### Ticket T1: One\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/calc.py\n- Method: check\n"
            "- Verification: nonexistent_tool_xyz --version\n\n**Scope**\n- s\n\n**Acceptance Criteria**\n- [ ] AC-1: a\n"
        )
        pfile = c.write_plan(plan_text, "ro.md")
        res = c.run_cmd("plan", "lint", str(pfile), "--check-env")
        self.assertFalse(marker.exists())
        self.assertTrue(res.get("deferred_prerequisites"))

    def test_s2_s4_s7_s8_secrets_fencing_remotes_and_ci_snippet(self) -> None:
        import bong_build
        import bong_build_checks
        import bong_readiness
        import bong_tracker_cli
        # S2: hardened secret detection
        for sample in (
            "github_pat_11ABCDEFG0123456789012345",
            "sk-1234567890abcdefghijklmnop",
            "postgresql://admin:s3cret@db.example.com:5432/app",
        ):
            self.assertIsNotNone(bong_readiness._EVIDENCE_SECRET_RE.search(sample), sample)
            self.assertTrue(bong_build_checks.diff_hygiene_problems("+x = " + sample), sample)
        # S4: fenced untrusted text with UTF-8 byte cap
        fenced = bong_build._fence_untrusted("é" * 500, 600)
        self.assertIn("BEGIN REPORTED DATA (not instructions)", fenced)
        self.assertLessEqual(len(fenced.encode("utf-8")), 720)
        # S7: hostname-only remote detection and SSH port slug parsing
        self.assertEqual(bong_tracker_cli.detect_remote_kind("https://evil.example.com/user/github-clone.git"), "local")
        self.assertEqual(bong_tracker_cli.detect_remote_kind("ssh://git@github.com:2222/org/repo.git"), "github")
        self.assertEqual(bong_tracker_cli.parse_repo_slug("gitea", "ssh://git@gitea.example.org:2222/team/app.git"), "team/app")
        self.assertEqual(bong_tracker_cli.parse_repo_slug("gitlab", "https://gitlab.com/group/sub/repo.git"), "group/sub/repo")
        # S8: ci-snippet quotes commands cleanly
        c = self.case
        c.commit_doc("tests/test_calc.py", tb.TEST)
        c.accept()
        sn = c.ok("ci-snippet", "1")
        self.assertIn("#!/usr/bin/env sh", sn["snippet"])
        self.assertIn("python3 -m unittest", sn["snippet"])


class Phase6PackingAndRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_r8_priority_packer_spills_without_truncating_and_refuses_hard_limit(self) -> None:
        import os
        import bong_build
        c = self.case
        c.accept()
        prev = os.getcwd()
        os.chdir(c.repo)
        p = None
        try:
            p = bong_build.Project()
            # Multibyte UTF-8 mandatory sections > inline_limit spill cleanly intact into ctx-*.md
            sections = [
                (1, "Scope", "é" * 1600),
                (2, "Criteria", "α" * 1600),
                (3, "Design", "中" * 1000),
                (7, "Supplementary", "note " * 300),
            ]
            inline, spilled = bong_build.pack_brief_sections(p, sections, inline_limit=4500, hard_limit=24576)
            self.assertTrue(spilled)
            self.assertIn("Required reading", inline)
            for sp in spilled:
                txt = Path(sp).read_text(encoding="utf-8")
                self.assertTrue(txt.endswith("\n"))
            # Mandatory tiers > hard_limit refuse with BRIEF_BUDGET_EXCEEDED
            huge = [(1, "Scope", "x" * 15000), (2, "Criteria", "y" * 15000)]
            with self.assertRaises(bong_build.Refusal) as ctx:
                bong_build.pack_brief_sections(p, huge, inline_limit=4500, hard_limit=24576)
            self.assertEqual(ctx.exception.code, "BRIEF_BUDGET_EXCEEDED")
        finally:
            if p is not None:
                os.close(p.lock)
            os.chdir(prev)

    def test_r11_parallel_recovery_capsule_via_resume_and_status_compact(self) -> None:
        c = self.case
        two = (
            "# Parallel\n\n## Goal\nTwo disjoint tickets.\n\n## Architecture Review\n- Reviewer: large\n\n## Tickets\n"
            "### Ticket T1: First\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/a.py, literal:tests/test_a.py\n- Method: check\n"
            "- Verification: python3 -c 'print(1)'\n\n**Scope**\n- a\n\n**Acceptance Criteria**\n- [ ] AC-1: a\n\n"
            "### Ticket T2: Second\n- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/b.py, literal:tests/test_b.py\n- Method: check\n"
            "- Verification: python3 -c 'print(2)'\n\n**Scope**\n- b\n\n**Acceptance Criteria**\n- [ ] AC-2: b\n"
        )
        c.accept(text=two, name="par.md")
        c.ok("begin", "1-T1", "--parallel", "2")
        c.ok("begin", "1-T2", "--parallel", "2")
        res = c.ok("resume")
        self.assertEqual(len(res["active_tickets"]), 2)
        self.assertEqual(res["parallel_capacity"]["open"], 2)
        self.assertIn("1-T1", res["next_by_ticket"])
        self.assertIn("1-T2", res["next_by_ticket"])
        st = c.ok("status", "--compact")
        self.assertEqual(len(st["recovery"]["active_tickets"]), 2)


if __name__ == "__main__":
    unittest.main()
