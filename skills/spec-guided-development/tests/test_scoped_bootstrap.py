"""Tests for LLM-driven scoped initial bootstrap and oversized directory summaries."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import test_workflow_bootstrap as fixtures

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import workflow
import workflow_registration as registration


class ScopedBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='sdd-scoped-bootstrap-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self._put('src/billing/core.py', 'def charge(amount):\n    return amount\n')
        self._put('tests/billing/test_core.py', 'assert True\n')
        # Large unrelated legacy module exceeding default 200,000 source_chars limit.
        self._put('src/legacy/monolith.py', '# ' + ('x' * 220_000) + '\n')
        self._put('docs_old/readme.md', 'legacy guide\n')

    def _put(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def test_oversized_unscoped_bootstrap_returns_actionable_directory_summary(self):
        engine = workflow.Workflow(self.root, worker=lambda *_: fixtures.registration())
        engine.start('unscoped', 'Set up SDD for billing', 'user:req')
        result = engine.advance('unscoped')
        self.assertEqual(result['phase'], 'blocked', result)
        msg = result['error']
        self.assertIn('--scope', msg)
        self.assertIn('directory_summary', msg)
        self.assertIn('src/legacy', msg)
        self.assertIn('src/billing', msg)

    def _billing_registration(self):
        reg = fixtures.registration()
        doc = reg['registration']['documents'][0]
        doc['code'] = ['src/billing/*']
        doc['tests'] = ['tests/billing/*']
        doc['structured']['python'] = 'src/billing/value_generated.py'
        return reg

    def test_scoped_bootstrap_ignores_oversized_siblings_and_exposes_preview_boundaries(self):
        seen_contexts = []

        def worker(role, context, *_):
            seen_contexts.append(context)
            if context.get('task') == 'candidate_content_review':
                return fixtures.accepted_content_review(context)
            return self._billing_registration()

        engine = workflow.Workflow(self.root, worker=worker)
        engine.start(
            'scoped-billing', 'Set up SDD for billing only', 'user:req',
            scope=['src/billing/*', 'tests/billing/*'],
        )
        waiting = engine.advance('scoped-billing')
        self.assertEqual(waiting['phase'], 'awaiting_registration', waiting)

        plan_ctx = seen_contexts[0]
        self.assertEqual(plan_ctx['discovery_scope'], ['src/billing/*', 'tests/billing/*'])
        self.assertIn('src/billing/core.py', plan_ctx['source_inputs'])
        self.assertIn('tests/billing/test_core.py', plan_ctx['source_inputs'])
        self.assertNotIn('src/legacy/monolith.py', plan_ctx['source_inputs'])
        self.assertIn('src/legacy', plan_ctx['excluded_directories'])
        self.assertIn('docs_old', plan_ctx['excluded_directories'])

        preview = json.loads((self.root / waiting['interaction']['preview']).read_text(encoding='utf-8'))
        self.assertEqual(preview['discovery_scope'], ['src/billing/*', 'tests/billing/*'])
        self.assertIn('src/legacy', preview['excluded_directories'])

        # Unrelated edit outside scope does not invalidate scoped registration approval.
        self._put('src/legacy/unrelated_new.py', 'y = 1\n')
        approved = engine.approve('scoped-billing', waiting['interaction']['token'], 'user:approve', [])
        self.assertEqual(approved['phase'], 'planning')
        self.assertTrue((self.root / '.sdd/config.json').is_file())
        self.assertTrue((self.root / 'specs/value.json').is_file())

        # Once registered, passing --scope is rejected.
        with self.assertRaisesRegex(ValueError, 'only to initial unregistered'):
            engine.start('later-change', 'Change billing', 'user:req2', scope=['src/billing/*'])

    def test_in_scope_concurrent_edit_still_invalidates_registration_approval(self):
        def worker(role, context, *_):
            if context.get('task') == 'candidate_content_review':
                return fixtures.accepted_content_review(context)
            return self._billing_registration()

        engine = workflow.Workflow(self.root, worker=worker)
        engine.start('scoped-tamper', 'Set up billing SDD', 'user:req', scope=['src/billing', 'tests/billing'])
        waiting = engine.advance('scoped-tamper')
        self._put('src/billing/core.py', 'def charge(amount):\n    return amount + 1\n')
        with self.assertRaisesRegex(ValueError, 'Project changed after interaction preview'):
            engine.approve('scoped-tamper', waiting['interaction']['token'], 'user:approve', [])

    def test_invalid_or_empty_scope_rejected_with_summary(self):
        for bad in (['../outside'], ['/abs/path'], ['.sdd/config.json'], ['']):
            with self.assertRaises(ValueError):
                registration.normalize_scope(bad)
        with self.assertRaises(ValueError) as ctx:
            registration.inputs(self.root, scope=['src/does_not_exist/*'])
        self.assertIn('directory_summary', str(ctx.exception))
        self.assertIn('src/billing', str(ctx.exception))

    def test_cli_start_accepts_repeated_scope_and_reaches_awaiting_agent(self):
        self._put('.sdd/runtime/req.txt', 'Set up SDD for billing domain\n')
        proc = subprocess.run(
            [
                sys.executable, '-B', str(SCRIPTS / 'workflow.py'),
                '--root', str(self.root), 'start',
                '--id', 'cli-scoped',
                '--request-file', '.sdd/runtime/req.txt',
                '--evidence', 'user:cli-req',
                '--scope', 'src/billing/*',
                '--scope', 'tests/billing/*',
            ],
            text=True, capture_output=True, check=True,
        )
        payload = json.loads(proc.stdout)
        self.assertEqual(payload['phase'], 'awaiting_agent')
        ctx_path = self.root / payload['interaction']['context']
        context = json.loads(ctx_path.read_text(encoding='utf-8'))
        self.assertEqual(context['discovery_scope'], ['src/billing/*', 'tests/billing/*'])
        self.assertNotIn('src/legacy/monolith.py', context['source_inputs'])


if __name__ == '__main__':
    unittest.main()
