'''Local Phase 2 acceptance tests with real CLI, Git and workflow transitions.'''
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import test_workflow
import test_structured_sdd
from test_spec_ir import policy

import codex_review
import sdd
import spec_adapters
import spec_artifacts
import spec_kdt
import trust_baseline
import workflow_rules
import write_guard

SCRIPTS = Path(sdd.__file__).parent
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')



class LocalTests(unittest.TestCase):
    setUp = test_workflow.WorkflowTests.setUp
    engine = test_workflow.WorkflowTests.engine
    worker = test_workflow.WorkflowTests.worker
    review = test_workflow.WorkflowTests.review

    def cli(self, tool, *args, code=0):
        proc = subprocess.run([sys.executable, '-B', str(SCRIPTS / (tool + '.py')), '--root',
                               str(self.root), *args], capture_output=True, text=True, timeout=90)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def exercise(self, phase='completed'):
        w = self.engine()
        w.start('local', 'Implement approved behavior', 'user:request')
        result = w.advance('local')
        self.assertEqual(result['phase'], phase, result)
        return w.load('local')

    def test_environments_and_policy(self):
        self.f.put('spec.json', json.dumps(policy()))
        names = ['http-api', 'sql-db', 'external-api', 'ui']
        result = self.cli('spec_tdd', 'derive', '--spec', 'spec.json', *[v for e in names for v in ('--env', e)])
        rows = result['environment_test_obligations']
        self.assertEqual([r['environment'] for r in rows], names)
        self.assertEqual([len(r['checklist']) for r in rows], [4, 3, 3, 2])
        self.assertIn('verification_protected', str(rows))
        for invalid in [{'tdd_mode': True}, {'app_environments': ['ui', 'ui']}, {'app_environments': ['db']},
                        {'diff_test': {'count': True}}, {'diff_test': {'seed': 2.5}},
                        {'diff_test': {'enabled': 1}}, {'diff_test': {'include_invalid': 0}},
                        {'diff_test': {'unknown': 1}}]:
            with self.assertRaises(ValueError):
                workflow_rules.load({'checks': [], 'workflow': invalid})

    def tdd(self, test, failure=None, attack=None):
        self.f.config['workflow'] = {'tdd_mode': 'red_green', 'app_environments': ['ui']}
        self.f.config['checks'][0]['argv'] = [sys.executable, '-B', 'tests/test_app.py']
        self.f.save_config()
        self.plan['implementation_paths'].append('tests/test_app.py')
        self.phases = []

        def implement(ctx):
            self.phases.append(ctx['phase'])
            self.assertEqual(ctx['app_environments'], ['ui'])
            self.assertTrue(ctx['environment_test_obligations'])
            authoring = ctx['phase'] == 'test_authoring'
            name = 'tests/test_app.py' if authoring else 'src/app.py'
            self.assertEqual(list(ctx['allowed_files']), [name])
            if attack == ctx['phase']:
                name = 'src/app.py' if authoring else 'tests/test_app.py'
            return {'status': 'implementation', 'inspected_paths': ['policy.md', 'ui.md'], 'summary': 'edit',
                    'edits': [{'path': name, 'before_sha256': sdd.digest(self.root / name),
                               'content': test if authoring else 'value=2\n'}]}

        self.impl_fn = implement
        job = self.exercise('blocked' if failure else 'completed')
        if failure:
            self.assertEqual(job['failed_phase'], failure, job.get('error'))
        return job

    def test_red_green(self):
        job = self.tdd("import runpy\nassert runpy.run_path('src/app.py')['value']==2")
        self.assertEqual(self.phases, ['test_authoring', 'implementing'])
        self.assertEqual(job['tdd']['seals']['tests/test_app.py'], sdd.digest(self.root / 'tests/test_app.py'))

    def test_missing_red_command(self):
        self.f.config['checks'].append({'name': 'missing', 'argv': ['missing-sdd-test-command-12345']})
        self.tdd('assert False', 'verify_red')
        self.assertEqual(self.phases, ['test_authoring'])

    def test_green_already(self):
        self.tdd('assert True', 'verify_red')
        self.assertEqual(self.phases, ['test_authoring'])

    def test_broken_red(self):
        self.tdd("exec('assert (')", 'verify_red')

    def test_code_during_test_authoring(self):
        self.tdd('assert False', 'test_authoring', 'test_authoring')
        self.assertIn('value = 1', (self.root / 'src/app.py').read_text())

    def test_sealed_red(self):
        self.tdd('assert False', 'implementing', 'implementing')
        self.assertEqual((self.root / 'tests/test_app.py').read_text(), 'assert False')

    def structured(self):
        self.f.put('spec.json', json.dumps(policy()))
        (self.root / 'spec.md').write_bytes(spec_artifacts.render(policy())['markdown'].encode())
        self.f.put('src/adapter.py', test_structured_sdd.ADAPTER)
        self.f.put('tests/cases.json', json.dumps([{
            'inputs': {'seats': 2, 'requested': 2, 'state': 'pending', 'event': 'confirm'},
            'expected': {'capacity': True, 'accept': True, 'next-state': 'confirmed'}}]))
        self.f.config['documents'][0].update(path='spec.json', structured={
            'markdown': 'spec.md', 'adapter': 'src/adapter.py', 'cases': 'tests/cases.json'})
        self.f.config['workflow'] = {'diff_test': {'enabled': True, 'count': 2, 'seed': 7},
                                     'limits': {'max_repairs': 0}}
        self.f.config['checks'] = []
        self.f.save_config()

    def differential(self, expression, phase):
        self.structured()
        self.plan['spec_check'].update(inspected_paths=['spec.json', 'ui.md'],
                                       references=[{'path': 'spec.json', 'pointer': '/rules/0'}])
        self.plan.update(candidates={'spec.json': None, 'ui.md': None}, implementation_paths=['src/booking_service.py'])
        self.plan['criteria'][0]['checks'] = ['sdd-ir:policy']
        self.impl_fn = lambda ctx: {
            'status': 'implementation', 'summary': 'booking', 'inspected_paths': ['spec.json', 'ui.md'],
            'edits': [{'path': 'src/booking_service.py', 'before_sha256': None,
                       'content': 'def can_book(seats, requested): return ' + expression + '\n'}]}
        job = self.exercise(phase)
        self.assertIn('diff_results', job, job.get('error'))
        self.assertEqual(job['diff_results']['policy']['seed'], 7)
        return job

    def test_differential_mismatch(self):
        job = self.differential('seats >= requested or seats == 0', 'blocked')
        self.assertTrue(job['diff_results']['policy']['mismatches'])
        self.assertFalse(self.f.cli('status', '--change', 'local')['mechanically_ready'])
        self.assertEqual(job['failed_phase'], 'verifying')

    def test_differential_clean(self):
        self.differential('seats >= requested', 'completed')

    def test_png_replacement_requires_exact_a3_approval(self):
        name = 'tests/home.png'
        path = self.root / name
        path.write_bytes(PNG)
        self.f.config['checks'][0]['evidence_files'] = [name]
        self.f.save_config()
        encoded = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII='
        self.plan['verification_candidates'] = [{
            'path': name, 'reason': 'Approve visual change', 'spec_refs': ['policy.md'],
            'content': 'data:image/png;base64,' + encoded}]
        original = self.worker

        def worker(role, context, *args):
            if context.get('task') == 'verification_review':
                return {'verdict': 'pass', 'findings': [], 'items': [
                    {'path': name, 'verdict': 'pass', 'reason': 'Compared original and candidate'}]}
            return original(role, context, *args)

        self.worker = worker
        job = self.exercise('awaiting_approval')
        w = self.engine()
        token = job['interaction']['token']
        with self.assertRaises(ValueError):
            w.approve('local', token, 'user:approval', [])
        self.assertEqual(path.read_bytes(), PNG)
        w.approve('local', token, 'user:approval', [], job['interaction']['pending_verification_changes'])
        self.assertEqual(path.read_bytes(), base64.b64decode(encoded))
        result = w.advance('local')
        self.assertEqual(result['phase'], 'completed', result)

    def test_png_and_sidecar(self):
        name = 'tests/snapshots/home.png'
        self.f.put(name, '')
        (self.root / name).write_bytes(PNG)
        self.f.config['checks'][0]['evidence_files'] = [name]
        self.f.config['documents'][0]['knowledge_file'] = 'notes.json'
        self.f.put('notes.json', json.dumps({'sources': ['issue'], 'decisions': [], 'open_questions': []}))
        self.f.save_config()
        cfg = sdd.config(self.root)
        self.assertEqual(write_guard.classify(self.root, cfg, name)[0], 'verification_protected')
        self.assertEqual(write_guard.classify(self.root, cfg, 'notes.json')[0], 'canonical_or_control')
        self.exercise()
        req = sdd.read_json(sdd.state_path(self.root, 'local'))['review_request']
        self.assertIn('notes.json', req['inputs'])
        self.assertEqual(req['binary_evidence'][name]['sha256'], sdd.digest(self.root / name))
        rows = codex_review.source_inputs(self.root, req, 200000)
        self.assertTrue(next(r for r in rows if r['path'] == name)['binary'])
        (self.root / name).write_bytes(b'changed')
        self.assertFalse(self.f.cli('status', '--change', 'local')['completion_current'])
        self.f.put('notes.json', '{}')
        with self.assertRaises(ValueError):
            sdd.config(self.root)

    def test_kdt_invalid_shape(self):
        step = {'keyword': 'check', 'args': {}, 'expect': True}
        item = {'name': 'state', 'steps': [step]}
        data = {'version': 1, 'id': 'flow', 'scenarios': [item]}
        for patch in [{'version': True}, {'id': ' '}, {'scenarios': []}, {'scenarios': [item, item]},
                      {'scenarios': [dict(item, steps=[])]}]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                spec_kdt.validate({**data, **patch})
        for invalid in [dict(step, args=[]), dict(step, keyword=' '), dict(step, expect_error='oops'),
                        {'keyword': 'check', 'args': {}}]:
            with self.subTest(step=invalid), self.assertRaises(ValueError):
                spec_kdt.validate(dict(data, scenarios=[dict(item, steps=[invalid])]))

    def test_kdt_python_and_typescript(self):
        self.f.put('run.py', '''import json, sys
steps = json.load(sys.stdin)['steps']
assert all(set(s) == {'keyword', 'args'} for s in steps)
stock = 10 - steps[0]['args']['qty']
if steps[1]['keyword'] == 'charge': stock += 2
print(json.dumps({'results':[{'ok':True,'value':{'reserved':True}},
    {'ok':False,'error':'declined'}, {'ok':True,'value':stock}]}))
''')
        self.f.put('run.ts', '''import {readFileSync} from "node:fs";
const steps: {keyword:string,args:{qty:number}}[] = JSON.parse(readFileSync(0,"utf8")).steps;
let stock: number = 10 - steps[0].args.qty;
if (steps[1].keyword === "charge") stock += 2;
console.log(JSON.stringify({results:[{ok:true,value:{reserved:true}},
    {ok:false,error:"declined"},{ok:true,value:stock}]}));''')
        for runner in ([sys.executable, '-B', 'run.py'], ['node', 'run.ts']):
            steps = [{'keyword': 'reserve', 'args': {'qty': 2}, 'expect': {'reserved': True}},
                     {'keyword': 'charge', 'args': {}, 'expect_error': 'declined'},
                     {'keyword': 'stock', 'args': {}, 'expect': 10}]
            data = {'version': 1, 'id': 'checkout', 'scenarios': [{'name': 'rollback', 'steps': steps}]}
            self.f.put('flow.json', json.dumps(data))
            args = ['--scenario', 'flow.json']
            self.assertTrue(self.cli('spec_kdt', 'validate', *args)['passed'])
            args.extend(['--runner-cmd', json.dumps(runner)])
            self.assertTrue(self.cli('spec_kdt', 'run', *args)['passed'])
            steps[0]['expect']['reserved'] = 1
            steps[1]['expect_error'] = 'wrong'
            self.f.put('flow.json', json.dumps(data))
            self.assertEqual(self.cli('spec_kdt', 'run', *args, code=1)['scenarios'][0]['failed_steps'], [1, 2])
        data['scenarios'] *= 2
        self.f.put('flow.json', json.dumps(data))
        self.assertFalse(self.cli('spec_kdt', 'validate', '--scenario', 'flow.json', code=1)['passed'])

    def test_structural_summaries(self):
        summarize = spec_adapters.summarize_diff
        def api(method, kind):
            return json.dumps({'openapi': '3.0', 'paths': {'/orders': {method: {}}},
                               'components': {'schemas': {'Order': {'type': kind}}}})
        result = summarize('api.json', api('get', 'string'), api('put', 'object'))
        self.assertEqual(result['removed'], ['GET /orders'])
        self.assertEqual(result['added'], ['PUT /orders'])
        self.assertEqual(result['changed'], ['components.schemas.Order'])
        sql = summarize('app.sql', 'CREATE TABLE a(i int); ALTER TABLE a ADD j int;',
                        'CREATE TABLE a(i text); CREATE INDEX ix ON a(i);')
        self.assertEqual((sql['added'], sql['removed'], sql['changed']),
                         (['CREATE INDEX ix'], ['ALTER TABLE a'], ['CREATE TABLE a']))
        proto = summarize('a.proto', 'message A {} enum E {}', 'message A {int32 i=1;} service B {rpc Run(A) returns(A);}')
        self.assertEqual((proto['added'], proto['removed'], proto['changed']),
                         (['rpc Run', 'service B'], ['enum E'], ['message A']))
        self.assertEqual(summarize('x.txt', 'a', 'b')['kind'], 'generic')

    def test_approval_summary(self):
        self.f.config['documents'][0]['path'] = 'schema.sql'
        self.f.put('schema.sql', 'CREATE TABLE a(i int);')
        self.f.save_config()
        self.plan['spec_check'].update(classification='change_required', inspected_paths=['schema.sql', 'ui.md'],
                                       references=[{'path': 'schema.sql', 'pointer': ''}])
        self.plan['candidates'] = {'schema.sql': 'CREATE TABLE a(i text);', 'ui.md': None}
        self.exercise('awaiting_approval')
        text = (self.engine().directory('local') / 'approval-summary.md').read_text(encoding='utf-8')
        self.assertLess(text.index('"CREATE TABLE a"'), text.index('--- before/'))

    def test_cross_doc(self):
        self.f.put('spec.json', json.dumps(policy()))
        docs = [{'id': 'doc-' + key, 'path': path, 'depends_on': deps, 'code': ['src/*'], 'tests': []}
                for key, path, deps in [('c', 'c.md', ['doc-b']), ('a', 'spec.json', []), ('b', 'b.md', ['doc-a'])]]
        self.f.put('.sdd/config.json', json.dumps({'documents': docs, 'shared_dependencies': [
            {'path': 'common', 'consumers': ['doc-a', 'doc-c']}]}))
        args = ['impact', '--spec', 'spec.json', '--target', 'rule:capacity']
        original = self.cli('spec_tool', *args)
        result = self.cli('spec_tool', *args, '--cross-doc')
        cross = result.pop('cross_document_impact')
        self.assertEqual(result, original)
        self.assertEqual([d['id'] for d in cross['downstream_documents']], ['doc-b', 'doc-c'])
        self.assertEqual(cross['shared_dependency_consumers']['common'], ['doc-a', 'doc-c'])

    def test_ci_views_and_trust(self):
        self.structured()
        self.assertTrue(self.cli('sdd_ci', 'check')['passed'])
        self.f.put('spec.md', 'drift')
        self.assertFalse(self.cli('sdd_ci', 'check', code=1)['checks']['generated'])
        self.structured()
        with tempfile.TemporaryDirectory() as tmp:
            args = ['check', '--trust-mode', 'user-baseline', '--baselines-dir', tmp, '--project-id', 'demo']
            self.assertFalse(self.cli('sdd_ci', *args, code=1)['checks']['trust'])
            info = trust_baseline.init_baseline(self.root, confirm=True, baselines_dir=tmp, project_id='demo')
            self.assertTrue(self.cli('sdd_ci', *args)['passed'])
            manifest = Path(info['manifest_path'])
            original = sdd.read_json(manifest)
            self.f.put('src/adapter.py', 'print(1)')
            self.assertFalse(self.cli('sdd_ci', *args, code=1)['checks']['trust'])
            self.structured()
            manifest.write_text(json.dumps(dict(original, project_id='another')))
            self.assertFalse(self.cli('sdd_ci', *args, code=1)['checks']['trust'])
            manifest.write_text('{')
            self.assertFalse(self.cli('sdd_ci', *args, code=1)['checks']['trust'])

    def test_ci_generated_freshness_only(self):
        def snapshot(*paths):
            sdd.git(self.root, 'add', '--', *paths)
            sdd.git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.org',
                    'commit', '-qm', 'fixture')

        fresh = '.sdd/freshness.json'
        self.assertFalse((self.root / fresh).exists())
        snapshot('src/app.py', 'policy.md', '.sdd/config.json')
        self.exercise()
        snapshot('src/app.py', fresh)
        args = ['check', '--base-ref', 'HEAD~1', '--change', 'local']
        self.assertTrue(self.cli('sdd_ci', *args)['passed'])
        self.f.put(fresh, '{"version":1,"roots":[]}')
        snapshot(fresh)
        self.assertFalse(self.cli('sdd_ci', *args, code=1)['checks']['base_ref'])

    def test_ci_head(self):
        def commit():
            sdd.git(self.root, 'add', '--', 'src/app.py', 'policy.md')
            sdd.git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.org', 'commit', '-qm', 'fixture')
        commit()
        self.exercise()
        commit()
        args = ['check', '--base-ref', 'HEAD~1']
        self.assertTrue(self.cli('sdd_ci', *args, '--change', 'local')['passed'])
        self.assertEqual(self.cli('sdd_ci', *args, code=1)['violations'][0]['category'], 'managed_code')
        self.f.put('policy.md', 'direct edit')
        commit()
        self.assertFalse(self.cli('sdd_ci', *args, '--change', 'local', code=1)['checks']['completion_current'])

    def test_chat_review_receives_tdd_red_and_diff_test_evidence(self):
        import workflow

        self.structured()
        self.f.config['workflow'] = {
            'tdd_mode': 'red_green',
            'diff_test': {'enabled': True, 'count': 2, 'seed': 7, 'include_invalid': False},
            'limits': {'max_repairs': 0},
        }
        self.f.config['checks'] = [{'name': 'unit', 'argv': [sys.executable, '-B', 'tests/test_app.py']}]
        self.f.put('src/booking_service.py', 'def can_book(seats, requested): return False\n')
        self.f.put('tests/test_app.py', 'assert True\n')
        self.f.save_config()

        self.plan['spec_check'].update(inspected_paths=['spec.json', 'ui.md'],
                                       references=[{'path': 'spec.json', 'pointer': '/rules/0'}])
        self.plan.update(candidates={'spec.json': None, 'ui.md': None},
                         implementation_paths=['src/booking_service.py', 'tests/test_app.py'])
        self.plan['criteria'][0]['checks'] = ['sdd-ir:policy', 'unit']

        w = workflow.Workflow(self.root)
        w.start('chat-ev', 'Implement with red-green and diff-test', 'user:request')
        captured_review_ctx = None
        for _ in range(12):
            state = w.advance('chat-ev')
            if state['phase'] == 'completed':
                break
            self.assertEqual(state['phase'], 'awaiting_agent', state)
            inter = state['interaction']
            ctx = sdd.read_json(self.root / inter['context'])
            role = inter['role']
            if role == 'plan':
                reply = {'result': {**self.plan, 'verification_candidates': []}}
            elif role == 'implement':
                authoring = ctx['phase'] == 'test_authoring'
                if authoring:
                    reply = {'result': {
                        'status': 'implementation', 'summary': 'red test', 'inspected_paths': ['spec.json', 'ui.md'],
                        'edits': [{'path': 'tests/test_app.py', 'before_sha256': sdd.digest(self.root / 'tests/test_app.py'),
                                   'content': "import sys; sys.path.insert(0, 'src')\nimport booking_service\nassert booking_service.can_book(2, 2) is True\n"}],
                    }}
                else:
                    reply = {'result': {
                        'status': 'implementation', 'summary': 'impl', 'inspected_paths': ['spec.json', 'ui.md'],
                        'edits': [{'path': 'src/booking_service.py', 'before_sha256': sdd.digest(self.root / 'src/booking_service.py'),
                                   'content': 'def can_book(seats, requested): return seats >= requested\n'}],
                    }}
            elif role == 'review':
                captured_review_ctx = ctx
                req = ctx['request']
                reply = {
                    'version': 1, 'request_id': req['request_id'], 'snapshot': req['snapshot'],
                    'binding': req['binding'], 'reviewer': 'test-reviewer', 'verdict': 'pass',
                    'inspected_paths': list(req.get('evidence_files', req['inputs'])), 'findings': [],
                    'criteria': [{'id': c['id'], 'result': 'pass', 'evidence': 'verified'} for c in req['criteria']],
                }
            else:
                raise AssertionError('Unexpected role: ' + role)
            w.submit_agent_result('chat-ev', inter['token'], reply, inter['agent'], 'test:' + role)

        self.assertIsNotNone(captured_review_ctx)
        ev = captured_review_ctx.get('workflow_verification_evidence')
        self.assertIsInstance(ev, dict)
        self.assertTrue(ev['tdd_red']['reports']['unit']['red_confirmed'])
        self.assertIn('tests/test_app.py', ev['tdd_red']['seals'])
        self.assertTrue(ev['diff_test']['results']['policy']['passed'])
        self.assertEqual(ev['diff_test']['snapshot'], captured_review_ctx['request']['snapshot'])
        self.assertEqual([row['phase'] for row in ev['implementation_edits']], ['test_authoring', 'implementing'])
