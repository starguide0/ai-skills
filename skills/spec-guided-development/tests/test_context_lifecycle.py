import hashlib
import json
import unittest

import test_structured_sdd
import spec_artifacts
from test_project_context import knowledge_spec


class ContextLifecycleTests(unittest.TestCase):
    def setUp(self):
        fixture = test_structured_sdd.StructuredWorkflowTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.f = fixture.f
        self.spec = knowledge_spec()
        raw = b'Fixture user approved the stated capacity rule.\n'
        self.f.put('evidence/approval.txt', raw.decode())
        actual = (self.f.root/'evidence/approval.txt').read_bytes()
        self.spec['knowledge']['sources'][0].update(path='evidence/approval.txt', sha256=hashlib.sha256(actual).hexdigest())
        self.save_draft()

    def save_draft(self):
        self.f.put('draft.json', json.dumps(self.spec))
        (self.f.root/'preview.md').write_bytes(spec_artifacts.render(self.spec)['markdown'].encode('utf-8'))

    def prepare_approved_fixture_scope(self):
        # Explicit fixture consent for newly introduced knowledge, never production auto-approval.
        result = self.f.cli('prepare', '--change', 'retention', '--proposal', 'proposal.md', '--plan', 'plan.json')
        self.f.plan['documents'][0]['accepted_spec_changes'] = [
            {'change_id': c['change_id'], 'reason': 'fixture: approved new knowledge and its stated provenance'}
            for c in result['spec_changes']['booking']]
        self.f.save_plan()

    def test_new_knowledge_is_bound_before_and_after_establishment(self):
        self.prepare_approved_fixture_scope(); self.f.approve()
        self.assertTrue(self.f.cli('status', '--change', 'retention')['approval_current'])
        self.f.cli('verify', '--change', 'retention', '--run')
        request = self.f.cli('request-review', '--change', 'retention')['review_request']
        self.assertIn('booking', request['project_context'])
        self.assertEqual(request['project_context']['booking']['rationale_status'], 'recorded')
        self.assertIn('evidence/approval.txt', request['inputs'])
        self.f.put('evidence/approval.txt', 'Different approval scope')
        self.assertFalse(self.f.cli('status', '--change', 'retention')['approval_current'])

    def test_explicit_unresolved_policy_stops_approval_before_writes(self):
        self.spec['knowledge']['open_questions'] = [{
            'id': 'boundary', 'question': 'Which boundary is intended?',
            'affects': ['rule:capacity'], 'impact': 'Changes accepted reservations'}]
        self.save_draft()
        original = (self.f.root/'specs/booking.json').read_bytes()
        self.prepare_approved_fixture_scope()
        result = self.f.cli('record-approval', '--change', 'retention', '--evidence', 'cannot approve unresolved policy', expected=1)
        self.assertIn('Unresolved', result['error'])
        self.assertEqual((self.f.root/'specs/booking.json').read_bytes(), original)

    def test_missing_rationale_stays_unknown_without_forcing_a_new_policy(self):
        del self.spec['knowledge']['decisions'][0]['rationale']
        self.save_draft()
        self.prepare_approved_fixture_scope(); self.f.approve()
        self.assertTrue(self.f.cli('verify', '--change', 'retention', '--run')['passed'])


if __name__ == '__main__':
    unittest.main()
