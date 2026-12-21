"""Local plan revisions and safe capability discovery."""
import unittest
from unittest import mock

import helpers
import bong_harness
import bong_tracker


def plan():
    domains = "\n".join(f"- Domain {d}: resolved | Confirmed in interview" for d in bong_tracker.PLAN_DOMAINS)
    return f'''# Example
Bong plan format: 2

## Domain dispositions
{domains}

## Requirements
- Requirement REQ-1: Users can save drafts | Tickets: T1

## End-to-End Verification
python3 -m unittest

## Tickets
### Ticket T1: Save drafts
- Labels: ticket, ready-for-agent
- Blocked by: none
- Touches: literal:src/draft.py
- Verification: python3 -m unittest
- Review depth: standard

**Scope**
- Save drafts

**Out of Scope**
- Nothing else

**Acceptance Criteria**
- [ ] REQ-1: Saving a draft persists it
'''


class PlanningV2(unittest.TestCase):
    def test_strict_traceability_and_marker_stable_revision(self):
        text = plan()
        self.assertEqual(bong_tracker.lint_plan(text, strict=True)['status'], 'ok')
        self.assertEqual(bong_tracker.plan_revision(text.rstrip('\n')), bong_tracker.plan_revision(text + '<!-- bong-parent: #1 -->\n'))
        moved = text.replace('- [ ] REQ-1: Saving a draft persists it', '- [ ] Draft persists').replace('- Nothing else', '- [ ] REQ-1: Save')
        self.assertEqual(bong_tracker.lint_plan(moved, strict=True)['status'], 'fail')
        self.assertNotEqual(bong_tracker.plan_revision(text), bong_tracker.plan_revision(text.replace('Users can', 'Users must')))

    def test_missing_format_and_deferred_gate_are_rejected(self):
        self.assertEqual(bong_tracker.lint_plan(plan().replace('Bong plan format: 2', ''), strict=True)['status'], 'fail')
        self.assertEqual(bong_tracker.lint_plan(plan().replace('Domain product: resolved | Confirmed in interview', 'Domain product: resolved | TBD'), strict=True)['status'], 'fail')
        self.assertEqual(bong_tracker.lint_plan(plan().replace('REQ-1: Saving a draft persists it', 'REQ-1: <binary observable outcome>'), strict=True)['status'], 'fail')
        self.assertEqual(bong_tracker.lint_plan(plan().replace('Domain data: resolved | Confirmed in interview', 'Domain data: deferred | owner=A gate=T1 impacts=T1'), strict=True)['status'], 'fail')

    def test_capabilities_without_a_known_harness_run_no_listing(self):
        with mock.patch.dict(bong_harness.os.environ, {}, clear=True), \
                mock.patch.object(bong_harness, 'ancestors', return_value=[]), \
                mock.patch.object(bong_harness.subprocess, 'run') as probe:
            self.assertEqual(bong_harness.capabilities()['status'], 'unknown')
            probe.assert_not_called()


class MoreCoverage(unittest.TestCase):
    def test_deferred_gate_transitive_and_bare_acceptance(self):
        text = plan().replace('Domain data: resolved | Confirmed in interview',
                              'Domain data: deferred | Retention undecided owner=A gate=T2 impacts=T1')
        text = text.replace('- Blocked by: none', '- Blocked by: T3', 1)
        ticket = text[text.index('### Ticket T1:'):]
        gate = ticket.replace('Ticket T1:', 'Ticket T2:').replace('ticket, ready-for-agent', 'ticket, needs-human').replace('Blocked by: T3', 'Blocked by: none')
        middle = ticket.replace('Ticket T1:', 'Ticket T3:').replace('Blocked by: T3', 'Blocked by: T2')
        text = text.replace('| Tickets: T1', '| Tickets: T1, T2, T3') + '\n' + gate + '\n' + middle
        self.assertEqual(bong_tracker.lint_plan(text, strict=True)['status'], 'ok')
        self.assertEqual(bong_tracker.lint_plan(text.replace('Blocked by: T2', 'Blocked by: none'), strict=True)['status'], 'fail')
        self.assertEqual(bong_tracker.lint_plan(text.replace('Retention undecided ', ''), strict=True)['status'], 'fail')
        self.assertEqual(bong_tracker.lint_plan(text.replace('owner=A', 'owner=TBD'), strict=True)['status'], 'fail')
        self.assertEqual(bong_tracker.lint_plan(plan().replace('REQ-1: Saving a draft persists it', 'REQ-1'), strict=True)['status'], 'fail')

    def test_strict_rejects_ambiguous_and_placeholder_rows(self):
        text = plan()
        for edit in ('Bong plan format:', 'Bong plan format: old draft'):
            self.assertEqual(bong_tracker.lint_plan(text.replace('Bong plan format: 2', 'Bong plan format: 2\n' + edit), strict=True)['status'], 'fail')
        self.assertEqual(bong_tracker.lint_plan(text.replace('## End-to-End Verification\npython3 -m unittest', '## End-to-End Verification\nTBD'), strict=True)['status'], 'fail')
        self.assertEqual(bong_tracker.lint_plan(text + '- [ ] TBD\n', strict=True)['status'], 'fail')
        fenced = text.replace('## Requirements', '```\nBong plan format: old draft\n```\n\n## Requirements')
        self.assertEqual(bong_tracker.lint_plan(fenced, strict=True)['status'], 'ok')
        text = text.replace('Domain data: resolved | Confirmed in interview',
                            'Domain data: deferred | Retention undecided owner=A gate=T2 impacts=T1')
        text = text.replace('- Blocked by: none', '- Blocked by: T2', 1)
        ticket = text[text.index('### Ticket T1:'):]
        gate = ticket.replace('Ticket T1:', 'Ticket T2:').replace('ticket, ready-for-agent', 'ticket, needs-human').replace('Blocked by: T2', 'Blocked by: none')
        text = text.replace('| Tickets: T1', '| Tickets: T1, T2') + '\n' + gate
        self.assertEqual(bong_tracker.lint_plan(text, strict=True)['status'], 'ok')
        for suffix in (' impacts=T999', ' gate=T999', ' owner=B'):
            self.assertEqual(bong_tracker.lint_plan(text.replace('impacts=T1', 'impacts=T1' + suffix), strict=True)['status'], 'fail')

    def test_workflow_safeguards_remain_present(self):
        skill = (helpers.REPO_ROOT / 'skills/bong-plan/SKILL.md').read_text().lower()
        reference = (helpers.REPO_ROOT / 'skills/bong-plan/references/interview.md').read_text().lower()
        for text in ('edit, check it with a diff', '1-ticket plan', '≤ 20 lines of product code', 'references/interview.md'):
            self.assertIn(text, skill)
        for text in ('use this only for complex or risky work', 'never treat silence as approval',
                     'asking the user to confirm the decisions and the plan'):
            self.assertIn(text, reference)
        for domain in bong_tracker.PLAN_DOMAINS:
            self.assertRegex(reference, rf"\*\*{domain}(?::\*\*|\*\* `\[[^`]+\]`:)")
