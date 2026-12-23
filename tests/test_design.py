"""Tests for controller-enforced UI design contracts, zero-LLM diff linting, and v1 -> v2 design iterations."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import helpers  # noqa: F401
import bong_tracker
from tests import test_build as tb

TOKENS_CSS = """\
:root {
  --bg: #f7f5f0;
  --text: #1c1b18;
  --accent: #c84b31;
  --font-display: 'Instrument Serif', serif;
  --font-body: 'Plus Jakarta Sans', sans-serif;
}
"""

PROTO_V1 = """\
<!doctype html>
<html lang="en">
<head><link rel="stylesheet" href="tokens.css"><title>Member Loans v1</title></head>
<body style="background:var(--bg);color:var(--text);font-family:var(--font-body)">
  <main><h1>Member Loans</h1><button style="background:var(--accent)">Renew</button></main>
</body>
</html>
"""

PROTO_V2 = PROTO_V1.replace("Member Loans v1", "Member Loans v2").replace("Renew", "Extend Loan")


def make_design_md(*, status: str = "active", strict: str = "true", version: str = "v1",
                   screen_status: str = "approved", proto: str = "docs/prototypes/loans-v1.html") -> str:
    return (
        "# UI Design Contract\n\n"
        f"Status: {status}\n"
        f"Strict-Tokens: {strict}\n"
        "Surface: operate\n"
        "Density: balanced\n"
        "Motion: subtle\n\n"
        "## Design Tokens\n"
        "- Tokens-File: docs/prototypes/tokens.css\n"
        "- Palette: #f7f5f0, #1c1b18, #c84b31\n"
        "- Fonts: Instrument Serif, Plus Jakarta Sans\n"
        "- Disallow-Fonts: Inter, Roboto, Arial\n"
        "- Disallow-Patterns: lorem ipsum, #6366f1\n\n"
        "## Screen: loans\n"
        f"- Version: {version}\n"
        f"- Status: {screen_status}\n"
        f"- Prototype: {proto}\n"
        "- Approved: 2026-12-23\n"
        "- Supersedes: none\n"
        "- Layout: Single-column ledger with summary header\n"
        "- Copy: Member Loans\n"
        "- States: default, focus, loading, empty, error\n"
        "- Breakpoints: 375px, 768px, 1280px\n"
        "- Accessibility: WCAG 2.2 AA\n"
    )


UI_PLAN = """\
# Loans UI

## Goal
Build the member loans screen matching the approved design.

## Sources
- docs/design.md | current

## Tickets
### Ticket T1: Build loans view
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: literal:src/loans.html, literal:tests/test_loans.py
- Method: check
- Verification: python3 -m unittest tests/test_loans.py
- Review depth: light
- Design: docs/design.md#loans

**Scope**
- Render the loans screen HTML

**Acceptance Criteria**
- [ ] AC-1: loans page renders with approved tokens and heading
"""

UI_TEST = """\
import unittest
from pathlib import Path


class LoansTest(unittest.TestCase):
    def test_ac1_loans_page(self):
        html = Path("src/loans.html").read_text(encoding="utf-8")
        self.assertIn("Member Loans", html)
