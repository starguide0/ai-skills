import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))


def policy():
    return {'version': 1, 'id': 'booking', 'title': '예약 정책',
            'inputs': {'seats': {'type': 'integer', 'minimum': 0, 'unit': 'seat'},
                       'requested': {'type': 'integer', 'minimum': 1, 'unit': 'seat'},
                       'state': {'type': 'string', 'enum': ['pending', 'confirmed']},
                       'event': {'type': 'string', 'enum': ['confirm', 'wait']}},
            'rules': [
                {'id': 'capacity', 'title': '예약 가능 인원', 'kind': 'constraint', 'depends_on': [],
                 'assert': {'op': 'gte', 'args': [{'input': 'seats'}, {'input': 'requested'}]}},
                {'id': 'accept', 'title': '예약 수락', 'kind': 'decision', 'depends_on': ['capacity'],
                 'output': {'type': 'boolean'}, 'hit_policy': 'unique',
                 'cases': [{'id': 'available', 'when': {'rule': 'capacity'}, 'then': True}],
                 'otherwise': False},
                {'id': 'next-state', 'title': '예약 상태', 'kind': 'transition', 'depends_on': ['accept'],
                 'state': {'input': 'state'}, 'event': {'input': 'event'},
                 'output': {'type': 'string', 'enum': ['pending', 'confirmed']},
                 'cases': [{'id': 'confirm', 'from': 'pending', 'event': 'confirm',
                            'when': {'rule': 'accept'}, 'to': 'confirmed'}], 'on_unmatched': 'stay'}]}


