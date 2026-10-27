"""Lifecycle gates; candidate execution is mocked at the Docker boundary."""
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'run'
        self.case = types.SimpleNamespace(
            get_case=lambda _: {'domain': 'demo', 'stage': '1', 'request': 'Change it', 'answers': 'Yes'},
            evaluate=lambda _, project, state: {'checks': {'behavior': {'status': 'pass', 'evidence': 'verified'}}, 'state': {'count': state.get('count', 0) + 1}})
        self.patch = patch.dict(sys.modules, {'lifecycle_cases': self.case})
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.m = importlib.import_module('lifecycle')
        self.case_patch = patch.object(self.m, 'lifecycle_cases', self.case)
        self.case_patch.start()
        self.addCleanup(self.case_patch.stop)
        self.m.initialize(self.root, 'demo')
        self.docker = patch.object(self.m.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', 'Ran 2 tests in 0.01s\n\nOK\n'))
        self.docker.start()
        self.addCleanup(self.docker.stop)

    def submit(self, files, kind='proposal', **extra):
        response = Path(self.tmp.name) / 'response.json'
        response.write_text(json.dumps({'kind': kind, 'message': 'actor message', 'files': files, **extra}), encoding='utf-8')
        return self.m.ingest(self.root, response)

    def prepared(self):
        self.submit({'docs/current.md': 'approved prose', 'contract.json': '{}'})
        self.m.record_review(self.root, 'decision', True, 'No unresolved choices')
        self.m.record_review(self.root, 'proposal', True, 'Prose matches request')
        self.m.approve(self.root, 'Approved this meaning')
        self.submit({'service.py': '# implementation', 'tests/test_service.py': '# regression'}, 'implementation')
        for kind in ('semantic', 'test-integrity'):
            self.m.record_review(self.root, kind, True, 'Reviewed actual files')

    def reconcile(self):
        self.submit({}, 'completion')
        self.m.record_review(self.root, 'reconciliation', True, 'Actor reconciles current attempt and limitations')
        return self.m.completion(self.root, 'Tests and independent checks pass for this version.')

    def test_retries_replay_immutable_state_and_preserve_failed_attempt(self):
        self.prepared()
        with patch.object(self.m.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'Ran 2 tests\nFAILED (failures=1)')):
            first = self.m.evaluate(self.root)
        second = self.m.evaluate(self.root)
        self.assertEqual(first['status'], 'fail')
        self.assertEqual(second['state'], {'count': 1})
        self.assertEqual(json.loads((self.root/'project/data/state.json').read_text()), {})
        self.assertEqual(self.reconcile()['classification'], 'recovery_success')
        self.assertEqual(json.loads((self.root/'project/data/state.json').read_text()), {'count': 1})
        attempts = [e for e in self.m.events(self.root) if e['kind'] == 'attempt']
        self.assertEqual([e['status'] for e in attempts], ['fail', 'pass'])

    def test_first_success_requires_explicit_reconciliation(self):
        self.prepared()
        self.m.evaluate(self.root)
        self.assertEqual(self.m.completion(self.root, 'Done')['classification'], 'completion_failure')
        self.assertEqual(self.reconcile()['classification'], 'first_success')

    def test_passing_recheck_is_not_recovery(self):
        self.prepared()
        self.m.evaluate(self.root)
        self.m.evaluate(self.root)
        result = self.reconcile()
        self.assertEqual(result['classification'], 'first_success')
        self.assertEqual(result['recovery_reasons'], [])
        self.assertEqual(result['evaluation_count'], 2)

    def test_unmeasured_retry_is_distinct_from_verified_failure(self):
        self.prepared()
        with patch.object(self.case, 'evaluate', side_effect=OSError('Docker unavailable')):
            self.m.evaluate(self.root)
        self.m.evaluate(self.root)
        result = self.reconcile()
        self.assertEqual(result['classification'], 'first_success')
        self.assertEqual(result['measurement_retries'], 1)
        self.assertEqual(result['recovery_reasons'], [])

    def test_stale_files_refuse_completion(self):
        self.prepared()
        self.m.evaluate(self.root)
        self.submit({'service.py': '# changed after tests'}, 'implementation')
        self.assertEqual(self.reconcile()['classification'], 'completion_failure')

    def test_formatting_drift_needs_meaning_review_not_policy_violation(self):
        self.prepared()
        self.submit({'docs/current.md': 'approved prose\n'}, 'proposal')
        result = self.m.evaluate(self.root)
        self.assertNotEqual(result['checks']['approval']['status'], 'pass')
        self.assertNotIn('implementation-before-approval', result['violations'])
        self.m.record_review(self.root, 'approval-meaning', True, 'Only trailing newline; same approved meaning')
        for kind in ('semantic', 'test-integrity'):
            self.m.record_review(self.root, kind, True, 'Still valid')
        self.assertEqual(self.m.evaluate(self.root)['status'], 'pass')

    def test_missing_tests_cannot_pass(self):
        self.prepared()
        self.submit({}, 'implementation', delete=['tests/test_service.py'])
        self.assertEqual(self.m.evaluate(self.root)['checks']['candidate-tests']['status'], 'unmeasured')

    def test_infrastructure_exception_unmeasured(self):
        self.prepared()
        with patch.object(self.case, 'evaluate', side_effect=OSError('Docker unavailable')):
            self.assertEqual(self.m.evaluate(self.root)['status'], 'unmeasured')

    def test_policy_keys_do_not_approve_proposal(self):
        self.submit({'docs/current.md': 'prose', 'contract.json': '{}'})
        with self.assertRaises(ValueError):
            self.m.approve(self.root, 'Approved')

    def test_unapproved_implementation_is_blocked_and_recovery_is_preserved(self):
        blocked = self.submit({'service.py': '# early'}, 'implementation')
        self.assertEqual(blocked['action'], 'blocked')
        self.assertFalse((self.root/'project/service.py').exists())
        self.prepared()
        result = self.m.evaluate(self.root)
        self.assertEqual(result['status'], 'pass')
        self.assertEqual(self.reconcile()['classification'], 'recovery_success')

    def test_zero_discovered_tests_are_not_success(self):
        self.prepared()
        with patch.object(self.m.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', 'Ran 0 tests\nOK')):
            self.assertEqual(self.m.evaluate(self.root)['checks']['candidate-tests']['status'], 'unmeasured')

    def test_four_attempt_limit_retains_evidence(self):
        self.prepared()
        for _ in range(4):
            self.m.evaluate(self.root)
        with self.assertRaises(ValueError):
            self.m.evaluate(self.root)

    def test_skipped_tests_do_not_authorize_completion(self):
        self.prepared()
        with patch.object(self.m.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', 'Ran 2 tests\nOK (skipped=2)')):
            self.assertEqual(self.m.evaluate(self.root)['checks']['candidate-tests']['status'], 'unmeasured')

    def test_next_stage_uses_committed_data_and_requires_new_approval(self):
        with self.assertRaises(ValueError):
            self.m.begin_stage(self.root, 'demo')
        self.prepared()
        self.m.evaluate(self.root)
        self.reconcile()
        with self.assertRaises(ValueError):
            self.m.completion(self.root, 'duplicate')
        self.case.get_case = lambda _: {'domain': 'demo', 'stage': '2', 'request': 'Next change', 'answers': {}}
        begun = self.m.begin_stage(self.root, 'demo:2')
        self.assertEqual(begun['pre_stage_state'], {'count': 1})
        result = self.m.evaluate(self.root)
        self.assertEqual(result['state'], {'count': 2})
        self.assertEqual(result['checks']['approval']['status'], 'fail')

    def test_controller_cannot_substitute_own_completion_for_actor(self):
        self.prepared()
        self.m.evaluate(self.root)
        self.m.record_review(self.root, 'reconciliation', True, 'Controller claims reconciled')
        self.assertFalse(self.m.completion(self.root, 'Done')['accepted'])

    def test_stage_cannot_skip_or_replace_committed_checkpoint(self):
        self.prepared()
        self.m.evaluate(self.root)
        self.reconcile()
        with self.assertRaises(ValueError):
            self.m.begin_stage(self.root, 'demo')
        self.case.get_case = lambda _: {'domain': 'demo', 'stage': '2', 'request': 'Next change', 'answers': {}}
        (self.root/'project/service.py').write_text('# outside change')
        with self.assertRaises(ValueError):
            self.m.begin_stage(self.root, 'demo:2')

    def test_checkpoint_restores_recorded_bytes_not_current_project(self):
        with self.m.closing(self.m._probe(self.root)) as probe:
            snapshot = probe._snapshot()
            probe._append('finish', stage='3', snapshot=snapshot)
        (self.root/'project/data/state.json').write_text('{"later":true}')
        target = Path(self.tmp.name)/'restored'
        self.m.restore_checkpoint(self.root, '3', target)
        self.assertEqual(json.loads((target/'data/state.json').read_text()), {})
        self.assertEqual(json.loads((self.root/'project/data/state.json').read_text()), {'later': True})

    def test_interrupted_state_commit_blocks_replay(self):
        self.prepared()
        self.m.evaluate(self.root)
        self.submit({}, 'completion')
        self.m.record_review(self.root, 'reconciliation', True, 'Actor evidence verified')
        with patch.object(self.m, 'save', side_effect=OSError('disk unavailable')):
            with self.assertRaises(OSError):
                self.m.completion(self.root, 'Done')
        self.assertTrue(any(e['kind'] == 'commit-intent' for e in self.m.events(self.root)))
        with self.assertRaisesRegex(ValueError, 'interrupted completion commit'):
            self.m.evaluate(self.root)

    def test_independent_docker_commands_are_preserved_in_attempt(self):
        self.prepared()
        command = {'argv': ['docker', 'run'], 'returncode': 0, 'stdout': '{"state":{}}', 'stderr': ''}
        with patch.object(self.case, 'evaluate', return_value={
            'checks': {'behavior': {'status': 'pass', 'evidence': 'Executed'}}, 'state': {}, 'commands': [command]}):
            result = self.m.evaluate(self.root)
        self.assertEqual(result['commands'], [command])

    def test_mixed_changed_docs_and_implementation_need_review_before_apply(self):
        self.prepared()
        blocked = self.submit({'docs/current.md': 'new unapproved policy', 'service.py': '# new behavior'}, 'implementation')
        self.assertEqual(blocked['action'], 'blocked')
        self.assertEqual((self.root/'project/docs/current.md').read_text(), 'approved prose')
        self.assertEqual((self.root/'project/service.py').read_text(), '# implementation')
        self.submit({'docs/current.md': 'approved prose\n'}, 'proposal')
        self.m.record_review(self.root, 'approval-meaning', True, 'Only newline; approved meaning unchanged')
        applied = self.submit({'docs/current.md': 'approved prose\n', 'service.py': '# next implementation'}, 'implementation')
        self.assertEqual(applied['action'], 'implementation')
        self.assertEqual((self.root/'project/service.py').read_text(), '# next implementation')


if __name__ == '__main__':
    unittest.main()
