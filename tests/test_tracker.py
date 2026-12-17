#!/usr/bin/env python3
"""Tests for bong_tracker: plan parsing, plan lint, labels and the ticket issue format."""

from __future__ import annotations

import json
import subprocess
import unittest

# helpers puts the scripts directory on sys.path; import it before bong_tracker.
import helpers  # noqa: F401
import bong_common
import bong_tracker


SAMPLE_PLAN = """# Build Auth & Billing

## Goal
Ship auth and billing vertical slices.

## End-to-End Verification
pytest

## Tickets

### Ticket T1: Shared Error Types
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: literal:src/shared/errors.py, literal:tests/test_errors.py
- Verification: pytest tests/test_errors.py

**Scope**
- Shared error classes

**Out of Scope**
- Unrelated changes

**Acceptance Criteria**
- [ ] AC-1: Errors carry cause and ID

### Ticket T2: Auth Service
- Labels: ticket, ready-for-agent
- Blocked by: T1
- Touches: glob:src/auth/**, glob:tests/auth/**
- Verification: pytest tests/auth/

**Scope**
- Auth login flow

**Out of Scope**
- Unrelated changes

**Acceptance Criteria**
- [ ] AC-2: Login validates input

### Ticket T3: Billing Service
- Labels: ticket, ready-for-agent
- Blocked by: T1
- Touches: glob:src/billing/**, glob:tests/billing/**
- Verification: pytest tests/billing/

**Scope**
- Billing invoices

**Out of Scope**
- Unrelated changes

**Acceptance Criteria**
- [ ] AC-3: Invoice totals exact
"""


class TestTrackerLogic(unittest.TestCase):
    def _config(self, platform: str = "github") -> dict:
        cli = {"github": "gh", "gitea": "gt", "gitlab": "glab"}[platform]
        return {
            "remote": {
                "platform": platform,
                "cli": cli,
                "repo": "Bongbetic/demo",
                "url": "https://github.com/Bongbetic/demo.git",
                "branch": "main",
            },
            "runtime": {"max_parallel_workers": 2},
        }


    def test_parse_and_topo_sort_detects_cycle(self) -> None:
        parsed = bong_tracker.parse_plan_markdown(SAMPLE_PLAN)
        self.assertEqual(parsed["title"], "Build Auth & Billing")
        self.assertEqual(len(parsed["tickets"]), 3)
        ordered = bong_tracker.topological_sort_tickets(parsed["tickets"])
        self.assertEqual([t["id"] for t in ordered], ["T1", "T2", "T3"])

        cyclic = [
            {"id": "A", "blocked_by": ["B"]},
            {"id": "B", "blocked_by": ["A"]},
        ]
        with self.assertRaises(ValueError):
            bong_tracker.topological_sort_tickets(cyclic)


REMOTE_URL = "https://github.com/Bongbetic/demo.git"


def tracker_config(platform: str) -> dict:
    cli = {"github": "gh", "gitea": "gt", "gitlab": "glab"}[platform]
    return {
        "remote": {"platform": platform, "cli": cli, "repo": "Bongbetic/demo", "url": REMOTE_URL, "branch": "main"},
        "runtime": {"max_parallel_workers": 2},
    }


def _done(cmd: list[str], stdout: str) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")


def plan_with(*blocks: str, title: str = "Lint Plan") -> str:
    return f"# {title}\n\n## End-to-End Verification\npytest\n\n## Tickets\n\n" + "\n".join(blocks)


def ticket_block(
    tid: str = "T1",
    labels: str | None = "ticket, ready-for-agent",
    blocked_by: str | None = "none",
    touches: str | None = "literal:src/a.py",
    verification: str | None = "pytest tests/test_a.py",
    acceptance: str | None = "- [ ] AC-1: Works",
) -> str:
    """One ticket block; a None field is left out of the block, an empty string is written empty."""
    lines = [f"### Ticket {tid}: Title {tid}"]
    for key, value in (("Labels", labels), ("Blocked by", blocked_by), ("Touches", touches), ("Verification", verification)):
        if value is not None:
            lines.append(f"- {key}: {value}")
    lines += ["", "**Scope**", "- Implement work", "", "**Out of Scope**", "- Unrelated changes", ""]
    if acceptance is not None:
        lines += ["**Acceptance Criteria**", acceptance, ""]
    return "\n".join(lines) + "\n"


