import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import portable_benchmark as bench


class PortableBenchmarkTests(unittest.TestCase):
    def test_legacy_exports_preserve_original_requests_and_answers(self):
        import series
        from legacy_benchmark import export
        with tempfile.TemporaryDirectory() as directory:
            for domain in ('payment', 'inventory', 'collaboration'):
                manifest, private = export(domain, Path(directory) / domain)
                public = bench.load(manifest, 'scenario')
                evaluation = bench.load(private, 'evaluation')
                original = series.suite(domain).STAGES
                self.assertEqual([s['request'] for s in public['stages']], [s['request'] for s in original])
                self.assertEqual([s['answer'] for s in evaluation['stages']], [s['answers'] for s in original])

    def test_command_adapter_and_external_evaluator_run_cumulatively(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            evaluator = root / 'evaluate.py'
            evaluator.write_text('''import json,sys
from pathlib import Path
project,stage,context=sys.argv[1:]
assert 'SECRET' not in (Path(project)/'app.txt').read_text()
ok=(Path(project)/'app.txt').read_text()==stage
print(json.dumps({'results':{'behavior':{'status':'pass' if ok else 'fail','evidence':'SECRET'}},'carry':{'completed':stage}}))
''', encoding='utf-8')
            actor = root / 'actor.py'
            actor.write_text('''import json,sys
r=json.load(sys.stdin)
assert 'SECRET' not in json.dumps(r)
stage=r['stage']
if stage=='second': assert r['files']['app.txt']=='first'
if r['phase']=='propose':
    kind, files='proposal',{'spec.md':stage}
else:
    kind='implementation'
    files={'app.txt':stage if stage=='second' or r['feedback'] else 'needs-repair'}
print(json.dumps({'version':1,'kind':kind,'message':'submitted','files':files}))
''', encoding='utf-8')
            stages = ['first', 'second']
            scenario = {'version': 1, 'id': 'external', 'spec_paths': ['spec.md'], 'implementation_patterns': ['app.txt'],
                        'max_retries': 1, 'stages': [{'id': s, 'request': 'Implement the stage.'} for s in stages]}
            private = {'version': 1, 'stages': [{'id': s, 'argv': [sys.executable, str(evaluator)], 'timeout': 5,
                        'criteria': [{'id': 'behavior', 'weight': 1, 'critical': True}]} for s in stages]}
            adapter = {'version': 1, 'id': 'external-process', 'argv': [sys.executable, str(actor)], 'timeout': 10}
            for name, data in [('scenario', scenario), ('evaluation', private), ('adapter', adapter)]:
                (root / (name + '.json')).write_text(json.dumps(data), encoding='utf-8')
            report = bench.run(root/'scenario.json', root/'evaluation.json', root/'adapter.json', root/'run')
            self.assertEqual(report['completed_stages'], 2)
            self.assertEqual([a['status'] for a in report['assessments']], ['fail', 'pass', 'pass'])
            self.assertEqual(bench.read_json(root/'run/evidence/carry.json'), {'completed': 'second'})

    def test_response_schema_rejects_unknown_kind(self):
        with self.assertRaises(ValueError):
            bench.validate({'version': 1, 'kind': 'approve', 'message': 'invalid'}, 'response')

    def test_bundled_schema_constraints(self):
        adapter = {'id': 'example', 'version': 1, 'argv': ['node', 'app.ts'], 'timeout': 30}
        for change in [{'version': True}, {'argv': ['node']}, {'argv': ['node', '']},
                       {'id': '/bad'}, {'extra': True}, {'timeout': 3601}, {'timeout': 1.5}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                bench.validate({**adapter, **change}, 'adapter')
        with self.assertRaises(ValueError):
            bench.validate({'results': {'a': {'status': 'unknown', 'evidence': 'example'}}}, 'result')
        with self.assertRaises(RuntimeError):
            bench._check_schema({}, {'unimplemented': True}, '$')
