import subprocess
import sys
import tempfile
from pathlib import Path
import unittest


class InstallConsentTests(unittest.TestCase):
    def test_missing_or_blank_consent_rejected_before_environment_creation(self):
        script = Path(__file__).resolve().parents[1] / 'scripts/setup_graphify.py'
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / 'not-created'
            for options in ([], ['--approval-evidence', '   ']):
                with self.subTest(options=options):
                    result = subprocess.run([sys.executable, str(script), '--env', str(destination), *options], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn('approval-evidence', result.stderr)
                    self.assertFalse(destination.exists())


if __name__ == '__main__': unittest.main()
