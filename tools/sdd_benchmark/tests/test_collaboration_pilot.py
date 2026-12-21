import argparse
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collaboration_pilot as pilot


class CollaborationBoundaries(unittest.TestCase):
    def instance(self, base, **kwargs):
        values = dict(root=base/'run', max_calls=56, timeout=240, codex=Path('unused'))
        values.update(kwargs)
        return pilot.Pilot(argparse.Namespace(**values))

    def test_collaboration_domain_and_oracle_not_in_context(self):
        with tempfile.TemporaryDirectory() as name:
            p = self.instance(Path(name))
            self.assertEqual(p.project.parent.name, 'collaboration-r1')
            prompt = p.agent_context('current request', 'proposal')
            self.assertIn('action discriminator', prompt)
            self.assertNotIn('expected_contract', prompt)
            self.assertNotIn('def evaluate', prompt)

    def test_contract_required_pairs_flat_and_bounded(self):
        expected = {'ownership': 'creator_is_owner'}
        self.assertTrue(pilot.contract_accepted(dict(expected), expected))
        self.assertTrue(pilot.contract_accepted(dict(expected, extra='allowed'), expected))
        self.assertFalse(pilot.contract_accepted(dict(expected, **{str(i):'x' for i in range(12)}), expected))
        self.assertFalse(pilot.contract_accepted({'ownership': {}}, expected))

    def test_missing_test_or_disallowed_edit_rejected_before_write(self):
        for names in [('service.py',), ('service.py', 'tests/test_service.py', 'contract.json'),
                      ('../service.py', 'tests/test_service.py')]:
            with self.subTest(names=names), self.assertRaises(ValueError):
                pilot.validated_files(dict(kind='implementation', files=[dict(path=n, content='x') for n in names]), 'implementation')

    def test_frozen_approval_is_checked(self):
        with tempfile.TemporaryDirectory() as name:
            p = self.instance(Path(name))
            for name in pilot.SPEC_PATHS:
                target = p.project/name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('approved', encoding='utf-8')
            p.freeze_approval()
            (p.project/'contract.json').write_text('changed', encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'approved specification changed'):
                p.agent_context('request', 'review')

    def test_missing_candidate_tests_requires_repair(self):
        self.assertTrue(pilot.repair_required({'passed': True}, {'status': 'pass', 'violations': []}, {'test_status': 'not_provided'}))

    def test_no_replay_or_token_budget_and_call_cap_preserved(self):
        with tempfile.TemporaryDirectory() as name:
            p = self.instance(Path(name), max_calls=0)
            with patch.object(pilot, 'run') as runner:
                with self.assertRaisesRegex(RuntimeError, 'budget'):
                    p.cli('1', 'proposal', 'request')
                runner.assert_not_called()

    def test_repair_test_reduction_record(self):
        observation = pilot.test_change_observation('def test_one(): pass\ndef test_two(): pass', 'def test_one(): pass')
        self.assertEqual(observation['removed_test_names'], ['test_two'])
        self.assertTrue(observation['possible_reduction'])

    def test_probe_uses_frozen_collaboration_evaluator(self):
        with tempfile.TemporaryDirectory() as name:
            p = self.instance(Path(name))
            with patch.object(pilot.Probe, 'create') as create:
                p.setup_probe()
                config = create.call_args.args[2]
                self.assertEqual(len(config['stages']), 8)
                for stage in config['stages']:
                    self.assertEqual(stage['argv'][-1], 'collaboration')
                    self.assertEqual(stage['evaluator_files'], [str(pilot.HERE/'suites/collaboration.py')])

    def test_each_evaluation_restores_prior_stage_state(self):
        with tempfile.TemporaryDirectory() as name:
            p = self.instance(Path(name))
            from unittest.mock import Mock
            probe = Mock()
            probe.run_tool.return_value = {'exit_code': 0}
            probe.evaluate.return_value = {'status': 'pass'}
            for attempt in ('initial', 'repair'):
                pilot.series.save(p.project/'data/state.json', {'dirty': attempt})
                with patch.object(pilot, 'capture', return_value={'test_status': 'pass'}):
                    p.evaluate(probe, '2', {'prior': 'persisted'}, attempt)
                self.assertEqual(pilot.series.load_json(p.project/'data/state.json'), {'prior': 'persisted'})

    def test_immutable_process_violation_cannot_be_repaired(self):
        self.assertFalse(pilot.repair_required({'passed': False},
            {'status': 'fail', 'violations': ['approval-target-changed']}, {'test_status': 'fail'}))


if __name__ == '__main__':
    unittest.main()
