import argparse
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import model_settings as m

class ModelSettingsTests(unittest.TestCase):
    def test_explicit_role_defaults_and_override(self):
        args = argparse.Namespace()
        self.assertIn('gpt-6.1-sol', m.options(args, 'review'))
        self.assertIn('gpt-6-luna', m.options(args, 'repair'))
        args.review_model, args.review_effort = 'gpt-6.1-sol', 'high'
        self.assertIn('model_reasoning_effort="high"', m.options(args, 'review'))

    def test_reject_invalid_effort(self):
        with self.assertRaises(ValueError):
            m.options(argparse.Namespace(review_effort='invalid'), 'review')
