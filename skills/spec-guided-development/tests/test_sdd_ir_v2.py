"""Language, application wire format and approval integration for sdd-ir/2."""
import copy
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import project_context
import spec_artifacts
import spec_changes
import spec_ir
import spec_tdd
from spec_runtime import check_inputs, check_value

INT = {'type': 'integer'}
BOOL = {'type': 'boolean'}
DATE = {'type': 'date'}
DEC = {'type': 'decimal', 'scale': 2}
ARRAY = {'type': 'array', 'items': INT}
X = {'input': 'x'}


def op(name, *args):
    return {'op': name, 'args': list(args)}


def dec(value, scale=2, **fields):
    return {'decimal': value, 'scale': scale, **fields}


def spec(expr, output, **inputs):
    return {'id': 'example', 'version': 2, 'title': 'Example', 'inputs': inputs,
            'rules': [{'id': 'result', 'kind': 'decision', 'title': 'Result', 'depends_on': [],
                       'output': output, 'cases': [], 'otherwise': expr, 'hit_policy': 'first'}]}


def result(expr, output):
    return spec_ir.evaluate(spec(expr, output), {})['results']['result']


class SamplingTests(unittest.TestCase):
    def test_decimal_scale_and_sum_ticks(self):
        price = dict(DEC, minimum='0.00')
        data = spec(op('gte', op('sum', X), dec('10000.00')), BOOL,
                    x=dict(ARRAY, items=price, min_items=1, max_items=5), price=price)
        rows = list(spec_tdd.samples(data, 100, 42))
        for v in ('9999.99', '10000.00', '10000.01'):
            self.assertIn([v], [r['x'] for r in rows])
        self.assertTrue(any(float(r['price']) > 10000 for r in rows[-100:]))
        self.assertTrue(any(float(v) > 10000 for r in rows[-100:] for v in r['x']))

    def test_literal_mix(self):
        item = {'type': 'string'}
        literals = ['giftcard', 'alcohol']
        for unique in (False, True):
            data = spec(op('any_in', X, {'array': literals, 'items': item}), BOOL,
                        x=dict(ARRAY, items=item, min_items=2, max_items=6, unique_items=unique))
            rows = list(spec_tdd.samples(data, 100, 42))[-100:]
            patterns = set()
            for row in rows:
                check_inputs(row, data['inputs'])
                flags = [v in literals for v in row['x']]
                patterns.add((any(flags), all(flags)))
            self.assertEqual(len(patterns), 3)

    def test_relative_dates_derive_and_detect_day_seven(self):
        from unittest.mock import patch
        day = dict(DATE, minimum='2024-01-01', maximum='2026-12-31')
        elapsed = op('days_between', {'input': 'paid_on'}, {'input': 'requested_on'})
        data = spec(0, INT, paid_on=day, requested_on=day, override=dict(INT, nullable=True))
        data['rules'][0]['cases'] = [
            {'id': 'full', 'when': op('or', op('ne', {'input': 'override'}, None),
                                      op('lte', elapsed, 7)), 'then': 2},
            {'id': 'half', 'when': op('lte', elapsed, 14), 'then': 1}]
        goals = spec_tdd.derive(data)['obligations']
        self.assertTrue(all('inputs' in g for g in goals if g['kind'] == 'decision_branch'))
        mutant = copy.deepcopy(data)
        mutant['rules'][0]['cases'][0]['when']['args'][1]['op'] = 'lt'
        with patch.object(spec_tdd.spec_tool, 'observe',
                          side_effect=lambda root, argv, row, timeout: spec_tdd.evaluate(mutant, row)[0]):
            self.assertFalse(spec_tdd.diff_test(None, data, [], 100, 7, 5)['passed'])


