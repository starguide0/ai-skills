"""Adversarial tests for B-Alpha: B3-1 (B3-T1..T7), B1-1 (B1-T1..T4), B2-1 (B2-T1..T8)."""
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_structured_sdd
import test_workflow_bootstrap as initial

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import codex_write_hook
import pipeline
import sdd
import spec_artifacts
import spec_changes
import trust_baseline
import workflow
import write_guard


def _make_structured_spec(doc_id, title, limit=5, note='Standard rule text'):
    return {
        'version': 1, 'id': doc_id, 'title': title, 'scope': 'Service behavior for ' + doc_id,
        'concepts': [
            {'id': 'limit', 'term': 'Limit', 'definition': 'Maximum allowed units', 'status': 'resolved'},
        ],
        'rules': [
            {'id': 'r1', 'title': 'Check limit', 'kind': 'policy', 'when': 'count > limit',
             'then': 'reject', 'statement': note + ' (max ' + str(limit) + ')', 'limit': limit,
             'concept_refs': ['limit'], 'source_refs': ['src-req']},
        ],
        'knowledge': {
            'sources': [{'id': 'src-req', 'kind': 'requirement', 'reference': 'req:' + doc_id, 'summary': 'Initial requirement'}],
            'decisions': [{'id': 'dec-1', 'status': 'accepted', 'summary': 'Set initial limit',
                           'rationale': 'Initial policy', 'source_refs': ['src-req']}],
            'open_questions': [],
        },
    }


def _make_dual_structured_repo(tc, *, shared_deps=None, extra_checks=None, doc_b_depends_on=()):
    """Create a clean Git repo with two registered structured documents (doc-a, doc-b)."""
    sf = test_structured_sdd.StructuredWorkflowTests()
    sf.setUp()
    tc.addCleanup(sf.doCleanups)
    f = sf.f
    root = f.root.resolve()

    spec_a = copy.deepcopy(sf.spec)
    spec_a['id'] = 'doc-a'
    spec_a['title'] = 'Doc A Policy'
    spec_b = copy.deepcopy(sf.spec)
    spec_b['id'] = 'doc-b'
    spec_b['title'] = 'Doc B Policy'

    for doc_id, spec in (('doc-a', spec_a), ('doc-b', spec_b)):
        rendered = spec_artifacts.render(spec)
        (root / 'specs').mkdir(parents=True, exist_ok=True)
        (root / 'docs').mkdir(parents=True, exist_ok=True)
        (root / 'src').mkdir(parents=True, exist_ok=True)
        (root / ('specs/' + doc_id + '.json')).write_bytes((json.dumps(spec, indent=2) + '\n').encode('utf-8'))
        (root / ('docs/' + doc_id + '.md')).write_bytes(rendered['markdown'].encode('utf-8'))
        (root / ('src/' + doc_id.replace('-', '_') + '_generated.py')).write_bytes(rendered['python'].encode('utf-8'))
    f.put('src/app_a.py', 'VALUE_A = 1\n')
    f.put('src/app_b.py', 'VALUE_B = 1\n')
    f.put('tests/test_a.py', 'import sys\nsys.exit(0)\n')
    f.put('tests/test_b.py', 'import sys\nsys.exit(0)\n')

    checks = [
        {'name': 'check-a', 'argv': [sys.executable, 'tests/test_a.py']},
        {'name': 'check-b', 'argv': [sys.executable, 'tests/test_b.py']},
    ]
    if extra_checks:
        checks.extend(extra_checks)

    cfg = {
        'version': 1,
        'documents': [
            {
                'id': 'doc-a', 'path': 'specs/doc-a.json', 'kind': 'behavior',
                'depends_on': [], 'code': ['src/app_a.py', 'src/*'], 'tests': ['tests/test_a.py'],
                'structured': {
                    'markdown': 'docs/doc-a.md', 'python': 'src/doc_a_generated.py',
                },
            },
            {
                'id': 'doc-b', 'path': 'specs/doc-b.json', 'kind': 'behavior',
                'depends_on': list(doc_b_depends_on), 'code': ['src/app_b.py', 'src/doc_b_generated.py'], 'tests': ['tests/test_b.py'],
                'structured': {
                    'markdown': 'docs/doc-b.md', 'python': 'src/doc_b_generated.py',
                },
            },
        ],
        'checks': checks,
    }
    if shared_deps is not None:
        cfg['shared_dependencies'] = shared_deps
    f.put('.sdd/config.json', json.dumps(cfg, indent=2) + '\n')
    f.put('.sdd/freshness.json', json.dumps({'version': 1, 'roots': ['specs/doc-a.json', 'specs/doc-b.json']}) + '\n')
    return f, root, spec_a, spec_b


def _content_review_pass(context):
    return initial.accepted_content_review(context)


def _pass_review(f):
    def review(args):
        f.cli('verify', '--change', args.change, '--run')
        q = f.cli('request-review', '--change', args.change)['review_request']
        val = {
            'version': 1, **{k: q[k] for k in ('request_id', 'snapshot', 'binding')},
            'reviewer': 'fixture', 'verdict': 'pass', 'findings': [],
            'inspected_paths': list(q['inputs']),
            'criteria': [{'id': c['id'], 'result': 'pass', 'evidence': 'ok'} for c in q['criteria']],
        }
        f.put('.sdd/runtime/review.json', json.dumps(val))
        f.cli('record-review', '--change', args.change, '--result-file', '.sdd/runtime/review.json')
        return {'ready': True, 'rounds': []}, 0
    return review


def _mutate_rule(spec, *, new_title='Updated capacity rule', new_summary=None):
    mutated = copy.deepcopy(spec)
    mutated['rules'][0]['title'] = new_title
    if new_summary is not None:
        mutated['rules'][0]['summary'] = new_summary
    return mutated


