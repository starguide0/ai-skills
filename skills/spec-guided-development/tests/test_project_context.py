import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_spec_ir import policy

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))


def knowledge_spec():
    spec = policy()
    spec['knowledge'] = {
        'sources': [{'id': 'approved-request', 'kind': 'approval', 'reference': 'fixture:request-1',
                     'summary': 'Approved illustrative capacity rule'}],
        'concepts': [{'id': 'available-capacity', 'title': 'Available capacity', 'status': 'confirmed',
                      'meaning': 'Seats available for a new reservation, not historical total seats',
                      'inputs': ['seats', 'requested'], 'source_refs': ['approved-request']}],
        'decisions': [{'id': 'capacity-boundary', 'status': 'accepted',
                       'statement': 'Accept a request equal to the remaining capacity',
                       'rationale': 'Every available seat may be reserved',
                       'applies_to': ['rule:capacity'], 'source_refs': ['approved-request']}],
        'open_questions': []}
    spec['rules'][0]['source_refs'] = ['approved-request']
    return spec


class ProjectContextTests(unittest.TestCase):
    def setUp(self):
        try:
            import project_context
        except ImportError:
            self.fail('Structured project context and provenance query are not implemented')
        import spec_ir
        self.context, self.ir = project_context, spec_ir
        self.spec = knowledge_spec()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_rule_query_traces_meaning_decision_and_source_without_markdown(self):
        self.ir.validate(self.spec)
        packet = self.context.query(self.spec, 'rule:accept', self.root)
        self.assertEqual({r['id'] for r in packet['rules']}, {'accept', 'capacity'})
        self.assertEqual(packet['concepts'][0]['id'], 'available-capacity')
        self.assertEqual(packet['decisions']['accepted'][0]['id'], 'capacity-boundary')
        self.assertEqual(packet['rationale_status'], 'recorded_unverified')
        self.assertEqual(packet['sources'][0]['evidence_status'], 'declared')
        self.assertTrue(all(c['pointer'].startswith('#/') for c in packet['citations']))
        self.assertNotIn('markdown', packet)

    def test_missing_reason_is_not_reconstructed_from_code_or_statement(self):
        del self.spec['knowledge']['decisions'][0]['rationale']
        packet = self.context.query(self.spec, 'rule:accept', self.root)
        self.assertEqual(packet['rationale_status'], 'unrecorded')
        self.assertIn('decision:capacity-boundary:rationale', packet['unknowns'])
        self.assertEqual(packet['decisions']['accepted'][0]['statement'],
                         'Accept a request equal to the remaining capacity')

    def test_observed_code_cannot_be_the_only_basis_of_an_accepted_business_decision(self):
        self.spec['knowledge']['sources'][0]['kind'] = 'observation'
        with self.assertRaises(ValueError):
            self.ir.validate(self.spec)

    def test_unresolved_meaning_blocks_consuming_rules_but_not_unrelated_context(self):
        concept = self.spec['knowledge']['concepts'][0]
        concept['status'] = 'unresolved'
        blockers = self.context.blockers(self.spec, self.root)
        self.assertTrue(any('rule:next-state' in item['affected_rules'] for item in blockers))
        for target in ('concept:available-capacity', 'input:seats'):
            packet = self.context.query(self.spec, target, self.root)
            self.assertFalse(packet['ready_for_implementation'])
            self.assertIn('rule:next-state', packet['affected_rules'])
        concept['inputs'] = []
        self.assertEqual(self.context.blockers(self.spec, self.root), [])

    def test_open_question_and_reverse_impact_follow_declared_connections(self):
        self.spec['knowledge']['open_questions'] = [{
            'id': 'boundary', 'question': 'Must one seat remain unused?',
            'affects': ['rule:capacity'], 'impact': 'Changes whether equal-capacity requests are accepted',
            'options': [{'id': 'all', 'label': 'Use all seats', 'consequence': 'Equality is accepted'},
                        {'id': 'reserve', 'label': 'Keep one seat', 'consequence': 'Equality is rejected'}]}]
        affected = self.context.impact(self.spec, ['rule:capacity'])
        self.assertEqual(set(affected['affected_rules']), {'rule:capacity', 'rule:accept', 'rule:next-state'})
        packet = self.context.query(self.spec, 'rule:next-state', self.root)
        self.assertEqual(packet['open_questions'][0]['id'], 'boundary')
        self.assertFalse(packet['ready_for_implementation'])

    def test_evidence_file_freshness_and_exact_excerpt_are_checked(self):
        raw = b'User approved the capacity boundary.\n'
        (self.root / 'approval.txt').write_bytes(raw)
        source = self.spec['knowledge']['sources'][0]
        source.update(path='approval.txt', sha256=hashlib.sha256(raw).hexdigest(),
                      excerpt='User approved the capacity boundary.')
        packet = self.context.query(self.spec, 'rule:accept', self.root)
        self.assertEqual(packet['rationale_status'], 'recorded')
        self.assertTrue(packet['ready_for_implementation'])
        (self.root / 'approval.txt').write_bytes(b'User rejected it.\n')
        self.assertFalse(self.context.query(self.spec, 'rule:accept', self.root)['ready_for_implementation'])
        self.assertTrue(self.context.blockers(self.spec, self.root))
        source['path'] = '../outside.txt'
        with self.assertRaises(ValueError):
            self.ir.validate(self.spec)

    def test_invalid_links_cycles_and_statuses_are_rejected(self):
        changes = [
            lambda s: s['knowledge']['concepts'][0].update(inputs=['unknown']),
            lambda s: s['knowledge']['decisions'][0].update(applies_to=['rule:unknown']),
            lambda s: s['knowledge']['decisions'][0].update(source_refs=['missing']),
            lambda s: s['knowledge']['decisions'][0].update(supersedes=['capacity-boundary']),
            lambda s: s['rules'][0].update(concept_refs=['missing']),
            lambda s: s['knowledge'].update(untyped='hidden policy'),
        ]
        for change in changes:
            spec = copy.deepcopy(self.spec)
            change(spec)
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.ir.validate(spec)

    def test_superseded_decision_is_history_not_current_policy(self):
        old = copy.deepcopy(self.spec['knowledge']['decisions'][0])
        old.update(id='old-boundary', status='superseded', statement='Keep one seat unused', rationale='Old reason')
        self.spec['knowledge']['decisions'].append(old)
        self.spec['knowledge']['decisions'][0]['supersedes'] = ['old-boundary']
        packet = self.context.query(self.spec, 'rule:accept', self.root)
        self.assertEqual([d['id'] for d in packet['decisions']['accepted']], ['capacity-boundary'])
        self.assertEqual([d['id'] for d in packet['decisions']['superseded']], ['old-boundary'])

    def test_unrecorded_knowledge_is_reported_without_inventing_records(self):
        spec = policy()
        packet = self.context.query(spec, 'rule:accept', self.root)
        self.assertEqual(packet['knowledge_status'], 'unrecorded')
        self.assertEqual(packet['decisions']['accepted'], [])
        self.assertEqual(packet['rationale_status'], 'unrecorded')

    def test_context_cli_is_usable_by_a_new_session(self):
        (self.root / 'spec.json').write_text(json.dumps(self.spec), encoding='utf-8')
        proc = subprocess.run([sys.executable, str(SCRIPTS/'spec_tool.py'), '--root', str(self.root),
                               'context', '--spec', 'spec.json', '--target', 'rule:accept'],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['decisions']['accepted'][0]['id'], 'capacity-boundary')

    def test_answer_check_rejects_packet_local_citations_and_invented_reasons(self):
        packet = self.context.query(self.spec, 'rule:capacity', self.root)
        answer = {'target': packet['target'], 'spec_sha256': packet['spec_sha256'],
                  'answer': 'Recorded reason', 'rule_ids': ['capacity'], 'decision_ids': ['capacity-boundary'],
                  'source_ids': ['approved-request'], 'rationale': 'Every available seat may be reserved',
                  'unknown': False, 'evidence_status': 'declared', 'can_implement': True,
                  'citations': ['#/rules/0', '#/knowledge/decisions/0', '#/knowledge/sources/0']}
        self.assertTrue(self.context.check_answer(self.spec, packet, answer)['valid'])

        bad = {**answer, 'citations': ['#/decisions/accepted/0/rationale']}
        self.assertFalse(self.context.check_answer(self.spec, packet, bad)['valid'])
        self.assertFalse(self.context.check_answer(self.spec, packet, {**answer, 'rationale': 'Maximize revenue'})['valid'])
        self.assertFalse(self.context.check_answer(self.spec, packet, {**answer, 'evidence_status': 'current'})['valid'])
        self.assertFalse(self.context.check_answer(self.spec, packet, {**answer, 'unknown': True, 'rationale': None})['valid'])
        del self.spec['knowledge']['decisions'][0]['rationale']
        packet = self.context.query(self.spec, 'rule:capacity', self.root)
        answer.update(spec_sha256=packet['spec_sha256'], unknown=True, rationale=None)
        self.assertTrue(self.context.check_answer(self.spec, packet, answer)['valid'])

    def test_concept_answer_schema_and_checker_share_citable_ids(self):
        self.spec['knowledge']['decisions'][0]['applies_to'].append('concept:available-capacity')
        packet=self.context.query(self.spec,'concept:available-capacity',self.root)
        self.assertEqual(packet['rules'],[])
        self.assertTrue(packet['affected_rules'])
        contract=packet['answer_contract']
        self.assertEqual(contract['allowed_references']['rule_ids'],[])
        self.assertEqual(contract['schema']['properties']['rule_ids']['maxItems'],0)
        self.assertEqual(contract['schema']['properties']['decision_ids']['items']['enum'],['capacity-boundary'])
        answer={'target':packet['target'],'spec_sha256':packet['spec_sha256'],
                'answer':'Recorded reason','rule_ids':[], 'decision_ids':['capacity-boundary'],
                'source_ids':['approved-request'],'rationale':'Every available seat may be reserved',
                'unknown':False,'evidence_status':'declared','can_implement':True,
                'citations':['#/knowledge/concepts/0','#/knowledge/decisions/0','#/knowledge/sources/0']}
        self.assertTrue(self.context.check_answer(self.spec,packet,answer)['valid'])
        bad={**answer,'rule_ids':['capacity']}
        checked=self.context.check_answer(self.spec,packet,bad)
        self.assertFalse(checked['valid'])
        self.assertIn('allowed=[]',' '.join(checked['errors']))

    def test_rule_answer_schema_tracks_current_scope_and_accepted_decisions(self):
        packet=self.context.query(self.spec,'rule:capacity',self.root)
        contract=packet['answer_contract']
        self.assertEqual(contract['schema']['properties']['rule_ids']['items']['enum'],['capacity'])
        self.assertEqual(contract['allowed_references']['rule_ids'],['capacity'])
        self.spec['knowledge']['decisions'][0]['status']='superseded'
        updated=self.context.query(self.spec,'rule:capacity',self.root)
        self.assertEqual(updated['answer_contract']['allowed_references']['decision_ids'],[])
        self.assertEqual(updated['answer_contract']['schema']['properties']['decision_ids']['maxItems'],0)



if __name__ == '__main__':
    unittest.main()