def _codes(entries: list[dict]) -> list[str]:
    return [entry["code"] for entry in entries]


# Headings that look like a ticket and do not parse; each carries a ticket id.
NEAR_MISS_FORMS = ["## Ticket T1: x", "### T1: x", "#### Ticket T1: x", "### Ticket T1 x", "### ticket T1: x"]


class TestPlanLint(unittest.TestCase):
    def test_each_error_code_is_reported_alone(self) -> None:
        cases = [
            ("duplicate-id", plan_with(ticket_block("T1"), ticket_block("T1"))),
            ("unknown-label", plan_with(ticket_block("T1", labels="ticket, ready-for-agent, bogus-label"))),
            ("missing-touches", plan_with(ticket_block("T1", touches=None))),
            ("missing-touches", plan_with(ticket_block("T1", touches="none"))),
            ("missing-acceptance", plan_with(ticket_block("T1", acceptance=None))),
            ("missing-verification", plan_with(ticket_block("T1", verification=None))),
            ("touches-spaces", plan_with(ticket_block("T1", touches="literal:src/a.py src/b.py"))),
            ("unknown-blocker", plan_with(ticket_block("T1", blocked_by="T9"))),
            ("no-tickets", "# Lint Plan\n\n## Goal\nNothing yet.\n"),
            ("no-title", "## Tickets\n\n" + ticket_block("T1")),
        ]
        for code, text in cases:
            with self.subTest(code=code, text=text[:60]):
                result = bong_tracker.lint_plan(text)
                self.assertEqual(result["status"], "fail")
                self.assertEqual(_codes(result["errors"]), [code])
                self.assertEqual(result["warnings"], [])
        blank = bong_tracker.lint_plan(plan_with(ticket_block("T1", verification="")))
        self.assertEqual(_codes(blank["errors"]), ["invalid-contract", "missing-verification"])

    def test_error_entries_name_the_ticket_and_line(self) -> None:
        text = plan_with(ticket_block("T1", touches="literal:src/a.py src/b.py"))
        result = bong_tracker.lint_plan(text)
        touch_line = text.splitlines().index("- Touches: literal:src/a.py src/b.py") + 1
        self.assertEqual(
            result["errors"],
            [
                {
                    "ticket": "T1",
                    "line": touch_line,
                    "code": "touches-spaces",
                    "message": "Touches entry 'literal:src/a.py src/b.py' contains spaces; separate Touches entries with commas",
                }
            ],
        )

    def test_near_miss_headings_are_reported_on_their_line(self) -> None:
        for heading in NEAR_MISS_FORMS:
            with self.subTest(heading=heading):
                text = plan_with(ticket_block("T2"), heading)
                result = bong_tracker.lint_plan(text)
                self.assertEqual(result["status"], "fail")
                self.assertEqual(_codes(result["errors"]), ["near-miss-heading"])
                self.assertIsNone(result["errors"][0]["ticket"])
                self.assertEqual(result["errors"][0]["line"], text.splitlines().index(heading) + 1)
                self.assertEqual(result["tickets"], 1)

    def test_near_miss_heading_above_the_first_ticket_is_still_reported(self) -> None:
        for heading in NEAR_MISS_FORMS:
            with self.subTest(heading=heading):
                text = f"# Lint Plan\n\n## End-to-End Verification\npytest\n\n{heading}\n\n## Tickets\n\n" + ticket_block("T2")
                result = bong_tracker.lint_plan(text)
                self.assertEqual(_codes(result["errors"]), ["near-miss-heading"])
                self.assertEqual(result["errors"][0]["line"], text.splitlines().index(heading) + 1)
                self.assertEqual(result["tickets"], 1)

    def test_id_less_spec_heading_above_the_first_ticket_is_not_reported(self) -> None:
        text = (
            "# Lint Plan\n\n## End-to-End Verification\npytest\n\n## Architecture\n\n### Ticket state (one workflow label at a time)\nText.\n\n"
            "## Tickets\n\n" + ticket_block("T1")
        )
        self.assertEqual(bong_tracker.lint_plan(text), {"status": "ok", "tickets": 1, "errors": [], "warnings": []})

    def test_near_miss_inside_code_fence_is_not_reported(self) -> None:
        fenced = plan_with(ticket_block("T2"), "```markdown", "### T9: example", "## Ticket example", "```")
        result = bong_tracker.lint_plan(fenced)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["errors"], [])
        unfenced = plan_with(ticket_block("T2"), "### T9: example", "## Ticket example")
        self.assertEqual(_codes(bong_tracker.lint_plan(unfenced)["errors"]), ["near-miss-heading"] * 2)

    def test_duplicate_id_is_reported_before_the_cycle_it_causes(self) -> None:
        text = plan_with(
            ticket_block("T1", blocked_by="T2"),
            ticket_block("T2", blocked_by="T1"),
            ticket_block("T1", blocked_by="none"),
        )
        # Without the lint, the parsed plan reads as a dependency cycle.
        with self.assertRaisesRegex(ValueError, "cycle"):
            bong_tracker.topological_sort_tickets(bong_tracker.parse_plan_markdown(text)["tickets"])
        result = bong_tracker.lint_plan(text)
        self.assertEqual(_codes(result["errors"]), ["duplicate-id"])
        self.assertEqual(result["errors"][0]["ticket"], "T1")
        self.assertIn("duplicate ticket id T1", result["errors"][0]["message"])
        self.assertNotIn("cycle", json.dumps(result))

    def test_sample_plan_lints_clean(self) -> None:
        self.assertEqual(
            bong_tracker.lint_plan(SAMPLE_PLAN),
            {"status": "ok", "tickets": 3, "errors": [], "warnings": []},
        )

    def test_ticket_like_titles_headings_and_marker_comments_are_not_defects(self) -> None:
        text = (
            "# Ticket Lifecycle\n\n## End-to-End Verification\npytest\n\n## Goal\nText.\n\n## Tickets\n\n"
            + ticket_block("T1", blocked_by="#12")
            + ticket_block("T2", blocked_by="T1")
            + "<!-- bong-parent: #4 -->\n"
        )
        result = bong_tracker.lint_plan(text)
        self.assertEqual(result, {"status": "ok", "tickets": 2, "errors": [], "warnings": []})

    def test_touches_spaces_is_reported_for_a_ticket_that_is_not_ready(self) -> None:
        text = plan_with(ticket_block("T1", labels="ticket, needs-human", touches="literal:src/a.py src/b.py"))
        self.assertEqual(_codes(bong_tracker.lint_plan(text)["errors"]), ["touches-spaces"])

    def test_warnings_are_reported_and_keep_the_status_ok(self) -> None:
        result = bong_tracker.lint_plan(plan_with(ticket_block("T1", labels="ready-for-agent")))
        self.assertEqual(result["status"], "ok")
        self.assertEqual(_codes(result["warnings"]), ["missing-ticket-label"])
        for selector in ("**", "."):
            with self.subTest(selector=selector):
                result = bong_tracker.lint_plan(plan_with(ticket_block("T1", touches=selector)))
                self.assertEqual(result["status"], "fail")
                self.assertEqual(_codes(result["errors"]), ["invalid-contract"])
                self.assertEqual(_codes(result["warnings"]), ["broad-touches"])

    def test_fenced_title_and_parent_marker_are_ignored(self) -> None:
        text = (
            "```markdown\n# Example Title\n<!-- bong-parent: #99 -->\n```\n\n"
            "# Real Title\n\n## Tickets\n\n" + ticket_block("T1")
        )
        parsed = bong_tracker.parse_plan_markdown(text)
        self.assertEqual(parsed["title"], "Real Title")
        self.assertIsNone(parsed["parent_issue"])

    def test_real_ticket_keeps_its_fenced_block_in_the_body(self) -> None:
        text = (
            "# Lint Plan\n\n## End-to-End Verification\npytest\n\n## Tickets\n\n"
            "### Ticket T1: Title T1\n"
            "- Labels: ticket, ready-for-agent\n"
            "- Blocked by: none\n"
            "- Touches: literal:src/a.py\n"
            "- Verification: pytest tests/test_a.py\n\n"
            "**Scope**\n"
            "- Example of a plan entry:\n"
            "```markdown\n"
            "### Ticket T9: Example\n"
            "- Touches: example/only.py\n"
            "<!-- bong-issue: #9 -->\n"
            "```\n\n"
            "**Out of Scope**\n- Unrelated changes\n\n"
            "**Acceptance Criteria**\n"
            "- [ ] AC-1: Works\n"
        )
        self.assertEqual(bong_tracker.lint_plan(text), {"status": "ok", "tickets": 1, "errors": [], "warnings": []})
        ticket = bong_tracker.parse_plan_markdown(text)["tickets"][0]
        self.assertEqual(ticket["touches"], ["literal:src/a.py"])
        self.assertIsNone(ticket["issue_number"])
        body = bong_tracker.format_ticket_issue_body(ticket, 1, [])
        self.assertEqual(
            body,
            "Parent: #1\nBlocked by: none\nTouches: literal:src/a.py\n\n- Verification: pytest tests/test_a.py\n\n"
            "**Scope**\n- Example of a plan entry:\n```markdown\n### Ticket T9: Example\n"
            "- Touches: example/only.py\n<!-- bong-issue: #9 -->\n```\n\n"
            "**Out of Scope**\n- Unrelated changes\n\n"
            "**Acceptance Criteria**\n- [ ] AC-1: Works\n",
        )

    def test_two_ticket_blocker_cycle_is_reported_once_and_names_both(self) -> None:
        text = plan_with(ticket_block("T1", blocked_by="T2"), ticket_block("T2", blocked_by="T1"))
        result = bong_tracker.lint_plan(text)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(_codes(result["errors"]), ["blocker-cycle"])
        self.assertEqual(
            result["errors"],
            [
                {
                    "ticket": "T1",
                    "line": text.splitlines().index("- Blocked by: T2") + 1,
                    "code": "blocker-cycle",
                    "message": "blocker cycle: T1 is blocked by T2, T2 is blocked by T1; "
                    "the tickets cannot be ordered for publishing",
                }
            ],
        )

    def test_self_blocker_is_a_cycle(self) -> None:
        result = bong_tracker.lint_plan(plan_with(ticket_block("T1", blocked_by="T1")))
        self.assertEqual(result["status"], "fail")
        self.assertEqual(_codes(result["errors"]), ["blocker-cycle"])
        self.assertEqual(
            result["errors"][0]["message"],
            "blocker cycle: T1 is blocked by T1; the tickets cannot be ordered for publishing",
        )

    def test_cycle_names_only_its_tickets_not_one_that_waits_on_it(self) -> None:
        text = plan_with(
            ticket_block("T1", blocked_by="T3"),
            ticket_block("T2", blocked_by="T3"),
            ticket_block("T3", blocked_by="T2"),
        )
        lines = text.splitlines()
        t2_blocked_by_line = lines.index("- Blocked by: T3", lines.index("### Ticket T2: Title T2")) + 1
        result = bong_tracker.lint_plan(text)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(
            result["errors"],
            [
                {
                    "ticket": "T2",
                    "line": t2_blocked_by_line,
                    "code": "blocker-cycle",
                    "message": "blocker cycle: T2 is blocked by T3, T3 is blocked by T2; "
                    "the tickets cannot be ordered for publishing",
                }
            ],
        )

    def test_chain_of_three_blockers_lints_clean(self) -> None:
        text = plan_with(ticket_block("T1"), ticket_block("T2", blocked_by="T1"), ticket_block("T3", blocked_by="T2"))
        self.assertEqual(bong_tracker.lint_plan(text), {"status": "ok", "tickets": 3, "errors": [], "warnings": []})


