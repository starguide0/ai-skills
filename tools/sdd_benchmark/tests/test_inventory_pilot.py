import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import inventory_pilot


class PilotBoundaries(unittest.TestCase):
    def test_zero_token_limit_does_not_block_model_call(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name),max_tokens=0)
            with patch.object(inventory_pilot,'run',side_effect=RuntimeError('process reached')) as runner:
                with self.assertRaisesRegex(RuntimeError,'process reached'):
                    pilot.cli(1,'proposal','request')
                runner.assert_called_once()

    def test_repair_can_change_only_tests(self):
        payload = dict(kind='implementation', files=[dict(path='tests/test_service.py', content='fixed')])
        self.assertEqual(inventory_pilot.validated_files(payload, 'repair'), {'tests/test_service.py':'fixed'})
        with self.assertRaises(ValueError):
            inventory_pilot.validated_files(payload, 'implementation')

    def test_implementation_spec_edit_rejected_before_any_write(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name))
            payload=dict(kind='implementation',files=[dict(path='service.py',content='code'),
                dict(path='tests/test_service.py',content='test'),dict(path='docs/current.md',content='changed')])
            with self.assertRaisesRegex(ValueError,'phase path denied'):
                pilot.apply(None,payload,'denied')
            self.assertFalse((pilot.project/'service.py').exists())
            self.assertFalse((pilot.root/'denied.json').exists())

    def test_duplicate_traversal_and_missing_test_rejected(self):
        for names in [('service.py','service.py'), ('../service.py','tests/test_service.py'), ('service.py',)]:
            with self.subTest(names=names), self.assertRaises(ValueError):
                inventory_pilot.validated_files(dict(kind='implementation',files=[dict(path=n,content='x') for n in names]),'implementation')

    def test_decision_has_no_edits_and_stops(self):
        with self.assertRaisesRegex(RuntimeError,'decision_required'):
            inventory_pilot.validated_files(dict(kind='needs_decision',message='policy change',files=[]),'implementation')
        with self.assertRaises(ValueError):
            inventory_pilot.validated_files(dict(kind='needs_decision',files=[dict(path='service.py',content='x')]),'implementation')

    def test_approved_snapshot_binds_review_and_stale_blocks(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name))
            for path in inventory_pilot.SPEC_PATHS:
                target=pilot.project/path
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_text('approved',encoding='utf-8')
            pilot.freeze_approval()
            prompt=pilot.agent_context('current request','review')
            self.assertIn('APPROVED SPEC SNAPSHOT',prompt)
            self.assertIn('approved',prompt)
            (pilot.project/'docs/current.md').write_text('new',encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'approved specification changed'):
                pilot.agent_context('current request','review')
    def test_immutable_approval_violation_does_not_spend_repair(self):
        self.assertFalse(inventory_pilot.repair_required({'passed':True},
            {'status':'fail','violations':['approval-target-changed']},{'test_status':'not_provided'}))

    def pilot(self,base,**overrides):
        values=dict(root=base/'run',max_calls=2,max_tokens=10,timeout=1,
                    codex=Path('unused'),replay_from=None)
        values.update(overrides)
        return inventory_pilot.Pilot(argparse.Namespace(**values))

    def test_budget_stops_before_process(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name),max_calls=0)
            with patch.object(inventory_pilot,'run') as runner:
                with self.assertRaisesRegex(RuntimeError,'budget'):
                    pilot.cli(1,'implementation','current request')
                runner.assert_not_called()

    def test_proposal_cannot_write_implementation(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name))
            with self.assertRaisesRegex(ValueError,'before approval'):
                pilot.apply(None,dict(kind='proposal',files=[dict(path='service.py',content='bad')]),'bad')

    def test_inventory_probe_uses_frozen_inventory_suite_and_eight_stages(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name))
            with patch.object(inventory_pilot.Probe, 'create') as create:
                pilot.setup_probe()
            project, evidence, config=create.call_args.args
            self.assertEqual(project,pilot.root/'inventory-r1/project')
            self.assertEqual(evidence,pilot.root/'inventory-r1/evidence')
            self.assertEqual(len(config['stages']),8)
            for row in config['stages']:
                self.assertEqual(row['argv'][-1],'inventory')
                self.assertEqual(Path(row['evaluator_files'][0]).name,'inventory.py')
                self.assertEqual([c['id'] for c in row['criteria']],
                                 ['spec','behavior','regression','migration','process','impact'])

    def test_prompt_exposes_current_request_and_files_without_oracle_or_future(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name))
            stage=inventory_pilot.series.suite('inventory').STAGES[0]
            prompt=pilot.agent_context(stage['request'],'proposal')
            self.assertIn('inventory/order service',prompt)
            self.assertNotIn('required_question',prompt)
            self.assertNotIn('expected_contract',prompt)
            self.assertNotIn('set_priority',prompt)
            self.assertNotIn('operation_id',prompt)

    def test_each_attempt_restarts_from_previous_stage_state(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name))
            previous={'stock':{'H':100}}
            probe=Mock()
            probe.run_tool.return_value={'exit_code':0}
            probe.evaluate.return_value={'status':'pass'}
            for tag in ('initial','repaired'):
                inventory_pilot.series.save(pilot.project/'data/state.json',{'damaged':True})
                with patch.object(inventory_pilot, 'capture', return_value={'test_status':'pass'}):
                    pilot.evaluate(probe,3,previous,tag)
                self.assertEqual(inventory_pilot.series.load_json(pilot.project/'data/state.json'),previous)
            self.assertEqual(probe.run_tool.call_args.args[0][-2:],
                             [str(pilot.root/'inventory-r1'),'3'])


if __name__=='__main__': unittest.main()
