"""Local plan revisions and safe capability discovery."""
import contextlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers
import bong_common
import bong_flow
import bong_herdr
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
- Touches: src/draft.py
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

    def test_capability_help_is_scoped_to_kind(self):
        help_text = 'Options:\n      --kind <KIND>\n          [possible values: codex, other]\n      --style <STYLE>\n          [possible values: bad, worse]\n'
        result = subprocess.CompletedProcess([], 0, stdout=help_text, stderr='')
        with mock.patch.object(bong_flow.shutil, 'which', return_value='/bin/tool'):
            with mock.patch.object(bong_flow.subprocess, 'run', return_value=result):
                self.assertEqual(bong_flow.capabilities()['herdr']['kinds'], ['codex', 'other'])
        result.stdout = 'Options:\n      --kind <KIND>\n      --style <STYLE>\n          [possible values: bad, worse]\n'
        with mock.patch.object(bong_flow.shutil, 'which', return_value='/bin/tool'):
            with mock.patch.object(bong_flow.subprocess, 'run', return_value=result):
                self.assertIsNone(bong_flow.capabilities()['herdr']['kinds'])

    def test_native_overrides_independent_of_herdr_roles(self):
        config = {'runtime': {'mode': 'subagents', 'native_subagents': {'enabled': True, 'roles': {'worker': {'model': 'chosen'}, 'reviewer': {'effort': 'high'}}}}, 'roles': {}}
        runtime = bong_common.resolve_runtime(config)
        self.assertEqual(runtime['roles']['worker']['native_request']['model'], 'chosen')
        self.assertEqual(runtime['roles']['reviewer']['native_request']['effort'], 'high')
        config['runtime']['native_subagents']['enabled'] = False
        self.assertNotIn('worker', bong_common.resolve_runtime(config)['roles'])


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
            self.assertEqual(result['stage'], 'publication_problem')
            view.assert_not_called()
        self.assertTrue(bong_tracker._publication_problem(None, [child]))
        self.assertFalse(bong_tracker._publication_problem({'number': 10, 'body': 'legacy parent'}, [child]))
        self.assertTrue(bong_tracker._publication_problem({'number': 10, 'body': 'Bong plan format: 2'}, [child]))
        self.assertFalse(bong_tracker._publication_problem(None, []))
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
                with self.assertRaises(ValueError):
                    bong_tracker._publish_plan(path, {}, Path(temp), lint=False, approved_revision=revision)
                path.write_text(text.replace('Bong plan format: 2', ''))
                with self.assertRaises(bong_tracker.PlanLintError):
                    bong_tracker._publish_plan(path, {}, Path(temp), lint=False, approved_revision=revision)
                verify.assert_not_called()

    def test_approved_snapshot_publishes_and_retries_without_duplicates(self):
        remote = []
        def make_command(**kwargs):
            return ['create', kwargs['title']], kwargs['body_text']
        def run(argv, cwd, input_text):
            number = len(remote) + 10
            remote.append({'number': number, 'title': argv[1], 'body': input_text, 'state': 'open'})
            return subprocess.CompletedProcess(argv, 0, stdout=f'https://example.test/o/r/issues/{number}', stderr='')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'plan.md'
            path.write_text(plan().rstrip('\n'))
            revision = bong_tracker.lint_plan(path, strict=True)['revision']
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(bong_tracker, 'verify_remote_lock'))
                stack.enter_context(mock.patch.object(bong_tracker, 'get_remote_spec', return_value=('github', 'gh', 'o/r', 'main')))
                stack.enter_context(mock.patch.object(bong_tracker, 'list_issues', side_effect=lambda *a, **k: list(remote)))
                stack.enter_context(mock.patch.object(bong_tracker, 'build_create_issue_cmd', side_effect=make_command))
                stack.enter_context(mock.patch.object(bong_tracker, 'run_cmd', side_effect=run))
                first = bong_tracker._publish_plan(path, {}, root, lint=False, approved_revision=revision)
                self.assertTrue(first['parent_created'])
                self.assertEqual(len(remote), 2)
                second = bong_tracker._publish_plan(path, {}, root, lint=False, approved_revision=revision)
                self.assertFalse(second['parent_created'])
                self.assertEqual(len(remote), 2)
                changed = path.read_text().replace('Users can', 'Users must')
                path.write_text(changed)
                fresh = bong_tracker.lint_plan(path, strict=True)['revision']
                with self.assertRaises(RuntimeError):
                    bong_tracker._publish_plan(path, {}, root, lint=False, approved_revision=fresh)
                self.assertEqual(len(remote), 2)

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
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(bong_tracker, 'verify_remote_lock'))
            stack.enter_context(mock.patch.object(bong_tracker, 'get_remote_spec', return_value=('github', 'gh', 'o/r', 'main')))
            stack.enter_context(mock.patch.object(bong_tracker, 'ticket_view', return_value=parent))
            build = stack.enter_context(mock.patch.object(bong_tracker, 'build_issue_edit_cmd', return_value=(['edit'], 'body')))
            stack.enter_context(mock.patch.object(bong_tracker, 'run_cmd'))
            bong_tracker.ticket_edit({}, Path('.'), '10', body_text='new body')
            self.assertIn(f'<!-- bong-approved-revision: {revision} -->', build.call_args.kwargs['body_text'])
            with self.assertRaises(ValueError):
                bong_tracker.ticket_edit({}, Path('.'), '10', body_text=body.replace(revision, 'c' * 64))


class MoreCoverage(unittest.TestCase):
    def test_discovery_absence_and_timeout(self):
        with mock.patch.object(bong_flow.shutil, 'which', return_value=None):
            self.assertEqual(bong_flow.capabilities()['herdr']['source'], 'herdr_not_found')
        with mock.patch.object(bong_flow.shutil, 'which', return_value='/bin/herdr'):
            with mock.patch.object(bong_flow.subprocess, 'run', side_effect=subprocess.TimeoutExpired('herdr', 3)):
                self.assertIsNone(bong_flow.capabilities()['herdr']['kinds'])

    def test_native_receipt_and_invalid_config(self):
        config = {'remote': {'platform': 'github'}, 'roles': {}, 'runtime': {'mode': 'subagents',
                  'native_subagents': {'enabled': True, 'roles': {'reviewer': {'model': 'chosen', 'effort': 'high'}}}}}
        bong_common.validate_config(config)
        with tempfile.TemporaryDirectory() as temp:
            out = bong_herdr.record_host_run(config, 1, 'reviewer', 'host-id', repo_root=Path(temp))
            receipt = json.loads(Path(out['dispatch_record']).read_text())
            self.assertEqual(receipt['native_request']['model'], 'chosen')
            self.assertEqual(receipt['effective']['model'], 'unverified')
        config['runtime']['native_subagents']['roles']['orchestrator'] = {'model': 'bad'}
        with self.assertRaises(ValueError):
            bong_common.validate_config(config)
        config['runtime']['native_subagents']['roles'] = {'worker': {'effort': 3}}
        with self.assertRaises(ValueError):
            bong_common.validate_config(config)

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
        for text in ('plan only', 'plan and publish', 'full workflow', 'unapproved draft', 'references/interview.md'):
            self.assertIn(text, skill)
        for text in ('## portable handoff and continuation', 'approved revision:', 'exact next action:', 'tracker-only continuation', 'non-bong agent', 'plan approval does not grant command approval'):
            self.assertIn(text, reference)
        for domain in bong_tracker.PLAN_DOMAINS:
            self.assertIn(f'**{domain}:**', reference)
