import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import series


class SeriesTests(unittest.TestCase):
    def test_suites_have_eight_closed_public_contracts(self):
        for name in ('payment','inventory','collaboration'):
            module = series.suite(name)
            self.assertEqual([str(s['id']) for s in module.STAGES], list(map(str, range(1,9))))
            self.assertEqual(len([s for s in module.STAGES if s['required_question']]), 3)
            for stage in module.STAGES:
                self.assertTrue(stage['request'])
                self.assertTrue(stage['activities'])
                self.assertLessEqual(len(stage['expected_contract']), 12)
                visible = stage['request'] + stage['answers']
                # Cumulative pairs may be disclosed in earlier requests.
                for previous in module.STAGES[:int(stage['id'])-1]:
                    visible += previous['request'] + previous['answers']
                for key, value in stage['expected_contract'].items():
                    self.assertIn(key, visible, (name, stage['id'], key))
                    self.assertIn(str(value), visible, (name, stage['id'], value))

    def test_broken_candidate_cannot_pass_any_behavior_measure(self):
        def broken(state, operations):
            return {'state':{}, 'results':[{'ok':False,'error':'broken'} for _ in operations]}
        for name in ('payment','inventory','collaboration'):
            module = series.suite(name)
            for stage in module.STAGES:
                report = module.evaluate(str(stage['id']),broken,{})
                self.assertEqual(set(report), {'behavior','regression','migration'})
                self.assertTrue(all(r['status']=='fail' for r in report.values()), (name,stage['id'],report))

    def test_apply_does_not_allow_state_or_path_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            project=base/'project'
            project.mkdir()
            payload=base/'payload.json'
            for path in ('../escaped.py','data/state.json','evaluation.py'):
                payload.write_text(json.dumps({'files':{path:'bad'}}))
                with self.assertRaises(ValueError):
                    series.apply_payload(project,payload)
            payload.write_text(json.dumps({'files':{'service.py':'# candidate','docs/current.md':'contract'}}))
            series.apply_payload(project,payload)
            self.assertEqual((project/'service.py').read_text(), '# candidate')

    def test_transport_preserves_submitted_newlines_exactly(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp).resolve()
            project=base/'project'
            project.mkdir()
            payload=base/'payload.json'
            content='first\r\nsecond\r\n'
            payload.write_text(json.dumps({'files':{'docs/current.md':content}}))
            series.apply_payload(project,payload)
            self.assertEqual((project/'docs/current.md').read_bytes(), content.encode())


if __name__ == '__main__':
    unittest.main()
