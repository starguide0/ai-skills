import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'sdd.py'

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        self.put('policy.md', 'Retain records.')
        self.put('ui.md', 'Cancel action')
        self.put('src/app.py', 'value = 1\n')
        self.put('tests/test_app.py', '# existing test')
        self.put('proposal.md', 'Change retention; approved scope to be decided.')
        self.put('draft.md', 'Retain records and allow cancellation.')
        self.config = {'version': 1, 'documents': [
            {'id': 'policy', 'path': 'policy.md', 'kind': 'behavior', 'depends_on': [], 'code': ['src/**'], 'tests': ['tests/**']},
            {'id': 'ui', 'path': 'ui.md', 'kind': 'design', 'depends_on': ['policy'], 'code': [], 'tests': []}],
            'checks': [{'name': 'test', 'argv': [sys.executable, '-c', 'print("ok")'], 'timeout': 10}]}
        self.save_config()
        self.plan = {'version': 1, 'documents': [{'id': 'policy', 'draft': 'draft.md', 'criteria': ['cancel']}, {'id': 'ui', 'unchanged': True, 'criteria': ['cancel']}],
                     'scope': ['policy.md', 'src/*', 'tests/*'],
                     'criteria': [{'id': 'cancel', 'description': 'Cancellation preserves records', 'checks': ['test']}]}
        self.save_plan()

    def save_plan(self):
        self.put('plan.json', json.dumps(self.plan))

    def put(self, name, value):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(value, encoding='utf-8')

    def save_config(self):
        self.put('.sdd/config.json', json.dumps(self.config))

    def cli(self, *args, expected=0):
        result = subprocess.run([sys.executable, str(SCRIPT), '--root', str(self.root), *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def prepare(self):
        self.cli('prepare', '--change', 'retention', '--proposal', 'proposal.md', '--plan', 'plan.json')

    def approve(self):
        self.cli('record-approval', '--change', 'retention', '--evidence', 'user-message:42; chose option 2')
        self.put('policy.md', (self.root / 'draft.md').read_text())

    def test_valid_and_transitive_impact(self):
        self.cli('validate')
        out = self.cli('impact', '--path', 'src/app.py')
        self.assertEqual(out['affected_documents'], ['policy', 'ui'])
        self.assertIn('tests/test_app.py', out['test_candidates'])

    def test_registered_independent_checker_evidence_has_body_and_baseline(self):
        self.put('verification/oracle.py','assert expected == actual\n')
        self.config['checks'][0]['evidence_files']=['verification/oracle.py']
        self.save_config();self.prepare();self.approve();self.cli('verify','--change','retention','--run')
        request=self.cli('request-review','--change','retention')['review_request']
        self.assertIn('verification/oracle.py',request['inputs'])
        self.assertEqual(request['prior_implementation']['src/app.py']['content'],(self.root/'src/app.py').read_bytes().decode('utf-8'))
        self.assertEqual(request['prior_tests']['verification/oracle.py']['content'],(self.root/'verification/oracle.py').read_bytes().decode('utf-8'))
        self.put('verification/oracle.py','assert True\n')
        self.assertFalse(self.cli('status','--change','retention')['mechanically_ready'])

    def test_registered_check_evidence_cannot_escape_project(self):
        self.config['checks'][0]['evidence_files']=['../outside.py'];self.save_config()
        self.cli('validate',expected=1)

    def test_source_cannot_be_proposal_or_draft(self):
        self.cli('prepare', '--change', 'bad', '--proposal', 'src/app.py', '--plan', 'plan.json', expected=1)
        self.plan['documents'][0]['draft'] = 'tests/test_app.py'
        self.save_plan()
        self.cli('prepare', '--change', 'bad', '--proposal', 'proposal.md', '--plan', 'plan.json', expected=1)

    def test_deletion_staging_preserves_verification(self):
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        self.prepare(); self.approve()
        (self.root / 'src/app.py').unlink()
        self.cli('verify', '--change', 'retention', '--run')
        subprocess.run(['git', '-C', str(self.root), 'add', '-u'], check=True)
        self.assertTrue(self.cli('status', '--change', 'retention')['mechanically_ready'])

    def test_other_proposal_does_not_hide_source_changes(self):
        self.prepare(); self.approve()
        self.cli('verify', '--change', 'retention', '--run')
        self.put('.sdd/changes/theme/proposal.md', 'Independent theme proposal')
        self.assertTrue(self.cli('status', '--change', 'retention')['mechanically_ready'])
        self.put('.sdd/changes/theme/execute.py', 'unexpected code')
        self.cli('verify', '--change', 'retention', '--run', expected=1)

    def test_manual_criterion_needs_current_evidence(self):
        self.config['checks'] = []
        self.save_config()
        self.plan['criteria'][0]['checks'] = []
        self.plan['criteria'][0]['manual'] = {'procedure': 'Inspect the cancellation screen with assistive technology'}
        self.save_plan()
        self.prepare(); self.approve()
        self.cli('verify', '--change', 'retention', '--run')
        self.cli('record-review', '--change', 'retention', '--evidence', 'review', expected=1)
        self.put('.sdd/runtime/evidence.txt', 'Reviewer inspected all acceptance conditions: pass')
        self.cli('record-manual', '--change', 'retention', '--criterion', 'cancel', '--reviewer', 'qa-user', '--result', 'pass', '--evidence-file', '.sdd/runtime/evidence.txt')
        self.cli('record-review', '--change', 'retention', '--evidence', 'actual review')
        self.put('.sdd/runtime/evidence.txt', 'Changed result: failed')
        self.cli('complete', '--change', 'retention', '--evidence', 'done', expected=1)

    def test_manual_completion_and_post_completion_evidence_freshness(self):
        self.config['checks'] = []
        self.save_config()
        self.plan['criteria'][0].update(checks=[], manual={'procedure': 'Inspect preserved records and accessible cancellation'})
        self.save_plan(); self.prepare(); self.approve()
        self.cli('verify', '--change', 'retention', '--run')
        self.put('.sdd/runtime/evidence.txt', 'Inspected recorded version; preserved records and accessible action pass')
        args = ('record-manual', '--change', 'retention', '--criterion', 'cancel', '--reviewer', 'qa', '--evidence-file', '.sdd/runtime/evidence.txt')
        self.cli(*args, '--result', 'fail')
        self.cli('record-review', '--change', 'retention', '--evidence', 'review', expected=1)
        self.cli(*args, '--result', 'pass')
        self.assertEqual(self.cli('verify','--change','retention','--run')['manual_pending'],[])
        self.cli('record-review', '--change', 'retention', '--evidence', 'review')
        self.cli('complete', '--change', 'retention', '--evidence', 'completed inspection')
        status = self.cli('status', '--change', 'retention')
        self.assertTrue(status['completion_current'])
        self.assertEqual(status['closure']['criteria'], [{'id': 'cancel', 'passed': True}])
        (self.root / '.sdd/runtime/evidence.txt').unlink()
        self.assertFalse(self.cli('status', '--change', 'retention')['completion_current'])

    def test_manual_null_is_not_an_approved_procedure(self):
        self.plan['criteria'][0]['manual'] = None
        self.save_plan()
        self.cli('prepare', '--change', 'bad', '--proposal', 'proposal.md', '--plan', 'plan.json', expected=1)

    def test_manual_record_does_not_replace_failing_automated_check(self):
        self.plan['criteria'][0]['manual'] = {'procedure': 'Inspect UI'}
        self.config['checks'][0]['argv'] = [sys.executable, '-c', 'raise SystemExit(1)']
        self.save_plan(); self.save_config(); self.prepare(); self.approve()
        self.cli('verify', '--change', 'retention', '--run', expected=1)
        self.put('.sdd/runtime/evidence.txt', 'Manual pass cannot override automatic failure')
        self.cli('record-manual', '--change', 'retention', '--criterion', 'cancel', '--reviewer', 'qa', '--result', 'pass', '--evidence-file', '.sdd/runtime/evidence.txt', expected=1)

    def test_mapped_json_in_proposal_folder_remains_implementation(self):
        self.config['documents'][0]['code'].append('.sdd/changes/runtime.json')
        self.save_config(); self.prepare(); self.approve()
        self.put('.sdd/changes/runtime.json', '{"enabled":true}')
        self.cli('verify', '--change', 'retention', '--run', expected=1)

    def test_real_behavior_assertions_reject_spec_only_implementation(self):
        self.put('src/app.py', 'def allowed(day):\n    return day <= 14\n')
        self.put('tests/test_app.py', 'import runpy\nf=runpy.run_path("src/app.py")["allowed"]\nassert f(30)\nassert not f(31)\n')
        self.config['checks'][0]['argv'] = [sys.executable, 'tests/test_app.py']
        self.save_config(); self.prepare(); self.approve()
        self.cli('verify', '--change', 'retention', '--run', expected=1)
        self.put('src/app.py', 'def allowed(day):\n    return day <= 30\n')
        self.cli('verify', '--change', 'retention', '--run')

    def test_staging_without_content_change_preserves_verification(self):
        self.prepare()
        self.approve()
        self.cli('verify', '--change', 'retention', '--run')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        self.assertTrue(self.cli('status', '--change', 'retention')['mechanically_ready'])

    def test_missing_document_allows_status_pause_and_discard(self):
        self.prepare()
        (self.root / 'policy.md').unlink()
        self.assertFalse(self.cli('status', '--change', 'retention')['mechanically_ready'])
        self.cli('pause', '--change', 'retention', '--evidence', 'investigate missing document')
        self.cli('discard', '--change', 'retention', '--evidence', 'abandon incomplete change')
        self.assertEqual(self.cli('status', '--change', 'retention')['state'], 'discarded')

    def test_invalid_reference_and_duplicate(self):
        self.config['documents'][1]['depends_on'] = ['missing']
        self.save_config()
        self.cli('validate', expected=1)
        self.config['documents'][1]['id'] = 'policy'
        self.save_config()
        self.cli('validate', expected=1)

    def test_cycles_and_escape(self):
        self.config['documents'][0]['depends_on'] = ['ui']
        self.save_config()
        self.cli('validate', expected=1)
        self.config['documents'][0]['depends_on'] = []
        self.config['documents'][0]['path'] = '../outside.md'
        self.save_config()
        self.cli('validate', expected=1)

    def test_proposal_approval_and_stale_verification(self):
        self.prepare()
        self.cli('verify', '--change', 'retention', '--run', expected=1)
        self.approve()
        self.cli('verify', '--change', 'retention', '--run')
        self.assertTrue(self.cli('status', '--change', 'retention')['mechanically_ready'])
        self.put('new-source.py', 'changed')
        self.assertFalse(self.cli('status', '--change', 'retention')['mechanically_ready'])

    def test_changed_proposal_requires_new_approval(self):
        self.prepare()
        self.approve()
        self.put('proposal.md', 'different scope')
        self.cli('verify', '--change', 'retention', '--run', expected=1)

    def test_failure_never_ready(self):
        self.config['checks'][0]['argv'] = [sys.executable, '-c', 'raise SystemExit(3)']
        self.save_config()
        self.prepare()
        self.approve()
        self.cli('verify', '--change', 'retention', '--run', expected=1)
        self.assertFalse(self.cli('status', '--change', 'retention')['mechanically_ready'])

    def test_empty_checks_not_success(self):
        self.prepare()
        self.approve()
        self.config['checks'] = []
        self.save_config()
        self.cli('verify', '--change', 'retention', '--run', expected=1)

    def test_scope_id_traversal_and_no_overwrite(self):
        self.cli('prepare', '--change', '../bad', '--proposal', 'proposal.md', '--plan', 'plan.json', expected=1)
        self.prepare()
        self.cli('prepare', '--change', 'retention', '--proposal', 'proposal.md', '--plan', 'plan.json', expected=1)

    def test_git_impact_includes_untracked_deleted(self):
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        (self.root / 'src/app.py').unlink()
        out = self.cli('impact')
        self.assertIn('src/app.py', out['changed_paths'])
        self.assertIn('policy', out['affected_documents'])

    def test_no_implicit_execution_and_invalid_config(self):
        self.prepare()
        self.approve()
        self.cli('verify', '--change', 'retention', expected=1)
        self.config['checks'] = [{'name': 'bad', 'argv': 'echo unsafe'}]
        self.save_config()
        self.cli('validate', expected=1)

    def test_mutating_check_and_timeout_fail(self):
        self.config['checks'][0]['argv'] = [sys.executable, '-c', 'from pathlib import Path; Path("src/app.py").write_text("new")']
        self.save_config()
        self.prepare()
        self.approve()
        out = self.cli('verify', '--change', 'retention', '--run', expected=1)
        self.assertFalse(out['files_unchanged_during_checks'])
        self.config['checks'][0].update(argv=[sys.executable, '-c', 'import time; time.sleep(2)'], timeout=0.05)
        self.save_config()
        self.cli('record-approval', '--change', 'retention', '--evidence', 'user approved revised validation')
        out = self.cli('verify', '--change', 'retention', '--run', expected=1)
        self.assertEqual(out['results'][0]['error'], 'TimeoutExpired')

    def test_config_change_and_deletion_invalidate(self):
        self.prepare()
        self.approve()
        self.cli('verify', '--change', 'retention', '--run')
        (self.root / 'src/app.py').unlink()
        self.assertFalse(self.cli('status', '--change', 'retention')['mechanically_ready'])
        self.put('src/app.py', 'value = 1\n')
        self.cli('verify', '--change', 'retention', '--run')
        self.config['checks'][0]['timeout'] = 11
        self.save_config()
        self.assertFalse(self.cli('status', '--change', 'retention')['mechanically_ready'])

    def test_nested_root_rejected(self):
        self.put('nested/.sdd/config.json', json.dumps({'version': 1, 'documents': [], 'checks': []}))
        result = subprocess.run([sys.executable, str(SCRIPT), '--root', str(self.root / 'nested'), 'impact'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)

    def test_committed_rename_and_untracked_impact(self):
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'baseline'], check=True)
        (self.root / 'src/app.py').rename(self.root / 'src/renamed.py')
        out = self.cli('impact')
        self.assertIn('src/app.py', out['changed_paths'])
        self.assertIn('src/renamed.py', out['changed_paths'])
        self.cli('impact', '--base', 'no-such-revision', expected=1)

    def test_ignored_canonical_doc_invalidates(self):
        self.put('.gitignore', 'policy.md\n')
        self.prepare()
        self.approve()
        self.cli('verify', '--change', 'retention', '--run')
        self.put('policy.md', 'Changed ignored canonical policy')
        self.assertFalse(self.cli('status', '--change', 'retention')['mechanically_ready'])

    def test_noncanonical_path_rejected(self):
        self.config['documents'][0]['path'] = './policy.md'
        self.save_config()
        self.cli('validate', expected=1)

    def test_approved_spec_mismatch_blocks_verification(self):
        self.prepare()
        self.approve()
        self.put('policy.md', 'DELETE ALL RECORDS')
        self.cli('verify', '--change', 'retention', '--run', expected=1)

    def test_draft_or_context_change_invalidates_approval(self):
        self.prepare()
        self.approve()
        self.put('draft.md', 'Different contract')
        self.assertFalse(self.cli('status', '--change', 'retention')['approval_current'])
        self.put('draft.md', 'Retain records and allow cancellation.')
        self.put('ui.md', 'Changed dependency')
        self.cli('verify', '--change', 'retention', '--run', expected=1)

    def test_missing_criterion_check_rejected(self):
        self.plan['criteria'][0]['checks'] = []
        self.save_plan()
        self.cli('prepare', '--change', 'retention', '--proposal', 'proposal.md', '--plan', 'plan.json', expected=1)

    def test_missing_affected_document_and_unmapped_changes(self):
        self.plan['documents'] = self.plan['documents'][:1]
        self.save_plan()
        self.cli('prepare', '--change', 'retention', '--proposal', 'proposal.md', '--plan', 'plan.json', expected=1)

    def test_unplanned_file_cannot_pass(self):
        self.prepare()
        self.approve()
        self.put('unplanned.py', 'unreviewed')
        self.cli('verify', '--change', 'retention', '--run', expected=1)

    def test_completion_requires_review_and_survives_artifact_removal(self):
        self.prepare()
        self.approve()
        self.cli('verify', '--change', 'retention', '--run')
        self.cli('complete', '--change', 'retention', '--evidence', 'done', expected=1)
        self.cli('record-review', '--change', 'retention', '--evidence', 'review: criteria and regression alignment checked')
        self.cli('complete', '--change', 'retention', '--evidence', 'review:42')
        for name in ('proposal.md', 'plan.json', 'draft.md'):
            (self.root / name).unlink()
        out = self.cli('status', '--change', 'retention')
        self.assertEqual(out['state'], 'completed')
        self.assertTrue(out['completion_current'])
        self.put('src/app.py', 'changed later')
        self.assertFalse(self.cli('status', '--change', 'retention')['completion_current'])

    def test_review_is_invalidated_by_change(self):
        self.prepare()
        self.approve()
        self.cli('verify', '--change', 'retention', '--run')
        self.cli('record-review', '--change', 'retention', '--evidence', 'review:42')
        self.put('src/app.py', 'later change')
        self.cli('complete', '--change', 'retention', '--evidence', 'done', expected=1)

    def test_pause_resume_discard_are_explicit(self):
        self.prepare()
        self.approve()
        self.cli('pause', '--change', 'retention', '--evidence', 'user pauses')
        self.cli('verify', '--change', 'retention', '--run', expected=1)
        self.cli('resume', '--change', 'retention', '--evidence', 'user resumes')
        self.cli('discard', '--change', 'retention', '--evidence', 'cancel requested')
        self.assertEqual(self.cli('status', '--change', 'retention')['state'], 'discarded')
        self.assertEqual((self.root / 'policy.md').read_text(), 'Retain records and allow cancellation.')

    def test_each_affected_document_needs_criterion(self):
        self.plan['documents'][1]['criteria'] = []
        self.save_plan()
        self.cli('prepare', '--change', 'retention', '--proposal', 'proposal.md', '--plan', 'plan.json', expected=1)

    def test_criterion_results_and_regression_commands(self):
        self.config['checks'].append({'name': 'unused', 'argv': [sys.executable, '-c', 'raise SystemExit(3)']})
        self.save_config()
        self.prepare()
        self.approve()
        result = self.cli('verify', '--change', 'retention', '--run')
        self.assertEqual(result['criteria'], [{'id': 'cancel', 'checks': ['test'], 'passed': True}])
        self.assertEqual([r['name'] for r in result['results']], ['test'])
        self.plan['regression_checks'] = ['unused']
        self.save_plan()
        self.cli('record-approval', '--change', 'retention', '--evidence', 'approved regression coverage')
        self.cli('verify', '--change', 'retention', '--run', expected=1)

    def test_manual_criteria_reconciled_in_verify_and_review_request(self):
        self.plan['criteria'][0]['manual'] = {'procedure': 'Inspect cancellation output manually'}
        self.save_plan()
        self.prepare()
        self.approve()
        v1 = self.cli('verify', '--change', 'retention', '--run')
        self.assertEqual(v1['criteria'][0]['passed'], False)
        self.assertEqual(v1['manual_pending'], ['cancel'])
        self.put('.sdd/runtime/manual.txt', 'Manually inspected cancellation output: passed.\n')
        self.cli('record-manual', '--change', 'retention', '--criterion', 'cancel',
                 '--reviewer', 'qa', '--result', 'pass', '--evidence-file', '.sdd/runtime/manual.txt')
        req = self.cli('request-review', '--change', 'retention')['review_request']
        self.assertTrue(req['manual_complete'])
        self.assertEqual(req['criteria_results'], [{'id': 'cancel', 'passed': True}])
        self.assertEqual(req['verification']['criteria'][0]['passed'], True)
        self.assertEqual(req['verification']['manual_pending'], [])
        v2 = self.cli('verify', '--change', 'retention', '--run')
        self.assertEqual(v2['criteria'][0]['passed'], True)
        self.assertEqual(v2['manual_pending'], [])

    def test_terminal_does_not_require_current_config_or_proposal(self):
        self.prepare()
        self.cli('discard', '--change', 'retention', '--evidence', 'cancelled before implementation')
        (self.root / '.sdd/config.json').unlink()
        (self.root / 'proposal.md').unlink()
        self.assertEqual(self.cli('status', '--change', 'retention')['state'], 'discarded')

if __name__ == '__main__':
    unittest.main()