class B3ScopedApprovalAndSummaryTests(unittest.TestCase):
    def _stage_dual_change(self, f, root, cand_a, cand_b, *, ident='b3-change', paths=None, criteria_docs=('doc-a', 'doc-b')):
        plan_payload = {
            'status': 'plan', 'summary': 'Update specifications', 'risk': 'medium',
            'spec_check': {
                'classification': 'change_required',
                'inspected_paths': ['specs/doc-a.json', 'specs/doc-b.json'],
                'references': [
                    {'path': 'specs/doc-a.json', 'pointer': '/rules/0'},
                    {'path': 'specs/doc-b.json', 'pointer': '/rules/0'},
                ],
                'explanation': 'Both documents require updated rule wording',
            },
            'candidates': {
                'specs/doc-a.json': json.dumps(cand_a, indent=2) + '\n' if cand_a is not None else None,
                'specs/doc-b.json': json.dumps(cand_b, indent=2) + '\n' if cand_b is not None else None,
            },
            'implementation_paths': list(paths) if paths is not None else [],
            'criteria': [{'id': 'c1', 'description': 'Updated spec checks pass', 'checks': ['check-a', 'check-b'],
                          'documents': list(criteria_docs), 'manual': None}],
        }

        def worker(role, ctx, *_):
            if ctx.get('task') == 'candidate_content_review':
                return _content_review_pass(ctx)
            if role == 'plan':
                return copy.deepcopy(plan_payload)
            return {'status': 'verification_only', 'summary': 'no code change',
                    'inspected_paths': ['specs/doc-a.json', 'specs/doc-b.json'], 'edits': []}

        eng = workflow.Workflow(root, worker=worker, review=_pass_review(f))
        eng.start(ident, 'Update both specs', 'user:req')
        res = eng.advance(ident)
        self.assertEqual(res['phase'], 'awaiting_approval', res)
        return eng, res

    def test_B3_T1_two_docs_same_change_id_rejects_single_bare_id(self):
        f, root, spec_a, spec_b = _make_dual_structured_repo(self)
        cand_a = _mutate_rule(spec_a, new_title='Shared identical delta')
        cand_b = _mutate_rule(spec_b, new_title='Shared identical delta')
        eng, res = self._stage_dual_change(f, root, cand_a, cand_b, ident='b3-t1')
        pending_a = res['interaction']['pending_changes']['doc-a']
        pending_b = res['interaction']['pending_changes']['doc-b']
        self.assertEqual(pending_a, pending_b)
        self.assertEqual(len(pending_a), 1)
        cid = pending_a[0]
        with self.assertRaisesRegex(ValueError, 'Ambiguous bare specification change ID'):
            eng.approve('b3-t1', res['interaction']['token'], 'user:approve', [cid])

    def test_B3_T2_two_docs_same_change_id_requires_both_scoped_ids(self):
        f, root, spec_a, spec_b = _make_dual_structured_repo(self)
        cand_a = _mutate_rule(spec_a, new_title='Shared identical delta')
        cand_b = _mutate_rule(spec_b, new_title='Shared identical delta')
        eng, res = self._stage_dual_change(f, root, cand_a, cand_b, ident='b3-t2')
        cid = res['interaction']['pending_changes']['doc-a'][0]
        self.assertEqual(res['interaction']['pending_change_ids'], ['doc-a:' + cid, 'doc-b:' + cid])
        # Submitting only one document's scoped ID must be rejected.
        with self.assertRaisesRegex(ValueError, 'Approve exactly the pending'):
            eng.approve('b3-t2', res['interaction']['token'], 'user:approve-one', ['doc-a:' + cid])
        # Submitting both scoped IDs succeeds and completes.
        eng.approve('b3-t2', res['interaction']['token'], 'user:approve-both', ['doc-a:' + cid, 'doc-b:' + cid])
        done = eng.advance('b3-t2')
        self.assertTrue(done['completion_current'], done)

    def test_B3_T3_doc_a_already_accepted_doc_b_pending_rejects_bare_id(self):
        f, root, spec_a, spec_b = _make_dual_structured_repo(self, doc_b_depends_on=('doc-a',))
        cand_a = _mutate_rule(spec_a, new_title='Identical rule update')
        cand_b = _mutate_rule(spec_b, new_title='Identical rule update')
        # Round 1: approve doc-a only (doc-b is affected consumer, unchanged) so doc-a has cid accepted.
        eng1, res1 = self._stage_dual_change(f, root, cand_a, None, ident='b3-t3', criteria_docs=('doc-a', 'doc-b'))
        cid = res1['interaction']['pending_changes']['doc-a'][0]
        eng1.approve('b3-t3', res1['interaction']['token'], 'user:approve-a', ['doc-a:' + cid])

        # Round 2: re-stage the same change (before completion) with doc-a keeping its approved candidate
        # and doc-b now proposing the exact same delta cid!
        plan2 = {
            'status': 'plan', 'summary': 'Also update doc-b', 'risk': 'medium',
            'spec_check': {
                'classification': 'change_required',
                'inspected_paths': ['specs/doc-a.json', 'specs/doc-b.json'],
                'references': [
                    {'path': 'specs/doc-a.json', 'pointer': '/rules/0'},
                    {'path': 'specs/doc-b.json', 'pointer': '/rules/0'},
                ],
                'explanation': 'Add matching update to doc-b',
            },
            'candidates': {
                'specs/doc-a.json': None,  # Already established on disk with cand_a!
                'specs/doc-b.json': json.dumps(cand_b, indent=2) + '\n',
            },
            'implementation_paths': ['src/app_a.py'],
            'criteria': [{'id': 'c1', 'description': 'Both checks', 'checks': ['check-a', 'check-b'],
                          'documents': ['doc-a', 'doc-b'], 'manual': None}],
        }

        def worker2(role, ctx, *_):
            if ctx.get('task') == 'candidate_content_review':
                return _content_review_pass(ctx)
            if role == 'plan':
                return copy.deepcopy(plan2)
            return {'status': 'verification_only', 'summary': 'ok',
                    'inspected_paths': ['specs/doc-a.json', 'specs/doc-b.json'], 'edits': []}

        eng2 = workflow.Workflow(root, worker=worker2, review=_pass_review(f))
        job = eng2.load('b3-t3')
        job.update(phase='planning', interaction=None, pending_worker=None, staged_plan_result=None)
        eng2.save(job)
        res2 = eng2.advance('b3-t3')
        self.assertEqual(res2['phase'], 'awaiting_approval', res2)
        self.assertEqual(res2['interaction']['pending_changes']['doc-a'], [])
        self.assertEqual(res2['interaction']['pending_changes']['doc-b'], [cid])
        # Even though only doc-b is pending, cid exists in doc-a (accepted) AND doc-b (pending),
        # so bare cid MUST be rejected as ambiguous!
        with self.assertRaisesRegex(ValueError, 'Ambiguous bare specification change ID'):
            eng2.approve('b3-t3', res2['interaction']['token'], 'user:approve-bare', [cid])
        # Scoped doc-b:<cid> succeeds.
        eng2.approve('b3-t3', res2['interaction']['token'], 'user:approve-b', ['doc-b:' + cid])
        self.assertEqual(eng2.status('b3-t3')['phase'], 'implementing')

    def test_B3_T4_mixed_bare_and_scoped_duplicate_rejected(self):
        f, root, spec_a, _ = _make_dual_structured_repo(self)
        cand_a = _mutate_rule(spec_a, new_title='Single doc delta')
        eng, res = self._stage_dual_change(f, root, cand_a, None, ident='b3-t4', criteria_docs=('doc-a',))
        cid = res['interaction']['pending_changes']['doc-a'][0]
        with self.assertRaisesRegex(ValueError, 'Duplicate specification change ID'):
            eng.approve('b3-t4', res['interaction']['token'], 'user:dup', [cid, 'doc-a:' + cid])

    def test_B3_T5_display_codes_and_unknown_doc_id_rejected(self):
        f, root, spec_a, _ = _make_dual_structured_repo(self)
        cand_a = _mutate_rule(spec_a, new_title='Display code guard')
        eng, res = self._stage_dual_change(f, root, cand_a, None, ident='b3-t5', criteria_docs=('doc-a',))
        cid = res['interaction']['pending_changes']['doc-a'][0]
        token = res['interaction']['token']
        with self.assertRaisesRegex(ValueError, 'Display code'):
            eng.approve('b3-t5', token, 'user:s1', ['S-1'])
        with self.assertRaisesRegex(ValueError, 'Display code'):
            eng.approve('b3-t5', token, 'user:v1', ['doc-a:' + cid], accepted_verification=['V-1'])
        with self.assertRaisesRegex(ValueError, 'Unknown specification document ID'):
            eng.approve('b3-t5', token, 'user:unknown', ['ghost-doc:' + cid])

    def test_B3_T6_summary_tamper_delete_or_stale_token_rejected(self):
        f, root, spec_a, _ = _make_dual_structured_repo(self)
        cand_a = _mutate_rule(spec_a, new_title='Tamper target')
        eng, res = self._stage_dual_change(f, root, cand_a, None, ident='b3-t6', criteria_docs=('doc-a',))
        cid = res['interaction']['pending_changes']['doc-a'][0]
        token = res['interaction']['token']
        summary_path = root / res['interaction']['summary_file']
        self.assertTrue(summary_path.is_file())
        original_bytes = summary_path.read_bytes()

        # 1. Tamper summary -> rejected.
        summary_path.write_bytes(original_bytes + b'\n<!-- forged -->\n')
        with self.assertRaisesRegex(ValueError, 'Approval summary changed'):
            eng.approve('b3-t6', token, 'user:tampered', ['doc-a:' + cid])

        # 2. Delete summary -> rejected.
        summary_path.unlink()
        with self.assertRaisesRegex(ValueError, 'Approval summary file is missing'):
            eng.approve('b3-t6', token, 'user:missing', ['doc-a:' + cid])

        # 3. Restore summary, then try stale token -> rejected.
        summary_path.write_bytes(original_bytes)
        with self.assertRaisesRegex(ValueError, 'Invalid or stale interaction token'):
            eng.approve('b3-t6', 'stale-token-000', 'user:stale', ['doc-a:' + cid])

        # 4. Exact token with intact summary succeeds.
        eng.approve('b3-t6', token, 'user:ok', ['doc-a:' + cid])
        self.assertEqual(eng.status('b3-t6')['phase'], 'verifying')

    def test_B3_T7_summary_deterministic_special_chars_no_truncation_and_title_only_diff(self):
        f, root, spec_a, spec_b = _make_dual_structured_repo(self)
        long_special = (
            'Line 1 | pipe | ```triple-backticks``` | # Heading\n'
            + 'Line 2 ' + ('X' * 1500) + '\n'
            + 'Line 3 ````quad-backticks```` ~tilde~ END_MARKER'
        )
        cand_a = _mutate_rule(spec_a, new_title=long_special)
        # Doc B has ONLY root title changed (structural spec_changes == [], candidate bytes changed!).
        cand_b = copy.deepcopy(spec_b)
        cand_b['title'] = 'Doc B Renamed Root Title Only'
        eng, res = self._stage_dual_change(f, root, cand_a, cand_b, ident='b3-t7')
        summary_path = root / res['interaction']['summary_file']
        view = sdd.read_json(root / res['interaction']['preview'])
        summary_text = summary_path.read_text(encoding='utf-8')
        # Deterministic re-render produces byte-identical output.
        rerendered = workflow._render_approval_summary(view, res['interaction']['preview'])
        self.assertEqual(summary_text, rerendered)
        # Zero truncation: full 1500-char payload and END_MARKER present verbatim.
        self.assertIn(long_special, summary_text)
        self.assertIn('END_MARKER', summary_text)
        # Dynamic fence uses >= 5 backticks because content contains 4 consecutive backticks.
        self.assertIn('`````text', summary_text)
        # Doc B has 0 structural spec_changes, yet its root title candidate diff is surfaced!
        self.assertEqual(view['spec_changes']['doc-b'], [])
        self.assertIn('doc-b', view['candidate_byte_changes'])
        self.assertIn('Doc B Renamed Root Title Only', summary_text)
        self.assertIn('candidate_bytes_changed=yes', summary_text)
        # Display code S-1 and exact scoped ID both present.
        cid_a = res['interaction']['pending_changes']['doc-a'][0]
        self.assertIn('### S-1', summary_text)
        self.assertIn('doc-a:' + cid_a, summary_text)


