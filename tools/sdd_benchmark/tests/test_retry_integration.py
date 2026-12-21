import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import langgraph_pilot as pilot
import langgraph_fixture as fixture
import langgraph_verification as evidence
from retry_policy import RetryStopped, load_policy


class RetryIntegration(unittest.TestCase):
    def bridge(self, **settings):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        parent = Path(temporary.name)
        policy = parent / 'policy.json'
        pilot.save(policy, {**load_policy(), **settings})
        root = parent / 'run'
        pilot.prepare(root, policy)
        old = pilot.process_runner.run
        self.addCleanup(setattr, pilot.process_runner, 'run', old)
        bridge = pilot.Bridge(root, 'payment')
        bridge.stage = 1
        pilot.save(bridge.project / 'evidence/prior-state.json', {'domain': 'payment', 'stage': 1, 'state': {}})
        return bridge

    def test_config_is_frozen_and_zero_stops_before_dispatch(self):
        b = self.bridge(max_retries_per_stage=0)
        action = Mock()
        with self.assertRaisesRegex(RetryStopped, 'budget_exhausted'):
            b.correct('proposal', 'failure', action)
        action.assert_not_called()
        self.assertEqual(b.freeze['retry_policy']['max_retries_per_stage'], 0)

    def test_frozen_answer_copy_cannot_be_changed_by_a_correction(self):
        b = self.bridge()
        oracle = b.project / '.sdd/review-evidence/suite.py'
        with self.assertRaisesRegex(RetryStopped, 'protected_input_changed'):
            b.correct('test_fixture', 'failure', lambda: oracle.write_text('changed expected answers'))
        self.assertEqual(b.report['retries']['1']['stopped']['reason'], 'protected_input_changed')

    def test_canonical_specification_cannot_be_changed_by_a_correction(self):
        b = self.bridge()
        cfg = pilot.series.load_json(b.project / '.sdd/config.json')
        cfg['documents'] = [{'path': 'specs/api.json'}]
        pilot.save(b.project / '.sdd/config.json', cfg)
        pilot.save(b.project / 'specs/api.json', {'rules': ['approved']})
        with self.assertRaisesRegex(RetryStopped, 'protected_input_changed'):
            b.correct('test_fixture', 'failure', lambda: pilot.save(b.project / 'specs/api.json', {'rules': ['different']}))

    def test_fixture_and_evidence_use_budget_already_spent_on_proposal(self):
        b = self.bridge()
        (b.project / 'service.py').write_text('candidate source is never imported')
        cfg = pilot.series.load_json(b.project / '.sdd/config.json')
        cfg['documents'] = [{'path': 'specs/api.json'}]
        pilot.save(b.project / '.sdd/config.json', cfg)
        pilot.save(b.project / 'specs/api.json', {'version': 1, 'id': 'api', 'title': 'API', 'inputs': {}, 'rules': [
            {'id': 'behavior', 'title': 'Behavior', 'kind': 'review', 'depends_on': [], 'description': 'Preserve the approved service behavior.'}]})
        probe = {'script': 'assert True', 'unresolved': [], 'source_sha256': pilot.digest(b.project / 'service.py'),
                 'canonical_hashes': {'specs/api.json': pilot.digest(b.project / 'specs/api.json')}}
        pilot.save(b.project / '.sdd/runtime/semantic-probe.json', probe)
        spec_bytes = (b.project / 'specs/api.json').read_bytes()
        oracle = b.project / '.sdd/review-evidence/suite.py'
        oracle_bytes = oracle.read_bytes()
        b.correct('proposal', 'wrong draft status', lambda: None)
        b.verification_reply = Mock(return_value={'status': 'implementation_defect', 'reason': 'Actual code failure',
            'normative_references': [], 'insertions': [], 'byte_comparators': []})
        with patch.object(fixture.checks, 'execute_probe', return_value={'exit_code': 1, 'stderr': 'behavior mismatch', 'stdout': ''}):
            fixture.prepare(b, SimpleNamespace(change='unit'))
        b.verification_reply.assert_called_once()
        state = {'review_result': {'verdict': 'inconclusive', 'findings': ['missing coverage']}}
        with patch.object(evidence.codex_review, 'dispatch', return_value=({}, 1)), \
             patch.object(evidence.sdd, 'read_json', side_effect=[state, copy.deepcopy(probe)]), \
             patch.object(evidence.sdd, 'config', return_value=cfg), \
             patch.object(evidence.sdd, 'assess', return_value={'approval_current': True, 'mechanically_ready': True, 'problems': []}):
            with self.assertRaisesRegex(RetryStopped, 'budget_exhausted'):
                evidence.review_with_evidence(b, SimpleNamespace(change='unit'))
        self.assertEqual([x['kind'] for x in b.report['retries']['1']['attempts']], ['proposal', 'test_fixture'])
        self.assertEqual(b.verification_reply.call_count, 1)
        self.assertEqual((b.project / 'specs/api.json').read_bytes(), spec_bytes)
        self.assertEqual(oracle.read_bytes(), oracle_bytes)
        self.assertEqual(pilot.series.load_json(b.project / '.sdd/runtime/semantic-probe.json'), probe)

    def test_restarting_requests_does_not_escape_repeat_stop(self):
        b = self.bridge()
        starts = []
        def operation(method, *args):
            if method == 'start':
                starts.append(args[0])
                return {}
            return {'phase': 'blocked', 'error': 'same unresolved failure'}
        b.operation = operation
        b.run()
        self.assertEqual(len(starts), 2)
        self.assertEqual(b.report['status'], 'stopped')
        self.assertEqual(b.report['stages'][0]['status'], 'blocked')
        self.assertTrue(all(row['status'] == 'not_reached' for row in b.report['stages'][1:]))
        self.assertEqual(b.report['retries']['1']['stopped']['reason'], 'repeated_failure')


if __name__ == '__main__':
    unittest.main()
