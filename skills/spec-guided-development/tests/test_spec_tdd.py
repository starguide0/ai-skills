"""Real stdio contract tests for the SDD TDD commands."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_spec_ir import policy

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / 'scripts'))
import spec_integration
import spec_ir
import spec_tdd
import spec_tool

TYPESCRIPT = """import {readFileSync} from 'node:fs';
type Booking = {seats: number, requested: number, event: string, state: string};
const v: Booking = JSON.parse(readFileSync(0, 'utf8'));
function reject(error: string): never {
    console.log(JSON.stringify({error}));
    process.exit(1);
}
if (!v || Object.keys(v).sort().join(',') !== 'event,requested,seats,state')
    reject('Input fields must match specification exactly');
for (const key of ['event', 'requested', 'seats', 'state'] as const) {
    const val = v[key];
    if (key === 'seats' || key === 'requested') {
        if (!Number.isInteger(val)) reject('input ' + key + ': expected integer');
        if (Number(val) < (key === 'seats' ? 0 : 1)) reject('input ' + key + ': violates minimum');
    } else {
        if (typeof val !== 'string') reject('input ' + key + ': expected string');
        if (!(key === 'event' ? ['wait','confirm'] : ['pending','confirmed']).includes(val))
            reject('input ' + key + ': value outside enum');
    }
}
const capacity = v.seats >= v.requested;
const accept = capacity && v.event === 'confirm' && v.state === 'pending';
console.log(JSON.stringify({results: {capacity, accept, remaining: v.seats - (accept ? v.requested : 0),
    'next-state': accept ? 'confirmed' : v.state}}));