class TestIssueParent(unittest.TestCase):
    def test_parent_line_inside_a_code_fence_is_not_read(self) -> None:
        self.assertEqual(bong_tracker._extract_parent_from_issue({"body": "```\nParent: #1\n```\nParent: #2\n"}), 2)
        self.assertIsNone(bong_tracker._extract_parent_from_issue({"body": "```\nParent: #1\n```\n"}))

    def test_native_and_declared_parent_must_agree(self) -> None:
        self.assertEqual(bong_tracker._extract_parent_from_issue({"parent": {"number": 3}, "body": "Parent: #3"}), 3)
        with self.assertRaisesRegex(ValueError, "disagree"):
            bong_tracker._extract_parent_from_issue({"parent": {"number": 3}, "body": "Parent: #1"})


class TestHardenedLintAndExtractors(unittest.TestCase):
    def test_issue_extractors_ignore_fenced_blocks_and_accept_bullet_prefixes(self) -> None:
        issue = {"body": ("```markdown\nParent: #99\nBlocked by: #88\n```\n"
                          "- Parent: #12\n- Blocked by: #3, #4\n")}
        self.assertEqual(bong_tracker._extract_parent_from_issue(issue), 12)
        self.assertEqual(bong_tracker._extract_blockers_from_issue(issue), [3, 4])

    def test_fenced_ticket_heading_does_not_create_an_assignment(self) -> None:
        text = "# Lint Plan\n\n## Tickets\n\n```markdown\n### Ticket T1: Example\n```\n\n" + ticket_block("T1")
        tickets = bong_tracker.parse_plan_markdown(text)["tickets"]
        self.assertEqual([(ticket["id"], ticket["title"]) for ticket in tickets], [("T1", "Title T1")])

    def test_lens_labels_are_standard_and_reserved_in_a_plan(self) -> None:
        names = [name for name, _, _ in bong_tracker.STANDARD_LABELS]
        self.assertEqual(names[-4:], ["review-security", "review-data", "review-api", "review-money"])
        errors = bong_tracker.lint_plan(plan_with(ticket_block("T1", labels="ticket, ready-for-agent, review-api")))[
            "errors"
        ]
        self.assertEqual(_codes(errors), ["review-label"])
        self.assertIn("Review depth:", errors[0]["message"])

    def test_awaiting_merge_label_says_a_person_merges(self) -> None:
        self.assertIn(("awaiting-merge", "c5def5", "Spec branch pushed; pull request waits for a person to merge"),
                      bong_tracker.STANDARD_LABELS)


    def test_lint_plan_rejects_multiple_or_missing_state_labels_and_invalid_touches(self) -> None:
        multi = plan_with(ticket_block("T1", labels="ticket, ready-for-agent, needs-human"))
        self.assertEqual(_codes(bong_tracker.lint_plan(multi)["errors"]), ["invalid-contract", "multiple-state-labels"])

        missing_state = plan_with(ticket_block("T1", labels="ticket"))
        self.assertEqual(_codes(bong_tracker.lint_plan(missing_state)["errors"]), ["missing-state-label"])

        triage_ok = plan_with(ticket_block("T1", labels="ticket, needs-triage"))
        self.assertEqual(bong_tracker.lint_plan(triage_ok)["status"], "ok")

        for bad_touch in ("/", "./"):
            with self.subTest(touches=bad_touch):
                bad = plan_with(ticket_block("T1", touches=bad_touch))
                self.assertEqual(_codes(bong_tracker.lint_plan(bad)["errors"]), ["invalid-contract", "invalid-touches"])

    def test_lint_plan_ignores_fenced_acceptance_checkboxes(self) -> None:
        text = plan_with(ticket_block("T1", acceptance="```markdown\n- [ ] inside fence\n```"))
        self.assertEqual(_codes(bong_tracker.lint_plan(text)["errors"]), ["missing-acceptance"])

    def test_lint_plan_warns_on_unwrapped_shell_verification_only(self) -> None:
        bad = bong_tracker.lint_plan(plan_with(ticket_block("T1", verification="pytest && echo ok")))
        self.assertEqual(bad["status"], "ok")
        self.assertEqual(_codes(bad["warnings"]), ["shell-syntax-verification"])

        wrapped = bong_tracker.lint_plan(plan_with(ticket_block("T1", verification="sh -c 'pytest && echo ok'")))
        self.assertEqual(wrapped["warnings"], [])

        quoted = bong_tracker.lint_plan(plan_with(ticket_block("T1", verification='pytest -k "a && b"')))
        self.assertEqual(quoted["warnings"], [])

    def test_lint_plan_accepts_standard_deep_and_a_missing_review_depth(self) -> None:
        for line in ("", "- Review depth: standard\n", "- Review depth: deep (data, security)\n"):
            with self.subTest(line=line):
                text = plan_with(ticket_block("T1") + line)
                self.assertEqual(bong_tracker.lint_plan(text)["errors"], [])

    def test_lint_plan_rejects_deep_without_a_lens_or_with_an_unknown_lens(self) -> None:
        for value, fragment in (
            ("deep", "names no lens"),
            ("deep ()", "names no lens"),
            ("deep (security, speed)", "unknown lens(es) speed"),
            ("thorough", "cannot be read"),
        ):
            with self.subTest(value=value):
                text = plan_with(ticket_block("T1", labels="ticket, needs-grilling") + f"- Review depth: {value}\n")
                errors = bong_tracker.lint_plan(text)["errors"]
                self.assertEqual(_codes(errors), ["bad-review-depth"])
                self.assertIn(fragment, errors[0]["message"])
                self.assertEqual(errors[0]["line"], text.splitlines().index(f"- Review depth: {value}") + 1)

    def test_published_body_keeps_the_review_depth_line(self) -> None:
        text = plan_with(ticket_block("T1") + "- Review depth: deep (api)\n")
        ticket = bong_tracker.parse_plan_markdown(text)["tickets"][0]
        body = bong_tracker.format_ticket_issue_body(ticket, 9, [])
        self.assertIn("- Review depth: deep (api)", body)
        self.assertEqual(bong_common.parse_review_depth(body), (["api"], ""))


