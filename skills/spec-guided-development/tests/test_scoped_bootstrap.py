"""Tests for LLM-driven scoped initial bootstrap and oversized directory summaries."""
from contextlib import nullcontext
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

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

    def test_installed_skill_dirs_and_symlinks_excluded_from_bootstrap_discovery(self):
        for skill_dir in registration.SKILL_DIRS:
            self._put(f'{skill_dir}/sample/SKILL.md', '# ' + ('s' * 50_000) + '\n')
        self._put('.agents/hooks.json', '{"sdd-write-guard": {}}\n')

        ext_dir = tempfile.TemporaryDirectory(prefix='sdd-linked-skill-')
        self.addCleanup(ext_dir.cleanup)
        ext_root = Path(ext_dir.name).resolve()
        (ext_root / 'SKILL.md').write_text('# symlinked skill\n', encoding='utf-8')
        link_path = self.root / '.agents/skills/linked-skill'
        symlink_ctx = nullcontext()
        try:
            link_path.symlink_to(ext_root, target_is_directory=True)
        except OSError:
            link_path.mkdir(parents=True, exist_ok=True)
            (link_path / 'SKILL.md').write_text('# symlinked skill\n', encoding='utf-8')
            orig_is_symlink = Path.is_symlink

            def fake_is_symlink(p):
                if p == link_path:
                    return True
                return orig_is_symlink(p)

            symlink_ctx = mock.patch.object(Path, 'is_symlink', fake_is_symlink)

        with symlink_ctx:
            summary = registration.directory_summary(self.root)
            self.assertEqual(summary['symlinks_skipped'], 0)
            summary_paths = {row['path'] for row in summary['directories']}
            for skill_dir in registration.SKILL_DIRS:
                self.assertNotIn(skill_dir, summary_paths)

            all_inputs = registration.inputs(self.root)
            self.assertIn('.agents/hooks.json', all_inputs)
            for rel in all_inputs:
                self.assertFalse(any(rel == d or rel.startswith(d + '/') for d in registration.SKILL_DIRS), rel)

            excluded = registration.excluded_directories(self.root, ['src/billing/*'])
            for skill_dir in registration.SKILL_DIRS:
                self.assertNotIn(skill_dir, excluded)

    def test_scoped_setup_host_stages_only_gitignore_and_leaves_prettierignore_untouched(self):
        self._put('.gitignore', 'node_modules/\n# .sdd/runtime/\n')
        self._put('.prettierignore', 'dist/')
        before_prettier = (self.root / '.prettierignore').read_bytes()

        seen_contexts = []

        def worker(role, context, *_):
            seen_contexts.append(context)
            if context.get('task') == 'candidate_content_review':
                return fixtures.accepted_content_review(context)
            return self._billing_registration()

        engine = workflow.Workflow(self.root, worker=worker)
        engine.start(
            'scoped-setup', 'Set up SDD for billing', 'user:req',
            setup_host='antigravity',
            scope=['src/billing/*', 'tests/billing/*'],
        )
        waiting = engine.advance('scoped-setup')
        self.assertEqual(waiting['phase'], 'awaiting_registration', waiting)

        plan_ctx = seen_contexts[0]
        self.assertNotIn('.gitignore', plan_ctx['source_inputs'])
        self.assertNotIn('.prettierignore', plan_ctx['source_inputs'])

        preview = json.loads((self.root / waiting['interaction']['preview']).read_text(encoding='utf-8'))
        ignore_map = {row['path']: row['added'] for row in preview['ignore_updates']}
        self.assertEqual(ignore_map, {'.gitignore': ['.sdd/runtime/', '.sdd/changes/']})

        approved = engine.approve('scoped-setup', waiting['interaction']['token'], 'user:approve', [])
        self.assertEqual(approved['phase'], 'setup_complete')

        gitignore_text = (self.root / '.gitignore').read_text(encoding='utf-8')
        self.assertTrue(gitignore_text.startswith('node_modules/\n# .sdd/runtime/\n# SDD local runtime\n'))
        gitignore_lines = gitignore_text.splitlines()
        self.assertIn('.sdd/runtime/', gitignore_lines)
        self.assertIn('.sdd/changes/', gitignore_lines)
        self.assertNotIn('.agents/hooks.json', gitignore_lines)
        self.assertNotIn('__pycache__/', gitignore_lines)
        self.assertNotIn('*.pyc', gitignore_lines)

        self.assertEqual((self.root / '.prettierignore').read_bytes(), before_prettier)


if __name__ == '__main__':
    unittest.main()