class LanguageTests(unittest.TestCase):
    def test_v1_rejects_v2(self):
        for d in [DEC, DATE, ARRAY, dict(INT, nullable=False)]:
            with self.subTest(d=d), self.assertRaises(ValueError):
                spec_ir.validate(dict(spec(1, INT, x=d), version=1))
        for expr in [None, op('is_null', 1), op('coalesce', 1, 2), dec('1'), {'date': '2024-01-01'},
                     {'array': [], 'items': INT}]:
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                spec_ir.validate(dict(spec(op('eq', expr, expr), BOOL), version=1))

    def test_null_propagation(self):
        nullable = dict(INT, nullable=True)
        data = spec(op('if', op('is_null', X), None, X), nullable, x=nullable)
        self.assertEqual(spec_ir.evaluate(data, {'x': None})['results'], {'result': None})
        self.assertEqual(spec_ir.evaluate(data, {'x': 3})['results'], {'result': 3})
        data['rules'][0].update(output=INT, otherwise=op('coalesce', X, 0))
        self.assertEqual(spec_ir.evaluate(data, {'x': None})['results']['result'], 0)
        self.assertTrue(result(op('eq', None, None), BOOL))
        self.assertTrue(result(op('ne', None, 0), BOOL))
        self.assertEqual(result(op('coalesce', None, 2), INT), 2)

    def test_static_rejections(self):
        for d, expr, out in [(INT, op('add', X, 1), INT), (INT, op('lt', X, 2), BOOL),
                             (BOOL, op('if', X, 1, 0), INT), (BOOL, op('not', X), BOOL),
                             (BOOL, op('or', X, False), BOOL), (ARRAY, op('len', X), INT),
                             (DATE, op('add_days', X, 1), DATE), (INT, X, INT),
                             (INT, op('if', True, 1, None), INT), (INT, op('coalesce', X, X), INT),
                             (INT, op('coalesce', X, 'x'), INT), (INT, op('coalesce', 1, 2), INT)]:
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                spec_ir.validate(spec(expr, out, x=dict(d, nullable=True)))

    def test_transition_rejects_nullable(self):
        from test_spec_ir import policy
        for key in ('event', 'state', 'output'):
            data = dict(policy(), version=2)
            (data['rules'][2] if key == 'output' else data['inputs'])[key]['nullable'] = True
            with self.assertRaises(ValueError):
                spec_ir.validate(data)

    def test_decimal_format_and_bounds(self):
        for bad in [0, 1.0, '1e5', 'NaN', ' 1', '+1', '01', '1.', '.1', '0.001', '1\n']:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_value(bad, DEC, 'price')
        self.assertEqual(check_value('-0.0', DEC, 'price'), '0.00')
        self.assertEqual(check_value('12.5', dict(DEC, minimum='9', enum=['12.50']), 'price'), '12.50')
        for d in [dict(DEC, scale=True), dict(DEC, scale=7), dict(DEC, enum=['1', '1.00']),
                  dict(DEC, minimum='10', maximum='2'), dict(DATE, minimum='2025-02-29')]:
            with self.assertRaises(ValueError):
                spec_ir.validate(spec(1, INT, x=d))

    def test_decimal_arithmetic(self):
        a, b = dec('12.5'), dec('2')
        for name, args, expected in [('add', [a, b], '14.50'), ('subtract', [a, b], '10.50'),
                                     ('multiply', [a, 3], '37.50'), ('multiply', [2, b], '4.00'),
                                     ('add', [dec('9' * 40), b], '1' + '0' * 39 + '1.00')]:
            self.assertEqual(result(op(name, *args), DEC), expected)
        self.assertTrue(result(op('gt', a, b), BOOL))
        with self.assertRaisesRegex(ValueError, 'divide_decimal by zero'):
            result(op('divide_decimal', a, dec('0'), 'UP'), DEC)

    def test_rounding(self):
        for mode, expected in [('HALF_UP', '-0.13'), ('HALF_EVEN', '-0.12'), ('UP', '-0.13'), ('DOWN', '-0.12')]:
            self.assertEqual(result(op('divide_decimal', dec('-1'), dec('8'), mode), DEC), expected)
            self.assertEqual(result(op('multiply_decimal', dec('-0.25'), dec('0.5', 1), mode), DEC), expected)
        self.assertEqual(result(op('multiply_decimal', dec('0.1'), dec('0.11'), 'UP'), DEC), '0.02')

    def test_units_and_scales(self):
        a = dec('1', unit='USD')
        self.assertEqual(result(op('divide_decimal', a, a, 'DOWN'), DEC), '1.00')
        self.assertEqual(result(op('multiply', a, 2), dict(DEC, unit='USD')), '2.00')
        for expr in [op('add', a, dec('1')), op('eq', dec('1'), dec('1', 1)),
                     op('divide_decimal', dec('1'), a, 'UP'), op('multiply_decimal', a, a, 'UP'),
                     op('multiply_decimal', dec('1'), dec('2'), 'OTHER'), op('multiply', a, a)]:
            with self.assertRaises(ValueError):
                spec_ir.validate(spec(op('is_null', expr), BOOL))

    def test_calendar(self):
        start, end = {'date': '2024-02-28'}, {'date': '2024-03-01'}
        self.assertTrue(result(op('lt', start, end), BOOL))
        self.assertEqual(result(op('days_between', start, end), INT), 2)
        self.assertEqual(result(op('add_days', end, -1), DATE), '2024-02-29')
        for value in ['2025-02-29', '20240101', '2024-W01-1', '2024-01-01Z']:
            with self.assertRaises(ValueError):
                result({'date': value}, DATE)

    def test_array_aggregates(self):
        a, b = {'array': [3, 1, 3], 'items': INT}, {'array': [3], 'items': INT}
        for name, args, out, expected in [('len', [a], INT, 3), ('sum', [a], INT, 7),
                                          ('min_of', [a], INT, 1), ('max_of', [a], INT, 3),
                                          ('any_in', [a, b], BOOL, True), ('all_in', [a, b], BOOL, False),
                                          ('contains', [a, 1], BOOL, True)]:
            self.assertEqual(result(op(name, *args), out), expected)
        self.assertEqual(result(op('sum', {'array': ['1.2', '3'], 'items': DEC}), DEC), '4.20')
        self.assertEqual(result(op('sum', {'array': [], 'items': DEC}), DEC), '0.00')
        self.assertEqual(result(op('sum', dict(a, array=[])), INT), 0)
        for name in ('min_of', 'max_of'):
            with self.assertRaisesRegex(ValueError, name + ' on empty array'):
                result(op(name, dict(a, array=[])), INT)

    def test_array_validation(self):
        for d in [dict(ARRAY, items=ARRAY), dict(ARRAY, items=dict(INT, nullable=True)),
                  dict(ARRAY, max_items=1001), dict(ARRAY, unique_items=1), dict(ARRAY, min_items=-1)]:
            with self.assertRaises(ValueError):
                spec_ir.validate(spec(1, INT, x=d))
        d = dict(ARRAY, items=DEC, min_items=1, max_items=2, unique_items=True)
        for values in [[], ['1', '1.00'], ['1', '2', '3'], [None]]:
            with self.assertRaises(ValueError):
                check_value(values, d, 'array')

    def test_artifacts_and_diff(self):
        data = spec(op('coalesce', X, {'array': [], 'items': DEC}), dict(ARRAY, items=DEC),
                    x=dict(ARRAY, items=DEC, nullable=True))
        md = spec_artifacts.render(data)['markdown']
        for token in ('sdd-ir/2', 'coalesce', 'decimal'):
            self.assertIn(token, md)
        for actual, passed in [(['1.00'], True), (['1'], False), (None, False)]:
            self.assertEqual(spec_artifacts.compare(data, {'x': ['1']}, {'result': actual})['passed'], passed)
        self.assertFalse(spec_artifacts.compare(spec(X, ARRAY, x=ARRAY), {'x': [1]}, {'result': [True]})['passed'])
        before = copy.deepcopy(data)
        before['inputs']['x']['items']['scale'] = 1
        self.assertEqual(spec_changes.compare(before, data)[0]['path'], '#/inputs/x/items/scale')

    def test_context_answer_and_impact(self):
        data = spec(op('sum', X), DEC, x=dict(ARRAY, items=DEC))
        packet = project_context.query(data, 'rule:result', SCRIPTS)
        answer = dict(packet['answer_contract']['allowed_references'], target='rule:result',
                      spec_sha256=packet['spec_sha256'], answer='No reason recorded', rationale=None,
                      unknown=True, can_implement=True, evidence_status='none')
        self.assertTrue(project_context.check_answer(data, packet, answer)['valid'])
        self.assertIn('rule:result', project_context.impact(data, ['input:x'])['affected_rules'])

    def test_array_coverage_uses_length_and_membership_literals(self):
        data = spec(False, BOOL, x=dict(ARRAY, min_items=1, max_items=2))
        data['rules'][0]['cases'] = [{'id': 'found', 'when': op('contains', X, 42), 'then': True}]
        report = spec_tdd.derive(data, [{'inputs': {'x': [42]}, 'expected': {'result': True}}])
        self.assertNotIn('input_boundary:x:min_items', report['coverage_summary']['uncovered_ids'])
        found = next(g for g in report['obligations'] if g.get('branch') == 'found')
        self.assertIn(42, found['inputs']['x'])

    def test_probes_and_sampling(self):
        data = spec(X, dict(DEC, nullable=True), x=dict(DEC, nullable=True, minimum='1', maximum='10'),
                    day=dict(DATE, minimum='2024-02-28', maximum='2024-03-01'),
                    ids=dict(ARRAY, min_items=1, max_items=3, unique_items=True))
        goals = spec_tdd.derive(data)['obligations']
        self.assertTrue(any(g.get('input') == 'x' and g['value'] is None for g in goals))
        probes = {g['probe'] for g in goals if g['kind'] == 'input_invalid'}
        self.assertTrue({'x:type', 'x:scale', 'x:minimum', 'x:maximum', 'day:date', 'day:minimum',
                         'day:maximum', 'day:null', 'ids:min_items', 'ids:max_items',
                         'ids:items', 'ids:unique_items'} <= probes)
        for g in goals:
            if g['kind'] == 'input_invalid':
                self.assertTrue(spec_tdd.covers_invalid(g, g['inputs'], data['inputs']), g)
                with self.assertRaises(ValueError):
                    check_inputs(g['inputs'], data['inputs'])
        for row in spec_tdd.samples(data, 25, 17):
            check_inputs(row, data['inputs'])
        rng = random.Random(12)
        for d in data['inputs'].values():
            self.assertFalse(spec_tdd.valid(spec_tdd.invalid_random_value(d, rng), d))


