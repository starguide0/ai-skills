import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import payment_pilot
import inventory_pilot
import collaboration_pilot


class FinalGuards(unittest.TestCase):
    def test_invalid_repair_batch_rejected_before_payload_or_source_write(self):
        for module in (payment_pilot, inventory_pilot, collaboration_pilot):
            with self.subTest(module=module.__name__), tempfile.TemporaryDirectory() as folder:
                root = Path(folder) / 'run'
                kwargs = dict(root=root, max_calls=3, max_tokens=0, timeout=1, codex=Path('unused'))
                if module is payment_pilot:
                    kwargs['replay_from'] = None
                pilot = module.Pilot(argparse.Namespace(**kwargs))
                for name in module.SPEC_PATHS:
                    path = pilot.project/name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('approved', encoding='utf-8')
                pilot.freeze_approval()
                source = pilot.project/'service.py'
                source.write_text('before = 1\n', encoding='utf-8')
                payload = {'kind':'implementation', 'files':[
                    {'path':'service.py','content':'after = 2\n'},
                    {'path':'tests/test_service.py','content':'@@\n    broken\n'}]}
                with self.assertRaisesRegex(ValueError, 'invalid Python replacement'):
                    pilot.apply(None, payload, 'bad', role='repair')
                self.assertEqual(source.read_text(encoding='utf-8'), 'before = 1\n')
                self.assertFalse((pilot.root/'bad.json').exists())

    def test_activity_state_is_tested_before_stage_assessment(self):
        for module in (payment_pilot, inventory_pilot, collaboration_pilot):
            with self.subTest(module=module.__name__), tempfile.TemporaryDirectory() as folder:
                kwargs = dict(root=Path(folder)/'run', max_calls=3, max_tokens=0, timeout=1, codex=Path('unused'))
                if module is payment_pilot:
                    kwargs['replay_from'] = None
                pilot = module.Pilot(argparse.Namespace(**kwargs))
                sequence = []
                class Probe:
                    def observe(self, boundary): pass
                    def run_tool(self, argv, timeout):
                        sequence.append('activity')
                        module.series.save(pilot.project/'data/state.json', {'after': True})
                        return {'exit_code':0}
                    def message(self, *args): pass
                    def evaluate(self):
                        sequence.append('assessment')
                        return {'status':'pass'}
                def post_checks(_root):
                    self.assertEqual(module.series.load_json(pilot.project/'data/state.json'), {'after': True})
                    sequence.append('tests')
                    print(json.dumps({'test_status':'fail'}))
                with patch.object(module.candidate_checks, 'check', side_effect=post_checks):
                    result = pilot.evaluate(Probe(), '1', {}, 'tag')
                self.assertEqual(sequence, ['activity', 'tests', 'assessment'])
                self.assertEqual(result['post_activity_tests']['test_status'], 'fail')


if __name__ == '__main__': unittest.main()
