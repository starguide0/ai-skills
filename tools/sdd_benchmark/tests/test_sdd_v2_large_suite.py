"""End-to-end regression for the benchmark CLI, including actual Node and Git."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / 'tools/sdd_benchmark/sdd_v2_large_suite.py'


class LargeSuiteTests(unittest.TestCase):
    def test_deterministic(self):
        runs = ROOT / '.local/sdd/runs'
        runs.mkdir(parents=True, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix='v2-', dir=runs))
        result = subprocess.run([sys.executable, '-B', str(SCRIPT), '--mode', 'deterministic',
                                 '--output-dir', str(out)], cwd=ROOT, capture_output=True,
                                encoding='utf-8', timeout=600)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        summary = json.loads(result.stdout)
        report = json.loads((out / 'report.json').read_bytes())
        self.assertTrue(summary['passed'] and report['passed'])
        self.assertEqual(summary['areas'], dict.fromkeys(
            ['approval', 'red_green', 'implementation', 'verification', 'review', 'completion_ci'], True))
        self.assertEqual(summary['faults'], {f'F{i}': True for i in range(1, 8)})
        self.assertTrue(report['red']['red_confirmed'])
        self.assertEqual(len(report['seal']), 64)
        self.assertTrue(report['used_hunks'])
        self.assertLess(report['implementation_bytes'], 10000)
        self.assertGreater(sum(report['sizes'].values()), 300000)
        self.assertEqual(report['source_chars'], 200000)
        self.assertTrue(report['review']['src/commerce.ts']['diff_first'])
        self.assertEqual(sum(r['unchanged_from_baseline'] for r in report['review'].values()), 4)
        self.assertEqual(set(report['checks']), {'test', 'sdd-ir:commerce'})
        self.assertGreater(report['diff']['tested'], 50)
        self.assertEqual(report['diff']['mismatches'], [])
        self.assertTrue(report['ci']['passed'] and report['completion_current'])
        faults = report['faults']
        for key in ('F2a', 'F2b', 'F2c'):
            item = faults['F2']['details'][key]
            self.assertFalse(item['diff_passed'])
            self.assertGreater(item['tested'], 100)
        self.assertGreater(faults['F4']['details']['diff_chars'], 200000)
        self.assertEqual(len(faults['F6']['details']), 2)
        if os.name == 'nt':
            self.assertEqual(report['shim']['stdout'], 'ok arg')
            self.assertEqual(set(faults['F7']['details']), set('&|>'))
        else:
            self.assertIn('skipped', faults['F7']['details'])


if __name__ == '__main__':
    unittest.main()
