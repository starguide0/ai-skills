"""Adversarial tests for P0-Alpha A1: external/user trust baseline and promotion (A1-01..05, A1-R5-01..08)."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

import test_workflow as base

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import sdd
import trust_baseline
import workflow


class TrustBaselineAdversarialTests(unittest.TestCase):
    def setUp(self):
        base.WorkflowTests.setUp(self)
        self.tmp_ext = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_ext.cleanup)
        self.ext_dir = Path(self.tmp_ext.name).resolve()
        self.baselines_dir = self.ext_dir / 'baselines'
        self.project_id = 'test-proj'

    def init_user_baseline(self, protect=(), require_checks=()):
        return trust_baseline.init_baseline(
            self.root, confirm=True, protect=protect, require_checks=require_checks,
            baselines_dir=self.baselines_dir, project_id=self.project_id)

    def make_engine(self, *, trust_mode='user-baseline', trust_manifest=None, repair=None):
        def scoped_review(args):
            import os
            saved = {k: os.environ.get(k) for k in (trust_baseline.ENV_MODE, trust_baseline.ENV_BASELINES_DIR,
                                                    trust_baseline.ENV_PROJECT_ID, trust_baseline.ENV_MANIFEST)}
            if trust_mode is not None:
                os.environ[trust_baseline.ENV_MODE] = trust_mode
            if trust_manifest is not None:
                os.environ[trust_baseline.ENV_MANIFEST] = str(trust_manifest)
            os.environ[trust_baseline.ENV_BASELINES_DIR] = str(self.baselines_dir)
            os.environ[trust_baseline.ENV_PROJECT_ID] = self.project_id
            try:
                return base.WorkflowTests.review(self, args)
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

        return workflow.Workflow(
            self.root, worker=lambda *a: base.WorkflowTests.worker(self, *a),
            review=scoped_review, repair=repair,
            trust_mode=trust_mode, trust_manifest=trust_manifest,
            baselines_dir=self.baselines_dir, project_id=self.project_id)

    def make_external_manifest(self, protect=(), require_checks=()):
        cfg = sdd.config(self.root)
        targets = trust_baseline.collect_disk_targets(
            self.root, cfg, extra_protected=protect, required_checks=require_checks)
        manifest = {
            'version': 1, 'project_id': self.project_id, 'mode': 'external-manifest',
            'parent_digest': None, 'target_digest': targets['target_digest'],
            'config_sha256': targets['config_sha256'], 'documents': targets['documents'],
            'verification': targets['verification'], 'source_change': None,
            'approval_binding': None, 'completion_ref': None, 'outstanding_obligations': [],
        }
        path = self.ext_dir / 'external-manifest.json'
        path.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        return path, manifest

    def test_A1_01_unapproved_pre_run_canonical_edit_blocks_before_plan(self):
        self.init_user_baseline()
        self.f.put('policy.md', 'Silently weakened policy without approval.')
        w = self.make_engine()
        with self.assertRaisesRegex(ValueError, 'Trusted baseline mismatch'):
            w.start('drift-run', 'Implement value two', 'user:req')
        self.assertEqual(self.calls, [])

    def test_A1_02_missing_manifest_or_foreign_project_baseline_is_blocked(self):
        w = self.make_engine(trust_mode='user-baseline')
        with self.assertRaisesRegex(ValueError, 'missing'):
            w.start('no-baseline', 'Implement value two', 'user:req')
        # Foreign project baseline copied into this project's slot must be rejected.
        self.init_user_baseline()
        manifest_path = self.baselines_dir / (self.project_id + '.json')
        data = json.loads(manifest_path.read_text(encoding='utf-8'))
        data['project_id'] = 'other-project'
        manifest_path.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'another project'):
            w.start('foreign-baseline', 'Implement value two', 'user:req')

    def test_A1_03_project_config_cannot_downgrade_or_configure_trust_mode(self):
        for key in ('trust_mode', 'trust_baseline', 'trust_manifest', 'trust'):
            with self.subTest(key=key):
                cfg = copy.deepcopy(self.f.config)
                cfg[key] = 'none'
                (self.root / '.sdd/config.json').write_text(json.dumps(cfg), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'Trust baseline mode cannot be configured'):
                    sdd.config(self.root)
        self.f.save_config()

    def test_A1_04_swapping_baseline_while_awaiting_approval_invalidates_approval(self):
        self.init_user_baseline()
        self.plan['candidates']['policy.md'] = 'Approved policy update.'
        self.plan['spec_check']['classification'] = 'change_required'
        w = self.make_engine()
        w.start('wait-swap', 'Update policy', 'user:req')
        r = w.advance('wait-swap')
        self.assertEqual(r['phase'], 'awaiting_approval', r)
        # Swap manifest out-of-band during approval wait.
        manifest_path = self.baselines_dir / (self.project_id + '.json')
        data = json.loads(manifest_path.read_text(encoding='utf-8'))
        data['source_change'] = 'injected-swap'
        manifest_path.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Trusted baseline changed'):
            w.approve('wait-swap', r['interaction']['token'], 'user:approval', [])

    def test_A1_05_approved_spec_change_and_explicit_promote_allows_next_stage(self):
        self.init_user_baseline()
        self.plan['candidates']['policy.md'] = 'Approved stage-1 policy.'
        self.plan['spec_check']['classification'] = 'change_required'
        w = self.make_engine()
        w.start('stage-1', 'Update policy', 'user:req')
        r = w.advance('stage-1')
        self.assertEqual(r['phase'], 'awaiting_approval', r)
        w.approve('stage-1', r['interaction']['token'], 'user:approval', [])
        done = w.advance('stage-1')
        self.assertEqual(done['phase'], 'completed', done)
        self.assertTrue(done['completion_current'])
        receipt = w.load('stage-1')['installation_receipt']
        promoted = trust_baseline.promote_baseline(
            self.root, from_change='stage-1', expect_target=receipt['target_digest'],
            baselines_dir=self.baselines_dir, project_id=self.project_id)
        self.assertTrue(promoted['promoted'])
        self.assertEqual(promoted['completion_ref'], 'stage-1')
        # Stage 2 now succeeds cleanly against the promoted baseline.
        self.plan['candidates']['policy.md'] = None
        self.plan['spec_check']['classification'] = 'within_spec'
        self.f.put('src/app.py', 'value = 1\n')
        w.start('stage-2', 'Implement value two', 'user:req2')
        done2 = w.advance('stage-2')
        self.assertEqual(done2['phase'], 'completed', done2)

    def test_A1_R5_01_stage2_without_promotion_after_stage1_spec_change_is_blocked(self):
        self.init_user_baseline()
        self.plan['candidates']['policy.md'] = 'Approved stage-1 policy.'
        self.plan['spec_check']['classification'] = 'change_required'
        w = self.make_engine()
        w.start('stage-1', 'Update policy', 'user:req')
        r = w.advance('stage-1')
        w.approve('stage-1', r['interaction']['token'], 'user:approval', [])
        self.assertEqual(w.advance('stage-1')['phase'], 'completed')
        # Starting stage-2 without promoting baseline must fail because policy.md changed.
        with self.assertRaisesRegex(ValueError, 'Trusted baseline mismatch'):
            w.start('stage-2', 'Next request without promote', 'user:req2')

    def test_A1_R5_02_partial_installation_without_full_receipt_cannot_be_promoted(self):
        self.init_user_baseline()
        self.plan['candidates']['policy.md'] = 'Approved stage-1 policy.'
        self.plan['spec_check']['classification'] = 'change_required'
        w = self.make_engine()
        w.start('partial-install', 'Update policy', 'user:req')
        r = w.advance('partial-install')
        w.approve('partial-install', r['interaction']['token'], 'user:approval', [])
        # Simulate partial installation by marking installation_receipt incomplete.
        job = w.load('partial-install')
        target = job['installation_receipt']['target_digest']
        job['installation_receipt']['complete'] = False
        w.save(job)
        core_path = sdd.state_path(self.root, 'partial-install')
        core = sdd.read_json(core_path)
        core['installation_receipt']['complete'] = False
        sdd.write_json(core_path, core)
        with self.assertRaisesRegex(ValueError, 'Full installation completion receipt is required'):
            trust_baseline.promote_baseline(
                self.root, from_change='partial-install', expect_target=target,
                accept_incomplete=True, baselines_dir=self.baselines_dir, project_id=self.project_id)

    def test_A1_R5_03_installed_but_blocked_change_requires_explicit_accept_incomplete(self):
        self.init_user_baseline()
        self.plan['candidates']['policy.md'] = 'Approved but unimplemented policy.'
        self.plan['spec_check']['classification'] = 'change_required'
        self.impl_value = 99  # Fails check after install.
        w = self.make_engine(repair=lambda args, ctx: {'status': 'repair', 'summary': 'bad', 'edits': []})
        w.start('incomplete-1', 'Update policy and fail impl', 'user:req')
        r = w.advance('incomplete-1')
        w.approve('incomplete-1', r['interaction']['token'], 'user:approval', [])
        blocked = w.advance('incomplete-1')
        self.assertEqual(blocked['phase'], 'blocked', blocked)
        receipt = w.load('incomplete-1')['installation_receipt']
        with self.assertRaisesRegex(ValueError, '--accept-incomplete'):
            trust_baseline.promote_baseline(
                self.root, from_change='incomplete-1', expect_target=receipt['target_digest'],
                baselines_dir=self.baselines_dir, project_id=self.project_id)
        promoted = trust_baseline.promote_baseline(
            self.root, from_change='incomplete-1', expect_target=receipt['target_digest'],
            accept_incomplete=True, baselines_dir=self.baselines_dir, project_id=self.project_id)
        self.assertTrue(promoted['promoted'])
        self.assertIsNone(promoted['completion_ref'])
        self.assertEqual(len(promoted['outstanding_obligations']), 1)
        self.assertEqual(promoted['outstanding_obligations'][0]['change'], 'incomplete-1')

    def test_A1_R5_04_post_approval_tampering_cannot_be_smuggled_into_promotion(self):
        self.init_user_baseline()
        self.plan['candidates']['policy.md'] = 'Approved stage-1 policy.'
        self.plan['spec_check']['classification'] = 'change_required'
        w = self.make_engine()
        w.start('tamper-prom', 'Update policy', 'user:req')
        r = w.advance('tamper-prom')
        w.approve('tamper-prom', r['interaction']['token'], 'user:approval', [])
        self.assertEqual(w.advance('tamper-prom')['phase'], 'completed')
        receipt = w.load('tamper-prom')['installation_receipt']
        # Tamper policy.md after completion before promoting.
        self.f.put('policy.md', 'Tampered after approval!')
        with self.assertRaisesRegex(ValueError, 'post-approval tampering'):
            trust_baseline.promote_baseline(
                self.root, from_change='tamper-prom', expect_target=receipt['target_digest'],
                baselines_dir=self.baselines_dir, project_id=self.project_id)

    def test_A1_R5_05_stale_receipt_or_parent_digest_mismatch_rejected(self):
        self.init_user_baseline()
        self.plan['candidates']['policy.md'] = 'Approved stage-1 policy.'
        self.plan['spec_check']['classification'] = 'change_required'
        w = self.make_engine()
        w.start('stage-1', 'Update policy', 'user:req')
        r = w.advance('stage-1')
        w.approve('stage-1', r['interaction']['token'], 'user:approval', [])
        self.assertEqual(w.advance('stage-1')['phase'], 'completed')
        receipt = w.load('stage-1')['installation_receipt']
        trust_baseline.promote_baseline(
            self.root, from_change='stage-1', expect_target=receipt['target_digest'],
            baselines_dir=self.baselines_dir, project_id=self.project_id)
        # Replaying stage-1 promotion must fail CAS parent_digest check.
        with self.assertRaisesRegex(ValueError, 'parent digest mismatch'):
            trust_baseline.promote_baseline(
                self.root, from_change='stage-1', expect_target=receipt['target_digest'],
                baselines_dir=self.baselines_dir, project_id=self.project_id)

    def test_A1_R5_06_unrelated_stage2_completion_preserves_stage1_outstanding_obligations(self):
        self.init_user_baseline()
        self.plan['candidates']['policy.md'] = 'Incomplete stage-1 policy.'
        self.plan['spec_check']['classification'] = 'change_required'
        self.impl_value = 99
        w = self.make_engine(repair=lambda args, ctx: {'status': 'repair', 'summary': 'bad', 'edits': []})
        w.start('stage-1', 'Incomplete stage-1', 'user:req1')
        r1 = w.advance('stage-1')
        w.approve('stage-1', r1['interaction']['token'], 'user:app1', [])
        self.assertEqual(w.advance('stage-1')['phase'], 'blocked')
        rec1 = w.load('stage-1')['installation_receipt']
        trust_baseline.promote_baseline(
            self.root, from_change='stage-1', expect_target=rec1['target_digest'],
            accept_incomplete=True, baselines_dir=self.baselines_dir, project_id=self.project_id)
        # Now run an unrelated stage-2 that changes ui.md and completes.
        self.impl_value = 2
        self.plan['candidates'] = {'policy.md': None, 'ui.md': 'Updated UI text.'}
        self.plan['spec_check']['classification'] = 'change_required'
        w2 = self.make_engine()
        w2.start('stage-2', 'Update UI', 'user:req2')
        r2 = w2.advance('stage-2')
        w2.approve('stage-2', r2['interaction']['token'], 'user:app2', [])
        self.assertEqual(w2.advance('stage-2')['phase'], 'completed')
        rec2 = w2.load('stage-2')['installation_receipt']
        promoted2 = trust_baseline.promote_baseline(
            self.root, from_change='stage-2', expect_target=rec2['target_digest'],
            baselines_dir=self.baselines_dir, project_id=self.project_id)
        # Stage 1's unfinished obligation MUST remain present!
        self.assertTrue(any(o['change'] == 'stage-1' for o in promoted2['outstanding_obligations']))

    def test_A1_R5_07_same_request_proceeds_immediately_after_establishing_approved_target(self):
        self.init_user_baseline()
        self.plan['candidates']['policy.md'] = 'Approved target within same request.'
        self.plan['spec_check']['classification'] = 'change_required'
        w = self.make_engine()
        w.start('same-req', 'Update policy and implement', 'user:req')
        r = w.advance('same-req')
        self.assertEqual(r['phase'], 'awaiting_approval', r)
        # Approve establishes policy.md on disk; A1 must allow the SAME request to implement/verify/complete!
        w.approve('same-req', r['interaction']['token'], 'user:approval', [])
        done = w.advance('same-req')
        self.assertEqual(done['phase'], 'completed', done)
        self.assertTrue(done['completion_current'])
        self.assertTrue(done['trust_baseline']['current'])

    def test_A1_R5_08_local_promote_rejects_external_manifest_mode(self):
        ext_path, manifest = self.make_external_manifest()
        with self.assertRaisesRegex(ValueError, 'Cannot promote external-manifest'):
            trust_baseline.promote_baseline(
                self.root, from_change='any', expect_target=manifest['target_digest'],
                trust_mode='external-manifest', trust_manifest=ext_path, project_id=self.project_id)
        with self.assertRaisesRegex(ValueError, 'Cannot initialize external-manifest'):
            trust_baseline.init_baseline(
                self.root, confirm=True, trust_mode='external-manifest',
                trust_manifest=ext_path, project_id=self.project_id)


    def test_A1_R5_09_dot_evidence_files_survive_establishment_and_runtime_probe_does_not_self_invalidate(self):
        self.f.put('.sdd/review-evidence/suite.py', 'assert True\n')
        self.f.put('.sdd/runtime/semantic-probe.json', '{"status": "init"}\n')
        self.f.config['checks'][0]['evidence_files'] = [
            '.sdd/review-evidence/suite.py',
            '.sdd/runtime/semantic-probe.json',
        ]
        self.f.save_config()
        self.init_user_baseline()
        # Establish an approval with dot-prefixed review-evidence + runtime probe evidence_files.
        self.plan['candidates']['policy.md'] = 'Updated policy with dot evidence.'
        self.plan['spec_check']['classification'] = 'change_required'
        w = self.make_engine()
        w.start('dot-ev', 'Update policy with dot evidence', 'user:req')
        r = w.advance('dot-ev')
        self.assertEqual(r['phase'], 'awaiting_approval', r)
        w.approve('dot-ev', r['interaction']['token'], 'user:approval', [])
        # Updating runtime-generated probe under .sdd/runtime/ after approval must NOT self-invalidate!
        self.f.put('.sdd/runtime/semantic-probe.json', '{"status": "generated"}\n')
        done = w.advance('dot-ev')
        self.assertEqual(done['phase'], 'completed', done)
        self.assertTrue(done['completion_current'])
        # Arbitrary control files passed via extra_protected MUST still be rejected.
        with self.assertRaisesRegex(ValueError, 'Control files cannot be registered'):
            trust_baseline.collect_disk_targets(self.root, sdd.config(self.root), extra_protected=['.sdd/config.json'])


if __name__ == '__main__':
    unittest.main()
