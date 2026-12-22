import copy
import json
from pathlib import Path
import sys
import unittest

import test_sdd
from test_spec_ir import policy

sys.path.insert(0, str(test_sdd.SCRIPT.parent))
import spec_artifacts
import pipeline


ADAPTER = """import json, sys
from booking_service import can_book
v = json.load(sys.stdin)
accepted = can_book(v['seats'], v['requested'])
state = 'confirmed' if accepted and v['event'] == 'confirm' else v['state']
print(json.dumps({'results': {'capacity': accepted, 'accept': accepted, 'next-state': state}}))
"""


class StructuredWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.f = test_sdd.WorkflowTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.spec = policy()
        self.draft = copy.deepcopy(self.spec)
        self.draft['title'] = '확인된 예약 정책'
        self.f.put('specs/booking.json', json.dumps(self.spec))
        self.f.put('draft.json', json.dumps(self.draft))
        (self.f.root / 'preview.md').write_bytes(spec_artifacts.render(self.draft)['markdown'].encode('utf-8'))
        self.f.put('src/booking_service.py', 'def can_book(seats, requested): return seats >= requested\n')
        self.f.put('src/adapter.py', ADAPTER)
        self.f.put('tests/cases.json', json.dumps([{'inputs': {'seats': 2, 'requested': 2,
                    'state': 'pending', 'event': 'confirm'},
                    'expected': {'capacity': True, 'accept': True, 'next-state': 'confirmed'}}]))
        self.f.config = {'version': 1, 'documents': [{
            'id': 'booking', 'path': 'specs/booking.json', 'kind': 'behavior',
            'depends_on': [], 'code': ['src/*'], 'tests': ['tests/*'],
            'structured': {'markdown': 'docs/booking.md',
                           'cases': 'tests/cases.json', 'adapter': 'src/adapter.py'}}], 'checks': []}
        self.f.plan = {'version': 1, 'documents': [{'id': 'booking', 'draft': 'draft.json',
                       'preview': 'preview.md', 'criteria': ['booking']}],
                       'scope': ['specs/*', 'docs/*', 'src/*', 'tests/*'],
                       'criteria': [{'id': 'booking', 'description': '予約規則', 'checks': ['sdd-ir:booking']}]}
        self.f.save_config()
        self.f.save_plan()
        self.f.approve = lambda: self.f.cli('record-approval', '--change', 'retention', '--evidence', 'test-user approved the displayed candidate')

    def test_approval_establishes_source_and_generated_outputs_before_implementation(self):
        self.f.prepare()
        self.f.approve()
        self.assertEqual(json.loads((self.f.root / 'specs/booking.json').read_text()), self.draft)
        self.assertEqual(spec_artifacts.check(self.f.root, self.draft, 'docs/booking.md'), [])
        result = self.f.cli('verify', '--change', 'retention', '--run')
        self.assertTrue(result['passed'])
        self.assertIn('sdd-ir:booking', [r['name'] for r in result['results']])
        request = self.f.cli('request-review', '--change', 'retention')['review_request']
        self.assertIn('specs/booking.json', request['inputs'])
        self.assertNotIn('docs/booking.md', request['inputs'])
        self.assertNotIn('preview.md', request['inputs'])
        self.assertNotIn('docs/booking.md', request['evidence_files'])
        self.assertNotIn('preview.md', request['evidence_files'])

    def test_preview_changes_cannot_be_approved_as_the_original_meaning(self):
        self.f.prepare()
        self.f.put('preview.md', 'Different user-facing statement')
        self.f.cli('record-approval', '--change', 'retention', '--evidence', 'human approval', expected=1)
        self.assertEqual(json.loads((self.f.root / 'specs/booking.json').read_text()), self.spec)

    def test_missing_generated_output_scope_rejects_before_any_write(self):
        self.f.plan['scope'] = ['specs/*', 'src/*']
        self.f.save_plan()
        self.f.cli('prepare', '--change', 'retention', '--proposal', 'proposal.md', '--plan', 'plan.json', expected=1)
        self.assertFalse((self.f.root / 'docs/booking.md').exists())

    def test_completion_rechecks_ignored_generated_artifacts(self):
        self.f.put('.gitignore', 'docs/booking.md\n')
        self.f.prepare(); self.f.approve()
        self.f.cli('verify', '--change', 'retention', '--run')
        self.f.cli('record-review', '--change', 'retention', '--evidence', 'test reviewer checked exact inputs')
        self.f.cli('complete', '--change', 'retention', '--evidence', 'test closure')
        self.assertTrue(self.f.cli('status', '--change', 'retention')['completion_current'])
        self.f.put('docs/booking.md', 'changed after completion\n')
        self.assertFalse(self.f.cli('status', '--change', 'retention')['completion_current'])

    def test_markdown_tampering_block_verification(self):
        self.f.prepare(); self.f.approve()
        for path in ('docs/booking.md',):
            original = (self.f.root / path).read_bytes()
            self.f.put(path, 'changed')
            result = self.f.cli('verify', '--change', 'retention', '--run', expected=1)
            self.assertIn('generated', json.dumps(result).lower())
            (self.f.root / path).write_bytes(original)

    def test_incorrect_application_adapter_fails_even_when_markdown_is_current(self):
        self.f.put('src/adapter.py', 'import json,sys\nv=json.load(sys.stdin)\nprint(json.dumps({"results":{"capacity":True,"accept":False,"next-state":"pending"}}))\n')
        self.f.prepare(); self.f.approve()
        result = self.f.cli('verify', '--change', 'retention', '--run', expected=1)
        self.assertFalse(result['passed'])

    def test_case_expectations_are_bound_to_approval_and_generated_files_cannot_be_repaired(self):
        self.f.prepare(); self.f.approve()
        _, _, allowed = pipeline.load_context(self.f.root.resolve(), 'retention')
        for name in ('src/adapter.py', 'docs/booking.md', 'tests/cases.json'):
            self.assertNotIn(name, allowed)
        original_adapter = (self.f.root / 'src/adapter.py').read_bytes()
        self.f.put('src/adapter.py', 'print("{}")\n')
        self.assertFalse(self.f.cli('status', '--change', 'retention')['approval_current'])
        (self.f.root / 'src/adapter.py').write_bytes(original_adapter)
        self.assertTrue(self.f.cli('status', '--change', 'retention')['approval_current'])
        self.f.put('tests/cases.json', '[]')
        self.assertFalse(self.f.cli('status', '--change', 'retention')['approval_current'])

    def test_output_cannot_alias_canonical_document_or_adapter(self):
        self.f.config['documents'].append({'id': 'generated', 'path': 'docs/booking.md', 'kind': 'behavior',
                                          'depends_on': [], 'code': [], 'tests': []})
        self.f.put('docs/booking.md', 'old generated projection')
        self.f.save_config()
        self.f.cli('validate', expected=1)

    def test_review_only_requirement_cannot_be_counted_as_verified(self):
        self.draft['rules'].append({'id': 'manual', 'kind': 'review', 'title': '追加確認',
                                   'description': '外部システムの確認', 'depends_on': []})
        self.f.put('draft.json', json.dumps(self.draft))
        (self.f.root / 'preview.md').write_bytes(spec_artifacts.render(self.draft)['markdown'].encode('utf-8'))
        prepared = self.f.cli('prepare', '--change', 'retention', '--proposal', 'proposal.md', '--plan', 'plan.json')
        self.f.plan['documents'][0]['accepted_spec_changes'] = [
            {'change_id': c['change_id'], 'reason': 'fixture: approved additional manual requirement'}
            for c in prepared['spec_changes']['booking']]
        self.f.save_plan()
        self.f.approve()
        self.f.cli('verify', '--change', 'retention', '--run', expected=1)

    def test_concurrent_source_or_output_change_is_not_overwritten_on_approval(self):
        for index, target in enumerate(('specs/booking.json', 'docs/booking.md',)):
            with self.subTest(target=target):
                # Each case has an independent prepare baseline.
                change = 'concurrent-' + str(index)
                self.f.cli('prepare', '--change', change, '--proposal', 'proposal.md', '--plan', 'plan.json')
                original = (self.f.root / target).read_bytes() if (self.f.root / target).exists() else None
                edited = json.dumps({**self.spec, 'title': 'Other chat'}).encode() if target.endswith('.json') else b'other chat work\n'
                self.f.put(target, edited.decode())
                current = (self.f.root / target).read_bytes()
                self.f.cli('record-approval', '--change', change, '--evidence', 'approve candidate', expected=1)
                self.assertEqual((self.f.root / target).read_bytes(), current)
                if original is None:
                    (self.f.root / target).unlink()
                else:
                    (self.f.root / target).write_bytes(original)

    def test_sequential_policy_update_regenerates_markdown_and_preserves_old_case(self):
        self.f.prepare(); self.f.approve()
        self.f.cli('verify', '--change', 'retention', '--run')
        self.f.cli('record-review', '--change', 'retention', '--evidence', 'fixture reviewer checked mapping')
        self.f.cli('complete', '--change', 'retention', '--evidence', 'fixture complete')
        previous_view = (self.f.root / 'docs/booking.md').read_bytes()
        # Change acceptance at exact capacity; preserve the existing below-capacity case separately.
        draft = copy.deepcopy(self.draft)
        draft['rules'][0]['assert']['op'] = 'gt'
        self.f.put('draft.json', json.dumps(draft))
        (self.f.root / 'preview.md').write_bytes(spec_artifacts.render(draft)['markdown'].encode('utf-8'))
        self.f.put('tests/cases.json', json.dumps([
            {'inputs': {'seats': 2, 'requested': 2, 'state': 'pending', 'event': 'confirm'},
             'expected': {'capacity': False, 'accept': False, 'next-state': 'pending'}},
            {'inputs': {'seats': 3, 'requested': 2, 'state': 'pending', 'event': 'confirm'},
             'expected': {'capacity': True, 'accept': True, 'next-state': 'confirmed'}}]))
        prepared = self.f.cli('prepare', '--change', 'next', '--proposal', 'proposal.md', '--plan', 'plan.json')
        self.f.plan['documents'][0]['accepted_spec_changes'] = [
            {'change_id': item['change_id'], 'reason': 'fixture: human approved equality-policy change'}
            for item in prepared['spec_changes']['booking']]
        self.f.save_plan()
        self.f.cli('record-approval', '--change', 'next', '--evidence', 'test-user approved exact-capacity delta')
        self.assertNotEqual((self.f.root / 'docs/booking.md').read_bytes(), previous_view)
        failed = self.f.cli('verify', '--change', 'next', '--run', expected=1)
        self.assertFalse(failed['passed'])
        self.f.put('src/booking_service.py', 'def can_book(seats, requested): return seats > requested\n')
        self.assertTrue(self.f.cli('verify', '--change', 'next', '--run')['passed'])

    def test_constraint_deletion_requires_exact_delta_before_any_write(self):
        del self.draft['inputs']['requested']['minimum']
        self.f.put('draft.json', json.dumps(self.draft))
        (self.f.root / 'preview.md').write_bytes(spec_artifacts.render(self.draft)['markdown'].encode('utf-8'))
        prepared = self.f.cli('prepare', '--change', 'retention', '--proposal', 'proposal.md', '--plan', 'plan.json')
        result = self.f.cli('record-approval', '--change', 'retention', '--evidence', 'generic approval', expected=1)
        self.assertIn('Unacknowledged', result['error'])
        self.assertEqual(json.loads((self.f.root / 'specs/booking.json').read_text()), self.spec)
        self.assertFalse((self.f.root / 'docs/booking.md').exists())
        self.f.plan['documents'][0]['accepted_spec_changes'] = [
            {'change_id': c['change_id'], 'reason': 'fixture: explicitly authorized contract removal'}
            for c in prepared['spec_changes']['booking']]
        self.f.save_plan()
        self.f.approve()
        self.assertTrue(self.f.cli('status', '--change', 'retention')['approval_current'])
        self.assertTrue(self.f.cli('verify', '--change', 'retention', '--run')['passed'])
        # Reapproval must keep the original baseline rather than hiding the loss.
        self.f.plan['documents'][0]['accepted_spec_changes'] = []
        self.f.save_plan()
        self.f.cli('record-approval', '--change', 'retention', '--evidence', 'generic reapproval', expected=1)

    def test_knowledge_loss_and_detachment_require_explicit_scope(self):
        from test_project_context import knowledge_spec
        for index, mode in enumerate(('remove', 'detach', 'reason', 'pin')):
            original = knowledge_spec()
            if mode == 'pin':
                import hashlib
                self.f.put('evidence.txt', 'approved fixture')
                original['knowledge']['sources'][0].update(path='evidence.txt', sha256=hashlib.sha256(b'approved fixture').hexdigest())
            candidate = copy.deepcopy(original)
            if mode == 'remove':
                del candidate['knowledge']
                candidate['rules'][0].pop('source_refs')
            elif mode == 'detach':
                candidate['knowledge']['concepts'][0]['inputs'] = []
            elif mode == 'reason':
                del candidate['knowledge']['decisions'][0]['rationale']
            else:
                candidate['knowledge']['sources'][0].pop('path')
                candidate['knowledge']['sources'][0].pop('sha256')
            self.f.put('specs/booking.json', json.dumps(original))
            self.f.put('draft.json', json.dumps(candidate))
            (self.f.root / 'preview.md').write_bytes(spec_artifacts.render(candidate)['markdown'].encode('utf-8'))
            change = 'loss-' + str(index)
            prepared = self.f.cli('prepare', '--change', change, '--proposal', 'proposal.md', '--plan', 'plan.json')
            self.assertTrue(prepared['pending_spec_changes']['booking'])
            self.f.cli('record-approval', '--change', change, '--evidence', 'generic approval', expected=1)
            self.assertEqual(json.loads((self.f.root / 'specs/booking.json').read_text()), original)


    def test_review_request_includes_generated_views_verification_without_leaking_markdown_body(self):
        import sdd
        self.f.prepare()
        self.f.approve()
        self.f.cli('verify', '--change', 'retention', '--run')
        req = self.f.cli('request-review', '--change', 'retention')['review_request']
        self.assertIn('docs/booking.md', req['human_only_paths'])
        self.assertNotIn('docs/booking.md', req['inputs'])
        views = req['generated_views_verification']
        self.assertEqual(len(views), 1)
        row = views[0]
        self.assertEqual(row['id'], 'booking')
        self.assertEqual(row['markdown'], 'docs/booking.md')
        self.assertEqual(set(row), {'id', 'source', 'source_sha256', 'tool_sha256', 'markdown',
                                    'markdown_sha256', 'current', 'mismatches'})
        self.assertTrue(row['current'])
        self.assertEqual(row['mismatches'], [])
        self.assertEqual(row['markdown_sha256'], sdd.digest(self.f.root / 'docs/booking.md'))
        self.assertEqual(row['tool_sha256'], spec_artifacts.tool_hash())


if __name__ == '__main__':
    unittest.main()
