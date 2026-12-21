import json
from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))


class OperatingPolicyTests(unittest.TestCase):
    def setUp(self):
        try:
            import workflow_policy
        except ImportError:
            self.fail('Structured operating and review policies are not loaded')
        self.policy = workflow_policy

    def test_current_policy_has_stable_controls_and_phase_boundaries(self):
        current = self.policy.load('operating-policy')
        ids = {c['id'] for c in current['controls']}
        self.assertTrue({'authority', 'intent-grounding', 'selective-clarification', 'approval-baseline',
                         'test-preservation', 'final-state-checks', 'freshness', 'retirement'} <= ids)
        phases = self.policy.load('phase-contracts')['phases']
        self.assertEqual(set(phases), {'propose', 'approve', 'implement', 'review', 'repair', 'complete'})
        self.assertEqual(set(phases['implement']['writable_categories']), {'source', 'tests'})
        self.assertEqual(phases['review']['writable_categories'], [])
        self.assertEqual(set(phases['repair']['writable_categories']), {'source', 'tests'})

    def test_review_policy_requires_meaning_provenance_and_real_test_evidence(self):
        review = self.policy.load('review-policy')
        ids = {item['id'] for item in review['checks']}
        self.assertTrue({'intent-versus-observation', 'rationale-grounding', 'test-baseline',
                         'final-state', 'unsupported-context'} <= ids)
        self.assertEqual(set(review['verdicts']), {'pass', 'changes_required', 'inconclusive'})
        self.assertEqual(len(self.policy.fingerprint()), 64)

    def test_unrecognized_policy_name_is_not_a_path_read(self):
        with self.assertRaises(ValueError):
            self.policy.load('../outside')

    def test_active_entry_has_one_workflow_and_no_retired_reference_links(self):
        skill = SCRIPTS.parent
        text = (skill/'SKILL.md').read_text(encoding='utf-8')
        self.assertIn('assets/operating-policy.json', text)
        self.assertIn('context', text)
        for name in ('document-boundaries.md', 'phase-harness.md', 'batch-review.md', 'sources.md', 'graphify.md'):
            self.assertNotIn(name, text)
            self.assertFalse((skill/'references'/name).exists())
        for path in (skill/'references').glob('*.md'):
            for name in ('document-boundaries.md', 'phase-harness.md', 'batch-review.md', 'graphify.md'):
                self.assertNotIn('](' + name + ')', path.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
