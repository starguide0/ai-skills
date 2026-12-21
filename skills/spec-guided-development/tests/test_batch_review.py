import argparse
import json
import subprocess
import sys
import unittest

import test_sdd

SCRIPT = test_sdd.SCRIPT

sys.path.insert(0, str(SCRIPT.parent))
import freshness


class BatchReviewTests(unittest.TestCase):
    def setUp(self):
        self.f = test_sdd.WorkflowTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.prepare()
        self.f.approve()
        self.f.put('src/app.py', 'value = 2\n')
        self.f.cli('verify', '--change', 'retention', '--run')

    def request(self):
        return self.f.cli('request-review', '--change', 'retention')['review_request']

    def result(self, request, verdict='pass'):
        return {'version': 1, **{k: request[k] for k in ('request_id', 'snapshot', 'binding')},
                'reviewer': 'independent-reviewer', 'verdict': verdict,
                'inspected_paths': list(request['inputs']), 'findings': [],
                'criteria': [{'id': 'cancel', 'result': 'pass',
                              'evidence': 'Compared policy, UI, changed source and tests against cancellation criterion.'}]}

    def submit(self, result, expected=0):
        self.f.put('.sdd/runtime/review-result.json', json.dumps(result))
        return self.f.cli('record-review', '--change', 'retention', '--result-file',
                          '.sdd/runtime/review-result.json', expected=expected)

    def test_request_contains_original_inputs_and_criteria(self):
        request = self.request()
        self.assertIn('src/app.py', request['changed_paths'])
        for name in ('policy.md', 'ui.md', 'src/app.py', 'tests/test_app.py', 'proposal.md', 'plan.json', 'draft.md'):
            self.assertIn(name, request['inputs'])
        self.assertEqual(request['criteria'], self.f.plan['criteria'])
        self.assertEqual(self.request()['request_id'], request['request_id'])

    def test_review_receives_prechange_tests_when_tests_are_replaced(self):
        self.f.put('tests/test_app.py', '# replacement test')
        self.f.cli('verify', '--change', 'retention', '--run')
        request = self.request()
        self.assertEqual(request['prior_tests']['tests/test_app.py']['content'], '# existing test')
        self.assertIn('tests/test_app.py', request['changed_paths'])

    def test_missing_old_test_baseline_blocks_review_request(self):
        path = self.f.root / '.sdd/runtime/retention.json'
        state = json.loads(path.read_text(encoding='utf-8'))
        state.pop('baseline_tests')
        path.write_text(json.dumps(state), encoding='utf-8')
        self.f.put('tests/test_app.py', '# replacement test')
        self.f.cli('verify', '--change', 'retention', '--run')
        result = self.f.cli('request-review', '--change', 'retention', expected=1)
        self.assertIn('baseline', result['error'])

    def test_legacy_cached_request_and_result_cannot_bypass_test_baseline(self):
        self.f.put('tests/test_app.py', '# replacement test')
        self.f.cli('verify', '--change', 'retention', '--run')
        request = self.request()
        path = self.f.root / '.sdd/runtime/retention.json'
        state = json.loads(path.read_text(encoding='utf-8'))
        state.pop('baseline_tests')
        state['review_request'].pop('prior_tests')
        path.write_text(json.dumps(state), encoding='utf-8')
        self.f.cli('request-review', '--change', 'retention', expected=1)
        self.submit(self.result(request), expected=1)

    def test_missing_baseline_cannot_be_bypassed_by_evidence_only_or_complete(self):
        self.f.put('tests/test_app.py', '# replacement test')
        self.f.cli('verify', '--change', 'retention', '--run')
        request = self.request()
        self.submit(self.result(request))
        path = self.f.root / '.sdd/runtime/retention.json'
        state = json.loads(path.read_text(encoding='utf-8'))
        state.pop('baseline_tests')
        state['review_request'] = None
        path.write_text(json.dumps(state), encoding='utf-8')
        self.f.cli('record-review', '--change', 'retention', '--evidence', 'reviewed', expected=1)
        self.f.cli('complete', '--change', 'retention', '--evidence', 'complete', expected=1)

    def test_spec_only_change_requires_unchanged_implementation_and_check_config(self):
        self.f.put('src/app.py', 'value = 1\n')
        self.f.cli('verify', '--change', 'retention', '--run')
        request = self.request()
        self.assertNotIn('src/app.py', request['changed_paths'])
        self.assertIn('src/app.py', request['inputs'])
        self.assertIn('.sdd/config.json', request['inputs'])
        self.assertEqual(request['checks'], self.f.config['checks'])
        result = self.result(request)
        result['inspected_paths'].remove('src/app.py')
        self.submit(result, expected=1)

    def test_discovered_helper_and_deleted_file_can_be_cited_with_freshness(self):
        self.f = test_sdd.WorkflowTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.put('lib/helper.py', 'def retain(): return False\n')
        self.f.put('legacy.py', 'old = True\n')
        self.f.plan['scope'].append('legacy.py')
        self.f.save_plan()
        self.f.prepare()
        self.f.approve()
        (self.f.root / 'legacy.py').unlink()
        self.f.cli('verify', '--change', 'retention', '--run')
        request = self.request()
        self.assertNotIn('lib/helper.py', request['inputs'])
        self.assertIn('lib/helper.py', request['evidence_files'])
        self.assertIsNone(request['evidence_files']['legacy.py'])
        result = self.result(request, 'changes_required')
        result['inspected_paths'].append('lib/helper.py')
        result['findings'] = [{'detail': 'The imported helper does not preserve records.',
                               'paths': ['lib/helper.py', 'policy.md', 'legacy.py']}]
        self.submit(result, expected=1)
        state = self.f.cli('status', '--change', 'retention')
        self.assertEqual(state['batch_review']['result']['findings'], result['findings'])
        request = self.request()
        result = self.result(request)
        result['inspected_paths'].append('lib/helper.py')
        self.f.put('lib/helper.py', 'def retain(): return True\n')
        self.submit(result, expected=1)

    def test_findings_cannot_cite_uncaptured_paths(self):
        request = self.request()
        result = self.result(request, 'changes_required')
        for name in ('../outside.py', '.sdd/runtime/unbound.json', 'missing.py'):
            result['findings'] = [{'detail': 'Unbound evidence', 'paths': [name]}]
            self.submit(result, expected=1)

    def test_manual_evidence_is_in_review_inputs(self):
        self.f.plan['criteria'][0]['manual'] = {'procedure': 'Observe cancellation state'}
        self.f.save_plan()
        self.f.cli('record-approval', '--change', 'retention', '--evidence', 'approved observation')
        self.f.cli('verify', '--change', 'retention', '--run')
        self.f.put('.sdd/runtime/observation.txt', 'Cancellation preserves the record.')
        self.f.cli('record-manual', '--change', 'retention', '--criterion', 'cancel',
                   '--reviewer', 'observer', '--result', 'pass', '--evidence-file', '.sdd/runtime/observation.txt')
        request = self.request()
        self.assertIn('.sdd/runtime/observation.txt', request['inputs'])
        self.assertEqual(request['manual']['cancel']['reviewer'], 'observer')
        self.f.put('.sdd/runtime/observation.txt', 'Actually failed')
        self.submit(self.result(request), expected=1)

    def test_manual_evidence_added_after_request_requires_fresh_review(self):
        self.f.plan['criteria'][0]['manual'] = {'procedure': 'Observe cancellation state'}
        self.f.save_plan()
        self.f.cli('record-approval', '--change', 'retention', '--evidence', 'approved observation')
        self.f.cli('verify', '--change', 'retention', '--run')
        old_request = self.request()
        self.assertEqual(old_request['manual'], {})
        self.f.put('.sdd/runtime/observation.txt', 'Cancellation preserves the record.')
        self.f.cli('record-manual', '--change', 'retention', '--criterion', 'cancel',
                   '--reviewer', 'observer', '--result', 'pass', '--evidence-file', '.sdd/runtime/observation.txt')
        self.submit(self.result(old_request), expected=1)
        self.assertFalse(self.f.cli('status', '--change', 'retention')['review_current'])
        new_request = self.request()
        self.assertNotEqual(old_request['request_id'], new_request['request_id'])
        self.assertIn('.sdd/runtime/observation.txt', new_request['inputs'])
        self.submit(self.result(new_request))

    def test_check_output_is_bounded_and_preserves_decode_failure(self):
        self.f.config['checks'][0]['argv'] = [sys.executable, '-c',
            'import sys; sys.stdout.buffer.write(b"x"*17000+b"\\xff"); sys.stderr.write("Ran 0 tests; skipped")']
        self.f.save_config()
        self.f.cli('record-approval', '--change', 'retention', '--evidence', 'approved output test')
        self.f.cli('verify', '--change', 'retention', '--run')
        request = self.request()
        output = request['verification']['results'][0]
        self.assertEqual(len(output['stdout']['text']), 16384)
        self.assertTrue(output['stdout']['truncated'])
        self.assertTrue(output['stdout']['decode_replacements'])
        self.assertIn('Ran 0 tests', output['stderr']['text'])

    def test_pending_review_cannot_use_legacy_evidence_shortcut(self):
        self.request()
        self.f.cli('record-review', '--change', 'retention', '--evidence', 'looks fine', expected=1)
        self.f.cli('complete', '--change', 'retention', '--evidence', 'done', expected=1)

    def test_clear_review_allows_complete(self):
        result = self.submit(self.result(self.request()))
        self.assertTrue(result['review_current'])
        self.f.cli('complete', '--change', 'retention', '--evidence', 'batch review done')

    def test_findings_and_inconclusive_block_complete(self):
        request = self.request()
        result = self.result(request, 'changes_required')
        result['findings'] = [{'detail': 'The code does not implement the preserved-record condition.', 'paths': ['policy.md', 'src/app.py']}]
        result['criteria'][0]['result'] = 'fail'
        self.assertEqual(self.submit(result, expected=1)['next_action'], 'revise_or_clarify')
        self.f.cli('complete', '--change', 'retention', '--evidence', 'done', expected=1)
        request = self.request()
        result = self.result(request, 'inconclusive')
        result['criteria'][0]['result'] = 'inconclusive'
        self.submit(result, expected=1)
        self.assertFalse(self.f.cli('status', '--change', 'retention')['review_current'])

    def test_missing_coverage_and_contradictory_pass_rejected(self):
        request = self.request()
        result = self.result(request)
        result['criteria'] = []
        self.submit(result, expected=1)
        result = self.result(request)
        result['inspected_paths'].remove('policy.md')
        self.submit(result, expected=1)
        result = self.result(request)
        result['findings'] = [{'detail': 'Missing implementation', 'paths': ['src/app.py']}]
        self.submit(result, expected=1)

    def test_stale_result_and_wrong_request_rejected(self):
        request = self.request()
        result = self.result(request)
        result['request_id'] = 'another-request'
        self.submit(result, expected=1)
        self.f.put('src/app.py', 'value = 3\n')
        self.submit(self.result(request), expected=1)
        self.f.cli('verify', '--change', 'retention', '--run')
        new_request = self.request()
        self.assertNotEqual(new_request['request_id'], request['request_id'])
        self.submit(self.result(request), expected=1)
        self.submit(self.result(new_request))
        self.f.put('src/app.py', 'value = 4\n')
        self.f.cli('complete', '--change', 'retention', '--evidence', 'done', expected=1)

    def test_review_requires_verification_and_findings_require_sources(self):
        self.f.put('src/app.py', 'value = 7\n')
        self.f.cli('request-review', '--change', 'retention', expected=1)
        self.f.cli('verify', '--change', 'retention', '--run')
        request = self.request()
        result = self.result(request, 'changes_required')
        result['findings'] = [{'detail': 'An unsupported claim without a source'}]
        self.submit(result, expected=1)

    def test_batch_event_requires_explicit_execution_and_current_spec_receipt(self):
        self.f.put('.sdd/freshness.json', json.dumps({'version': 1, 'roots': ['policy.md', 'ui.md']}))
        command = [sys.executable, str(SCRIPT.with_name('hooks.py')), '--root', str(self.f.root),
                   '--session', 'dev', '--event', 'implementation-ready', '--change', 'retention']
        proc = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        proc = subprocess.run(command + ['--run-checks'], capture_output=True, text=True)
        result = json.loads(proc.stdout)
        self.assertEqual(result['pipeline']['next_action'], 'refresh_specifications')
        self.assertNotIn('review_request', result['pipeline'])

    def test_file_events_do_not_dispatch_and_batch_event_does(self):
        self.f.put('.sdd/freshness.json', json.dumps({'version': 1, 'roots': ['policy.md', 'ui.md']}))
        # Freshness configuration changes the working-tree snapshot; verify again at the batch event.
        self.f.plan['scope'].append('.sdd/freshness.json')
        self.f.save_plan()
        self.f.cli('record-approval', '--change', 'retention', '--evidence', 'approved batch config')

        def hook(event, *extra):
            process = subprocess.run([sys.executable, str(SCRIPT.with_name('hooks.py')),
                                      '--root', str(self.f.root), '--session', 'dev', '--event', event,
                                      '--change', 'retention', *extra], capture_output=True, text=True)
            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
            return json.loads(process.stdout)

        first = hook('request')
        freshness.run(argparse.Namespace(root=self.f.root, session='dev', command='ack', hash=first['freshness']['hash']))
        for value in range(3, 6):
            self.f.put('src/app.py', f'value = {value}\n')
            self.assertNotIn('pipeline', hook('files-changed'))
        batch = hook('implementation-ready', '--run-checks')
        self.assertEqual(batch['pipeline']['next_action'], 'dispatch_review')
        self.assertFalse(batch['pipeline']['dispatch_performed'])
        self.assertFalse(batch['pipeline']['ready'])
        self.assertFalse(hook('completion')['completion']['ready'])
        request = batch['pipeline']['review_request']
        self.submit(self.result(request))
        self.assertTrue(hook('completion')['completion']['ready'])


if __name__ == '__main__':
    unittest.main()
