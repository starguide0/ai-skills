import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_spec_ir import policy

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        try:
            import spec_artifacts
            import spec_ir
        except ImportError:
            self.fail('Specification projection and Python emitter are not implemented')
        self.artifacts, self.ir = spec_artifacts, spec_ir
        self.spec = policy()
        self.inputs = {'seats': 3, 'requested': 2, 'state': 'pending', 'event': 'confirm'}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def generated(self):
        outputs = self.artifacts.render(self.spec)
        namespace = {}
        exec(compile(outputs['python'], '<generated>', 'exec'), namespace)
        return outputs, namespace

    def test_generated_module_is_self_contained_and_deterministic(self):
        first, ns = self.generated()
        self.assertEqual(first, self.artifacts.render(copy.deepcopy(self.spec)))
        self.assertEqual(first, self.artifacts.render(json.loads(json.dumps(self.spec, sort_keys=True))))
        self.assertEqual(ns['evaluate'](self.inputs), self.ir.evaluate(self.spec, self.inputs))
        self.assertEqual(ns['SPEC_SHA256'], self.ir.spec_hash(self.spec))
        self.assertNotIn('import spec_', first['python'])
        path = self.root / 'policy.py'
        path.write_text(first['python'], encoding='utf-8')
        proc = subprocess.run([sys.executable, '-I', '-B', str(path)],
                              input=json.dumps(self.inputs), capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), self.ir.evaluate(self.spec, self.inputs))

    def test_markdown_contains_all_canonical_fields_and_version(self):
        outputs, _ = self.generated()
        self.assertIn(self.ir.spec_hash(self.spec), outputs['markdown'])
        for rule in self.spec['rules']:
            self.assertIn(rule['id'], outputs['markdown'])
            self.assertIn(rule['title'], outputs['markdown'])
        self.assertIn('on_unmatched', outputs['markdown'])
        self.assertIn('otherwise', outputs['markdown'])
        self.assertIn('사람', outputs['markdown'])
        self.assertIn('≥', outputs['markdown'])

    def test_runtime_parity_for_negative_and_ambiguous_cases(self):
        _, ns = self.generated()
        for seats in range(4):
            for requested in range(1, 5):
                for event in ('confirm', 'wait'):
                    values = {**self.inputs, 'seats': seats, 'requested': requested, 'event': event}
                    self.assertEqual(ns['evaluate'](values), self.ir.evaluate(self.spec, values))
        self.spec['rules'][1]['cases'].append({'id': 'overlap', 'when': True, 'then': False})
        _, ns = self.generated()
        with self.assertRaises(ValueError):
            ns['evaluate'](self.inputs)

    def test_generated_value_types_and_short_circuit(self):
        _, ns = self.generated()
        with self.assertRaises(ValueError):
            ns['evaluate']({**self.inputs, 'seats': True})
        self.spec['rules'][0]['assert'] = {'op': 'or', 'args': [True, {'op': 'eq', 'args': [
            {'op': 'floor_divide', 'args': [1, 0]}, 0]}]}
        _, ns = self.generated()
        self.assertTrue(ns['evaluate'](self.inputs)['results']['capacity'])

    def test_multiple_invalid_inputs_have_the_same_error_in_both_engines(self):
        _, ns = self.generated()
        values = {**self.inputs, 'seats': True, 'event': 'unknown'}
        errors = []
        for evaluate in (lambda v: self.ir.evaluate(self.spec, v), ns['evaluate']):
            with self.assertRaises(ValueError) as caught:
                evaluate(values)
            errors.append(str(caught.exception))
        self.assertEqual(errors[0], errors[1])

    def test_safe_build_checks_tampering_and_no_partial_invalid_write(self):
        self.artifacts.generate(self.root, self.spec, 'docs/spec.md', 'src/policy.py')
        self.assertEqual(self.artifacts.check(self.root, self.spec, 'docs/spec.md', 'src/policy.py'), [])
        path = self.root / 'docs/spec.md'
        path.write_text('changed', encoding='utf-8')
        self.assertEqual(self.artifacts.check(self.root, self.spec, 'docs/spec.md', 'src/policy.py'), ['docs/spec.md'])
        original = (self.root / 'src/policy.py').read_bytes()
        self.spec['rules'][0]['assert'] = {'op': 'unknown', 'args': []}
        with self.assertRaises(ValueError):
            self.artifacts.generate(self.root, self.spec, 'docs/spec.md', 'src/policy.py')
        self.assertEqual((self.root / 'src/policy.py').read_bytes(), original)
        self.spec = policy()
        for md, py in [('../escape.md', 'src/policy.py'), ('same', 'same')]:
            with self.assertRaises(ValueError):
                self.artifacts.generate(self.root, self.spec, md, py)

    def test_compare_requires_every_executable_rule_and_strict_result_types(self):
        actual = self.ir.evaluate(self.spec, self.inputs)['results']
        self.assertTrue(self.artifacts.compare(self.spec, self.inputs, actual)['passed'])
        self.assertFalse(self.artifacts.compare(self.spec, self.inputs, {**actual, 'accept': 1})['passed'])
        self.assertFalse(self.artifacts.compare(self.spec, self.inputs, {'accept': True})['passed'])
        self.spec['rules'].append({'id': 'manual', 'title': '手動', 'kind': 'review',
                                  'description': 'Manual verification', 'depends_on': []})
        result = self.artifacts.compare(self.spec, self.inputs, actual)
        self.assertTrue(result['passed'])
        self.assertFalse(result['mechanically_complete'])

    def test_cli_checks_independent_cases_and_observations(self):
        (self.root / 'spec.json').write_text(json.dumps(self.spec), encoding='utf-8')
        (self.root / 'cases.json').write_text(json.dumps([{'inputs': self.inputs, 'expected': {
            'capacity': True, 'accept': True, 'next-state': 'confirmed'}}]), encoding='utf-8')
        def cli(*args):
            proc = subprocess.run([sys.executable, str(SCRIPTS / 'spec_tool.py'), '--root', str(self.root), *args],
                                  capture_output=True, text=True)
            return proc.returncode, json.loads(proc.stdout)
        code, out = cli('cases', '--spec', 'spec.json', '--cases', 'cases.json')
        self.assertEqual(code, 0, out)
        (self.root / 'cases.json').write_text('[]', encoding='utf-8')
        code, out = cli('cases', '--spec', 'spec.json', '--cases', 'cases.json')
        self.assertEqual(code, 1)

    def test_independent_negative_cases_require_the_exact_declared_error(self):
        import spec_tool
        self.spec['rules'][2]['on_unmatched'] = 'reject'
        cases = [{'inputs': self.inputs, 'expected': {'capacity': True, 'accept': True, 'next-state': 'confirmed'}},
                 {'inputs': {**self.inputs, 'event': 'wait'}, 'expected_error': 'next-state: unmatched transition'}]
        module = self.root / 'adapter.py'
        module.write_bytes(self.artifacts.render(self.spec)['python'].encode())
        out = spec_tool.run_cases(self.root, self.spec, cases, module)
        self.assertTrue(out['mechanically_complete'])
        module.write_text('raise RuntimeError("crash")\n')
        self.assertFalse(spec_tool.run_cases(self.root, self.spec, cases, module)['passed'])
        cases[-1]['expected_error'] = 'different error'
        self.assertFalse(spec_tool.run_cases(self.root, self.spec, cases)['passed'])


if __name__ == '__main__':
    unittest.main()