PYTHON_ADAPTER = r"""
import json, sys
from decimal import Decimal

def reject(message):
    print(json.dumps({'error': message}))
    sys.exit(1)

row = json.load(sys.stdin)
if set(row) != {'x'}:
    reject('Input fields must match specification exactly')
x = row['x']
if x is not None:
    if not isinstance(x, list):
        reject('input x: expected array')
    if len(x) > 3:
        reject('input x: violates max_items')
    if any(not isinstance(item, str) for item in x):
        reject('input x item: expected decimal')
    if len(set(map(Decimal, x))) < len(x):
        reject('input x: violates unique_items')
    x = [format(Decimal(item), '.2f') for item in x]
print(json.dumps({'results': {'result': x}}))
"""

TYPESCRIPT_ADAPTER = r"""
import {readFileSync} from 'node:fs'
function reject(error: string): never {
    console.log(JSON.stringify({error}))
    process.exit(1)
}
const row = JSON.parse(readFileSync(0, 'utf8'))
if (Object.keys(row).length !== 1 || !Object.hasOwn(row, 'x'))
    reject('Input fields must match specification exactly')
let x = row.x
if (x !== null) {
    if (!Array.isArray(x)) reject('input x: expected array')
    if (x.length > 3) reject('input x: violates max_items')
    if (x.some((item: unknown) => typeof item !== 'string')) reject('input x item: expected decimal')
    x = x.map((item: string) => Number(item).toFixed(2))
    if (new Set(x).size !== x.length) reject('input x: violates unique_items')
}
console.log(JSON.stringify({results: {result: x}}))
"""


