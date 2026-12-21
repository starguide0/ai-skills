import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import process_runner as p


class ProcessRunnerTests(unittest.TestCase):
    def test_normal_capture_text_and_check(self):
        result = p.run([sys.executable, '-c', 'print("ok")'], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.stdout.strip(), 'ok')
        with self.assertRaises(subprocess.CalledProcessError):
            p.run([sys.executable, '-c', 'raise SystemExit(3)'], capture_output=True, timeout=5, check=True)

    def test_timeout_terminates_grandchild_and_not_unrelated_process(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            delayed = root / 'late.txt'
            started = root / 'started.txt'
            other = root / 'unrelated.txt'
            grandchild = ('from pathlib import Path; import time; '
                          f'Path({str(started)!r}).write_text("started"); '
                          f'time.sleep(1.5); Path({str(delayed)!r}).write_text("late")')
            child = 'import subprocess,sys,time; subprocess.Popen([sys.executable,"-c",' + repr(grandchild) + ']); time.sleep(30)'
            unrelated = subprocess.Popen([sys.executable, '-c',
                'from pathlib import Path; import time; time.sleep(1); Path(' + repr(str(other)) + ').write_text("alive")'])
            try:
                with self.assertRaises(subprocess.TimeoutExpired) as caught:
                    p.run([sys.executable, '-c', child], capture_output=True, timeout=0.7)
                self.assertNotIsInstance(caught.exception, p.ProcessTreeTerminationError)
                self.assertTrue(started.exists())
                time.sleep(1.6)
                self.assertFalse(delayed.exists(), 'A timed-out grandchild kept writing')
                unrelated.wait(timeout=5)
                self.assertTrue(other.exists(), 'Unrelated process was terminated')
            finally:
                if unrelated.poll() is None:
                    unrelated.kill()
                    unrelated.wait(timeout=5)

    def test_outer_timeout_cleans_nested_runner_descendants(self):
        with tempfile.TemporaryDirectory() as folder:
            late = Path(folder) / 'nested-late.txt'
            task = 'from pathlib import Path; import time; time.sleep(1.5); Path(' + repr(str(late)) + ').write_text("late")'
            nested = ('import sys; sys.path.insert(0,' + repr(str(Path(p.__file__).parent)) + '); '
                      'import process_runner; process_runner.run([sys.executable,"-c",' + repr(task)
                      + '],capture_output=True,timeout=20)')
            with self.assertRaises(subprocess.TimeoutExpired) as caught:
                p.run([sys.executable, '-c', nested], capture_output=True, timeout=0.7)
            self.assertNotIsInstance(caught.exception, p.ProcessTreeTerminationError)
            time.sleep(1.6)
            self.assertFalse(late.exists())

    def test_cleanup_failure_is_explicit(self):
        actual = p._terminate_tree
        def fail_after_cleanup(process, group):
            actual(process, group)
            raise OSError('simulated cleanup uncertainty')
        with patch.object(p, '_terminate_tree', fail_after_cleanup):
            with self.assertRaises(p.ProcessTreeTerminationError) as caught:
                p.run([sys.executable, '-c', 'import time;time.sleep(30)'], capture_output=True, timeout=0.3)
        self.assertTrue(caught.exception.teardown_failed)


if __name__ == '__main__':
    unittest.main()
