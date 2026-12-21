import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import payment_pilot


class PilotBoundaries(unittest.TestCase):
    def test_zero_token_limit_does_not_block_model_call(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name),max_tokens=0)
            with patch.object(payment_pilot,'run',side_effect=RuntimeError('process reached')) as runner:
                with self.assertRaisesRegex(RuntimeError,'process reached'):
                    pilot.cli(1,'proposal','request')
                runner.assert_called_once()

    def test_repair_can_change_only_tests(self):
        payload = dict(kind='implementation', files=[dict(path='tests/test_service.py', content='fixed')])
        self.assertEqual(payment_pilot.validated_files(payload, 'repair'), {'tests/test_service.py':'fixed'})
        with self.assertRaises(ValueError):
            payment_pilot.validated_files(payload, 'implementation')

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
                payment_pilot.validated_files(dict(kind='implementation',files=[dict(path=n,content='x') for n in names]),'implementation')

    def test_decision_has_no_edits_and_stops(self):
        with self.assertRaisesRegex(RuntimeError,'decision_required'):
            payment_pilot.validated_files(dict(kind='needs_decision',message='policy change',files=[]),'implementation')
        with self.assertRaises(ValueError):
            payment_pilot.validated_files(dict(kind='needs_decision',files=[dict(path='service.py',content='x')]),'implementation')

    def test_approved_snapshot_binds_review_and_stale_blocks(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name))
            for path in payment_pilot.SPEC_PATHS:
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
        self.assertFalse(payment_pilot.repair_required({'passed':True},
            {'status':'fail','violations':['approval-target-changed']},{'test_status':'not_provided'}))

    def pilot(self,base,**overrides):
        values=dict(root=base/'run',max_calls=2,max_tokens=10,timeout=1,
                    codex=Path('unused'),replay_from=None)
        values.update(overrides)
        return payment_pilot.Pilot(argparse.Namespace(**values))

    def test_budget_stops_before_process(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name),max_calls=0)
            with patch.object(payment_pilot,'run') as runner:
                with self.assertRaisesRegex(RuntimeError,'budget'):
                    pilot.cli(1,'implementation','current request')
                runner.assert_not_called()

    def test_completed_response_replayed_without_cli(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name); source=base/'source'
            path=source/'calls/01-stage1-implementation/response.json'
            path.parent.mkdir(parents=True)
            response=dict(kind='proposal',message='proposal',questions=[],files=[])
            path.write_text(json.dumps(response),encoding='utf-8')
            path.with_name('prompt.txt').write_text('current request',encoding='utf-8')
            payment_pilot.series.save(path.with_name('schema.json'),payment_pilot.ACTOR_SCHEMA)
            payment_pilot.series.save(source/'pilot-report.json',{'calls':[dict(stage=1,role='implementation',status='returned',total_tokens=4,requested_model='gpt-6.1-sol',requested_effort='medium')]})
            pilot=self.pilot(base,replay_from=source)
            with patch.object(payment_pilot,'run') as runner:
                self.assertEqual(pilot.cli(1,'implementation','current request'),response)
                runner.assert_not_called()
            self.assertEqual(pilot.calls[0]['total_tokens'],4)

    def test_replay_rejects_changed_context_without_model_call(self):
        with tempfile.TemporaryDirectory() as name:
            base=Path(name); source=base/'source'
            path=source/'calls/01-stage1-implementation/response.json'
            path.parent.mkdir(parents=True)
            path.write_text('{}',encoding='utf-8')
            path.with_name('prompt.txt').write_text('old request',encoding='utf-8')
            payment_pilot.series.save(path.with_name('schema.json'),payment_pilot.ACTOR_SCHEMA)
            payment_pilot.series.save(source/'pilot-report.json',{'calls':[dict(stage=1,role='implementation',status='returned',requested_model='gpt-6.1-sol',requested_effort='medium')]})
            pilot=self.pilot(base,replay_from=source)
            with patch.object(payment_pilot,'run') as runner:
                with self.assertRaisesRegex(RuntimeError,'cannot reuse'):
                    pilot.cli(1,'implementation','changed request')
                runner.assert_not_called()

    def test_proposal_cannot_write_implementation(self):
        with tempfile.TemporaryDirectory() as name:
            pilot=self.pilot(Path(name))
            with self.assertRaisesRegex(ValueError,'before approval'):
                pilot.apply(None,dict(kind='proposal',files=[dict(path='service.py',content='bad')]),'bad')


if __name__=='__main__': unittest.main()
