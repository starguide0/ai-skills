import argparse
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_sdd

sys.path.insert(0, str(test_sdd.SCRIPT.parent))
import pipeline


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.f = test_sdd.WorkflowTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.prepare()
        self.f.approve()
        self.f.put('src/app.py', 'value = 2\n')
        self.args = argparse.Namespace(root=self.f.root, change='retention', session='test',
                                       codex='codex', timeout=20, max_repairs=2, complete=False)
        self.verdicts = []
        self.reviews = 0

    def review(self, args):
        self.reviews += 1
        self.f.cli('verify', '--change', 'retention', '--run')
        request = self.f.cli('request-review', '--change', 'retention')['review_request']
        verdict = self.verdicts.pop(0)
        result = {'version': 1, **{key: request[key] for key in ('request_id', 'snapshot', 'binding')},
                  'reviewer': 'test-reviewer', 'verdict': verdict, 'inspected_paths': list(request['inputs']),
                  'findings': [] if verdict == 'pass' else [{'paths': ['src/app.py'], 'detail': 'Incorrect value'}],
                  'criteria': [{'id': 'cancel', 'result': 'pass' if verdict == 'pass' else 'fail',
                                'evidence': 'Test reviewer observation'}]}
        self.f.put('.sdd/runtime/result.json', json.dumps(result))
        accepted = self.f.cli('record-review', '--change', 'retention', '--result-file',
                             '.sdd/runtime/result.json', expected=0 if verdict == 'pass' else 1)
        return {'status': 'reviewed' if verdict == 'pass' else 'incomplete',
                'ready': verdict == 'pass', 'dispatch_performed': True, 'review': accepted}, 0 if verdict == 'pass' else 1

    def repair(self, args, context):
        return {'status': 'repair', 'summary': 'Correct implementation', 'edits': [
            {'path': 'src/app.py', 'before_sha256': context['allowed_files']['src/app.py'], 'content': 'value = 3\n'}]}

    def test_review_repair_review_and_explicit_complete(self):
        self.verdicts = ['changes_required', 'pass']
        self.args.complete = True
        result, code = pipeline.run_pipeline(self.args, self.review, self.repair)
        self.assertEqual(code, 0)
        self.assertTrue(result['completed'])
        self.assertEqual(self.reviews, 2)
        self.assertEqual((self.f.root / 'src/app.py').read_text(), 'value = 3\n')
        self.assertEqual(self.f.cli('status', '--change', 'retention')['state'], 'completed')
        self.assertTrue((self.f.root / result['record']).is_file())

    def test_invalid_python_repair_rejects_all_files_before_writing(self):
        self.f.put('src/test_app.py', 'def test_old():\n    assert True\n')
        root = self.f.root.resolve()
        paths = ('src/app.py', 'src/test_app.py')
        originals = {name: (root / name).read_bytes() for name in paths}
        allowed = {name: pipeline.sdd.digest(root / name) for name in paths}
        baseline = {'snapshot': 'snap', 'binding': 'binding'}
        state = {'approval': {'binding': 'binding'}}
        proposal = {'status': 'repair', 'edits': [
            {'path': paths[0], 'before_sha256': allowed[paths[0]], 'content': 'value = 3\n'},
            {'path': paths[1], 'before_sha256': allowed[paths[1]], 'content': '@@ -1,2 +1,2 @@\n    assert False\n'},
        ]}
        with patch.object(pipeline, 'load_context', return_value=(state, {'snapshot': 'snap'}, allowed)):
            with self.assertRaisesRegex(ValueError, 'Python syntax'):
                pipeline.apply_repair(root, 'retention', baseline, allowed, proposal)
        self.assertEqual({name: (root / name).read_bytes() for name in paths}, originals)

    def test_valid_python_repair_replacements_are_applied(self):
        self.f.put('src/test_app.py', 'def test_old():\n    assert True\n')
        root = self.f.root.resolve()
        paths = ('src/app.py', 'src/test_app.py')
        allowed = {name: pipeline.sdd.digest(root / name) for name in paths}
        baseline = {'snapshot': 'snap', 'binding': 'binding'}
        state = {'approval': {'binding': 'binding'}}
        proposal = {'status': 'repair', 'edits': [
            {'path': paths[0], 'before_sha256': allowed[paths[0]], 'content': 'value = 3\n'},
            {'path': paths[1], 'before_sha256': allowed[paths[1]], 'content': 'def test_new():\n    assert 3 > 2\n'},
        ]}
        with patch.object(pipeline, 'load_context', return_value=(state, {'snapshot': 'snap'}, allowed)):
            self.assertEqual(pipeline.apply_repair(root, 'retention', baseline, allowed, proposal), list(paths))
        self.assertEqual((root / paths[0]).read_text(), 'value = 3\n')
        self.assertEqual((root / paths[1]).read_text(), 'def test_new():\n    assert 3 > 2\n')

    def test_clear_does_not_repair_or_complete_by_default(self):
        self.verdicts = ['pass']
        result, code = pipeline.run_pipeline(self.args, self.review, lambda *_: self.fail('Unexpected repair'))
        self.assertEqual(code, 0)
        self.assertTrue(result['ready'])
        self.assertFalse(result['completed'])

    def test_inconclusive_and_failed_dispatch_do_not_repair(self):
        self.verdicts = ['inconclusive']
        result, code = pipeline.run_pipeline(self.args, self.review, lambda *_: self.fail('Unexpected repair'))
        self.assertEqual(code, 1)
        self.assertEqual(result['next_action'], 'clarify_or_inspect')
        result, code = pipeline.run_pipeline(self.args, lambda _: ({'status': 'error', 'ready': False}, 1),
                                            lambda *_: self.fail('Unexpected repair'))
        self.assertFalse(result['ready'])

    def test_budget_and_noop_stop(self):
        self.args.max_repairs = 0
        self.verdicts = ['changes_required']
        result, code = pipeline.run_pipeline(self.args, self.review, lambda *_: self.fail('Unexpected repair'))
        self.assertEqual(result['next_action'], 'repair_budget_exhausted')
        self.args.max_repairs = 2
        self.verdicts = ['changes_required']
        def noop(args, context):
            value = self.repair(args, context)
            value['edits'][0]['content'] = 'value = 2\n'
            return value
        result, code = pipeline.run_pipeline(self.args, self.review, noop)
        self.assertEqual(code, 1)
        self.assertIn('no-op', result['detail'])

    def test_protected_paths_and_stale_input_never_written(self):
        original = (self.f.root / 'policy.md').read_text()
        self.verdicts = ['changes_required']
        def policy(args, context):
            proposal = self.repair(args, context)
            proposal['edits'][0]['path'] = 'policy.md'
            return proposal
        result, code = pipeline.run_pipeline(self.args, self.review, policy)
        self.assertEqual(code, 1)
        self.assertEqual((self.f.root / 'policy.md').read_text(), original)
        self.verdicts = ['changes_required']
        def stale(args, context):
            proposal = self.repair(args, context)
            self.f.put('src/app.py', 'external = True\n')
            return proposal
        result, code = pipeline.run_pipeline(self.args, self.review, stale)
        self.assertEqual(code, 1)
        self.assertEqual((self.f.root / 'src/app.py').read_text(), 'external = True\n')

    def test_policy_decision_and_timeout_halt(self):
        self.verdicts = ['changes_required']
        result, code = pipeline.run_pipeline(self.args, self.review,
            lambda *_: {'status': 'needs_decision', 'summary': 'Policy decision needed', 'edits': []})
        self.assertEqual(result['next_action'], 'user_decision_required')
        self.verdicts = ['changes_required']
        def timeout(*_):
            raise subprocess.TimeoutExpired('codex', 20)
        result, code = pipeline.run_pipeline(self.args, self.review, timeout)
        self.assertEqual(result['error'], 'TimeoutExpired')
        self.assertFalse(result['ready'])

    def test_duplicate_execution_marker_blocks(self):
        marker = self.f.root / '.sdd/runtime/pipelines/retention.lock'
        marker.parent.mkdir(parents=True)
        marker.write_text('active')
        result, code = pipeline.run_pipeline(self.args, lambda _: self.fail('Should not dispatch'))
        self.assertEqual(code, 1)
        self.assertEqual(marker.read_text(), 'active')

    def test_file_save_event_not_supported(self):
        proc = subprocess.run([sys.executable, str(Path(pipeline.__file__)), '--root', str(self.f.root),
                               '--session', 'test', '--change', 'retention', '--event', 'files-changed'],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)

    def test_uncertain_process_cleanup_preserves_execution_guard(self):
        failure = {'ready': False, 'status': 'incomplete', 'preparation': {
            'pipeline': {'verification': {'results': [{'teardown_failed': True}]}}}}
        result, code = pipeline.run_pipeline(self.args, lambda _: (failure, 1))
        self.assertEqual(code, 1)
        self.assertTrue(result['teardown_failed'])
        self.assertEqual(result['next_action'], 'inspect_process_tree_before_retry')
        self.assertTrue((self.f.root / '.sdd/runtime/pipelines/retention.lock').exists())


if __name__ == '__main__':
    unittest.main()
