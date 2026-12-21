import argparse
from pathlib import Path
import sys
import unittest

import test_sdd
sys.path.insert(0, str(test_sdd.SCRIPT.parent))
import stop_hook


class StopHookTests(unittest.TestCase):
    def setUp(self):
        self.f = test_sdd.WorkflowTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.prepare()
        self.f.approve()
        self.event = {'hook_event_name': 'Stop', 'cwd': str(self.f.root), 'session_id': 'chat'}
        self.options = argparse.Namespace(codex='codex', timeout=20, max_repairs=2)
        self.calls = []

    def execute(self, args):
        self.calls.append(args)
        return {'ready': True, 'completed': True, 'rounds': []}

    def test_unarmed_or_file_event_does_not_dispatch(self):
        self.assertEqual(stop_hook.handle(self.f.root, self.event, self.options, self.execute), {})
        stop_hook.arm(self.f.root, 'chat', 'retention')
        self.assertEqual(stop_hook.handle(self.f.root, {**self.event, 'hook_event_name': 'PostToolUse'}, self.options, self.execute), {})
        self.assertEqual(self.calls, [])

    def test_one_shot_result_continuation_does_not_repeat(self):
        stop_hook.arm(self.f.root, 'chat', 'retention')
        with self.assertRaises(ValueError):
            stop_hook.arm(self.f.root, 'chat', 'retention')
        result = stop_hook.handle(self.f.root, self.event, self.options, self.execute)
        self.assertEqual(result['decision'], 'block')
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.calls[0].complete)
        self.assertEqual(stop_hook.handle(self.f.root, {**self.event, 'stop_hook_active': True}, self.options, self.execute), {})
        self.assertEqual(len(self.calls), 1)

    def test_changed_files_do_not_run_against_old_signal(self):
        stop_hook.arm(self.f.root, 'chat', 'retention')
        self.f.put('src/app.py', 'value = 9\n')
        result = stop_hook.handle(self.f.root, self.event, self.options, self.execute)
        self.assertIn('incomplete', result['reason'])
        self.assertEqual(self.calls, [])

    def test_wrong_session_and_wrong_root(self):
        stop_hook.arm(self.f.root, 'chat', 'retention')
        self.assertEqual(stop_hook.handle(self.f.root, {**self.event, 'session_id': 'other'}, self.options, self.execute), {})
        with self.assertRaises(ValueError):
            stop_hook.handle(self.f.root, {**self.event, 'cwd': str(self.f.root.parent)}, self.options, self.execute)

    def test_failure_is_reported_and_signal_consumed(self):
        stop_hook.arm(self.f.root, 'chat', 'retention')
        def fail(args):
            raise ValueError('Review timed out')
        result = stop_hook.handle(self.f.root, self.event, self.options, fail)
        self.assertIn('incomplete', result['reason'])
        self.assertEqual(stop_hook.handle(self.f.root, self.event, self.options, self.execute), {})


if __name__ == '__main__':
    unittest.main()
