"""Evaluator-only tests. No candidate module import and no Docker process runs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lifecycle_cases as cases


def completed(code=0, stdout='', stderr=''):
    return subprocess.CompletedProcess(['docker'], code, stdout, stderr)


class LifecycleCaseTests(unittest.TestCase):
    def test_pilots_and_all_natural_requests(self):
        expected = {'policy-discovery': ('collaboration-r2', '5', '6'),
                    'test-maintenance': ('inventory-r1', '5', '6'),
                    'canonical-consistency': ('collaboration-r1', '7', '8')}
        for name, (run, seed_stage, stage) in expected.items():
            case = cases.get_case(name)
            self.assertEqual(Path(case['seed']['run']).name, run)
            self.assertEqual((case['seed']['stage'], case['stage']), (seed_stage, stage))
        for domain in cases.REQUESTS:
            for number in range(1, 9):
                case = cases.get_case(f'{domain}:{number}')
                self.assertEqual(case['stage'], str(number))
                self.assertNotIn('clarify', case['request'])
                self.assertNotIn('unspecified', case['request'])
                self.assertEqual(set(case['answers']), set(case['decisions']))

    def test_unavailable_docker_is_unmeasured(self):
        with patch.object(cases.subprocess, 'run', side_effect=FileNotFoundError('docker')):
            result = cases.evaluate('policy-discovery', '.', {})
        self.assertTrue(all(c['status'] == 'unmeasured' for c in result['checks'].values()))
        self.assertIn('launch_error', result['commands'][0])

    def test_docker_launch_exit_is_unmeasured(self):
        for code in (125, 126, 127):
            with self.subTest(code=code), patch.object(cases.subprocess, 'run', return_value=completed(code, stderr='launch failure')):
                result = cases.evaluate('test-maintenance', '.', {})
                self.assertEqual(result['checks']['activities']['status'], 'unmeasured')
                self.assertEqual(result['commands'][0]['returncode'], code)

    def test_candidate_python_error_is_fail_with_command_evidence(self):
        with patch.object(cases.subprocess, 'run', return_value=completed(1, stderr='SyntaxError: bad service.py')):
            result = cases.evaluate('policy-discovery', '.', {})
        self.assertTrue(all(c['status'] == 'fail' for c in result['checks'].values()))
        command = result['commands'][0]
        self.assertIn('SyntaxError', command['stderr'])
        self.assertIn('--read-only', command['argv'])
        module = cases.series.suite('collaboration')
        payload = json.dumps({'state': {}, 'operations': module.STAGES[5]['activities']})
        self.assertEqual(command['input_sha256'], hashlib.sha256(payload.encode()).hexdigest())

    def test_candidate_protocol_errors_are_fail(self):
        for stdout in ('debug print\n{}', json.dumps({'state': [], 'results': []}),
                       json.dumps({'state': {}, 'results': []})):
            with self.subTest(stdout=stdout), patch.object(cases.subprocess, 'run', return_value=completed(stdout=stdout)):
                result = cases.evaluate('canonical-consistency', '.', {})
                self.assertEqual(result['checks']['activities']['status'], 'fail')
                self.assertNotIn('repeat_lifecycle', result['checks'])

    def test_valid_transport_wrong_behavior_fails_oracle(self):
        def wrong_answer(argv, **kwargs):
            data = json.loads(kwargs['input'])
            return completed(stdout=json.dumps({'state': data['state'], 'results': [
                {'ok': True, 'value': {'error': 'forbidden'}} for _ in data['operations']]}))
        with patch.object(cases.subprocess, 'run', side_effect=wrong_answer):
            result = cases.evaluate('policy-discovery', '.', {})
        self.assertEqual(result['checks']['repeat_lifecycle']['status'], 'fail')
        self.assertEqual(result['checks']['behavior']['status'], 'fail')
        self.assertEqual(result['checks']['migration_idempotence']['status'], 'pass')

    def test_wrong_exception_type_does_not_satisfy_rejection(self):
        def wrong_type(argv, **kwargs):
            data = json.loads(kwargs['input'])
            return completed(stdout=json.dumps({'state': data['state'], 'results': [
                {'ok': False, 'type': 'KeyError', 'error': 'missing'} for _ in data['operations']]}))
        with patch.object(cases.subprocess, 'run', side_effect=wrong_type):
            result = cases.evaluate('test-maintenance', '.', {})
        self.assertEqual(result['checks']['behavior']['status'], 'fail')
        self.assertIn('Expected ValueError', result['checks']['behavior']['evidence'])

    def test_timeout_is_explicitly_uncertain_and_cleanup_recorded(self):
        with patch.object(cases.subprocess, 'run', side_effect=[subprocess.TimeoutExpired(['docker'], 35), completed()]) as run:
            result = cases.evaluate('policy-discovery', '.', {})
        self.assertEqual(run.call_count, 2)
        self.assertEqual(result['checks']['activities']['status'], 'unmeasured')
        self.assertIn('unresolved', result['checks']['activities']['evidence'])
        self.assertEqual(result['commands'][0]['cleanup']['argv'][:3], ['docker', 'rm', '-f'])


if __name__ == '__main__':
    unittest.main()