class SpecificationTests(unittest.TestCase):
    def setUp(self):
        try:
            import spec_ir
        except ImportError:
            self.fail('Executable specification validator/evaluator has not been implemented')
        self.ir = spec_ir
        self.spec = policy()
        self.inputs = {'seats': 3, 'requested': 2, 'state': 'pending', 'event': 'confirm'}

    def test_fixed_expected_results_and_boundaries(self):
        self.assertEqual(self.ir.evaluate(self.spec, self.inputs),
                         {'results': {'capacity': True, 'accept': True, 'next-state': 'confirmed'},
                          'constraints_passed': True, 'unverified': []})
        self.inputs['requested'] = 4
        out = self.ir.evaluate(self.spec, self.inputs)
        self.assertEqual(out['results'], {'capacity': False, 'accept': False, 'next-state': 'pending'})
        self.assertFalse(out['constraints_passed'])

    def test_dependencies_ordered_without_relying_on_array_order(self):
        self.spec['rules'].reverse()
        self.assertEqual(self.ir.evaluate(self.spec, self.inputs)['results']['next-state'], 'confirmed')

    def test_invalid_grammar_types_and_references(self):
        mutations = [
            lambda s: s.update(version=True),
            lambda s: s.update(unknown='policy hidden here'),
            lambda s: s['rules'][0].update(assertion=True),
            lambda s: s['rules'][0].update(depends_on=['accept']),
            lambda s: s['rules'][1].update(depends_on=[]),
            lambda s: s['rules'][0].update(**{'assert': {'op': 'eval', 'args': ['1']}}),
            lambda s: s['rules'][1]['cases'][0].update(when=1),
            lambda s: s['inputs']['seats'].update(type='number'),
            lambda s: s['rules'][1].update(otherwise=1),
            lambda s: s['rules'][0].update(**{'assert': {'input': 'missing'}}),
            lambda s: s['rules'][2]['cases'][0].update(to='deleted'),
        ]
        for mutate in mutations:
            spec = copy.deepcopy(self.spec)
            mutate(spec)
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.ir.validate(spec)

    def test_strict_runtime_inputs(self):
        for field, value in [('seats', True), ('seats', 1.0), ('seats', -1),
                             ('state', 'deleted'), ('event', None)]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.ir.evaluate(self.spec, {**self.inputs, field: value})
        with self.assertRaises(ValueError):
            self.ir.evaluate(self.spec, {**self.inputs, 'extra': 1})
        with self.assertRaises(ValueError):
            self.ir.evaluate(self.spec, {'seats': 1})

    def test_unique_decision_overlap_is_error_not_first_match(self):
        self.spec['rules'][1]['cases'].append({'id': 'overlap', 'when': True, 'then': False})
        with self.assertRaisesRegex(ValueError, 'multiple|overlap'):
            self.ir.evaluate(self.spec, self.inputs)
        self.spec['rules'][1]['hit_policy'] = 'first'
        self.assertTrue(self.ir.evaluate(self.spec, self.inputs)['results']['accept'])

    def test_transition_reject_and_ambiguous_match(self):
        rule = self.spec['rules'][2]
        rule['on_unmatched'] = 'reject'
        with self.assertRaisesRegex(ValueError, 'unmatched'):
            self.ir.evaluate(self.spec, {**self.inputs, 'event': 'wait'})
        rule['cases'].append({**rule['cases'][0], 'id': 'duplicate'})
        with self.assertRaisesRegex(ValueError, 'multiple|overlap'):
            self.ir.evaluate(self.spec, self.inputs)

    def test_explicit_review_rules_are_not_mechanical_success(self):
        self.spec['rules'].append({'id': 'accessibility', 'kind': 'review', 'title': '접근성',
                                   'depends_on': [], 'description': '키보드 접근성 검토'})
        result = self.ir.evaluate(self.spec, self.inputs)
        self.assertEqual(result['unverified'], ['accessibility'])
        self.assertNotIn('accessibility', result['results'])

    def test_integer_units_and_rounding(self):
        spec = {'version': 1, 'id': 'fee', 'title': '수수료',
                'inputs': {'amount': {'type': 'integer', 'unit': 'minor', 'minimum': 0}},
                'rules': [{'id': 'fee', 'kind': 'decision', 'title': '수수료', 'depends_on': [],
                           'output': {'type': 'integer', 'unit': 'minor', 'minimum': 0},
                           'hit_policy': 'unique', 'cases': [],
                           'otherwise': {'op': 'floor_divide', 'args': [
                               {'op': 'multiply', 'args': [{'input': 'amount'}, 3]}, 100]}}]}
        self.assertEqual(self.ir.evaluate(spec, {'amount': 199})['results']['fee'], 5)
        spec['rules'][0]['otherwise'] = {'op': 'add', 'args': [{'input': 'amount'}, 3]}
        with self.assertRaisesRegex(ValueError, 'unit'):
            self.ir.validate(spec)

    def test_output_constraints_are_checked_and_short_circuit_preserved(self):
        rule = self.spec['rules'][1]
        rule['output'] = {'type': 'integer', 'minimum': 0}
        rule['cases'][0]['then'] = -1
        rule['otherwise'] = 0
        self.spec['rules'].pop()
        with self.assertRaisesRegex(ValueError, 'minimum'):
            self.ir.evaluate(self.spec, self.inputs)
        self.spec = policy()
        self.spec['rules'][0]['assert'] = {'op': 'or', 'args': [True, {'op': 'eq', 'args': [
            {'op': 'floor_divide', 'args': [1, 0]}, 0]}]}
        self.ir.validate(self.spec)
        self.assertTrue(self.ir.evaluate(self.spec, {**self.inputs, 'seats': 0})['results']['capacity'])

    def test_operator_meanings_against_fixed_expectations(self):
        vectors = [
            ('eq', [3, 3], True), ('ne', [3, 4], True), ('lt', [3, 4], True),
            ('lte', [3, 3], True), ('gt', [4, 3], True), ('gte', [3, 3], True),
            ('add', [3, 4], 7), ('subtract', [3, 4], -1), ('multiply', [3, 4], 12),
            ('floor_divide', [-7, 3], -3), ('and', [True, False], False),
            ('or', [False, True], True), ('not', [False], True), ('if', [False, 8, 9], 9)]
        import spec_artifacts
        for op, args, expected in vectors:
            with self.subTest(op=op):
                spec = {'version': 1, 'id': 'operator', 'title': op, 'inputs': {}, 'rules': [
                    {'id': 'result', 'kind': 'decision', 'title': op, 'depends_on': [],
                     'output': {'type': 'boolean' if type(expected) is bool else 'integer'},
                     'hit_policy': 'unique', 'cases': [], 'otherwise': {'op': op, 'args': args}}]}
                self.assertEqual(self.ir.evaluate(spec, {})['results']['result'], expected)
                namespace = {}
                exec(compile(spec_artifacts.render(spec)['python'], '<operator>', 'exec'), namespace)
                self.assertEqual(namespace['evaluate']({})['results']['result'], expected)

    def test_duplicate_json_keys_and_nonfinite_values_are_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'input.json'
            for data in ('{"a": 1, "a": 2}', '{"a": NaN}', '{"a": Infinity}'):
                path.write_text(data)
                with self.subTest(data=data), self.assertRaises(ValueError):
                    self.ir.read_data(path)


if __name__ == '__main__':
    unittest.main()