class IntegrationTests(unittest.TestCase):
    def test_adapters(self):
        d = dict(ARRAY, items=DEC, max_items=3, unique_items=True, nullable=True)
        data = spec(X, d, x=d)
        cases = [{'inputs': {'x': x}, 'expected': {'result': expected}}
                 for x, expected in [(None, None), ([], []), (['1', '2.5'], ['1.00', '2.50'])]]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'data.json').write_text(json.dumps(data))
            (root / 'cases.json').write_text(json.dumps(cases))

            def cli(tool, command, *args):
                proc = subprocess.run([sys.executable, '-S', '-B', str(SCRIPTS / tool),
                                       '--root', folder, command, '--spec', 'data.json', *args],
                                      capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                return json.loads(proc.stdout)

            report = cli('spec_tdd.py', 'derive', '--cases', 'cases.json')
            self.assertGreaterEqual(report['coverage_summary']['covered'], 3)
            for name, source, argv in [('adapter.py', PYTHON_ADAPTER, [sys.executable, '-S', '-B']),
                                       ('adapter.ts', TYPESCRIPT_ADAPTER, ['node'])]:
                with self.subTest(name=name):
                    (root / name).write_text(source)
                    args = ['--adapter-cmd', json.dumps(argv + [name])]
                    self.assertTrue(cli('spec_tool.py', 'cases', '--cases', 'cases.json', *args)['passed'])
                    diff = cli('spec_tdd.py', 'diff-test', '--include-invalid', '--count', '3', *args)
                    self.assertTrue(diff['passed'])
                    self.assertGreater(diff['tested'], 6)

    def test_approved_v2_workflow(self):
        import test_structured_sdd
        import test_workflow
        from test_workflow_bootstrap import accepted_content_review
        import workflow

        fixture = test_structured_sdd.StructuredWorkflowTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.f = fixture.f
        root = self.f.root.resolve()
        candidate = dict(copy.deepcopy(fixture.spec), version=2)
        rule = candidate['rules'][0]
        rule['assert'] = op('and', rule['assert'], op('is_null', None))
        proposal = {'status': 'plan', 'summary': 'Upgrade booking', 'risk': 'low',
                    'spec_check': {'classification': 'change_required', 'inspected_paths': ['specs/booking.json'],
                                   'references': [{'path': 'specs/booking.json', 'pointer': '/rules/0'}],
                                   'explanation': 'Use version 2 expressions'},
                    'candidates': {'specs/booking.json': json.dumps(candidate)}, 'implementation_paths': [],
                    'criteria': [{'id': 'booking', 'description': 'Booking contract', 'checks': ['sdd-ir:booking'],
                                  'documents': ['booking'], 'manual': None}]}

        def worker(role, context, *args):
            if context.get('task') == 'candidate_content_review':
                return accepted_content_review(context)
            self.assertEqual(role, 'plan')
            return proposal

        engine = workflow.Workflow(root, worker=worker, review=lambda args: test_workflow.WorkflowTests.review(self, args))
        engine.start('upgrade', 'Upgrade booking', 'fixture:request')
        step = engine.advance('upgrade')
        self.assertEqual(step['phase'], 'awaiting_approval', step)
        pending = step['interaction']
        ids = [key for changes in pending['pending_changes'].values() for key in changes]
        engine.approve('upgrade', pending['token'], 'fixture:approval', ids)
        self.assertEqual(spec_ir.read_spec(root / 'specs/booking.json'), candidate)
        self.assertEqual(spec_artifacts.check(root, candidate, 'docs/booking.md'), [])
        final = engine.advance('upgrade')
        self.assertEqual(final['phase'], 'completed', final)
        self.assertTrue(self.f.cli('status', '--change', 'upgrade')['completion_current'])


if __name__ == '__main__':
    unittest.main()
