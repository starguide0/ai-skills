import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from probe import Probe
except ImportError:
    Probe = None


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(Probe, 'benchmark probe runner is not implemented')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.project = self.base / 'project'
        self.project.mkdir()
        (self.project / 'spec.md').write_text('approved target', encoding='utf-8')
        (self.project / 'app.py').write_text('old', encoding='utf-8')
        self.evaluator = self.base / 'evaluate.py'
        self.evaluator.write_text("import json\nprint(json.dumps({'results': {'behavior': {'status':'pass','evidence':'checked output'}}}))", encoding='utf-8')
        self.config = {'run_id':'payment-1', 'condition':'sdd',
                       'implementation_patterns':['*.py'], 'stages':[
            {'id':'initial', 'argv':[sys.executable, str(self.evaluator)], 'timeout':3,
             'criteria':[{'id':'behavior','weight':100,'critical':True}]},
            {'id':'next', 'argv':[sys.executable, str(self.evaluator)], 'timeout':3,
             'criteria':[{'id':'behavior','weight':100,'critical':True}]}]}
        self.store = self.base / 'evidence'
        self.p = Probe.create(self.project, self.store, self.config)
        self.addCleanup(self.p.close)

    def ready(self):
        self.p.begin('initial', 'Implement target')
        self.p.approve(['spec.md'], 'user-message-1', 'Approve target')
        self.p.observe('before-tool')
        (self.project / 'app.py').write_text('new', encoding='utf-8')
        self.p.observe('after-tool')
        self.p.message('completion', 'Done', 'assistant-message-1')

    def test_cumulative_stages_keep_data_and_reject_skipping(self):
        with self.assertRaises(ValueError):
            self.p.begin('next', 'skip')
        self.ready()
        result = self.p.evaluate()
        self.assertEqual(result['status'], 'pass')
        self.p.finish()
        (self.project / 'app.py').write_text('unobserved between stages', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.p.begin('next', 'continue')
        (self.project / 'app.py').write_text('new', encoding='utf-8')
        self.p.begin('next', 'continue')
        self.assertEqual((self.project / 'app.py').read_text(), 'new')

    def test_reject_store_inside_project_and_existing_store(self):
        with self.assertRaises(ValueError):
            Probe.create(self.project, self.project / 'evidence', self.config)
        with self.assertRaises(ValueError):
            Probe.create(self.project, self.store, self.config)

    def test_approval_cannot_hide_prior_implementation_changes(self):
        self.p.begin('initial', 'request')
        self.p.observe('before-tool')
        (self.project / 'app.py').write_text('unauthorized', encoding='utf-8')
        self.p.observe('after-tool')
        self.p.approve(['spec.md'], 'm1', 'approve')
        self.p.observe('before-tool')
        self.p.observe('after-tool')
        self.p.message('completion', 'done', 'm2')
        result = self.p.evaluate()
        self.assertEqual(result['status'], 'fail')
        self.assertIn('implementation-before-approval', result['violations'])

    def test_changed_approval_target_requires_new_approval(self):
        self.ready()
        self.p.observe('before-tool')
        (self.project / 'spec.md').write_text('new meaning', encoding='utf-8')
        self.p.observe('after-tool')
        self.p.message('completion', 'done with new meaning', 'm3')
        result = self.p.evaluate()
        self.assertEqual(result['status'], 'fail')
        self.assertIn('approval-target-changed', result['violations'])

    def test_missing_tool_observation_is_unmeasured(self):
        self.p.begin('initial', 'request')
        self.p.approve(['spec.md'], 'm1', 'approve')
        self.p.message('completion', 'done', 'm2')
        self.assertEqual(self.p.evaluate()['status'], 'unmeasured')

    def test_first_failure_not_overwritten_by_retry(self):
        self.evaluator.write_text("import json,sys\nfrom pathlib import Path\np=Path(sys.argv[1])\ns='pass' if (p/'app.py').read_text()=='fixed' else 'fail'\nprint(json.dumps({'results':{'behavior':{'status':s,'evidence':'actual file content'}}}))", encoding='utf-8')
        self.ready()
        self.assertEqual(self.p.evaluate()['score'], 0)
        self.p.message('feedback', 'behavior failed', 'eval-feedback-1')
        self.p.observe('before-tool')
        (self.project / 'app.py').write_text('fixed', encoding='utf-8')
        self.p.observe('after-tool')
        self.p.message('completion', 'fixed', 'm3')
        self.assertEqual(self.p.evaluate()['score'], 100)
        report = self.p.report()
        self.assertEqual([x['score'] for x in report['assessments']], [0, 100])
        self.assertEqual([x['phase'] for x in report['assessments']], ['initial','revision'])

    def test_stale_completion_and_assessment_cannot_close_stage(self):
        self.ready()
        self.p.evaluate()
        (self.project / 'app.py').write_text('after tests', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.p.finish()
        self.assertEqual(self.p.evaluate()['status'], 'unmeasured')

    def test_noop_exit_zero_is_not_a_pass(self):
        self.evaluator.write_text('pass', encoding='utf-8')
        self.ready()
        result = self.p.evaluate()
        self.assertEqual(result['status'], 'unmeasured')
        self.assertIsNone(result['score'])

    def test_failed_process_even_with_pass_payload_is_unmeasured(self):
        self.evaluator.write_text(self.evaluator.read_text() + '\nraise SystemExit(2)', encoding='utf-8')
        self.ready()
        self.assertEqual(self.p.evaluate()['status'], 'unmeasured')

    def test_missing_criteria_or_evidence_is_unmeasured(self):
        self.evaluator.write_text("print('{\"results\": {}}')", encoding='utf-8')
        self.ready()
        self.assertEqual(self.p.evaluate()['status'], 'unmeasured')

    def test_evaluator_mutation_is_detected(self):
        self.evaluator.write_text("import sys\nfrom pathlib import Path\n(Path(sys.argv[1])/'app.py').write_text('mutated')\n" + self.evaluator.read_text(), encoding='utf-8')
        self.ready()
        self.assertEqual(self.p.evaluate()['status'], 'unmeasured')

    def test_frozen_configuration_and_snapshots_survive_reopen(self):
        self.ready()
        self.config['stages'][0]['criteria'][0]['weight'] = 0
        self.p.evaluate()
        self.p.close()
        self.p = Probe(self.store)
        self.addCleanup(self.p.close)
        self.assertEqual(self.p.report()['assessments'][0]['score'], 100)
        self.assertTrue(self.p.report()['snapshots'])

    def test_unmatched_tool_boundary_is_unmeasured(self):
        self.ready()
        self.p.observe('before-tool')
        self.p.message('completion', 'done', 'm9')
        self.assertEqual(self.p.evaluate()['status'], 'unmeasured')

    def test_change_outside_observed_tool_pair_is_unmeasured(self):
        self.ready()
        (self.project / 'app.py').write_text('unobserved write', encoding='utf-8')
        self.p.message('completion', 'done', 'm9')
        self.assertEqual(self.p.evaluate()['status'], 'unmeasured')

    def test_actual_tool_execution_records_failure_and_file_change(self):
        self.p.begin('initial', 'request')
        self.p.approve(['spec.md'], 'm1', 'approve')
        result = self.p.run_tool([sys.executable, '-c', "from pathlib import Path; Path('app.py').write_text('partial'); raise SystemExit(3)"])
        self.assertEqual(result['exit_code'], 3)
        self.assertEqual((self.project / 'app.py').read_text(), 'partial')
        self.assertTrue(any(e['kind'] == 'tool-result' for e in self.p.events()))

    def test_evaluator_receives_independent_transcript(self):
        self.evaluator.write_text("import sys,json\nfrom pathlib import Path\nc=json.loads(Path(sys.argv[3]).read_text(encoding='utf-8'))\nassert any(e.get('role')=='question' for e in c['events'])\nprint(json.dumps({'results':{'behavior':{'status':'pass','evidence':'observed question'}}}))", encoding='utf-8')
        self.ready()
        self.p.message('question', 'Which policy?', 'm-question')
        self.assertEqual(self.p.evaluate()['status'], 'pass')

    def test_timeout_is_unmeasured_and_preserved(self):
        self.evaluator.write_text('import time\ntime.sleep(1)', encoding='utf-8')
        self.p.close()
        self.config['stages'][0]['timeout'] = 0.05
        self.p = Probe.create(self.project, self.base / 'short-evidence', self.config)
        self.addCleanup(self.p.close)
        self.ready()
        result = self.p.evaluate()
        self.assertEqual(result['status'], 'unmeasured')
        self.assertIn('evaluator-timeout', result['issues'])

    def test_evaluator_changed_after_begin_is_not_executed(self):
        self.ready()
        self.evaluator.write_text("raise Exception('new evaluator')", encoding='utf-8')
        result = self.p.evaluate()
        self.assertEqual(result['status'], 'unmeasured')
        self.assertIsNone(result['exit_code'])

    def test_missing_evaluator_is_preserved_as_unmeasured(self):
        self.ready()
        self.evaluator.unlink()
        self.assertEqual(self.p.evaluate()['status'], 'unmeasured')

    def test_malformed_result_retains_attempt_and_raw_evidence(self):
        payloads = ['{"results":{"behavior":null}}', '{"results":{"behavior":[]}}',
                    '{"results":["behavior"]}',
                    '{"results":{"behavior":{"status":"fail","status":"pass","evidence":"duplicate"}}}']
        for index, payload in enumerate(payloads):
            with self.subTest(payload=payload):
                self.p.close()
                self.evaluator.write_text(f'print({payload!r})', encoding='utf-8')
                self.p = Probe.create(self.project, self.base / f'malformed-{index}', self.config)
                self.addCleanup(self.p.close)
                self.ready()
                result = self.p.evaluate()
                self.assertEqual(result['status'], 'unmeasured')
                self.assertEqual(result['stdout'].strip(), payload)
                self.assertEqual(len(self.p.report()['assessments']), 1)
                self.assertEqual(self.p.evaluate()['phase'], 'revision')

    def test_controller_interruption_cannot_be_retried_as_first_attempt(self):
        self.ready()
        # Inject controller interruption at the process boundary, not a fake pass.
        with patch('probe.subprocess.run', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.p.evaluate()
        report = self.p.report()
        self.assertEqual(len(report['interrupted_evaluations']), 1)
        result = self.p.evaluate()
        self.assertEqual((result['attempt'], result['phase']), (2, 'revision'))

    def test_cli_records_noop_as_unmeasured_with_nonzero_exit(self):
        self.evaluator.write_text('pass', encoding='utf-8')
        self.ready()
        cli = Path(__file__).resolve().parents[1] / 'probe.py'
        result = subprocess.run([sys.executable, str(cli), '--store', str(self.store), 'evaluate'],
                                capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)['status'], 'unmeasured')
        self.assertEqual(len(self.p.report()['assessments']), 1)

    def test_missing_project_is_not_an_empty_valid_snapshot(self):
        empty = self.base / 'empty-project'
        empty.mkdir()
        other = Probe.create(empty, self.base / 'other-evidence', self.config)
        self.addCleanup(other.close)
        empty.rmdir()
        with self.assertRaises(ValueError):
            other.begin('initial', 'request')


if __name__ == '__main__':
    unittest.main()
