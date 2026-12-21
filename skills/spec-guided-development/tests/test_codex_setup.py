import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

import test_workflow_bootstrap as fixtures


class CodexSetupTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="sdd's project ")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.calls = []

    def engine(self):
        def worker(role, context, *_):
            self.calls.append((role, context))
            if context.get('task') == 'candidate_content_review':
                return fixtures.accepted_content_review(context)
            return fixtures.registration()

        return fixtures.workflow.Workflow(self.root, worker=worker)

    def test_setup_publishes_hook_only_after_approval(self):
        engine = self.engine()
        engine.start('setup', 'Set up SDD', 'user:request', setup_codex=True)
        pending = engine.advance('setup')
        hook = self.root / '.codex/hooks.json'
        self.assertFalse(hook.exists())
        preview = json.loads((self.root / pending['interaction']['preview']).read_text(encoding='utf-8'))
        self.assertEqual(preview['codex_hook']['path'], '.codex/hooks.json')
        self.assertEqual(preview['registration']['documents'][0]['code'], ['src/*'])
        self.assertEqual(preview['registration']['checks'][0]['name'], 'unit')
        engine.approve('setup', pending['interaction']['token'], 'user:approval', [])
        self.assertEqual(engine.advance('setup')['phase'], 'setup_complete')
        self.assertTrue(engine.status('setup')['codex_hook_configured'])
        self.assertTrue(hook.is_file())
        self.assertFalse((self.root / 'src/app.py').exists())
        self.assertEqual(len(self.calls), 2)

    def test_hook_subprocess_protects_new_files_and_move_destinations(self):
        engine = self.engine()
        engine.start('setup', 'Set up SDD', 'user:request', setup_codex=True)
        pending = engine.advance('setup')
        engine.approve('setup', pending['interaction']['token'], 'user:approval', [])
        config = json.loads((self.root / '.codex/hooks.json').read_text(encoding='utf-8'))
        group = config['hooks']['PreToolUse'][-1]
        self.assertEqual(group['matcher'], '^apply_patch$')
        handler = group['hooks'][0]
        self.assertIn('codex_write_hook.py', handler['command'])
        self.assertIn('codex_write_hook.py', handler['commandWindows'])
        if os.name == 'nt':
            shell = shutil.which('pwsh') or shutil.which('powershell')
            command = [shell, '-NoProfile', '-Command', handler['commandWindows']]
        else:
            command = shlex.split(handler['command'])

        def invoke(tool, source, event='PreToolUse'):
            result = subprocess.run(
                command,
                input=json.dumps({'cwd': str(self.root), 'hook_event_name': event,
                                  'tool_name': tool, 'tool_input': {'command': source}}),
                text=True, capture_output=True, check=True,
            )
            return json.loads(result.stdout)

        add = '*** Begin Patch\n*** Add File: src/app.py\n+value = 2\n*** End Patch'
        self.assertEqual(invoke('Read', add), {})
        self.assertEqual(invoke('apply_patch', add, 'UserPromptSubmit'), {})
        self.assertEqual(invoke('apply_patch', add.replace('src/app.py', 'notes.txt')), {})
        self.assertEqual(invoke('apply_patch', add)['hookSpecificOutput']['permissionDecision'], 'deny')
        alternate = add.replace('*** Begin Patch\n', '*** Begin Patch\n*** Environment ID: other\n')
        self.assertEqual(invoke('apply_patch', alternate)['hookSpecificOutput']['permissionDecision'], 'deny')
        move = ('*** Begin Patch\n*** Update File: notes.txt\n*** Move to: src/new.py\n'
                '@@\n-old\n+new\n*** End Patch')
        self.assertEqual(invoke('apply_patch', move)['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertFalse((self.root / 'src/app.py').exists())

        workflow = fixtures.workflow

        def implement(role, context, *_):
            if role == 'plan':
                return {'status': 'plan', 'summary': 'Create the registered implementation', 'risk': 'high',
                        'spec_check': {'classification': 'within_spec', 'inspected_paths': ['specs/value.json'],
                                       'references': [{'path': 'specs/value.json', 'pointer': '/rules/0'}],
                                       'explanation': 'The requested source implements the registered value'},
                        'candidates': {'specs/value.json': None}, 'implementation_paths': ['src/app.py'],
                        'criteria': [{'id': 'value', 'description': 'Exports two', 'checks': ['unit'],
                                      'documents': ['value'], 'manual': None}]}
            return {'status': 'implementation', 'summary': 'Export two', 'inspected_paths': ['specs/value.json'],
                    'edits': [{'path': 'src/app.py', 'before_sha256': context['allowed_files']['src/app.py'],
                               'content': 'value = 2\n'}]}

        def review(args):
            def core(*words):
                completed = subprocess.run([sys.executable, '-B', workflow.sdd.__file__,
                                            '--root', str(self.root), *words],
                                           text=True, capture_output=True, check=True)
                return json.loads(completed.stdout)

            request = core('request-review', '--change', args.change)['review_request']
            fixture = '.sdd/runtime/setup-test-review.json'
            workflow.sdd.write_json(self.root / fixture,
                                    {'version': 1, **{k: request[k] for k in ('request_id', 'snapshot', 'binding')},
                                     'reviewer': 'test fixture', 'verdict': 'pass', 'findings': [],
                                     'inspected_paths': list(request['inputs']),
                                     'criteria': [{'id': 'value', 'result': 'pass', 'evidence': 'Unit check'}]})
            core('record-review', '--change', args.change, '--result-file', fixture)
            return {'ready': True, 'rounds': []}, 0

        change = workflow.Workflow(self.root, worker=implement, review=review)
        change.start('first-write', 'Implement the registered value', 'user:change')
        approval = change.advance('first-write')
        self.assertEqual(approval['phase'], 'awaiting_approval', approval)
        self.assertFalse((self.root / 'src/app.py').exists())
        change.approve('first-write', approval['interaction']['token'], 'user:approve-change', [])
        self.assertTrue(change.advance('first-write')['completion_current'])
        self.assertEqual((self.root / 'src/app.py').read_text(encoding='utf-8'), 'value = 2\n')

    def test_existing_project_previews_current_mapping_and_preserves_its_hook(self):
        engine = self.engine()
        engine.start('initial', 'Register approved value', 'user:initial')
        first = engine.advance('initial')
        engine.approve('initial', first['interaction']['token'], 'user:approve-initial', [])
        config = self.root / '.sdd/config.json'
        before = config.read_bytes()
        hook = self.root / '.codex/hooks.json'
        hook.parent.mkdir()
        existing = {'matcher': '^Bash$', 'hooks': [{'type': 'command', 'command': 'echo example'}]}
        hook.write_text('{"hooks": []}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'hooks must be an object'):
            engine.start('setup', 'Connect Codex hook', 'user:setup', setup_codex=True)
        hook.write_text(json.dumps({'hooks': {'PreToolUse': [existing]}}), encoding='utf-8')
        original_hook = hook.read_bytes()

        pending = engine.start('setup', 'Connect Codex hook', 'user:setup', setup_codex=True)
        preview = json.loads((self.root / pending['interaction']['preview']).read_text(encoding='utf-8'))
        self.assertFalse(preview['requires_git_initialization'])
        self.assertEqual(preview['registration']['checks'][0]['name'], 'unit')
        self.assertEqual(hook.read_bytes(), original_hook)
        engine.approve('setup', pending['interaction']['token'], 'user:approve-setup', [])
        installed = json.loads(hook.read_text(encoding='utf-8'))
        self.assertEqual(installed['hooks']['PreToolUse'][0], existing)
        self.assertEqual(config.read_bytes(), before)
        self.assertEqual(engine.status('setup')['phase'], 'setup_complete')

    def test_intervening_hook_edit_invalidates_approval(self):
        engine = self.engine()
        engine.start('setup', 'Set up SDD', 'user:request', setup_codex=True)
        result = engine.advance('setup')
        hook = self.root / '.codex/hooks.json'
        hook.parent.mkdir()
        hook.write_text('{"hooks": {}}', encoding='utf-8')
        with self.assertRaises(ValueError):
            engine.approve('setup', result['interaction']['token'], 'user:approval', [])
        self.assertEqual(hook.read_text(encoding='utf-8'), '{"hooks": {}}')
        self.assertFalse((self.root / '.sdd/config.json').exists())

    def test_ignored_hook_change_rejects_approval_before_any_install(self):
        engine = self.engine()
        engine.start('initial', 'Register approved value', 'user:initial')
        first = engine.advance('initial')
        engine.approve('initial', first['interaction']['token'], 'user:approve-initial', [])
        (self.root / '.gitignore').write_text('.codex/hooks.json\n', encoding='utf-8')
        freshness = self.root / '.sdd/freshness.json'
        freshness.unlink()
        pending = engine.start('setup', 'Connect Codex hook', 'user:setup', setup_codex=True)
        hook = self.root / '.codex/hooks.json'
        hook.parent.mkdir()
        hook.write_text('{"hooks": {}}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'registration target changed'):
            engine.approve('setup', pending['interaction']['token'], 'user:approve-setup', [])
        self.assertEqual(engine.status('setup')['phase'], 'awaiting_registration')
        self.assertFalse(freshness.exists())
