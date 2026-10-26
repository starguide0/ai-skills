import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import freshness as f

HOOK = Path(__file__).resolve().parents[1] / 'scripts/hooks.py'


class HookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / '.sdd').mkdir()
        (self.root / '.sdd/freshness.json').write_text(json.dumps({'version': 1, 'roots': ['specs']}))
        (self.root / 'specs').mkdir()
        self.spec = self.root / 'specs/a.md'
        self.spec.write_text('old')

    def hook(self, event, session='a', *extra):
        proc = subprocess.run([sys.executable, str(HOOK), '--root', str(self.root), '--session', session,
                               '--event', event, *extra], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        return json.loads(proc.stdout)

    def test_request_detects_unpublished_edit_without_acknowledging(self):
        first = self.hook('request')
        f.run(argparse.Namespace(root=self.root, command='ack', session='a', hash=first['freshness']['hash']))
        self.spec.write_text('new')
        result = self.hook('request')
        self.assertTrue(result['freshness']['reread_required'])
        self.assertNotEqual(first['freshness']['hash'], result['freshness']['hash'])
        self.assertTrue(self.hook('request')['freshness']['reread_required'])

    def test_publish_does_not_finish_editing_or_approve(self):
        self.hook('spec-begin')
        self.spec.write_text('draft')
        result = self.hook('files-changed', 'b')
        self.assertEqual(result['freshness']['editing'][0]['session'], 'a')
        self.assertFalse(result['blocking'])
        self.assertEqual(self.hook('spec-end')['freshness']['editing'], [])
        self.assertFalse((self.root / '.sdd/runtime/a.json').exists())

    def test_resume_forces_refresh_even_with_existing_receipt(self):
        first = self.hook('request')
        f.run(argparse.Namespace(root=self.root, command='ack', session='a', hash=first['freshness']['hash']))
        self.assertFalse(self.hook('request')['freshness']['reread_required'])
        self.assertTrue(self.hook('resume')['refresh_required'])

    def test_complete_without_change_is_not_certified(self):
        result = self.hook('completion')
        self.assertEqual(result['completion']['status'], 'not_assessed')
        self.assertFalse(result['completion']['ready'])

    def test_busy_publisher_does_not_block_reader_or_publish(self):
        self.hook('request')
        with f.publication_guard(self.root) as acquired:
            self.assertTrue(acquired)
            result = self.hook('request')
            self.assertFalse(result['publication']['published'])
            self.assertTrue(result['publication']['retry_required'])
            self.assertFalse(result['blocking'])

    def test_missing_configuration_reports_failure(self):
        (self.root / '.sdd/freshness.json').unlink()
        proc = subprocess.run([sys.executable, str(HOOK), '--root', str(self.root), '--session', 'a',
                               '--event', 'request'], capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout)['status'], 'error')

    def test_completion_requires_review_and_rejects_later_code_change(self):
        import test_sdd
        fixture = test_sdd.WorkflowTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.root = fixture.root
        fixture.put('.sdd/freshness.json', json.dumps({'version': 1, 'roots': ['policy.md', 'ui.md']}))
        fixture.prepare()
        fixture.approve()
        fixture.cli('verify', '--change', 'retention', '--run')
        result = self.hook('request')
        f.run(argparse.Namespace(root=self.root, command='ack', session='a', hash=result['freshness']['hash']))
        self.assertFalse(self.hook('completion', 'a', '--change', 'retention')['completion']['ready'])
        fixture.cli('record-review', '--change', 'retention', '--evidence', 'reviewed assertions and diff')
        self.assertTrue(self.hook('completion', 'a', '--change', 'retention')['completion']['ready'])
        fixture.put('src/app.py', 'value = 999\n')
        self.assertFalse(self.hook('completion', 'a', '--change', 'retention')['completion']['ready'])

    def test_publisher_guard_released_after_process_termination(self):
        code = ('import sys,time;sys.path.insert(0,sys.argv[1]);import freshness as f;'
                'from pathlib import Path\n'
                'with f.publication_guard(Path(sys.argv[2])) as ok:\n'
                ' print(ok,flush=True)\n time.sleep(60)\n')
        proc = subprocess.Popen([sys.executable, '-c', code, str(HOOK.parent), str(self.root)],
                                stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(proc.stdout.readline().strip(), 'True')
            self.assertFalse(self.hook('request')['publication']['published'])
        finally:
            proc.kill()
            proc.wait(timeout=5)
            proc.stdout.close()
        self.assertTrue(self.hook('request')['publication']['published'])


if __name__ == '__main__':
    unittest.main()