"""


class TddTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(SKILL / 'examples/executable-booking', self.root, dirs_exist_ok=True)
        (self.root / 'src/adapter.ts').write_text(TYPESCRIPT, encoding='utf-8')
        self.spec = spec_ir.read_spec(self.root / 'specs/booking.json')
        self.python = ['--adapter', 'src/adapter.py']
        self.node = ['--adapter-cmd', json.dumps(['node', 'src/adapter.ts'])]
        self.cases = ['--cases', 'tests/cases.json']

    def cli(self, command, *args, code=0):
        script = 'spec_tool.py' if command == 'cases' else 'spec_tdd.py'
        p = subprocess.run([sys.executable, '-B', str(SKILL / 'scripts' / script),
                            '--root', str(self.root), command, '--spec', 'specs/booking.json', *args],
                           capture_output=True, text=True, timeout=90)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def test_booking_obligations_and_gap_audit(self):
        data = self.cli('derive', *self.cases, '--output', 'out/probes.json')
        self.assertEqual(data, spec_ir.read_data(self.root / 'out/probes.json'))
        self.assertEqual(data, self.cli('derive', *self.cases))
        rows = data['obligations']
        self.assertEqual(len(rows), len({row['id'] for row in rows}))
        self.assertEqual(sum(r['kind'] == 'decision_branch' for r in rows), 4)
        self.assertEqual(sum(r['kind'] == 'transition_unmatched' for r in rows), 3)
        for row in rows:
            if row['kind'] == 'input_invalid':
                self.assertEqual(row['expected_kind'], 'error')
                self.assertTrue(row['expected_error_hint'])
                continue
            self.assertIsNone(row['expected'])
            self.assertTrue(row['requires_independent_oracle'])
            self.assertEqual(row['non_authoritative_spec_preview'], spec_ir.evaluate(self.spec, row['inputs']))
        summary = data['coverage_summary']
        self.assertEqual(summary['total_obligations'], summary['covered'] + summary['uncovered'])
        self.assertNotIn('input_invalid:seats:type', summary['uncovered_ids'])
        self.assertIn('input_invalid:requested:type', summary['uncovered_ids'])
        self.assertNotIn('constraint:capacity:equal', summary['uncovered_ids'])
        self.assertEqual(sum(i.startswith('transition_unmatched:') for i in summary['uncovered_ids']), 1)

    def test_review_and_unreachable_first_match_branch(self):
        spec = policy()
        spec['rules'].append({'id': 'transaction', 'title': 'Rollback', 'description': 'Restore balances',
                              'kind': 'review', 'depends_on': []})
        decision = spec['rules'][1]
        decision['hit_policy'] = 'first'
        decision['cases'].append({'id': 'shadowed', 'when': {'rule': 'capacity'}, 'then': True})
        data = spec_tdd.derive(spec)
        self.assertEqual(data['integration_test_obligations'][0]['rule'], 'transaction')
        shadow = next(r for r in data['obligations'] if r.get('branch') == 'shadowed')
        self.assertEqual(shadow['synthesis'], 'manual_required')

    def test_scalar_bounds_boolean_enum_and_reject_transition(self):
        spec = policy()
        spec['inputs']['seats']['maximum'] = 5
        spec['inputs']['flag'] = {'type': 'boolean'}
        spec['inputs']['note'] = {'type': 'string'}
        spec['rules'][2]['on_unmatched'] = 'reject'
        goals = {r['id']: r for r in spec_tdd.derive(spec)['obligations']}
        self.assertIs(goals['input_invalid:seats:type']['inputs']['seats'], True)
        self.assertEqual(goals['input_invalid:flag:type']['inputs']['flag'], 'not_bool')
        self.assertEqual(goals['input_invalid:note:type']['inputs']['note'], 123)
        self.assertEqual(goals['input_invalid:seats:maximum']['inputs']['seats'], 6)
        self.assertEqual(goals['input_boundary:seats:maximum']['value'], 5)
        self.assertEqual({g['value'] for g in goals.values() if g.get('input') == 'flag'}, {True, False})
        for goal in goals.values():
            if goal['kind'] == 'transition_unmatched':
                self.assertEqual(goal['non_authoritative_spec_preview']['error'], 'next-state: unmatched transition')
        samples = list(spec_tdd.samples(spec, 50, 42))
        self.assertEqual(samples, list(spec_tdd.samples(spec, 50, 42)))
        self.assertTrue(all(0 <= v['seats'] <= 5 and type(v['flag']) is bool for v in samples))

    def test_constraint_and_decision_literal_probes(self):
        for op in ('lt', 'lte', 'gt', 'gte', 'eq', 'ne'):
            spec = policy()
            spec['rules'][0]['assert'] = {'op': op, 'args': [{'input': 'seats'}, {'value': 73, 'unit': 'seat'}]}
            probes = {r['probe']: r for r in spec_tdd.derive(spec)['obligations'] if r['kind'] == 'constraint'}
            self.assertEqual(probes['equal']['inputs']['seats'], 73)
            for probe in ('pass', 'fail'):
                self.assertEqual(probes[probe]['non_authoritative_spec_preview']['results']['capacity'], probe == 'pass')

    def test_output_and_command_validation(self):
        for output in ('../escape.json', 'tests/cases.json', 'specs/booking.json'):
            self.assertIn('error', self.cli('derive', *self.cases, '--output', output, code=1))
        for value in ('null', '[]', '{}', '[""]', '[1]'):
            self.assertIn('error', self.cli('cases', *self.cases, '--adapter-cmd', value, code=1))
        self.assertEqual(spec_tool.adapter_command('build/adapter', None), ['build/adapter'])

    def test_typescript_cases_and_protected_source_with_explicit_command(self):
        self.assertTrue(self.cli('cases', *self.cases, *self.node)['mechanically_complete'])
        cfg = spec_ir.read_data(self.root / '.sdd/config.json')
        settings = cfg['documents'][0]['structured']
        settings.update(adapter='src/adapter.ts', adapter_argv=['node', 'src/adapter.ts'])
        spec_integration.validate_configuration(self.root, cfg)
        self.assertEqual(spec_integration.verification_protected_paths(cfg), {'src/adapter.ts', 'tests/cases.json'})
        del settings['adapter']
        spec_integration.validate_configuration(self.root, cfg)
        self.assertIn('sdd-ir:booking', spec_integration.check_names(cfg))
        del settings['cases']
        with self.assertRaises(ValueError):
            spec_integration.validate_configuration(self.root, cfg)

    def test_python_and_native_typescript_pass_and_detect_equality_bug(self):
        for args, path in [(self.python, 'src/service.py'), (self.node, 'src/adapter.ts')]:
            with self.subTest(path=path):
                good = self.cli('diff-test', *args, '--count', '8')
                self.assertTrue(good['passed'])
                self.assertGreater(good['tested'], 8)
                source = self.root / path
                source.write_text(source.read_text().replace(' >= ', ' > '))
                bad = self.cli('diff-test', *args, '--count', '0', code=1)
                self.assertTrue(bad['mismatches'])
                self.assertTrue(self.cli('check-red', *args, *self.cases)['red_confirmed'])

    def test_seeded_hidden_edge_and_strict_boolean_type(self):
        source = self.root / 'src/adapter.ts'
        value = list(spec_tdd.samples(self.spec, 1, 917))[-1]['requested']
        self.assertGreater(value, 2)
        source.write_text(TYPESCRIPT.replace('capacity, accept, remaining:',
                           f'capacity: v.requested === {value} ? Number(capacity) : capacity, accept, remaining:'))
        self.assertTrue(self.cli('cases', *self.node, *self.cases)['passed'])
        bad = self.cli('diff-test', *self.node, '--seed', '917', '--count', '1', code=1)
        self.assertEqual(bad['mismatches'][0]['inputs']['requested'], value)

    def test_red_rejects_green_crash_bad_json_and_missing_adapter(self):
        green = self.cli('check-red', *self.cases, *self.python, code=1)
        self.assertFalse(green['red_confirmed'])
        self.assertEqual(len(green['passing_cases']), 10)
        path = self.root / 'src/adapter.py'
        for content in ['def invalid(', 'print("not json")', 'raise RuntimeError("failure")']:
            path.write_text(content)
            self.assertFalse(self.cli('check-red', *self.cases, *self.python, code=1)['red_confirmed'])
        path.unlink()
        self.assertFalse(self.cli('check-red', *self.cases, *self.python, code=1)['red_confirmed'])

    def test_native_red_and_broken_commands(self):
        def native(argv, red):
            out = self.cli('check-red', '--check-cmd', json.dumps(argv), code=int(not red))
            self.assertIs(out['red_confirmed'], red)
        native([sys.executable, '-c', 'assert False'], True)
        for program in ['pass', 'def bad(', 'import missing_sdd_module', 'exit(127)', 'exit(9009)']:
            native([sys.executable, '-c', program], False)
        for msg in ('[build failed]', 'error: could not compile', 'ERR_INVALID_TYPESCRIPT_SYNTAX', 'No tests were found'):
            native([sys.executable, '-c', f'import sys; print({msg!r}, file=sys.stderr); sys.exit(1)'], False)
        native(['missing-sdd-executable-12345'], False)

    def test_large_and_negative_threshold_scale_sampling_catches_hidden_bug(self):
        spec = {
            'version': 1, 'id': 'tier-discount', 'title': 'Tier discount',
            'inputs': {
                'subtotal': {'type': 'integer', 'minimum': 0, 'unit': 'krw'},
                'delta': {'type': 'integer'},
            },
            'rules': [
                {'id': 'eligible', 'title': 'Minimum order', 'kind': 'constraint', 'depends_on': [],
                 'assert': {'op': 'gte', 'args': [{'input': 'subtotal'}, {'value': 30000, 'unit': 'krw'}]}},
                {'id': 'non-deep-negative', 'title': 'Delta floor', 'kind': 'constraint', 'depends_on': [],
                 'assert': {'op': 'gte', 'args': [{'input': 'delta'}, -5000]}},
            ],
        }
        drawn = list(spec_tdd.samples(spec, 60, 42))
        self.assertTrue(any(row['subtotal'] >= 15000 for row in drawn))
        self.assertTrue(any(row['subtotal'] > 30000 for row in drawn))
        self.assertTrue(any(row['delta'] < -1000 for row in drawn))

    def test_diff_test_include_invalid_catches_loose_schema_and_supports_zero_inputs(self):
        # Loose adapter that accepts missing/extra/wrong-type inputs silently fails --include-invalid
        loose = self.root / 'src/loose_adapter.py'
        loose.write_text(
            'import json, sys\n'
            'v = json.load(sys.stdin)\n'
            'seats = int(v.get("seats", 0))\n'
            'req = int(v.get("requested", 1))\n'
            'cap = seats >= req\n'
            'acc = cap and v.get("state") == "pending" and v.get("event") == "confirm"\n'
            'print(json.dumps({"results": {"capacity": cap, "accept": acc, '
            '"remaining": seats - (req if acc else 0), "next-state": "confirmed" if acc else v.get("state", "pending")}}))\n',
            encoding='utf-8',
        )
        # Valid-only diff-test passes on loose adapter, while --include-invalid catches schema violations!
        self.assertTrue(self.cli('diff-test', '--adapter', 'src/loose_adapter.py', '--count', '5')['passed'])
        bad = self.cli('diff-test', '--adapter', 'src/loose_adapter.py', '--count', '5', '--include-invalid', code=1)
        self.assertTrue(bad['mismatches'])

        # Zero-input constant spec works cleanly in derive and samples
        const_spec = {
            'version': 1, 'id': 'policy-const', 'title': 'Constant policy', 'inputs': {},
            'rules': [{'id': 'policy-currency', 'title': 'Currency', 'kind': 'decision', 'depends_on': [],
                       'output': {'type': 'string'}, 'hit_policy': 'unique', 'cases': [], 'otherwise': 'krw'}],
        }
        derived = spec_tdd.derive(const_spec)
        self.assertTrue(derived['obligations'])
        self.assertTrue(list(spec_tdd.samples(const_spec, 3, 7)))


if __name__ == '__main__':
    unittest.main()
