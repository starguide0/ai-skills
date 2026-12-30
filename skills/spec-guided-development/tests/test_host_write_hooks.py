"""Subprocess and registration tests for Antigravity, Claude Code, and Gemini CLI write hooks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import test_structured_sdd

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import antigravity_write_hook
import claude_write_hook
import gemini_write_hook
import sdd
import trust_baseline


def _is_denied(host, payload):
    if host == 'claude':
        out = payload.get('hookSpecificOutput') or {}
        return out.get('hookEventName') == 'PreToolUse' and out.get('permissionDecision') == 'deny'
    return payload.get('decision') == 'deny' and isinstance(payload.get('reason'), str) and bool(payload['reason'])


def _is_allowed(host, payload):
    if host == 'claude':
        return payload == {}
    return payload == {'decision': 'allow'}


def _event_for(host, target_path, *, cwd=None, tool=None, event_name=None, path_key=None, workspace_paths=None):
    if host == 'antigravity':
        payload = {
            'hookEventName': event_name or 'PreToolUse',
            'toolCall': {
                'id': 'call_1',
                'name': tool or 'write_file',
                'args': {path_key or 'Path': target_path},
            },
        }
        if cwd is not None:
            payload['cwd'] = str(cwd)
        if workspace_paths is not None:
            payload['workspacePaths'] = [str(p) for p in workspace_paths]
        return payload
    if host == 'claude':
        payload = {
            'hook_event_name': event_name or 'PreToolUse',
            'tool_name': tool or 'Edit',
            'tool_input': {path_key or 'file_path': target_path},
        }
        if cwd is not None:
            payload['cwd'] = str(cwd)
        return payload
    if host == 'gemini':
        payload = {
            'hook_event_name': event_name or 'BeforeTool',
            'tool_name': tool or 'write_file',
            'tool_input': {path_key or 'file_path': target_path},
        }
        if cwd is not None:
            payload['cwd'] = str(cwd)
        return payload
    raise AssertionError('Unknown host: ' + host)


ADAPTERS = (
    ('antigravity', antigravity_write_hook, SCRIPTS / 'antigravity_write_hook.py'),
    ('claude', claude_write_hook, SCRIPTS / 'claude_write_hook.py'),
    ('gemini', gemini_write_hook, SCRIPTS / 'gemini_write_hook.py'),
)


class HostWriteHooksTests(unittest.TestCase):
    def setUp(self):
        sf = test_structured_sdd.StructuredWorkflowTests()
        sf.setUp()
        self.addCleanup(sf.doCleanups)
        self.f = sf.f
        self.root = sf.f.root.resolve()
        # Add a shared_readonly dependency overlapping src/* and an unmanaged note file.
        self.f.put('src/shared_money.py', 'def round_krw(v): return int(v)\n')
        self.f.put('README_local.txt', 'local scratch note\n')
        self.f.put('external_checks/guard.py', 'assert True\n')
        cfg = sdd.config(self.root)
        cfg['checks'].append({'name': 'unit', 'argv': [sys.executable, '-B', '-c', 'pass']})
        cfg['shared_dependencies'] = [
            {'path': 'src/shared_money.py', 'consumers': ['booking'], 'checks': ['unit']}
        ]
        self.f.put('.sdd/config.json', json.dumps(cfg, indent=2) + '\n')
        ext_dir = tempfile.TemporaryDirectory(prefix='sdd-ext-ws-')
        self.addCleanup(ext_dir.cleanup)
        self.external_dir = Path(ext_dir.name).resolve()

    def _run_cli(self, script_path, event_text, *, extra_args=()):
        cmd = [sys.executable, '-B', str(script_path), '--root', str(self.root), *extra_args]
        proc = subprocess.run(cmd, input=event_text, text=True, capture_output=True, check=True)
        return json.loads(proc.stdout)

    def test_all_hosts_five_class_protection_and_boundary_rules(self):
        protected_targets = [
            'src/app.py',                # managed_code (existing)
            'src/brand_new_module.py',   # managed_code (new file matching src/*)
            'specs/booking.json',        # canonical_or_control (spec)
            'docs/booking.md',           # canonical_or_control (derived markdown)
            '.sdd/config.json',          # canonical_or_control (control dotfile)
            '.agents/hooks.json',        # canonical_or_control (antigravity hook)
            '.claude/settings.json',     # canonical_or_control (claude settings)
            '.gemini/settings.json',     # canonical_or_control (gemini settings)
            'AGENTS.md',                 # canonical_or_control (AGENTS.md)
            'tests/cases.json',          # verification_protected
            'src/adapter.py',            # verification_protected
            'src/shared_money.py',       # shared_readonly (overrides src/*)
            'src/../tests/cases.json',   # relative traversal inside root
            '../outside_escape.txt',     # relative escape from root
        ]
        if os.name == 'nt':
            protected_targets.append('SRC/ADAPTER.PY')

        for host, _mod, script_path in ADAPTERS:
            with self.subTest(host=host):
                # 1. Non-write tool & unrelated event -> allow
                read_event = _event_for(host, 'specs/booking.json', cwd=self.root, tool='read_file')
                self.assertTrue(_is_allowed(host, self._run_cli(script_path, json.dumps(read_event))))

                other_event = _event_for(host, 'specs/booking.json', cwd=self.root, event_name='PostToolUse')
                self.assertTrue(_is_allowed(host, self._run_cli(script_path, json.dumps(other_event))))

                # 2. Unmanaged file inside project -> allow
                unmanaged = _event_for(host, 'README_local.txt', cwd=self.root)
                self.assertTrue(_is_allowed(host, self._run_cli(script_path, json.dumps(unmanaged))))

                # 3. External absolute file (e.g. another workspace or artifact) -> allow
                ext_file = str(self.external_dir / 'plan.md')
                ext_event = _event_for(host, ext_file, cwd=self.root)
                self.assertTrue(_is_allowed(host, self._run_cli(script_path, json.dumps(ext_event))))

                # 4. All protected categories + traversal -> deny
                for target in protected_targets:
                    ev = _event_for(host, target, cwd=self.root)
                    res = self._run_cli(script_path, json.dumps(ev))
                    self.assertTrue(_is_denied(host, res), (host, target, res))

                # 5. Absolute path pointing inside managed project from external cwd -> deny
                abs_inside = str(self.root / 'specs/booking.json')
                abs_ev = _event_for(host, abs_inside, cwd=self.external_dir)
                self.assertTrue(_is_denied(host, self._run_cli(script_path, json.dumps(abs_ev))))

                # 6. Malformed stdin JSON & missing path key -> fail-closed deny with exit 0
                bad_json = self._run_cli(script_path, '{not-valid-json')
                self.assertTrue(_is_denied(host, bad_json), (host, bad_json))

                missing_path = _event_for(host, '', cwd=self.root)
                res_missing = self._run_cli(script_path, json.dumps(missing_path))
                self.assertTrue(_is_denied(host, res_missing), (host, res_missing))

    def test_host_specific_tools_and_path_keys(self):
        # Antigravity: workspacePaths fallback + replace_file_content(TargetFile) + edit_file(Path)
        ag_script = SCRIPTS / 'antigravity_write_hook.py'
        ev1 = _event_for(
            'antigravity', 'src/app.py', cwd=None, workspace_paths=[self.root],
            tool='replace_file_content', path_key='TargetFile',
        )
        self.assertTrue(_is_denied('antigravity', self._run_cli(ag_script, json.dumps(ev1))))
        ev2 = _event_for('antigravity', 'src/app.py', cwd=self.root, tool='edit_file', path_key='Path')
        self.assertTrue(_is_denied('antigravity', self._run_cli(ag_script, json.dumps(ev2))))

        # Claude Code: Write, MultiEdit, NotebookEdit(notebook_path)
        cl_script = SCRIPTS / 'claude_write_hook.py'
        for tool, key, path in (
            ('Write', 'file_path', 'src/app.py'),
            ('MultiEdit', 'file_path', 'src/app.py'),
            ('NotebookEdit', 'notebook_path', 'src/analysis.ipynb'),
        ):
            ev = _event_for('claude', path, cwd=self.root, tool=tool, path_key=key)
            self.assertTrue(_is_denied('claude', self._run_cli(cl_script, json.dumps(ev))))

        # Gemini CLI: replace and write_file
        gm_script = SCRIPTS / 'gemini_write_hook.py'
        for tool in ('write_file', 'replace'):
            ev = _event_for('gemini', 'src/app.py', cwd=self.root, tool=tool, path_key='file_path')
            self.assertTrue(_is_denied('gemini', self._run_cli(gm_script, json.dumps(ev))))

    def test_all_hosts_trust_manifest_propagation_and_fail_closed(self):
        manifest_path = self.external_dir / 'sdd-manifest.json'
        targets = trust_baseline.collect_disk_targets(
            self.root, sdd.config(self.root), extra_protected=['external_checks/guard.py'],
        )
        manifest = {
            'version': 1,
            'project_id': 'proj-hooks',
            'mode': 'external-manifest',
            'parent_digest': None,
            'target_digest': targets['target_digest'],
            'config_sha256': targets['config_sha256'],
            'documents': targets['documents'],
            'verification': targets['verification'],
            'source_change': None,
            'approval_binding': None,
            'completion_ref': None,
            'outstanding_obligations': [],
        }
        manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        valid_args = (
            '--trust-mode', 'external-manifest',
            '--trust-manifest', str(manifest_path),
            '--project-id', 'proj-hooks',
        )
        missing_args = (
            '--trust-mode', 'external-manifest',
            '--trust-manifest', str(self.external_dir / 'does-not-exist.json'),
            '--project-id', 'proj-hooks',
        )
        foreign_args = (
            '--trust-mode', 'external-manifest',
            '--trust-manifest', str(manifest_path),
            '--project-id', 'other-project',
        )

        for host, _mod, script_path in ADAPTERS:
            with self.subTest(host=host):
                # Without manifest, external_checks/guard.py is unmanaged -> allowed
                ev_guard = _event_for(host, 'external_checks/guard.py', cwd=self.root)
                self.assertTrue(_is_allowed(host, self._run_cli(script_path, json.dumps(ev_guard))))

                # With valid external manifest, manifest-only protected file -> denied
                res_guard = self._run_cli(script_path, json.dumps(ev_guard), extra_args=valid_args)
                self.assertTrue(_is_denied(host, res_guard), (host, res_guard))

                # Unmanaged file still allowed when manifest is valid
                ev_note = _event_for(host, 'README_local.txt', cwd=self.root)
                self.assertTrue(_is_allowed(host, self._run_cli(script_path, json.dumps(ev_note), extra_args=valid_args)))

                # Missing manifest -> fail-closed deny even on unmanaged file!
                res_missing = self._run_cli(script_path, json.dumps(ev_note), extra_args=missing_args)
                self.assertTrue(_is_denied(host, res_missing), (host, res_missing))

                # Foreign project_id -> fail-closed deny even on unmanaged file!
                res_foreign = self._run_cli(script_path, json.dumps(ev_note), extra_args=foreign_args)
                self.assertTrue(_is_denied(host, res_foreign), (host, res_foreign))

    def test_registration_targets_preserve_existing_config_and_propagate_trust(self):
        tkw = {
            'trust_mode': 'external-manifest',
            'trust_manifest': str(self.external_dir / 'manifest.json'),
            'project_id': 'proj-1',
        }

        # Antigravity (.agents/hooks.json)
        ag_file = self.root / antigravity_write_hook.HOOK_PATH
        ag_file.parent.mkdir(parents=True, exist_ok=True)
        ag_file.write_text(json.dumps({'other-hook': {'Stop': [{'command': 'echo hi'}]}}), encoding='utf-8')
        ag_out = json.loads(antigravity_write_hook.registration_target(self.root, trust_kwargs=tkw))
        self.assertIn('other-hook', ag_out)
        self.assertIn('sdd-write-guard', ag_out)
        ag_cmd = ag_out['sdd-write-guard']['PreToolUse'][0]['hooks'][0]['command']
        self.assertIn('antigravity_write_hook.py', ag_cmd)
        self.assertIn('--trust-mode', ag_cmd)
        self.assertIn('--project-id', ag_cmd)
        # Idempotent & conflict detection
        ag_file.write_text(json.dumps(ag_out), encoding='utf-8')
        self.assertEqual(json.loads(antigravity_write_hook.registration_target(self.root, trust_kwargs=tkw)), ag_out)
        with self.assertRaisesRegex(ValueError, 'Existing SDD hook differs'):
            antigravity_write_hook.registration_target(self.root)

        # Claude Code (.claude/settings.json)
        cl_file = self.root / claude_write_hook.HOOK_PATH
        cl_file.parent.mkdir(parents=True, exist_ok=True)
        cl_file.write_text(json.dumps({
            'permissions': {'allow': ['Read']},
            'hooks': {'PreToolUse': [{'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'echo ok'}]}]},
        }), encoding='utf-8')
        cl_out = json.loads(claude_write_hook.registration_target(self.root, trust_kwargs=tkw))
        self.assertEqual(cl_out['permissions'], {'allow': ['Read']})
        self.assertEqual(len(cl_out['hooks']['PreToolUse']), 2)
        cl_cmd = cl_out['hooks']['PreToolUse'][1]['hooks'][0]['command']
        self.assertIn('claude_write_hook.py', cl_cmd)
        self.assertIn('--trust-manifest', cl_cmd)
        cl_file.write_text(json.dumps(cl_out), encoding='utf-8')
        self.assertEqual(json.loads(claude_write_hook.registration_target(self.root, trust_kwargs=tkw)), cl_out)
        with self.assertRaisesRegex(ValueError, 'Existing SDD hook differs'):
            claude_write_hook.registration_target(self.root)

        # Gemini CLI (.gemini/settings.json)
        gm_file = self.root / gemini_write_hook.HOOK_PATH
        gm_file.parent.mkdir(parents=True, exist_ok=True)
        gm_file.write_text(json.dumps({
            'theme': 'Default',
            'hooks': {'BeforeTool': [{'matcher': 'run_shell_command', 'hooks': [{'type': 'command', 'command': 'echo ok'}]}]},
        }), encoding='utf-8')
        gm_out = json.loads(gemini_write_hook.registration_target(self.root, trust_kwargs=tkw))
        self.assertEqual(gm_out['theme'], 'Default')
        self.assertEqual(len(gm_out['hooks']['BeforeTool']), 2)
        gm_cmd = gm_out['hooks']['BeforeTool'][1]['hooks'][0]['command']
        self.assertIn('gemini_write_hook.py', gm_cmd)
        self.assertIn('--project-id', gm_cmd)
        gm_file.write_text(json.dumps(gm_out), encoding='utf-8')
        self.assertEqual(json.loads(gemini_write_hook.registration_target(self.root, trust_kwargs=tkw)), gm_out)
        with self.assertRaisesRegex(ValueError, 'Existing SDD hook differs'):
            gemini_write_hook.registration_target(self.root)

    def test_workflow_setup_host_installs_and_verifies_all_hosts(self):
        import codex_write_hook
        import workflow
        import write_guard

        expected_hooks = {
            'codex': (codex_write_hook.HOOK_PATH, 'codex_write_hook.py', 'review_and_trust_codex_hook'),
            'antigravity': (antigravity_write_hook.HOOK_PATH, 'antigravity_write_hook.py', 'review_and_verify_host_hook'),
            'claude': (claude_write_hook.HOOK_PATH, 'claude_write_hook.py', 'review_and_verify_host_hook'),
            'gemini': (gemini_write_hook.HOOK_PATH, 'gemini_write_hook.py', 'review_and_verify_host_hook'),
        }

        cfg = sdd.config(self.root)
        for hook_path, _marker, _next_action in expected_hooks.values():
            category, _rel = write_guard.classify(self.root, cfg, hook_path)
            self.assertEqual(category, write_guard.CANONICAL_OR_CONTROL, hook_path)

        engine = workflow.Workflow(self.root)
        with self.assertRaisesRegex(ValueError, 'Conflicting --setup-codex and --setup-host'):
            engine.start('setup-conflict', 'Set up SDD', 'user:setup', setup_codex=True, setup_host='claude')

        for host, (hook_path, marker, expected_next) in expected_hooks.items():
            with self.subTest(host=host):
                change_id = 'setup-' + host
                pending = engine.start(change_id, f'Set up SDD for {host}', 'user:setup', setup_host=host)
                self.assertEqual(pending['phase'], 'awaiting_registration')
                preview = json.loads((self.root / pending['interaction']['preview']).read_text(encoding='utf-8'))
                self.assertEqual(preview['host_hook']['host'], host)
                self.assertEqual(preview['host_hook']['path'], hook_path)
                self.assertIn(marker, json.dumps(preview['host_hook']['configuration']))
                if host == 'codex':
                    self.assertEqual(preview['codex_hook']['path'], hook_path)
                else:
                    self.assertNotIn('codex_hook', preview)

                engine.approve(change_id, pending['interaction']['token'], 'user:approve', [])
                done = engine.advance(change_id)
                self.assertEqual(done['phase'], 'setup_complete')
                status = engine.status(change_id)
                self.assertEqual(status['setup_host'], host)
                self.assertEqual(status['host_hook_path'], hook_path)
                self.assertTrue(status['host_hook_configured'])
                self.assertEqual(status['next_action'], expected_next)
                if host == 'codex':
                    self.assertTrue(status['codex_hook_configured'])
                self.assertTrue((self.root / hook_path).is_file())

    def test_setup_host_stages_only_gitignore_idempotently(self):
        import workflow

        engine = workflow.Workflow(self.root)
        gitignore = self.root / '.gitignore'
        prettier = self.root / '.prettierignore'
        self.assertFalse(gitignore.exists())
        self.assertFalse(prettier.exists())

        # Without .prettierignore or .gitignore, --setup-host stages only .gitignore with pure SDD runtime paths.
        pending = engine.start('setup-gitignore-only', 'Set up SDD for antigravity', 'user:setup', setup_host='antigravity')
        preview = json.loads((self.root / pending['interaction']['preview']).read_text(encoding='utf-8'))
        self.assertEqual(
            preview['ignore_updates'],
            [{'path': '.gitignore', 'added': ['.sdd/runtime/', '.sdd/changes/']}],
        )
        self.assertFalse(gitignore.exists())
        self.assertFalse(prettier.exists())

        engine.approve('setup-gitignore-only', pending['interaction']['token'], 'user:approve', [])
        self.assertTrue(gitignore.is_file())
        self.assertFalse(prettier.exists())
        gitignore_text = gitignore.read_text(encoding='utf-8')
        self.assertIn('# SDD local runtime', gitignore_text)
        gitignore_lines = gitignore_text.splitlines()
        self.assertIn('.sdd/runtime/', gitignore_lines)
        self.assertIn('.sdd/changes/', gitignore_lines)
        for excluded in ('__pycache__/', '*.pyc', '.agents/hooks.json'):
            self.assertNotIn(excluded, gitignore_lines)

        # With an existing .prettierignore and existing custom .gitignore entry, .prettierignore stays untouched
        # and only missing pure SDD runtime paths are appended to .gitignore.
        prettier.write_text('dist/\n', encoding='utf-8')
        before_prettier = prettier.read_bytes()
        gitignore.write_text('dist/\n.sdd/runtime/\n', encoding='utf-8')
        pending_two = engine.start('setup-with-prettier', 'Set up SDD for claude', 'user:setup', setup_host='claude')
        preview_two = json.loads((self.root / pending_two['interaction']['preview']).read_text(encoding='utf-8'))
        self.assertEqual(
            preview_two['ignore_updates'],
            [{'path': '.gitignore', 'added': ['.sdd/changes/']}],
        )
        engine.approve('setup-with-prettier', pending_two['interaction']['token'], 'user:approve', [])
        self.assertEqual(prettier.read_bytes(), before_prettier)
        updated_lines = gitignore.read_text(encoding='utf-8').splitlines()
        self.assertEqual(updated_lines.count('.sdd/runtime/'), 1)
        self.assertEqual(updated_lines.count('.sdd/changes/'), 1)
        self.assertIn('dist/', updated_lines)
        self.assertNotIn('.claude/settings.json', updated_lines)

        # Re-running setup when both runtime entries already exist is idempotent and emits no ignore_updates.
        before_gitignore = gitignore.read_bytes()
        pending_three = engine.start('setup-idempotent', 'Verify claude setup', 'user:setup', setup_host='claude')
        preview_three = json.loads((self.root / pending_three['interaction']['preview']).read_text(encoding='utf-8'))
        self.assertNotIn('ignore_updates', preview_three)
        engine.approve('setup-idempotent', pending_three['interaction']['token'], 'user:approve', [])
        self.assertEqual(gitignore.read_bytes(), before_gitignore)
        self.assertEqual(prettier.read_bytes(), before_prettier)


if __name__ == '__main__':
    unittest.main()
