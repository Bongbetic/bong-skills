"""Local plan revisions and safe capability discovery."""
import contextlib
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import helpers
import bong_flow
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

    def test_capabilities_require_live_host_report_without_probing(self):
        with mock.patch.object(bong_flow.subprocess, 'run') as probe:
            self.assertEqual(bong_flow.capabilities()['source'], 'live-host-report-required')
            probe.assert_not_called()


class PublicationSafety(unittest.TestCase):
    def test_incomplete_manifest_blocks_resume_and_start_before_mutation(self):
        key = 'a' * 32
        parent = {'number': 10, 'body': f'<!-- bong-publication: {key}:parent -->\n<!-- bong-expected-tickets: ["T1","T2"] -->'}
        child = {'number': 11, 'body': f'Parent: #10\n<!-- bong-publication: {key}:T1 -->', 'state': 'closed'}
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(bong_tracker, 'list_issues', return_value=[parent, child]))
            view = stack.enter_context(mock.patch.object(bong_tracker, 'ticket_view'))
            result = bong_flow.resume({}, Path('.'), 10, 'unused')
            self.assertEqual(result['stage'], 'publication_problem')
            result = bong_flow._start_ticket_locked({}, Path('.'), 10, 11, 'unused')
            self.assertEqual(result['stage'], 'authority')
            view.assert_not_called()
        self.assertTrue(bong_tracker._publication_problem(None, [child]))
        self.assertFalse(bong_tracker._publication_problem({'number': 10, 'body': 'legacy parent'}, [child]))
        self.assertTrue(bong_tracker._publication_problem({'number': 10, 'body': 'Bong plan format: 2'}, [child]))
        self.assertIn('parent issue is missing', bong_tracker._publication_problem(None, []))
        second = {'number': 12, 'body': f'Parent: #10\n<!-- bong-publication: {key}:T2 -->', 'state': 'open'}
        self.assertFalse(bong_tracker._publication_problem(parent, [child, second]))

    def test_approval_cannot_be_bypassed_by_no_lint_or_removing_format(self):
        text = plan()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.md'
            path.write_text(text)
            revision = bong_tracker.lint_plan(text, strict=True)['revision']
            with mock.patch.object(bong_tracker, 'verify_remote_lock') as verify:
                path.write_text(text.replace('Users can', 'Users must'))
                with self.assertRaises(RuntimeError):
                    bong_tracker._publish_plan(path, {}, Path(temp), lint=False, approved_revision=revision)
                path.write_text(text.replace('Bong plan format: 2', ''))
                with self.assertRaises(RuntimeError):
                    bong_tracker._publish_plan(path, {}, Path(temp), lint=False, approved_revision=revision)
                verify.assert_not_called()

    def test_publication_without_protected_authority_has_no_effect(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'plan.md'
            path.write_text(plan())
            with mock.patch.object(bong_tracker, 'run_cmd') as run:
                with self.assertRaises(RuntimeError):
                    bong_tracker.publish_plan(path, {}, root)
                run.assert_not_called()

    def test_v2_metadata_requires_single_valid_revision_and_is_preserved(self):
        key, revision = 'a' * 32, 'b' * 64
        child = {'body': f'<!-- bong-publication: {key}:T1 -->'}
        body = (f'<!-- bong-publication: {key}:parent -->\n'
                f'<!-- bong-approved-revision: {revision} -->\n'
                '<!-- bong-expected-tickets: ["T1"] -->\nBong plan format: 2')
        parent = {'number': 10, 'body': body}
        self.assertFalse(bong_tracker._publication_problem(parent, [child]))
        for changed in (body.replace(revision, 'bad'), body + f'\n<!-- bong-approved-revision: {revision} -->',
                        body.replace(f'<!-- bong-publication: {key}:parent -->', '').replace('<!-- bong-expected-tickets: ["T1"] -->', '')):
            self.assertTrue(bong_tracker._publication_problem({'body': changed}, [child]))
        with mock.patch.object(bong_tracker, 'run_cmd') as run:
            with self.assertRaises(RuntimeError):
                bong_tracker.ticket_edit({}, Path('.'), '10', body_text='new body')
            run.assert_not_called()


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
        for text in ('plan only', 'plan and publish', 'full workflow', 'references/interview.md'):
            self.assertIn(text, skill)
        for text in ('## portable handoff and continuation', 'approved revision:', 'exact next action:',
                     'unapproved draft', 'tracker-only continuation', 'non-bong agent',
                     'plan approval does not grant command approval',
                     'reconcile its absence against the original intent and current tracker manifest',
                     'for an external handoff include the exact plan revision and selected work',
                     'do not transmit it to another provider until the user authorizes that destination'):
            self.assertIn(text, reference)
        for domain in bong_tracker.PLAN_DOMAINS:
            self.assertIn(f'**{domain}:**', reference)