"""


class DesignEnforcementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.case = tb.BuildTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def _commit_design(self, design_text: str, proto_path: str = "docs/prototypes/loans-v1.html",
                       proto_text: str | None = PROTO_V1, include_tokens: bool = True) -> None:
        c = self.case
        tokens = c.repo / "docs/prototypes/tokens.css"
        if include_tokens and (not tokens.is_file() or tokens.read_text(encoding="utf-8") != TOKENS_CSS):
            c.commit_doc("docs/prototypes/tokens.css", TOKENS_CSS)
        if proto_text is not None:
            proto = c.repo / proto_path
            if not proto.is_file() or proto.read_text(encoding="utf-8") != proto_text:
                c.commit_doc(proto_path, proto_text)
        doc = c.repo / "docs/design.md"
        if not doc.is_file() or doc.read_text(encoding="utf-8") != design_text:
            c.commit_doc("docs/design.md", design_text)

    def test_pending_design_missing_prototype_and_bong_path_are_refused(self) -> None:
        c = self.case
        c.commit_doc("tests/test_loans.py", UI_TEST)
        # 1. Pending design doc listed as current -> refused at preview & accept.
        self._commit_design(make_design_md(status="pending"))
        plan_file = c.write_plan(UI_PLAN, "ui.md")
        preview = c.ok("accept", str(plan_file))
        self.assertTrue(any("Status: pending" in item for item in preview["open"]))
        self.assertEqual(c.accept(text=UI_PLAN, name="ui.md")["status"], "refused")

        # 2. Prototype stored under forbidden .bong/ path -> refused.
        self._commit_design(make_design_md(proto=".bong/prototypes/loans-v1.html"), proto_text=None)
        ref = c.accept(text=UI_PLAN, name="ui.md")
        self.assertEqual(ref["status"], "refused")
        self.assertIn(".bong/", ref["error"])

        # 3. Missing prototype file -> refused.
        self._commit_design(make_design_md(proto="docs/prototypes/missing.html"), proto_text=None)
        ref2 = c.accept(text=UI_PLAN, name="ui.md")
        self.assertEqual(ref2["status"], "refused")
        self.assertIn("missing or uncommitted", ref2["error"])

        # 4. UI ticket without Design: while docs/design.md is pending -> refused.
        self._commit_design(make_design_md(status="pending"))
        no_design_plan = UI_PLAN.replace("- Design: docs/design.md#loans\n", "").replace("- docs/design.md | current\n", "")
        ref3 = c.accept(text=no_design_plan, name="ui_unbound.md")
        self.assertEqual(ref3["status"], "refused")
        self.assertIn("Status: pending", ref3["error"])

    def test_strict_green_lint_and_mandatory_reviewer_design_evidence(self) -> None:
        c = self.case
        c.commit_doc("tests/test_loans.py", UI_TEST)
        self._commit_design(make_design_md())
        self.assertEqual(c.accept(text=UI_PLAN, name="ui.md")["status"], "ok")

        begun = c.ok("begin", "1-T1")
        self.assertIn("Approved UI Design Contract", begun["brief"])
        self.assertIn("## Screen: loans", begun["brief"])

        # Off-palette hex, disallowed font, lorem ipsum, outline: none, missing img alt -> strictly blocked at green!
        bad_html = (
            "<style>body{color:#123456;font-family:Inter,sans-serif;} a:focus{outline:none;}</style>"
            "<h1>Member Loans</h1><p>Lorem ipsum</p><img src='logo.png'>"
        )
        c.write("src/loans.html", bad_html)
        bad_green = c.run_cmd("green", "1-T1")
        self.assertEqual(bad_green["status"], "failed")
        self.assertIn("off-palette-color", bad_green["problems"])
        self.assertIn("disallowed-font", bad_green["problems"])
        self.assertIn("disallowed-pattern", bad_green["problems"])
        self.assertIn("a11y-focus-outline", bad_green["problems"])
        self.assertIn("a11y-img-alt", bad_green["problems"])

        # Compliant UI using approved tokens -> green passes!
        good_html = (
            "<style>body{color:#1c1b18;background:var(--bg);font-family:'Plus Jakarta Sans',sans-serif;}"
            "a:focus-visible{outline:2px solid #c84b31;}</style>"
            "<h1>Member Loans</h1><img src='logo.png' alt='Loan badge'>"
        )
        c.write("src/loans.html", good_html)
        self.assertEqual(c.ok("green", "1-T1")["status"], "ok")

        rev = c.ok("review", "1-T1")
        self.assertIn("Light review:", rev["brief"])
        self.assertIn('"design": {"loans":', rev["brief"])
        # Reviewer passing without "design" evidence is refused even under Review depth: light!
        bad_rev = c.answer_file("pass", rev["commit"])
        ref = c.refused("review", "1-T1", "--result", bad_rev, contains="design")
        self.assertEqual(ref.get("code"), "MISSING_DESIGN_EVIDENCE")

        good_rev = Path(c.top) / "design-pass.json"
        good_rev.write_text(json.dumps({
            "commit": rev["commit"], "verdict": "pass", "findings": [],
            "design": {"loans": "Verified layout, #1c1b18/var(--bg) tokens, copy, focus-visible, and alt text."},
        }), encoding="utf-8")
        self.assertEqual(c.ok("review", "1-T1", "--result", str(good_rev))["status"], "passed")
        self.assertEqual(c.ok("merge", "1-T1")["status"], "ok")

    def test_strict_tokens_false_downgrades_to_warning_and_surfaces_to_reviewer(self) -> None:
        c = self.case
        c.commit_doc("tests/test_loans.py", UI_TEST)
        self._commit_design(make_design_md(strict="false"))
        self.assertEqual(c.accept(text=UI_PLAN, name="ui.md")["status"], "ok")
        c.ok("begin", "1-T1")
        c.write("src/loans.html", "<h1 style='color:#123456'>Member Loans</h1>")
        green = c.ok("green", "1-T1")
        self.assertTrue(any("Design lint warning" in w for w in green.get("warnings", [])))
        rev = c.ok("review", "1-T1")
        self.assertIn("Deterministic design lint warnings", rev["brief"])
        self.assertIn("off-palette-color", rev["brief"])

    def test_mid_build_drift_refuses_and_v2_revision_invalidates_merged_ui_ticket(self) -> None:
        c = self.case
        c.commit_doc("tests/test_loans.py", UI_TEST)
        self._commit_design(make_design_md(version="v1", proto="docs/prototypes/loans-v1.html"))
        two_ticket_plan = (
            "# Loans feature\n\n## Goal\nUI and backend.\n\n## Sources\n- docs/design.md | current\n\n"
            "## Architecture Review\n- Reviewer: large\n\n"
            "## Tickets\n"
            "### Ticket T1: Build loans view\n"
            "- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/loans.html, literal:tests/test_loans.py\n"
            "- Method: check\n- Verification: python3 -m unittest tests/test_loans.py\n"
            "- Review depth: light\n- Design: docs/design.md#loans\n\n"
            "**Scope**\n- Render loans view\n\n**Acceptance Criteria**\n- [ ] AC-1: renders view\n\n"
            "### Ticket T2: Add calc backend\n"
            "- Labels: ticket, ready-for-agent\n- Blocked by: none\n"
            "- Touches: literal:src/calc.py, literal:tests/test_calc.py\n"
            "- Method: tdd\n- Verification: python3 -m unittest tests/test_calc.py\n"
            "- Review depth: standard\n\n"
            "**Scope**\n- Add sub\n\n**Acceptance Criteria**\n- [ ] AC-2: sub returns difference\n"
        )
        self.assertEqual(c.accept(text=two_ticket_plan, name="two_ui.md")["status"], "ok")

        # Build and merge T1 (UI) on v1, and T2 (backend) without design.
        c.ok("begin", "1-T1")
        c.write("src/loans.html", "<h1>Member Loans</h1>")
        c.ok("green", "1-T1")
        r1 = c.ok("review", "1-T1")
        pass1 = Path(c.top) / "p1.json"
        pass1.write_text(json.dumps({"commit": r1["commit"], "verdict": "pass", "findings": [],
                                     "design": {"loans": "matches v1"}}), encoding="utf-8")
        c.ok("review", "1-T1", "--result", str(pass1))
        c.ok("merge", "1-T1")

        # Backend ticket T2 should NOT receive UI design excerpt!
        b2 = c.ok("begin", "1-T2")
        self.assertNotIn("Approved UI Design Contract", b2["brief"])
        wt2 = Path(b2["worktree"])
        (wt2 / "tests/test_calc.py").write_text(tb.TEST, encoding="utf-8")
        c.ok("red", "1-T2")
        (wt2 / "src/calc.py").write_text(tb.GOOD, encoding="utf-8")
        c.ok("green", "1-T2")
        r2 = c.ok("review", "1-T2")
        self.assertNotIn('"design":', r2["brief"])
        c.ok("review", "1-T2", "--result", c.answer_file("pass", r2["commit"]))
        c.ok("merge", "1-T2")

        # Now iterate design v1 -> v2 mid-build before finish -> finish refuses with DESIGN_CHANGED!
        self._commit_design(make_design_md(version="v2", proto="docs/prototypes/loans-v2.html"),
                            proto_path="docs/prototypes/loans-v2.html", proto_text=PROTO_V2)
        drift = c.refused("finish", "1", contains="Approved UI design changed")
        self.assertEqual(drift.get("code"), "DESIGN_CHANGED")

        # Revise the plan (note: T1 markdown text is UNCHANGED, only Goal updated slightly).
        revised_plan = two_ticket_plan.replace("UI and backend.", "UI (v2) and backend.")
        plan_file = c.write_plan(revised_plan, "two_ui.md")
        preview = c.ok("accept", str(plan_file))
        # T1 MUST be flagged design_changed (NOT carried over), while T2 IS carried over!
        self.assertEqual([d["id"] for d in preview["changes"]["design_changed"]], ["T1"])
        self.assertTrue(any(entry.startswith("T2:") for entry in preview["changes"]["carry"]))
        self.assertFalse(any(entry.startswith("T1:") for entry in preview["changes"]["carry"]))

        # Re-accepting carries T2 and creates a fresh T1 bound to v2, bringing loans-v2.html onto the branch!
        accepted = c.accept(text=revised_plan, name="two_ui.md")
        self.assertEqual(accepted["status"], "ok")
        self.assertEqual([x["ticket"] for x in accepted["carried"]], ["T2"])
        self.assertEqual(len(accepted["tickets"]), 1)
        self.assertTrue(accepted["tickets"][0].endswith("-T1"))
        v2_blob = tb.git(c.repo, "show", f"{accepted['branch']}:docs/prototypes/loans-v2.html")
        self.assertIn("Member Loans v2", v2_blob)


if __name__ == "__main__":
    unittest.main()
