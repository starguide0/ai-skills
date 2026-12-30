"""Large managed files and Windows command shims."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import test_workflow
import codex_review
import pipeline
import process_runner
import sdd


def hunk(old, new):
    return {'old_text': old, 'new_text': new}


class LargeFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def apply(self, edits):
        allowed = {name: sdd.digest(self.root / name) if (self.root / name).exists() else None
                   for name in edits}
        batch = [dict({'path': name, 'before_sha256': allowed[name]}, **fields)
                 for name, fields in edits.items()]
        return pipeline._apply_batch(self.root, {'snapshot': 's', 'binding': 'b'}, allowed,
                                     {'status': 'repair', 'edits': batch}, 'Repair', 'repair',
                                     lambda: ({'approval': {'binding': 'b'}}, {'snapshot': 's'}, allowed))

    def test_batch_over_content_budget_preserves_crlf(self):
        files = {}
        for i in range(12):
            name = str(i) + '.py'
            (self.root / name).write_bytes(b'# big\r\n' * 10000 + b'x=1\r\n')
            files[name] = {'hunks': [hunk('x=1\n', 'x=2\n'), hunk('x=2', 'x=3')]}
        self.assertEqual(self.apply(files), list(files))
        for name in files:
            self.assertEqual((self.root / name).read_bytes(), b'# big\r\n' * 10000 + b'x=3\r\n')

    def test_rejected_edits_leave_original(self):
        path = self.root / 'old.py'
        original = b'x=1\ny=1\n'
        path.write_bytes(original)
        good = hunk('x', 'z')
        for fields in [dict(hunks=hs) for hs in ([], [hunk('', 'x')], [hunk('missing', 'z')],
                       [hunk('1', '2')], [hunk('x', 'x')], [good, hunk('z', 'x')],
                       [hunk('x', '(')], [dict(good, extra=True)], [hunk('x', 'a'*800000)])] + [
                       dict(hunks=[good], content='z'), dict(hunks=[good], before_sha256='wrong'),
                       dict(content='z'*800001)]:
            with self.assertRaises(ValueError):
                self.apply({'old.py': fields})
            self.assertEqual(path.read_bytes(), original)
        with self.assertRaises(ValueError):
            self.apply({'new.py': {'hunks': [good]}})
        path.write_bytes(original + b'#'*2000000)
        with self.assertRaisesRegex(ValueError, 'output budget'):
            self.apply({'old.py': {'hunks': [good]}})

    def test_diff_first_and_unchanged(self):
        req = {'inputs': {}, 'prior_implementation': {}, 'test_baseline': {}}
        for i in range(5):
            name = str(i) + '.py'
            old = ''.join(f'# {i} {j:05}\n' for j in range(6000))
            new = old.replace('03000', 'CHANGED') if i < 2 else old
            (self.root / name).write_bytes(new.encode())
            req['inputs'][name] = sdd.digest(self.root / name)
            req['test_baseline' if i == 1 else 'prior_implementation'][name] = {
                'sha256': hashlib.sha256(old.encode()).hexdigest(), 'content': old}
        rows = codex_review.source_inputs(self.root, req)
        for row in rows[:2]:
            self.assertTrue(row['diff_first'])
            self.assertIn('CHANGED', row['unified_diff'])
        self.assertTrue(all(r['unchanged_from_baseline'] for r in rows[2:]))
        for name in req['inputs']:
            (self.root / name).write_bytes(b'# different\n'*5000 + name.encode())
            req['inputs'][name] = sdd.digest(self.root / name)
        with self.assertRaisesRegex(ValueError, 'inline source budget'):
            codex_review.source_inputs(self.root, req)

    def test_actual_diff_budget_and_full_text_fallback(self):
        path = self.root / 'large.txt'
        before = ''.join(f'line {i:06}\n' for i in range(30000))
        req = {'inputs': {}, 'prior_implementation': {
            path.name: {'content': before, 'sha256': hashlib.sha256(before.encode()).hexdigest()}}}
        # A smaller contiguous change yields a diff smaller than the file but over budget.
        after = before.replace('line', 'edit', 9500)
        path.write_bytes(after.encode())
        req['inputs'][path.name] = sdd.digest(path)
        row, = codex_review.source_inputs(self.root, req, limit=400000)
        self.assertGreater(len(row['unified_diff']), 200000)
        with self.assertRaisesRegex(ValueError, 'inline source budget'):
            codex_review.source_inputs(self.root, req)
        path.write_bytes(b'new\n'*6000)
        req['inputs'][path.name] = sdd.digest(path)
        row, = codex_review.source_inputs(self.root, req)
        self.assertEqual(row['content'], 'new\n'*6000)

    @unittest.skipUnless(os.name == 'nt', 'Windows command processor')
    def test_cmd_shim_and_descendant_timeout(self):
        shim = self.root / 'mytool-shim.cmd'
        env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ['PATH'])
        shim.write_text('@echo off\necho %~1\nexit /b 17\n')
        result = process_runner.run(['mytool-shim', 'arg with space'], env=env,
                                    capture_output=True, text=True, timeout=10)
        self.assertEqual((result.returncode, result.stdout.strip()), (17, 'arg with space'))
        with self.assertRaisesRegex(ValueError, 'Unsafe Windows batch'):
            process_runner.run(['mytool-shim', 'a&b'], env=env)
        if 'windowsapps' in sys.executable.lower():
            node = shutil.which('node')
            if node:
                (self.root / 'child.js').write_text(
                    "const fs = require('fs');\n"
                    "fs.writeFileSync('started', '');\n"
                    "setTimeout(() => fs.writeFileSync('survived', ''), 2000);\n",
                    encoding='utf-8',
                )
                shim.write_text(f'@echo off\n"{node}" child.js\n', encoding='utf-8')
            else:
                ps = shutil.which('powershell.exe') or 'powershell.exe'
                (self.root / 'child.ps1').write_text(
                    "$null = New-Item -ItemType File -Path started -Force\n"
                    "Start-Sleep -Seconds 2\n"
                    "$null = New-Item -ItemType File -Path survived -Force\n",
                    encoding='utf-8',
                )
                shim.write_text(
                    f'@echo off\n"{ps}" -NoProfile -ExecutionPolicy Bypass -File child.ps1\n',
                    encoding='utf-8',
                )
        else:
            (self.root / 'child.py').write_text(
                "from pathlib import Path\nimport time\nPath('started').touch()\n"
                "time.sleep(2)\nPath('survived').touch()\n")
            shim.write_text('@echo off\n"' + sys.executable + '" -B child.py\n')
        with self.assertRaises(subprocess.TimeoutExpired):
            process_runner.run(['mytool-shim'], env=env, cwd=self.root, timeout=1)
        self.assertTrue((self.root / 'started').exists())
        time.sleep(2)
        self.assertFalse((self.root / 'survived').exists())


class WorkflowHunks(unittest.TestCase):
    setUp = test_workflow.WorkflowTests.setUp
    engine = test_workflow.WorkflowTests.engine
    worker = test_workflow.WorkflowTests.worker
    review = test_workflow.WorkflowTests.review

    def test_implement_to_completion(self):
        def implement(ctx):
            self.assertEqual(engine.load('large')['phase'], 'implementing')
            return dict(status='implementation', summary='Change value', inspected_paths=['policy.md', 'ui.md'],
                        edits=[dict(path='src/app.py', before_sha256=ctx['allowed_files']['src/app.py'],
                                    hunks=[hunk('value = 1', 'value = 2')])])
        self.impl_fn = implement
        engine = self.engine()
        engine.start('large', 'Change value', 'fixture:request')
        result = engine.advance('large')
        self.assertEqual(result['phase'], 'completed', result)
        self.assertEqual((self.root / 'src/app.py').read_text(), 'value = 2\n')