class B1UnifiedWriteGuardTests(unittest.TestCase):
    def setUp(self):
        self.sf = test_structured_sdd.StructuredWorkflowTests()
        self.sf.setUp()
        self.addCleanup(self.sf.doCleanups)
        self.f = self.sf.f
        self.root = self.f.root.resolve()
        self.tmp_ext = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_ext.cleanup)
        self.baselines_dir = Path(self.tmp_ext.name).resolve() / 'baselines'
        self.project_id = 'b1-proj'
        self.f.put('src/app.py', 'x = 1\n')
        self.f.put('tests/manifest_only_guard.py', 'assert True\n')
        self.f.put('unmanaged_notes.txt', 'hello\n')

    def _run_hook_cli(self, event, extra_args=()):
        cmd = [sys.executable, '-B', str(Path(codex_write_hook.__file__).resolve()),
               '--root', str(self.root), *extra_args]
        proc = subprocess.run(cmd, input=json.dumps(event), text=True, capture_output=True, check=True)
        return json.loads(proc.stdout)

    def test_B1_T1_codex_hook_blocks_manifest_only_protected_verification_file(self):
        # Put manifest_only_guard.py OUTSIDE any registered code/tests glob so ONLY the trust manifest protects it!
        self.f.put('external_checks/manifest_guard.py', 'assert True\n')
        manifest_path = Path(self.tmp_ext.name).resolve() / 'ext-manifest.json'
        trust_baseline.init_baseline(
            self.root, confirm=True, protect=['external_checks/manifest_guard.py'],
            baselines_dir=self.baselines_dir, project_id=self.project_id)
        # Export to an external manifest file with mode='external-manifest'.
        user_manifest = self.baselines_dir / (self.project_id + '.json')
        ext_data = json.loads(user_manifest.read_text(encoding='utf-8'))
        ext_data['mode'] = 'external-manifest'
        ext_data['trust_level'] = 'strong'
        manifest_path.write_text(json.dumps(ext_data, indent=2) + '\n', encoding='utf-8')

        patch = '*** Begin Patch\n*** Update File: external_checks/manifest_guard.py\n@@\n-assert True\n+assert False\n*** End Patch'
        event = {'cwd': str(self.root), 'hook_event_name': 'PreToolUse',
                 'tool_name': 'apply_patch', 'tool_input': {'command': patch}}
        # Without manifest, file is unmanaged -> allowed.
        self.assertEqual(self._run_hook_cli(event), {})
        # With external-manifest, hook blocks it!
        denied = self._run_hook_cli(
            event, ('--trust-mode', 'external-manifest', '--trust-manifest', str(manifest_path),
                    '--project-id', self.project_id))
        self.assertEqual(denied['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertIn('external_checks/manifest_guard.py', denied['hookSpecificOutput']['permissionDecisionReason'])

        # Registration target also propagates trust kwargs into .codex/hooks.json command!
        hook_text = codex_write_hook.registration_target(
            self.root, trust_kwargs={'trust_mode': 'external-manifest', 'trust_manifest': manifest_path})
        hook_cfg = json.loads(hook_text)
        handler = hook_cfg['hooks']['PreToolUse'][0]['hooks'][0]
        self.assertIn('--trust-mode', handler['command'])
        self.assertIn('--trust-manifest', handler['command'])

    def test_B1_T2_codex_hook_fails_closed_on_missing_corrupt_or_foreign_manifest(self):
        patch = '*** Begin Patch\n*** Update File: unmanaged_notes.txt\n@@\n-hello\n+world\n*** End Patch'
        event = {'cwd': str(self.root), 'hook_event_name': 'PreToolUse',
                 'tool_name': 'apply_patch', 'tool_input': {'command': patch}}

        # 1. Missing manifest -> fail closed (deny).
        missing = Path(self.tmp_ext.name).resolve() / 'does-not-exist.json'
        res_missing = self._run_hook_cli(event, ('--trust-mode', 'external-manifest', '--trust-manifest', str(missing)))
        self.assertEqual(res_missing['hookSpecificOutput']['permissionDecision'], 'deny')

        # 2. Corrupt JSON manifest -> fail closed (deny).
        corrupt = Path(self.tmp_ext.name).resolve() / 'corrupt.json'
        corrupt.write_text('{not valid json', encoding='utf-8')
        res_corrupt = self._run_hook_cli(event, ('--trust-mode', 'external-manifest', '--trust-manifest', str(corrupt)))
        self.assertEqual(res_corrupt['hookSpecificOutput']['permissionDecision'], 'deny')

        # 3. Foreign project manifest (valid JSON, wrong project_id/targets) -> fail closed (deny).
        foreign = Path(self.tmp_ext.name).resolve() / 'foreign.json'
        trust_baseline.init_baseline(
            self.root, confirm=True, baselines_dir=self.baselines_dir, project_id='other-project')
        data = json.loads((self.baselines_dir / 'other-project.json').read_text(encoding='utf-8'))
        data['project_root_hint'] = '/completely/different/repo'
        data['version'] = 999  # Invalid/foreign schema triggers verification failure.
        foreign.write_text(json.dumps(data), encoding='utf-8')
        res_foreign = self._run_hook_cli(event, ('--trust-mode', 'external-manifest', '--trust-manifest', str(foreign)))
        self.assertEqual(res_foreign['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_B1_T3_codex_hook_blocks_case_alias_dotdot_symlink_and_move_destination(self):
        # 1. Case alias (on Windows) & dotdot traversal inside project -> blocked.
        dotdot_patch = '*** Begin Patch\n*** Update File: src/../tests/cases.json\n@@\n-[]\n+[]\n*** End Patch'
        ev_dotdot = {'cwd': str(self.root), 'hook_event_name': 'PreToolUse',
                     'tool_name': 'apply_patch', 'tool_input': {'command': dotdot_patch}}
        self.assertEqual(self._run_hook_cli(ev_dotdot)['hookSpecificOutput']['permissionDecision'], 'deny')

        if os.name == 'nt':
            case_patch = '*** Begin Patch\n*** Update File: SRC/ADAPTER.PY\n@@\n-x\n+y\n*** End Patch'
            ev_case = {'cwd': str(self.root), 'hook_event_name': 'PreToolUse',
                       'tool_name': 'apply_patch', 'tool_input': {'command': case_patch}}
            self.assertEqual(self._run_hook_cli(ev_case)['hookSpecificOutput']['permissionDecision'], 'deny')

        # 2. Escape outside project via .. -> blocked (fail-closed).
        escape_patch = '*** Begin Patch\n*** Update File: ../outside.txt\n@@\n-a\n+b\n*** End Patch'
        ev_escape = {'cwd': str(self.root), 'hook_event_name': 'PreToolUse',
                     'tool_name': 'apply_patch', 'tool_input': {'command': escape_patch}}
        self.assertEqual(self._run_hook_cli(ev_escape)['hookSpecificOutput']['permissionDecision'], 'deny')

        # 3. Move destination into protected path -> blocked.
        move_patch = ('*** Begin Patch\n*** Update File: unmanaged_notes.txt\n'
                      '*** Move to: tests/cases.json\n@@\n-hello\n+hijack\n*** End Patch')
        ev_move = {'cwd': str(self.root), 'hook_event_name': 'PreToolUse',
                   'tool_name': 'apply_patch', 'tool_input': {'command': move_patch}}
        self.assertEqual(self._run_hook_cli(ev_move)['hookSpecificOutput']['permissionDecision'], 'deny')

        # 4. Symlink target -> blocked (real symlink if OS permits, else deterministic symlink check).
        link_path = self.root / 'link_to_cases.json'
        created_symlink = False
        try:
            os.symlink(self.root / 'tests/cases.json', link_path)
            created_symlink = True
        except OSError:
            created_symlink = False

        if created_symlink:
            sym_patch = '*** Begin Patch\n*** Update File: link_to_cases.json\n@@\n-[]\n+[]\n*** End Patch'
            ev_sym = {'cwd': str(self.root), 'hook_event_name': 'PreToolUse',
                      'tool_name': 'apply_patch', 'tool_input': {'command': sym_patch}}
            self.assertEqual(self._run_hook_cli(ev_sym)['hookSpecificOutput']['permissionDecision'], 'deny')
        else:
            cfg = sdd.config(self.root)
            orig_is_symlink = Path.is_symlink

            def fake_is_symlink(p):
                if p.name == 'unmanaged_notes.txt':
                    return True
                return orig_is_symlink(p)

            with mock.patch.object(Path, 'is_symlink', fake_is_symlink):
                with self.assertRaisesRegex(ValueError, 'Symlink path is protected'):
                    write_guard.classify(self.root, cfg, 'unmanaged_notes.txt')

    def test_B1_T4_hook_plan_implement_repair_agree_on_protected_classification(self):
        self.f.put('tests/manifest_only_guard.py', 'assert True\n')
        trust_baseline.init_baseline(
            self.root, confirm=True, protect=['tests/manifest_only_guard.py'],
            baselines_dir=self.baselines_dir, project_id=self.project_id)
        tkw = {'trust_mode': 'user-baseline', 'baselines_dir': self.baselines_dir, 'project_id': self.project_id}

        # 1. Hook classifies tests/manifest_only_guard.py as blocked (verification_protected).
        cfg = sdd.config(self.root)
        cat, _ = write_guard.classify(self.root, cfg, 'tests/manifest_only_guard.py', trust_kwargs=tkw)
        self.assertEqual(cat, write_guard.VERIFICATION_PROTECTED)
        patch = '*** Begin Patch\n*** Update File: tests/manifest_only_guard.py\n@@\n-assert True\n+pass\n*** End Patch'
        hook_res = codex_write_hook.handle(
            self.root, {'cwd': str(self.root), 'hook_event_name': 'PreToolUse',
                        'tool_name': 'apply_patch', 'tool_input': {'command': patch}},
            trust_kwargs=tkw)
        self.assertEqual(hook_res['hookSpecificOutput']['permissionDecision'], 'deny')

        # 2. Plan (workflow.stage) rejects tests/manifest_only_guard.py in implementation_paths.
        spec_path = cfg['documents'][0]['path']
        bad_plan = {
            'status': 'plan', 'summary': 'Try editing protected guard', 'risk': 'low',
            'spec_check': {'classification': 'within_spec', 'inspected_paths': [spec_path],
                           'references': [{'path': spec_path, 'pointer': '/rules/0'}], 'explanation': 'ok'},
            'candidates': {spec_path: None}, 'implementation_paths': ['tests/manifest_only_guard.py'],
            'criteria': [{'id': 'c1', 'description': 'x', 'checks': ['sdd-ir:booking'],
                          'documents': ['booking'], 'manual': None}],
        }
        eng = workflow.Workflow(self.root, worker=lambda *a: copy.deepcopy(bad_plan), **tkw)
        eng.start('b1-t4-plan', 'Edit protected guard', 'user:req')
        blocked = eng.advance('b1-t4-plan')
        self.assertEqual(blocked['phase'], 'blocked', blocked)
        self.assertIn('verification_protected', blocked['error'])

        # 3 & 4. Implement (implementation_context) and Repair (load_context) also reject/exclude it.
        with trust_baseline.scoped(**tkw):
            self.f.prepare()
            self.f.approve()
            with self.assertRaisesRegex(ValueError, 'verification_protected'):
                pipeline.implementation_context(self.root, 'retention', ['tests/manifest_only_guard.py'])
            _, _, repair_allowed = pipeline.load_context(self.root, 'retention')
            self.assertNotIn('tests/manifest_only_guard.py', repair_allowed)


class B2SharedDependenciesTests(unittest.TestCase):
    def _setup_shared_repo(self, *, shared_path='src/shared_money.py', shared_body='RATE = 100\n',
                           consumers=('doc-a',), checks=('check-a',), doc_b_depends_on=(),
                           extra_checks=None):
        f, root, spec_a, spec_b = _make_dual_structured_repo(
            self, doc_b_depends_on=doc_b_depends_on, extra_checks=extra_checks)
        f.put(shared_path, shared_body)
        cfg = sdd.read_json(root / '.sdd/config.json')
        cfg['shared_dependencies'] = [
            {'path': shared_path, 'consumers': list(consumers), 'checks': list(checks)},
        ]
        f.put('.sdd/config.json', json.dumps(cfg, indent=2) + '\n')
        return f, root, spec_a, spec_b

    def test_B2_T1_config_rejects_duplicate_glob_unknown_consumer_or_unknown_check(self):
        f, root, _, _ = _make_dual_structured_repo(self)
        f.put('src/shared_money.py', 'RATE = 100\n')
        base_cfg = sdd.read_json(root / '.sdd/config.json')

        bad_cases = [
            ('duplicate', [
                {'path': 'src/shared_money.py', 'consumers': ['doc-a'], 'checks': ['check-a']},
                {'path': 'src/shared_money.py', 'consumers': ['doc-b'], 'checks': ['check-b']},
            ], 'Duplicate'),
            ('glob', [
                {'path': 'src/shared_*.py', 'consumers': ['doc-a'], 'checks': ['check-a']},
            ], 'glob'),
            ('unknown_consumer', [
                {'path': 'src/shared_money.py', 'consumers': ['ghost'], 'checks': ['check-a']},
            ], 'consumers'),
            ('unknown_check', [
                {'path': 'src/shared_money.py', 'consumers': ['doc-a'], 'checks': ['no-such-check']},
            ], 'checks'),
        ]
        for label, shared_list, pattern in bad_cases:
            with self.subTest(case=label):
                cfg = copy.deepcopy(base_cfg)
                cfg['shared_dependencies'] = shared_list
                f.put('.sdd/config.json', json.dumps(cfg, indent=2) + '\n')
                with self.assertRaisesRegex(ValueError, pattern):
                    sdd.config(root)

    def test_B2_T2_shared_dependency_overlapping_code_glob_blocked_in_plan_implement_repair(self):
        # Note: doc-a has code glob 'src/*' which overlaps 'src/shared_money.py'!
        # shared_readonly MUST take priority over managed_code!
        f, root, _, _ = self._setup_shared_repo(shared_path='src/shared_money.py')
        cfg = sdd.config(root)
        cat, _ = write_guard.classify(root, cfg, 'src/shared_money.py')
        self.assertEqual(cat, write_guard.SHARED_READONLY)
        self.assertFalse(write_guard.implementation_writable(cat))

        # 1. Plan rejects shared_money.py in implementation_paths.
        bad_plan = {
            'status': 'plan', 'summary': 'Edit shared money', 'risk': 'low',
            'spec_check': {'classification': 'within_spec', 'inspected_paths': ['specs/doc-a.json', 'specs/doc-b.json'],
                           'references': [{'path': 'specs/doc-a.json', 'pointer': '/rules/0'}], 'explanation': 'ok'},
            'candidates': {'specs/doc-a.json': None, 'specs/doc-b.json': None},
            'implementation_paths': ['src/shared_money.py'],
            'criteria': [{'id': 'c1', 'description': 'a', 'checks': ['check-a'], 'documents': ['doc-a'], 'manual': None}],
        }
        eng = workflow.Workflow(root, worker=lambda *a: copy.deepcopy(bad_plan))
        eng.start('b2-t2-plan', 'Edit shared', 'user:req')
        blocked = eng.advance('b2-t2-plan')
        self.assertEqual(blocked['phase'], 'blocked', blocked)
        self.assertIn('shared_readonly', blocked['error'])

        # 2 & 3. Implement & Repair both block/exclude shared_money.py even when approved scope includes 'src/*'.
        self._prepare_and_approve_doc_a(
            f, root, 'b2-t2-core', scope=['specs/doc-a.json', 'docs/doc-a.md', 'src/*', 'tests/test_a.py'])
        with self.assertRaisesRegex(ValueError, 'shared_readonly'):
            pipeline.implementation_context(root, 'b2-t2-core', ['src/shared_money.py'])
        _, _, repair_allowed = pipeline.load_context(root, 'b2-t2-core')
        self.assertIn('src/app_a.py', repair_allowed)
        self.assertNotIn('src/shared_money.py', repair_allowed)

    def test_B2_T3_shared_dependency_rejected_in_verification_candidates(self):
        f, root, _, _ = self._setup_shared_repo(shared_path='src/shared_money.py')
        plan_with_shared_v = {
            'status': 'plan', 'summary': 'Smuggle shared file via verification_candidates', 'risk': 'medium',
            'spec_check': {'classification': 'within_spec', 'inspected_paths': ['specs/doc-a.json', 'specs/doc-b.json'],
                           'references': [{'path': 'specs/doc-a.json', 'pointer': '/rules/0'}], 'explanation': 'ok'},
            'candidates': {'specs/doc-a.json': None, 'specs/doc-b.json': None},
            'implementation_paths': ['src/app_a.py'],
            'verification_candidates': [{
                'path': 'src/shared_money.py', 'content': 'RATE = 999\n',
                'reason': 'Try sneaking shared edit through A3', 'spec_refs': ['specs/doc-a.json#/rules/0'],
            }],
            'criteria': [{'id': 'c1', 'description': 'a', 'checks': ['check-a'], 'documents': ['doc-a'], 'manual': None}],
        }
        eng = workflow.Workflow(root, worker=lambda *a: copy.deepcopy(plan_with_shared_v))
        eng.start('b2-t3', 'Sneak shared into A3', 'user:req')
        blocked = eng.advance('b2-t3')
        self.assertEqual(blocked['phase'], 'blocked', blocked)
        self.assertIn('shared_readonly', blocked['error'])
        self.assertEqual((root / 'src/shared_money.py').read_text(encoding='utf-8'), 'RATE = 100\n')

    def test_B2_T4_post_approval_external_edit_or_delete_invalidates_approval(self):
        f, root, _, _ = self._setup_shared_repo(shared_path='src/shared_money.py')
        self._prepare_and_approve_doc_a(f, root, 'b2-t4')
        self.assertTrue(f.cli('status', '--change', 'b2-t4')['approval_current'])

        # External edit to shared_money.py invalidates approval_current!
        orig = (root / 'src/shared_money.py').read_bytes()
        f.put('src/shared_money.py', 'RATE = 200\n')
        self.assertFalse(f.cli('status', '--change', 'b2-t4')['approval_current'])

        # Restoring restores approval_current.
        (root / 'src/shared_money.py').write_bytes(orig)
        self.assertTrue(f.cli('status', '--change', 'b2-t4')['approval_current'])

        # External deletion invalidates approval_current!
        (root / 'src/shared_money.py').unlink()
        res = f.cli('status', '--change', 'b2-t4', expected=0)
        self.assertFalse(res.get('approval_current', False))
        self.assertTrue(any('Missing shared dependency file' in p for p in res.get('problems', [])), res)

    def test_B2_T5_shared_dependency_forces_direct_and_transitive_consumer_checks(self):
        # doc-b depends_on doc-a; shared_money.py declares consumers=['doc-a'], checks=['check-a', 'check-b'].
        # Make check-b FAIL while doc-a's criterion only lists check-a!
        f, root, _, _ = self._setup_shared_repo(
            shared_path='src/shared_money.py', consumers=('doc-a',),
            checks=('check-a', 'check-b'), doc_b_depends_on=('doc-a',))
        f.put('tests/test_b.py', 'import sys\nsys.exit(1)\n')

        # impact() on shared_money.py expands to direct consumer doc-a AND transitive consumer doc-b!
        imp = sdd.impact(root, sdd.config(root), ['src/shared_money.py'])
        self.assertEqual(imp['affected_documents'], ['doc-a', 'doc-b'])
        self.assertEqual(imp['required_checks'], ['check-a', 'check-b'])

        # Prepare plan for doc-a + affected consumer doc-b with regression_checks=[] and criterion only listing check-a:
        # plan_data MUST force check-b into selected checks, so verify --run fails and blocks completion!
        f.put('.sdd/changes/b2-t5/proposal.json', json.dumps({'summary': 'Test b2-t5'}))
        f.put('.sdd/changes/b2-t5/plan.json', json.dumps({
            'version': 1,
            'documents': [
                {'id': 'doc-a', 'unchanged': True, 'preview': 'docs/doc-a.md', 'criteria': ['c1']},
                {'id': 'doc-b', 'unchanged': True, 'preview': 'docs/doc-b.md', 'criteria': ['c1']},
            ],
            'scope': ['specs/doc-a.json', 'docs/doc-a.md', 'src/doc_a_generated.py',
                      'specs/doc-b.json', 'docs/doc-b.md', 'src/doc_b_generated.py', 'src/app_a.py', 'tests/test_a.py'],
            'criteria': [{'id': 'c1', 'description': 'Doc A passes', 'checks': ['check-a']}],
            'regression_checks': [],
        }))
        f.cli('prepare', '--change', 'b2-t5',
              '--proposal', '.sdd/changes/b2-t5/proposal.json',
              '--plan', '.sdd/changes/b2-t5/plan.json')
        f.cli('record-approval', '--change', 'b2-t5', '--evidence', 'user:approve-b2-t5')
        verify_res = f.cli('verify', '--change', 'b2-t5', '--run', expected=1)
        ran_checks = {r['name']: r['exit_code'] for r in verify_res['results']}
        self.assertIn('check-b', ran_checks)
        self.assertNotEqual(ran_checks['check-b'], 0)
        self.assertFalse(f.cli('status', '--change', 'b2-t5')['mechanically_ready'])

    def test_B2_T6_gitignored_shared_rejected_at_prepare_and_unreadable_baseline_fails_review(self):
        # Part 1: Git-ignored shared dependency is rejected at prepare!
        f, root, _, _ = self._setup_shared_repo(shared_path='src/shared_money.py')
        f.put('.gitignore', 'src/shared_money.py\n')
        f.put('.sdd/changes/b2-t6/proposal.json', json.dumps({'summary': 'x'}))
        f.put('.sdd/changes/b2-t6/plan.json', json.dumps({
            'version': 1, 'documents': [{'id': 'doc-a', 'unchanged': True, 'preview': 'docs/doc-a.md', 'criteria': ['c1']}],
            'scope': ['specs/doc-a.json', 'docs/doc-a.md', 'src/doc_a_generated.py', 'src/app_a.py'],
            'criteria': [{'id': 'c1', 'description': 'a', 'checks': ['check-a']}], 'regression_checks': [],
        }))
        err = f.cli('prepare', '--change', 'b2-t6', '--proposal', '.sdd/changes/b2-t6/proposal.json',
                    '--plan', '.sdd/changes/b2-t6/plan.json', expected=1)
        self.assertIn('Git-ignored', err['error'])

        # Part 2: Oversized (>200KB) or non-UTF-8 shared dependency fails request-review explicitly!
        for label, raw_bytes in (('oversized', b'A' * 210_000), ('non_utf8', b'\xff\xfe\x00\x80')):
            with self.subTest(unreadable=label):
                f2, root2, _, _ = self._setup_shared_repo(shared_path='src/shared_money.py')
                (root2 / 'src/shared_money.py').write_bytes(raw_bytes)
                ident = 'b2-t6-' + label.replace('_', '-')
                self._prepare_and_approve_doc_a(f2, root2, ident)
                f2.cli('verify', '--change', ident, '--run')
                rev_err = f2.cli('request-review', '--change', ident, expected=1)
                self.assertIn('readable pre-change baseline', rev_err['error'])

    def test_B2_T7_mixed_normal_and_shared_edit_batch_rejected_with_zero_writes(self):
        f, root, _, _ = self._setup_shared_repo(shared_path='src/shared_money.py')
        self._prepare_and_approve_doc_a(
            f, root, 'b2-t7', scope=['specs/doc-a.json', 'docs/doc-a.md', 'src/*', 'tests/test_a.py'])
        state, assessment, allowed = pipeline.load_context(root, 'b2-t7')
        self.assertIn('src/app_a.py', allowed)
        self.assertNotIn('src/shared_money.py', allowed)
        proposal = {
            'status': 'repair', 'summary': 'Try editing both app_a and shared_money',
            'edits': [
                {'path': 'src/app_a.py', 'before_sha256': allowed['src/app_a.py'], 'content': 'VALUE_A = 2\n'},
                {'path': 'src/shared_money.py', 'before_sha256': sdd.digest(root / 'src/shared_money.py'),
                 'content': 'RATE = 999\n'},
            ],
        }
        with self.assertRaises(ValueError):
            pipeline.apply_repair(root, 'b2-t7',
                                  {'snapshot': assessment['snapshot'], 'binding': state['approval']['binding']},
                                  allowed, proposal)
        # ZERO files written — both files preserve exact original contents!
        self.assertEqual((root / 'src/app_a.py').read_text(encoding='utf-8'), 'VALUE_A = 1\n')
        self.assertEqual((root / 'src/shared_money.py').read_text(encoding='utf-8'), 'RATE = 100\n')

    def test_B2_T8_new_owner_registration_preserves_shared_dependencies_and_mirror_validates(self):
        f, root, _, _ = self._setup_shared_repo(shared_path='src/shared_money.py')
        before_shared = sdd.read_json(root / '.sdd/config.json')['shared_dependencies']
        reg = initial.registration()
        reg['spec_check'] = {
            'classification': 'change_required',
            'inspected_paths': ['specs/doc-a.json', 'specs/doc-b.json'],
            'references': [{'path': 'specs/doc-a.json', 'pointer': '/rules/0'}],
            'explanation': 'Registering independent new owner value',
        }
        # Avoid colliding with doc-a's src/* or check names.
        reg['registration']['documents'][0]['code'] = ['src/value_mod.py', 'src/value_generated.py']
        reg['registration']['documents'][0]['tests'] = ['tests/test_value.py']
        reg['registration']['documents'][0]['structured'] = {
            'markdown': 'docs/value.md', 'python': 'src/value_generated.py',
        }
        reg['registration']['checks'] = [{'name': 'value-unit', 'argv': [sys.executable, '-c', 'pass']}]

        def worker(role, ctx, *_):
            if ctx.get('task') == 'candidate_content_review':
                return _content_review_pass(ctx)
            return copy.deepcopy(reg)

        eng = workflow.Workflow(root, worker=worker, review=_pass_review(f))
        eng.start('b2-t8', 'Add new owner value', 'user:req')
        pending = eng.advance('b2-t8')
        self.assertEqual(pending['phase'], 'awaiting_registration', pending)
        eng.approve('b2-t8', pending['interaction']['token'], 'user:approve-reg', [])
        after_cfg = sdd.config(root)
        self.assertEqual(after_cfg['shared_dependencies'], before_shared)
        self.assertIn('value', {d['id'] for d in after_cfg['documents']})
        self.assertEqual((root / 'src/shared_money.py').read_text(encoding='utf-8'), 'RATE = 100\n')

    def _prepare_and_approve_doc_a(self, f, root, ident, *, scope=None, regression_checks=None):
        f.put('.sdd/changes/' + ident + '/proposal.json', json.dumps({'summary': 'Test ' + ident}))
        f.put('.sdd/changes/' + ident + '/plan.json', json.dumps({
            'version': 1,
            'documents': [{'id': 'doc-a', 'unchanged': True, 'preview': 'docs/doc-a.md', 'criteria': ['c1']}],
            'scope': scope if scope is not None else ['specs/doc-a.json', 'docs/doc-a.md', 'src/doc_a_generated.py', 'src/app_a.py', 'tests/test_a.py'],
            'criteria': [{'id': 'c1', 'description': 'Doc A passes', 'checks': ['check-a']}],
            'regression_checks': [] if regression_checks is None else regression_checks,
        }))
        f.cli('prepare', '--change', ident,
              '--proposal', '.sdd/changes/' + ident + '/proposal.json',
              '--plan', '.sdd/changes/' + ident + '/plan.json')
        f.cli('record-approval', '--change', ident, '--evidence', 'user:approve-' + ident)


if __name__ == '__main__':
    unittest.main()
