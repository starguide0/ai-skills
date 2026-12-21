import copy
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from test_project_context import knowledge_spec
import spec_ir


class PreservationTests(unittest.TestCase):
    def test_dangling_source_without_knowledge_is_rejected(self):
        spec = knowledge_spec()
        del spec['knowledge']
        with self.assertRaises(ValueError):
            spec_ir.validate(spec)

    def test_every_existing_obligation_loss_has_a_stable_exact_change(self):
        import spec_changes
        original = knowledge_spec()
        mutations = [lambda s: s.pop('knowledge'),
                     lambda s: s['knowledge']['decisions'][0].pop('rationale'),
                     lambda s: s['knowledge']['concepts'][0].update(inputs=[]),
                     lambda s: s['inputs']['requested'].pop('minimum')]
        for mutate in mutations:
            candidate = copy.deepcopy(original)
            mutate(candidate)
            changes = spec_changes.compare(original, candidate)
            self.assertTrue(changes)
            self.assertEqual(changes, spec_changes.compare(original, candidate))
            with self.assertRaises(ValueError):
                spec_changes.authorize(changes, [], required=True)
            acknowledgements = [{'change_id': c['change_id'], 'reason': 'fixture: explicitly approved change'} for c in changes]
            self.assertEqual(spec_changes.authorize(changes, acknowledgements, required=True), [])
            candidate['inputs']['requested']['description'] = 'additional meaning change'
            with self.assertRaises(ValueError):
                spec_changes.authorize(spec_changes.compare(original, candidate), acknowledgements, required=True)

    def test_rule_order_and_display_title_do_not_change_the_contract(self):
        import spec_changes
        original = knowledge_spec()
        candidate = copy.deepcopy(original)
        candidate['rules'].reverse()
        candidate['title'] = 'Display title'
        self.assertEqual(spec_changes.compare(original, candidate), [])

    def test_ordered_decision_cases_cannot_be_reordered_silently(self):
        import spec_changes
        before = {'rules': [{'id': 'choice', 'cases': [
            {'id': 'one', 'when': True, 'then': 1},
            {'id': 'two', 'when': True, 'then': 2}]}]}
        after = copy.deepcopy(before)
        after['rules'][0]['cases'].reverse()
        self.assertTrue(spec_changes.compare(before, after))

    def test_unordered_enum_and_reference_lists_do_not_require_new_scope(self):
        import spec_changes
        original = knowledge_spec()
        original['inputs']['state']['enum'] = ['pending', 'confirmed']
        original['knowledge']['concepts'][0]['inputs'] = ['seats', 'requested']
        candidate = copy.deepcopy(original)
        candidate['inputs']['state']['enum'].reverse()
        candidate['knowledge']['concepts'][0]['inputs'].reverse()
        self.assertEqual(spec_changes.compare(original, candidate), [])


if __name__ == '__main__':
    unittest.main()
