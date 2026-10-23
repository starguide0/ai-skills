import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import os

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import freshness as f


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.put('.sdd/freshness.json', json.dumps({'version': 1, 'roots': ['specs']}))
        self.put('specs/policy.md', 'First policy')

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def call(self, command, **kwargs):
        return f.run(argparse.Namespace(root=self.root, command=command, **kwargs))

    def test_two_sessions_and_unchanged_scan(self):
        digest = self.call('publish')['hash']
        self.assertTrue(self.call('check', session='a')['reread_required'])
        self.call('ack', session='a', hash=digest)
        self.assertFalse(self.call('check', session='a')['reread_required'])
        self.assertTrue(self.call('check', session='b')['reread_required'])
        self.assertEqual(digest, self.call('audit')['hash'])

    def test_in_progress_is_advisory_and_end_notifies(self):
        digest = self.call('publish')['hash']
        self.call('ack', session='b', hash=digest)
        self.call('begin', session='a')
        self.put('specs/policy.md', 'New policy')
        status = self.call('check', session='b')
        self.assertFalse(status['reread_required'])
        self.assertEqual(len(status['editing']), 1)
        self.assertFalse(status['blocking'])
        self.call('end', session='a')
        self.assertTrue(self.call('check', session='b')['reread_required'])

    def test_forgotten_publish_recovered_by_audit(self):
        digest = self.call('publish')['hash']
        self.call('ack', session='a', hash=digest)
        self.put('specs/policy.md', 'Unpublished')
        self.call('audit')
        self.assertTrue(self.call('check', session='a')['reread_required'])
        with self.assertRaises(ValueError):
            self.call('ack', session='a', hash=digest)

    def test_add_delete_rename_nested_and_exclusions(self):
        original = self.call('publish')['hash']
        self.put('specs/nested/schema.json', '{}')
        self.assertNotEqual(original, self.call('publish')['hash'])
        (self.root / 'specs/nested/schema.json').unlink()
        self.assertEqual(original, self.call('publish')['hash'])
        (self.root / 'specs/policy.md').rename(self.root / 'specs/renamed.md')
        self.assertNotEqual(original, self.call('publish')['hash'])
        self.put('outside.txt', 'not a spec')
        digest = self.call('publish')['hash']
        self.put('outside.txt', 'changed')
        self.assertEqual(digest, self.call('publish')['hash'])

    def test_sessions_do_not_clear_other_editors(self):
        self.call('begin', session='a'); self.call('begin', session='b')
        result = self.call('end', session='a')
        self.assertEqual([x['session'] for x in result['editing']], ['b'])

    def test_invalid_roots_and_session(self):
        with self.assertRaises(ValueError): self.call('begin', session='../escape')
        self.put('.sdd/freshness.json', json.dumps({'version': 1, 'roots': ['../escape']}))
        with self.assertRaises(ValueError): self.call('publish')

    def test_graph_tracks_spec_and_output(self):
        digest = self.call('publish')['hash']
        self.put('graphify-out/graph.json', '{}')
        self.call('graph-record', hash=digest, graph='graphify-out/graph.json')
        self.assertTrue(self.call('graph-status')['current_for_published_spec'])
        self.put('graphify-out/graph.json', '{"changed": true}')
        self.assertFalse(self.call('graph-status')['current_for_published_spec'])
        self.put('specs/policy.md', 'Unpublished')
        with self.assertRaises(ValueError): self.call('graph-record', hash=digest, graph='graphify-out/graph.json')

    def test_unstable_scan_does_not_replace_last_publication(self):
        digest = self.call('publish')['hash']
        with patch.object(f, 'scan', side_effect=[{'hash': 'a', 'files': {}}, {'hash': 'b', 'files': {}}]):
            self.assertFalse(self.call('publish')['published'])
        self.assertEqual(self.call('check', session='a')['hash'], digest)

    def test_explicit_exclusion_and_mtime_do_not_change_hash(self):
        self.put('.sdd/freshness.json', json.dumps({'version': 1, 'roots': ['specs'], 'exclude': ['specs/generated/*']}))
        digest = self.call('publish')['hash']
        self.put('specs/generated/output.json', '{}')
        os.utime(self.root / 'specs/policy.md', (1, 1))
        self.assertEqual(self.call('publish')['hash'], digest)

    def test_new_publication_invalidates_graph(self):
        digest = self.call('publish')['hash']
        self.put('graphify-out/graph.json', '{}')
        self.call('graph-record', hash=digest, graph='graphify-out/graph.json')
        self.put('specs/policy.md', 'Next revision')
        self.call('publish')
        self.assertFalse(self.call('graph-status')['current_for_published_spec'])

    def test_deleted_file_root_publishes_and_does_not_block_reader(self):
        self.put('.sdd/freshness.json', json.dumps({'version': 1, 'roots': ['specs/policy.md']}))
        digest = self.call('publish')['hash']
        self.call('ack', session='reader', hash=digest)
        (self.root / 'specs/policy.md').unlink()
        self.assertEqual(self.call('check', session='reader')['hash'], digest)
        result = self.call('audit')
        self.assertEqual(result['missing_roots'], ['specs/policy.md'])
        self.assertNotEqual(result['hash'], digest)
        self.assertTrue(self.call('check', session='reader')['reread_required'])

    def test_ack_does_not_invalidate_implementation_verification(self):
        import test_sdd as workflow
        fixture = workflow.WorkflowTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.put('.sdd/freshness.json', json.dumps({'version': 1, 'roots': ['policy.md', 'ui.md']}))
        fixture.prepare(); fixture.approve()
        fixture.cli('verify', '--change', 'retention', '--run')
        published = f.run(argparse.Namespace(root=fixture.root, command='audit'))
        f.run(argparse.Namespace(root=fixture.root, command='ack', session='reader', hash=published['hash']))
        self.assertTrue(fixture.cli('status', '--change', 'retention')['mechanically_ready'])


if __name__ == '__main__': unittest.main()
