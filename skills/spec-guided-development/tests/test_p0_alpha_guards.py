"""Adversarial tests for P0-Alpha A2 (A2-01..08) and A3 (A3-01..06, A3-R5-01..09)."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

import test_workflow as base
import test_structured_sdd
import test_workflow_bootstrap as initial

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import pipeline
import sdd
import spec_artifacts
import trust_baseline
import workflow


class A2DecisionLockAndCitationTests(unittest.TestCase):
    def setUp(self):
        base.WorkflowTests.setUp(self)

    def make_engine(self, repair=None):
        return workflow.Workflow(
            self.root, worker=lambda *a: base.WorkflowTests.worker(self, *a),
            review=lambda args: base.WorkflowTests.review(self, args), repair=repair)

    def test_A2_01_check_repair_needs_decision_blocks_immediately_on_plan_bypass(self):
        self.impl_value = 3  # Check fails -> repair returns needs_decision.
        # Planner tries to ignore required_decision and return normal plan!
        w = self.make_engine(lambda args, ctx: {'status': 'needs_decision', 'summary': 'Choose fee policy', 'edits': []})
        w.start('a2-01', 'Implement value two', 'user:req')
        r = w.advance('a2-01')
        self.assertEqual(r['phase'], 'blocked', r)
        self.assertIn('cannot bypass', r['error'])
        self.assertIsNotNone(w.load('a2-01').get('required_decision'))
        # Must block immediately on first bypass attempt without burning retries.
        self.assertEqual(w.load('a2-01')['plan_calls'], 2)

    def test_A2_02_review_repair_needs_decision_blocks_immediately_on_registration_bypass(self):
        reg = initial.registration()
        reg['spec_check'] = copy.deepcopy(self.plan['spec_check'])
        reg['spec_check']['classification'] = 'change_required'
        reg['registration']['checks'] = []
        self.plan_fn = lambda ctx: copy.deepcopy(reg) if ctx.get('required_decision') else copy.deepcopy(self.plan)
        w = self.make_engine(lambda args, ctx: {'status': 'needs_decision', 'summary': 'Resolve policy clash', 'edits': []})

        def reject_review(args):
            self.f.cli('verify', '--change', args.change, '--run')
            q = self.f.cli('request-review', '--change', args.change)['review_request']
            val = {'version': 1, **{k: q[k] for k in ('request_id', 'snapshot', 'binding')}, 'reviewer': 'fixture',
                   'verdict': 'changes_required', 'inspected_paths': list(q['inputs']),
                   'findings': [{'paths': ['src/app.py'], 'detail': 'Policy clash'}],
                   'criteria': [{'id': c['id'], 'result': 'fail', 'evidence': 'clash'} for c in q['criteria']]}
            self.f.put('.sdd/runtime/rej.json', json.dumps(val))
            self.f.cli('record-review', '--change', args.change, '--result-file', '.sdd/runtime/rej.json', expected=1)
            return {'status': 'incomplete', 'dispatch_performed': True, 'ready': False}, 1

        w.review = reject_review
        w.start('a2-02', 'Implement value two', 'user:req')
        r = w.advance('a2-02')
        self.assertEqual(r['phase'], 'blocked', r)
        self.assertIn('registration', r['error'])
        self.assertIsNotNone(w.load('a2-02').get('required_decision'))

    def test_A2_03_chat_repair_needs_decision_blocks_on_edits_mixed_in_decision_response(self):
        w = workflow.Workflow(self.root)
        w.start('a2-03', 'Implement value two', 'user:req')
        step = w.advance('a2-03')
        w.submit_agent_result('a2-03', step['interaction']['token'], {'result': self.plan}, 'main', 'host:m1')
        imp = w.advance('a2-03')
        ctx = sdd.read_json(self.root / imp['interaction']['context'])
        w.submit_agent_result('a2-03', imp['interaction']['token'], {'result': {
            'status': 'implementation', 'summary': 'wrong value', 'inspected_paths': ['policy.md', 'ui.md'],
            'edits': [{'path': 'src/app.py', 'before_sha256': ctx['allowed_files']['src/app.py'], 'content': 'value = 3\n'}]
        }}, 'main', 'host:m2')
        rep = w.advance('a2-03')
        self.assertEqual(rep['interaction']['role'], 'repair')
        w.submit_agent_result('a2-03', rep['interaction']['token'],
                              {'status': 'needs_decision', 'summary': 'Clarify policy', 'edits': []}, 'main', 'host:m3')
        plan2 = w.advance('a2-03')
        self.assertEqual(plan2['interaction']['role'], 'plan')
        self.assertIsNotNone(w.load('a2-03').get('required_decision'))
        # Submitting needs_decision with smuggled edits must block immediately!
        smuggled = {'result': {'status': 'needs_decision', 'summary': 'x', 'questions': [base.question()],
                               'spec_check': {'classification': 'needs_decision', 'inspected_paths': ['policy.md', 'ui.md'],
                                              'references': [], 'explanation': 'x'},
                               'edits': [{'path': 'src/app.py', 'before_sha256': 'x', 'content': 'y'}]}}
        with self.assertRaisesRegex(ValueError, 'cannot include edits'):
            w.submit_agent_result('a2-03', plan2['interaction']['token'], smuggled, 'main', 'host:m4')
        self.assertEqual(w.status('a2-03')['phase'], 'blocked')

    def test_A2_04_format_error_retries_keep_lock_then_valid_questions_enter_awaiting_decision(self):
        self.impl_value = 3
        attempts = [0]

        def plan_fn(ctx):
            if not ctx.get('required_decision'):
                return copy.deepcopy(self.plan)
            attempts[0] += 1
            if attempts[0] == 1:
                # 4 options -> pure question format error (max 3).
                bad_q = base.question()
                bad_q['options'].extend([
                    {'id': 'opt3', 'label': 'Three', 'consequence': 'C3'},
                    {'id': 'opt4', 'label': 'Four', 'consequence': 'C4'},
                ])
                return {'status': 'needs_decision', 'summary': 'Choose', 'questions': [bad_q],
                        'spec_check': {'classification': 'needs_decision', 'inspected_paths': ['policy.md', 'ui.md'],
                                       'references': [], 'explanation': 'Need choice'}}
            return {'status': 'needs_decision', 'summary': 'Choose', 'questions': [base.question()],
                    'spec_check': {'classification': 'needs_decision', 'inspected_paths': ['policy.md', 'ui.md'],
                                   'references': [], 'explanation': 'Need choice'}}

        self.plan_fn = plan_fn
        w = self.make_engine(lambda args, ctx: {'status': 'needs_decision', 'summary': 'Choose value', 'edits': []})
        w.start('a2-04', 'Implement value two', 'user:req')
        r = w.advance('a2-04')
        self.assertEqual(r['phase'], 'awaiting_decision', r)
        self.assertEqual(attempts[0], 2)
        self.assertEqual(w.load('a2-04')['required_decision']['question_ids'], ['scope'])

    def test_A2_05_repeated_format_errors_and_resume_cannot_reset_budget(self):
        self.impl_value = 3

        def bad_questions_plan(ctx):
            if not ctx.get('required_decision'):
                return copy.deepcopy(self.plan)
            bad_q = base.question()
            bad_q['options'].extend([
                {'id': 'opt3', 'label': 'Three', 'consequence': 'C3'},
                {'id': 'opt4', 'label': 'Four', 'consequence': 'C4'},
            ])
            return {'status': 'needs_decision', 'summary': 'Choose', 'questions': [bad_q],
                    'spec_check': {'classification': 'needs_decision', 'inspected_paths': ['policy.md', 'ui.md'],
                                   'references': [], 'explanation': 'Need choice'}}

        self.plan_fn = bad_questions_plan
        w = self.make_engine(lambda args, ctx: {'status': 'needs_decision', 'summary': 'Choose value', 'edits': []})
        w.start('a2-05', 'Implement value two', 'user:req')
        r = w.advance('a2-05')
        self.assertEqual(r['phase'], 'blocked', r)
        # Resume MUST NOT reset plan_failures or drop required_decision once budget is exhausted.
        with self.assertRaisesRegex(ValueError, 'budget exhausted'):
            w.resume('a2-05', 'try to reset budget')
        self.assertIsNotNone(w.load('a2-05').get('required_decision'))

    def test_A2_06_defer_or_unresolved_or_unrelated_decision_keeps_lock_and_blocks_impl(self):
        self.impl_value = 3
        self.plan_fn = lambda ctx: (
            {'status': 'needs_decision', 'summary': 'Choose', 'questions': [base.question('policy-choice')],
             'spec_check': {'classification': 'needs_decision', 'inspected_paths': ['policy.md', 'ui.md'],
                            'references': [], 'explanation': 'Need choice'}}
            if ctx.get('required_decision') else copy.deepcopy(self.plan))
        w = self.make_engine(lambda args, ctx: {'status': 'needs_decision', 'summary': 'Choose value', 'edits': []})
        w.start('a2-06', 'Implement value two', 'user:req')
        r = w.advance('a2-06')
        self.assertEqual(r['phase'], 'awaiting_decision', r)
        # Deferring must keep waiting and keep required_decision locked!
        r2 = w.answer('a2-06', r['interaction']['token'],
                      [{'id': 'policy-choice', 'option': 'defer', 'text': 'Later'}], 'user:defer')
        self.assertEqual(r2['phase'], 'awaiting_decision')
        self.assertIsNotNone(w.load('a2-06').get('required_decision'))
        self.assertEqual(w.advance('a2-06')['phase'], 'awaiting_decision')
        # Direct stage() or implement() call cannot bypass an active required_decision.
        with self.assertRaisesRegex(ValueError, 'required policy decision'):
            w.stage(w.load('a2-06'), copy.deepcopy(self.plan))

    def test_A2_07_and_08_json_empty_and_invalid_pointers_rejected_while_valid_and_nonjson_pass(self):
        sf = test_structured_sdd.StructuredWorkflowTests()
        sf.setUp()
        self.addCleanup(sf.doCleanups)
        root = sf.f.root.resolve()
        w = workflow.Workflow(root)
        # A2-07: empty pointer "", nonexistent pointer, out-of-range array index on JSON all fail!
        for bad_ptr in ('', '/rules/99', '/nonexistent'):
            with self.subTest(bad_ptr=bad_ptr), self.assertRaises(ValueError) as ctx:
                w.preflight({'classification': 'within_spec', 'inspected_paths': ['specs/booking.json'],
                             'references': [{'path': 'specs/booking.json', 'pointer': bad_ptr}],
                             'explanation': 'test'})
            if bad_ptr == '/rules/99':
                self.assertIn('rules count=', str(ctx.exception))
        # A2-08: concrete JSON pointer passes; non-JSON "" pointer passes!
        w.preflight({'classification': 'within_spec', 'inspected_paths': ['specs/booking.json'],
                     'references': [{'path': 'specs/booking.json', 'pointer': '/rules/0'}],
                     'explanation': 'valid json pointer'})
        w_md = workflow.Workflow(self.root)
        w_md.preflight({'classification': 'within_spec', 'inspected_paths': ['policy.md', 'ui.md'],
                        'references': [{'path': 'policy.md', 'pointer': ''}],
                        'explanation': 'valid non-json whole-source pointer'})


class A3ProtectedVerificationTests(unittest.TestCase):
    def setUp(self):
        self.sf = test_structured_sdd.StructuredWorkflowTests()
        self.sf.setUp()
        self.addCleanup(self.sf.doCleanups)
        self.f = self.sf.f
        self.root = self.f.root.resolve()
        self.spec = self.sf.spec
        self.tmp_ext = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_ext.cleanup)
        self.baselines_dir = Path(self.tmp_ext.name).resolve() / 'baselines'
        self.project_id = 'booking-proj'

    def review(self, args):
        self.f.cli('verify', '--change', args.change, '--run')
        q = self.f.cli('request-review', '--change', args.change)['review_request']
        val = {'version': 1, **{k: q[k] for k in ('request_id', 'snapshot', 'binding')}, 'reviewer': 'fixture',
               'verdict': 'pass', 'inspected_paths': list(q['inputs']), 'findings': [],
               'criteria': [{'id': c['id'], 'result': 'pass', 'evidence': 'passed'} for c in q['criteria']]}
        self.f.put('.sdd/runtime/review.json', json.dumps(val))
        self.f.cli('record-review', '--change', args.change, '--result-file', '.sdd/runtime/review.json')
        return {'ready': True, 'status': 'reviewed', 'dispatch_performed': True}, 0

    def test_A3_01_adapter_or_cases_edit_in_implementation_or_repair_rejected_as_batch(self):
        self.f.put('src/app.py', 'x = 1\n')
        self.f.prepare()
        self.f.approve()
        for target in ('src/adapter.py', 'tests/cases.json'):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, 'protected'):
                pipeline.implementation_context(self.root, 'retention', ['src/app.py', target])
        _, _, allowed = pipeline.load_context(self.root, 'retention')
        self.assertNotIn('src/adapter.py', allowed)
        self.assertNotIn('tests/cases.json', allowed)

    def test_A3_02_mixed_normal_code_and_protected_test_edit_preserves_all_files(self):
        self.f.put('src/app.py', 'x = 1\n')
        self.f.put('tests/protected_test.py', 'assert True\n')
        trust_baseline.init_baseline(
            self.root, confirm=True, protect=['tests/protected_test.py'],
            baselines_dir=self.baselines_dir, project_id=self.project_id)
        old_env = os.environ.get(trust_baseline.ENV_BASELINES_DIR)
        old_pid = os.environ.get(trust_baseline.ENV_PROJECT_ID)
        old_mode = os.environ.get(trust_baseline.ENV_MODE)
        os.environ[trust_baseline.ENV_BASELINES_DIR] = str(self.baselines_dir)
        os.environ[trust_baseline.ENV_PROJECT_ID] = self.project_id
        os.environ[trust_baseline.ENV_MODE] = 'user-baseline'
        try:
            self.f.prepare()
            self.f.approve()
            state, assessment, allowed = pipeline.load_context(self.root, 'retention')
            self.assertIn('src/app.py', allowed)
            self.assertNotIn('tests/protected_test.py', allowed)
            proposal = {'status': 'repair', 'summary': 'mix', 'edits': [
                {'path': 'src/app.py', 'before_sha256': allowed['src/app.py'], 'content': 'x = 2\n'},
                {'path': 'tests/protected_test.py', 'before_sha256': sdd.digest(self.root / 'tests/protected_test.py'),
                 'content': 'pass\n'},
            ]}
            with self.assertRaises(ValueError):
                pipeline.apply_repair(self.root, 'retention',
                                      {'snapshot': assessment['snapshot'], 'binding': state['approval']['binding']},
                                      allowed, proposal)
            # BOTH files remain untouched!
            self.assertEqual((self.root / 'src/app.py').read_text(encoding='utf-8'), 'x = 1\n')
            self.assertEqual((self.root / 'tests/protected_test.py').read_text(encoding='utf-8'), 'assert True\n')
        finally:
            for k, v in ((trust_baseline.ENV_BASELINES_DIR, old_env), (trust_baseline.ENV_PROJECT_ID, old_pid),
                         (trust_baseline.ENV_MODE, old_mode)):
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_A3_03_case_alias_and_dot_escape_paths_rejected(self):
        self.f.prepare()
        self.f.approve()
        for alias in ('SRC/ADAPTER.PY', './src/adapter.py', 'src/../src/adapter.py'):
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                pipeline.implementation_context(self.root, 'retention', [alias])

    def test_A3_04_and_05_post_approval_and_post_completion_adapter_edit_invalidates_status(self):
        self.f.prepare()
        self.f.approve()
        self.assertTrue(self.f.cli('status', '--change', 'retention')['approval_current'])
        orig = (self.root / 'src/adapter.py').read_bytes()
        # A3-04: deleting or editing adapter after approval invalidates approval_current.
        (self.root / 'src/adapter.py').unlink()
        self.assertFalse(self.f.cli('status', '--change', 'retention')['approval_current'])
        (self.root / 'src/adapter.py').write_bytes(orig)
        self.assertTrue(self.f.cli('status', '--change', 'retention')['approval_current'])
        # Complete change, then tamper adapter -> A3-05 completion_current=False.
        self.f.cli('verify', '--change', 'retention', '--run')
        self.f.cli('record-review', '--change', 'retention', '--evidence', 'ok')
        self.f.cli('complete', '--change', 'retention', '--evidence', 'done')
        self.assertTrue(self.f.cli('status', '--change', 'retention')['completion_current'])
        self.f.put('src/adapter.py', 'print("{}")\n')
        self.assertFalse(self.f.cli('status', '--change', 'retention')['completion_current'])

    def test_A3_06_unprotected_normal_implementation_and_test_proceed_normally(self):
        self.f.put('src/service.py', 'x = 1\n')
        self.f.put('tests/unit_test.py', 'assert True\n')
        self.f.prepare()
        self.f.approve()
        state, assessment, allowed = pipeline.implementation_context(self.root, 'retention', ['src/service.py', 'tests/unit_test.py'])
        proposal = {'status': 'implementation', 'edits': [
            {'path': 'src/service.py', 'before_sha256': allowed['src/service.py'], 'content': 'x = 2\n'},
            {'path': 'tests/unit_test.py', 'before_sha256': allowed['tests/unit_test.py'], 'content': 'assert 2 == 2\n'},
        ]}
        applied = pipeline.apply_implementation(
            self.root, 'retention', {'snapshot': assessment['snapshot'], 'binding': state['approval']['binding']},
            ['src/service.py', 'tests/unit_test.py'], proposal)
        self.assertEqual(applied, ['src/service.py', 'tests/unit_test.py'])

    def _new_cases_text(self):
        return json.dumps([
            {'inputs': {'seats': 2, 'requested': 2, 'state': 'pending', 'event': 'confirm'},
             'expected': {'capacity': True, 'accept': True, 'next-state': 'confirmed'}},
            {'inputs': {'seats': 1, 'requested': 2, 'state': 'pending', 'event': 'confirm'},
             'expected': {'capacity': False, 'accept': False, 'next-state': 'pending'}},
        ], indent=2) + '\n'

    def _make_v_worker(self, *, spec_changed=False, review_verdict='pass', v_candidates=None):
        candidate_spec = copy.deepcopy(self.spec)
        if spec_changed:
            candidate_spec['inputs']['requested']['minimum'] = 2
        v_list = v_candidates if v_candidates is not None else [{
            'path': 'tests/cases.json', 'content': self._new_cases_text(),
            'reason': 'Add insufficient capacity test case', 'spec_refs': ['capacity'],
        }]

        def worker(role, context, schema, options, directory):
            if context.get('task') == 'candidate_content_review':
                return initial.accepted_content_review(context)
            if context.get('task') == 'verification_review':
                items = [{'path': c['path'], 'verdict': review_verdict, 'reason': 'checked'}
                         for c in context['verification_candidates']]
                findings = [] if review_verdict == 'pass' else ['Unjustified expectation weakening detected']
                return {'verdict': review_verdict, 'items': items, 'findings': findings}
            return {
                'status': 'plan', 'summary': 'Update verification cases', 'risk': 'low',
                'spec_check': {'classification': 'change_required' if spec_changed else 'within_spec',
                               'inspected_paths': ['specs/booking.json'],
                               'references': [{'path': 'specs/booking.json', 'pointer': '/rules/0'}],
                               'explanation': 'Strengthen independent verification cases'},
                'candidates': {'specs/booking.json': json.dumps(candidate_spec) if spec_changed else None},
                'verification_candidates': v_list,
                'implementation_paths': [],
                'criteria': [{'id': 'booking', 'description': 'Booking contract', 'checks': ['sdd-ir:booking'],
                              'documents': ['booking'], 'manual': None}],
            }
        return worker

    def test_A3_R5_01_02_06_verification_update_forces_human_approval_exact_ids_and_binding_continuity(self):
        # A3-R5-01: spec_changed=False with verification_candidates STILL forces awaiting_approval!
        w = workflow.Workflow(self.root, worker=self._make_v_worker(spec_changed=False), review=self.review)
        w.start('v-only', 'Add negative case', 'user:req')
        r = w.advance('v-only')
        self.assertEqual(r['phase'], 'awaiting_approval', r)
        v_ids = r['interaction']['pending_verification_changes']
        self.assertEqual(len(v_ids), 1)
        # A3-R5-02: approving without verification ID (or wildcard) is rejected!
        with self.assertRaisesRegex(ValueError, 'verification change IDs'):
            w.approve('v-only', r['interaction']['token'], 'user:approval', [])
        with self.assertRaisesRegex(ValueError, 'Invalid accepted verification IDs'):
            w.approve('v-only', r['interaction']['token'], 'user:approval', [], ['*'])
        # Exact verification ID installs cases.json and preserves binding!
        w.approve('v-only', r['interaction']['token'], 'user:approval', [], v_ids)
        # A3-R5-06: approval_current stays True right after install, and tampering adapter afterward invalidates it!
        self.assertTrue(self.f.cli('status', '--change', 'v-only')['approval_current'])
        done = w.advance('v-only')
        self.assertEqual(done['phase'], 'completed', done)
        self.assertTrue(done['completion_current'])
        self.f.put('src/adapter.py', 'print("{}")\n')
        self.assertFalse(w.status('v-only')['completion_current'])

    def test_A3_R5_03_weakened_verification_candidate_blocked_by_independent_verification_review(self):
        w = workflow.Workflow(self.root, worker=self._make_v_worker(spec_changed=True, review_verdict='changes_required'),
                              review=self.review)
        w.start('v-reject', 'Weaken test', 'user:req')
        r = w.advance('v-reject')
        self.assertEqual(r['phase'], 'blocked', r)
        self.assertIn('verification_review rejected', r['error'])

    def test_A3_R5_04_unregistered_or_aliased_or_duplicate_verification_candidate_rejected(self):
        bad_sets = [
            [{'path': 'src/unregistered.py', 'content': 'x=1\n', 'reason': 'bad', 'spec_refs': ['capacity']}],
            [{'path': 'tests/cases.json', 'content': self._new_cases_text(), 'reason': 'a', 'spec_refs': ['capacity']},
             {'path': 'tests/cases.json', 'content': self._new_cases_text(), 'reason': 'b', 'spec_refs': ['capacity']}],
        ]
        for idx, v_list in enumerate(bad_sets):
            with self.subTest(idx=idx):
                w = workflow.Workflow(self.root, worker=self._make_v_worker(v_candidates=v_list), review=self.review)
                w.start('v-bad-' + str(idx), 'Bad verification', 'user:req')
                r = w.advance('v-bad-' + str(idx))
                self.assertEqual(r['phase'], 'blocked', r)

    def test_A3_R5_05_initial_cases_adapter_registration_recovers_only_approved_files(self):
        # Start with a structured owner lacking cases/adapter, then register pair via verification_additions.
        cfg = copy.deepcopy(self.f.config)
        cfg['documents'][0]['structured'].pop('cases')
        cfg['documents'][0]['structured'].pop('adapter')
        (self.root / 'tests/cases.json').unlink()
        (self.root / 'src/adapter.py').unlink()
        (self.root / '.sdd/config.json').write_text(json.dumps(cfg), encoding='utf-8')
        adapter_code = 'import json, sys\nfrom policy_generated import evaluate\nprint(json.dumps(evaluate(json.load(sys.stdin))))\n'
        cases_code = self._new_cases_text()
        reg = {
            'status': 'registration', 'summary': 'Register initial cases and adapter',
            'spec_check': {'classification': 'change_required', 'inspected_paths': ['specs/booking.json'],
                           'references': [{'path': 'specs/booking.json', 'pointer': '/rules/0'}],
                           'explanation': 'Add executable verification binding'},
            'registration': {'documents': [], 'checks': []},
            'verification_additions': [{'id': 'booking', 'cases': 'tests/cases.json', 'adapter': 'src/adapter.py'}],
            'candidates': [{'path': 'tests/cases.json', 'content': cases_code},
                           {'path': 'src/adapter.py', 'content': adapter_code}],
            'design_review': {'purpose': 'Bind verification', 'edge_cases': 'Preserve spec', 'verification': 'sdd-ir:booking'},
        }
        w = workflow.Workflow(self.root, worker=lambda *a: copy.deepcopy(reg), review=self.review)
        w.start('v-reg', 'Bind cases and adapter', 'user:req')
        r = w.advance('v-reg')
        self.assertEqual(r['phase'], 'awaiting_registration', r)
        # Interrupt right after first file install (before config publish), then recover!
        orig_save = w.save
        interrupted = [False]

        def crash_save(job):
            orig_save(job)
            if job['phase'] == 'registering' and job['registration_package'].get('installed') and not interrupted[0]:
                interrupted[0] = True
                raise KeyboardInterrupt('crash before config publish')

        w.save = crash_save
        with self.assertRaises(KeyboardInterrupt):
            w.approve('v-reg', r['interaction']['token'], 'user:approval', [])
        w.save = orig_save
        # Config was NOT published yet before crash!
        self.assertNotIn('adapter', sdd.config(self.root)['documents'][0]['structured'])
        # Recovering establishment finishes only approved files and publishes config last.
        w.establish_registration(w.load('v-reg'))
        self.assertEqual(sdd.config(self.root)['documents'][0]['structured']['adapter'], 'src/adapter.py')
        self.assertTrue((self.root / 'src/adapter.py').is_file())
        self.assertTrue((self.root / 'tests/cases.json').is_file())

    def test_A3_R5_07_repair_finding_verification_defect_locks_A2_required_decision(self):
        # Implementation fails because adapter returns wrong output; repair returns needs_decision -> A2 lock!
        self.f.put('src/service.py', 'x = 1\n')
        self.f.put('src/adapter.py', 'import json,sys\njson.load(sys.stdin)\nprint(json.dumps({"results":{"capacity":True,"accept":False,"next-state":"pending"}}))\n')

        def worker(role, context, schema, options, directory):
            if role == 'plan':
                return {
                    'status': 'plan', 'summary': 'Edit service', 'risk': 'low',
                    'spec_check': {'classification': 'within_spec', 'inspected_paths': ['specs/booking.json'],
                                   'references': [{'path': 'specs/booking.json', 'pointer': '/rules/0'}],
                                   'explanation': 'Service update'},
                    'candidates': {'specs/booking.json': None},
                    'implementation_paths': ['src/service.py'],
                    'criteria': [{'id': 'booking', 'description': 'Booking', 'checks': ['sdd-ir:booking'],
                                  'documents': ['booking'], 'manual': None}],
                }
            return {'status': 'implementation', 'summary': 'edit', 'inspected_paths': ['specs/booking.json'],
                    'edits': [{'path': 'src/service.py', 'before_sha256': context['allowed_files']['src/service.py'],
                               'content': 'x = 2\n'}]}

        w = workflow.Workflow(self.root, worker=worker, review=self.review,
                              repair=lambda args, ctx: {'status': 'needs_decision', 'summary': 'Adapter mismatch needs human approval', 'edits': []})
        w.start('v-a2', 'Update service', 'user:req')
        r = w.advance('v-a2')
        # Planner tried to re-return normal plan after repair needs_decision -> A2 lock blocks immediately!
        self.assertEqual(r['phase'], 'blocked', r)
        self.assertIn('cannot bypass', r['error'])
        self.assertIsNotNone(w.load('v-a2').get('required_decision'))

    def test_A3_R5_08_direct_record_approval_cannot_install_unreviewed_or_unacknowledged_verification(self):
        # Stage a verification.json directly in plan without verification_review_passed or accepted_verification_changes.
        new_cases = self._new_cases_text()
        before_sha = sdd.digest(self.root / 'tests/cases.json')
        after_sha = sdd.hashlib.sha256(new_cases.encode('utf-8')).hexdigest()
        spec_delta_digest = sdd.object_hash({'booking': []})
        cid = sdd.spec_integration.verification_change_id('booking', 'tests/cases.json', before_sha, after_sha, spec_delta_digest)
        v_doc = {'version': 1, 'items': [{'owner': 'booking', 'path': 'tests/cases.json', 'content': new_cases,
                                          'reason': 'bypass', 'spec_refs': ['capacity'],
                                          'before_sha256': before_sha, 'after_sha256': after_sha, 'change_id': cid}]}
        self.f.put('.sdd/changes/direct/verification.json', json.dumps(v_doc))
        self.f.plan['verification'] = '.sdd/changes/direct/verification.json'
        self.f.plan['accepted_verification_changes'] = []
        self.f.save_plan()
        self.f.cli('prepare', '--change', 'direct', '--proposal', 'proposal.md', '--plan', 'plan.json')
        # Fails without accepted_verification_changes.
        res1 = self.f.cli('record-approval', '--change', 'direct', '--evidence', 'bypass', expected=1)
        self.assertIn('Unacknowledged verification', res1['error'])
        # Even if caller manually adds accepted_verification_changes without verification_review_passed -> still rejected!
        self.f.plan['accepted_verification_changes'] = [{'change_id': cid, 'reason': 'bypass'}]
        self.f.save_plan()
        res2 = self.f.cli('record-approval', '--change', 'direct', '--evidence', 'bypass', expected=1)
        self.assertIn('verification_review', res2['error'])

    def test_A3_R5_09_verification_only_failure_with_no_writable_files_routes_to_human_decision(self):
        # Provide a verification-only case that FAILS against the real adapter -> no writable files -> locks required_decision!
        failing_cases = json.dumps([
            {'inputs': {'seats': 2, 'requested': 2, 'state': 'pending', 'event': 'confirm'},
             'expected': {'capacity': True, 'accept': False, 'next-state': 'pending'}}  # Deliberately wrong expected!
        ])
        q_returned = [False]

        def worker(role, context, schema, options, directory):
            if context.get('task') == 'verification_review':
                return {'verdict': 'pass', 'items': [{'path': 'tests/cases.json', 'verdict': 'pass', 'reason': 'ok'}], 'findings': []}
            if context.get('required_decision'):
                q_returned[0] = True
                return {'status': 'needs_decision', 'summary': 'Verification failed with no writable code',
                        'questions': [base.question('resolve-v-fail')],
                        'spec_check': {'classification': 'needs_decision', 'inspected_paths': ['specs/booking.json'],
                                       'references': [], 'explanation': 'Needs human decision'}}
            return {
                'status': 'plan', 'summary': 'Verification only change', 'risk': 'low',
                'spec_check': {'classification': 'within_spec', 'inspected_paths': ['specs/booking.json'],
                               'references': [{'path': 'specs/booking.json', 'pointer': '/rules/0'}],
                               'explanation': 'Update cases only'},
                'candidates': {'specs/booking.json': None},
                'verification_candidates': [{'path': 'tests/cases.json', 'content': failing_cases,
                                             'reason': 'Test failure path', 'spec_refs': ['accept']}],
                'implementation_paths': [],
                'criteria': [{'id': 'booking', 'description': 'Booking', 'checks': ['sdd-ir:booking'],
                              'documents': ['booking'], 'manual': None}],
            }

        w = workflow.Workflow(self.root, worker=worker, review=self.review)
        w.start('v-fail', 'Update cases only', 'user:req')
        r = w.advance('v-fail')
        self.assertEqual(r['phase'], 'awaiting_approval', r)
        w.approve('v-fail', r['interaction']['token'], 'user:approval', [], r['interaction']['pending_verification_changes'])
        after = w.advance('v-fail')
        self.assertEqual(after['phase'], 'awaiting_decision', after)
        self.assertTrue(q_returned[0])
        self.assertIsNotNone(w.load('v-fail').get('required_decision'))


if __name__ == '__main__':
    unittest.main()