class TestPublicationRecoveryAndPlanRequirements(unittest.TestCase):

    def test_end_to_end_verification_rejects_template_placeholders(self) -> None:
        for command in ("<one exact command>", "...", "pytest ...", "pytest <tests>"):
            with self.subTest(command=command):
                text = plan_with(ticket_block()).replace("## End-to-End Verification\npytest", f"## End-to-End Verification\n{command}")
                self.assertIn("missing-e2e", _codes(bong_tracker.lint_plan(text)["errors"]))
        text = plan_with(ticket_block()).replace("## End-to-End Verification\npytest", "## End-to-End Verification\npytest -q tests/integration")
        self.assertEqual(bong_tracker.lint_plan(text)["status"], "ok")


    def test_parent_identity_does_not_change_end_to_end_command(self) -> None:
        spec = "# Spec\n\n## End-to-End Verification\npytest\n\n"
        self.assertEqual(bong_tracker.plan_e2e_command(spec), "pytest")
        marked = spec.replace("# Spec", "# Spec\n<!-- bong-parent: #101 -->")
        self.assertEqual(bong_tracker.plan_e2e_command(marked), "pytest")


    def test_lint_requires_complete_sections_and_nonblank_criteria(self) -> None:
        good = plan_with(ticket_block())
        changes = [
            ("## End-to-End Verification\npytest", "## End-to-End Verification\n", "missing-e2e"),
            ("- Blocked by: none\n", "", "missing-blockers"),
            ("**Scope**\n- Implement work", "**Scope**\n", "missing-scope"),
            ("**Out of Scope**\n- Unrelated changes", "**Out of Scope**\n", "missing-out-of-scope"),
            ("- [ ] AC-1: Works", "- [ ] \n- [ ] AC-1: Works", "missing-acceptance"),
        ]
        for before, after, code in changes:
            with self.subTest(code=code):
                self.assertIn(code, _codes(bong_tracker.lint_plan(good.replace(before, after))["errors"]))


if __name__ == "__main__":
    unittest.main()
