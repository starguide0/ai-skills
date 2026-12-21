import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import codex_review as adapter


class DispatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.args = argparse.Namespace(root=Path(self.tmp.name), session='session',
            change='batch; literal', timeout=60, codex='codex')
        self.calls = []
        self.request = {'version': 1, 'request_id': 'r', 'snapshot': 's', 'binding': 'b', 'inputs': {}}

    def fake(self, argv, **kwargs):
        self.calls.append(argv)
        self.assertFalse(kwargs['shell'])
        self.assertEqual(kwargs['timeout'], 60)
        if 'implementation-ready' in argv:
            payload = {'pipeline': {'next_action': 'dispatch_review', 'review_request': self.request}}
        elif argv[0] == 'codex':
            self.assertEqual(argv[argv.index('--model') + 1], 'gpt-6.1-sol')
            self.assertIn('model_reasoning_effort="medium"', argv)
            self.assertIn('--ignore-user-config', argv)
            self.assertEqual(argv[argv.index('--disable') + 1], 'hooks')
            self.assertEqual(argv[argv.index('--sandbox') + 1], 'read-only')
            self.assertEqual(argv[-1], '-')
            self.assertIn('Review request:', kwargs['input'])
            self.assertIn('"review_policy":', kwargs['input'])
            supplied=json.loads(Path(argv[argv.index('--output-schema')+1]).read_text(encoding='utf-8'))
            self.assertEqual(supplied,adapter.result_schema(self.request))
            self.assertIn(adapter.SOURCE_INPUT_INSTRUCTIONS,kwargs['input'])
            output = Path(argv[argv.index('--output-last-message') + 1])
            output.write_text(json.dumps({**self.request, 'reviewer': 'codex-exec',
                'verdict': 'pass', 'inspected_paths': [], 'criteria': [], 'findings': []}))
            payload = {}
        elif 'record-review' in argv:
            payload = {'review_current': True}
        else:
            self.assertIn('completion', argv)
            payload = {'completion': {'ready': True}}
        return subprocess.CompletedProcess(argv, 0, json.dumps(payload), '')

    def test_explicit_batch_dispatches_once_and_does_not_complete(self):
        result, code = adapter.dispatch(self.args, self.fake)
        self.assertEqual(code, 0)
        self.assertTrue(result['ready'])
        self.assertFalse(result['completed'])
        self.assertEqual(result['next_action'], 'complete_change')
        self.assertEqual(sum(a[0] == 'codex' for a in self.calls), 1)
        self.assertFalse(any('complete' in a for a in self.calls))
        self.assertIn('batch; literal', self.calls[0])
        self.assertIn('--run-checks', self.calls[0])

    def test_inline_originals_bound_to_hash_and_not_silently_truncated(self):
        import hashlib
        source = self.args.root / 'source.py'
        source.write_bytes(b'value = 1\n')
        request = {'inputs': {'source.py': hashlib.sha256(source.read_bytes()).hexdigest(), 'deleted.py': None}}
        originals = adapter.source_inputs(self.args.root, request)
        self.assertEqual(originals[0]['content'], 'value = 1\n')
        self.assertTrue(originals[1]['absent'])
        with self.assertRaises(ValueError):
            adapter.source_inputs(self.args.root, request, limit=2)
        source.write_bytes(b'value = 2\n')
        with self.assertRaises(ValueError):
            adapter.source_inputs(self.args.root, request)

    def test_inline_originals_reject_external_and_newly_present_paths(self):
        with self.assertRaises(ValueError):
            adapter.source_inputs(self.args.root, {'inputs': {'../escape.txt': None}})
        (self.args.root / 'new.txt').write_text('new')
        with self.assertRaises(ValueError):
            adapter.source_inputs(self.args.root, {'inputs': {'new.txt': None}})

    def test_request_values_are_bound_in_the_model_response_schema(self):
        request={**self.request,'inputs':{'service.py':'digest'},
                 'criteria':[{'id':'behavior'}]}
        schema=adapter.result_schema(request)
        for key in ('request_id','snapshot','binding'):
            self.assertEqual(schema['properties'][key]['enum'],[request[key]])
        self.assertEqual(schema['properties']['inspected_paths']['items']['enum'],['service.py'])
        self.assertEqual(schema['properties']['criteria']['items']['properties']['id']['enum'],['behavior'])

    def test_duplicate_bodies_keep_individual_paths_hashes_and_freshness(self):
        import hashlib
        raw=b'original body\n'
        first=self.args.root/'one.txt';second=self.args.root/'two.txt'
        first.write_bytes(raw);second.write_bytes(raw)
        sha=hashlib.sha256(raw).hexdigest()
        request={'inputs':{'one.txt':sha,'two.txt':sha}}
        records=adapter.source_inputs(self.args.root,request,limit=len(raw))
        self.assertEqual(records[0]['content'],raw.decode())
        self.assertEqual(records[1]['same_content_as'],'one.txt')
        self.assertNotIn('content',records[1])
        self.assertEqual(records[1]['sha256'],sha)
        second.write_bytes(b'changed body\n')
        with self.assertRaisesRegex(ValueError,'changed'):
            adapter.source_inputs(self.args.root,request,limit=len(raw))

    def test_different_bodies_cannot_bypass_the_unique_source_budget(self):
        import hashlib
        for name,raw in [('a.txt',b'AAA'),('b.txt',b'BBB')]:
            (self.args.root/name).write_bytes(raw)
        request={'inputs':{name:hashlib.sha256((self.args.root/name).read_bytes()).hexdigest() for name in ['a.txt','b.txt']}}
        with self.assertRaises(ValueError):
            adapter.source_inputs(self.args.root,request,limit=3)

    def test_refresh_prevents_dispatch(self):
        def run(argv, **kw):
            self.calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, json.dumps({
                'pipeline': {'next_action': 'refresh_specifications'}}), '')
        result, code = adapter.dispatch(self.args, run)
        self.assertEqual(code, 1)
        self.assertFalse(result['dispatch_performed'])
        self.assertEqual(len(self.calls), 1)

    def test_child_timeout_and_failure_never_record_approval(self):
        for failure in ('timeout', 'exit', 'malformed', 'missing'):
            with self.subTest(failure=failure):
                self.calls = []
                def run(argv, **kw):
                    if argv[0] != 'codex':
                        return self.fake(argv, **kw)
                    self.calls.append(argv)
                    if failure == 'timeout':
                        raise subprocess.TimeoutExpired(argv, 60)
                    if failure == 'exit':
                        return subprocess.CompletedProcess(argv, 1, '', 'failure')
                    if failure == 'malformed':
                        Path(argv[argv.index('--output-last-message') + 1]).write_text('invalid')
                    return subprocess.CompletedProcess(argv, 0, '', '')
                result, code = adapter.dispatch(self.args, run)
                self.assertEqual(code, 1)
                self.assertFalse(result['ready'])
                self.assertFalse(any('record-review' in a for a in self.calls))

    def test_rejected_or_stale_review_stops_without_completion(self):
        def run(argv, **kw):
            if 'record-review' in argv:
                self.calls.append(argv)
                return subprocess.CompletedProcess(argv, 1, json.dumps({'error': 'stale'}), '')
            return self.fake(argv, **kw)
        result, code = adapter.dispatch(self.args, run)
        self.assertEqual(code, 1)
        self.assertFalse(result['ready'])
        self.assertFalse(any('completion' in a for a in self.calls))

    def test_freshness_rechecked_after_review(self):
        def run(argv, **kw):
            if 'completion' in argv:
                return subprocess.CompletedProcess(argv, 0, '{"completion":{"ready":false}}', '')
            return self.fake(argv, **kw)
        result, code = adapter.dispatch(self.args, run)
        self.assertEqual(code, 1)
        self.assertFalse(result['ready'])
        self.assertEqual(result['next_action'], 'refresh_or_reverify')


if __name__ == '__main__':
    unittest.main()
