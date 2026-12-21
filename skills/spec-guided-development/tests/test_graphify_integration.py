"""Optional real Graphify build/query test; host extraction fixture is explicitly supplied."""
import importlib.util
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(importlib.util.find_spec('graphify'), 'Graphify optional dependency not installed')
class GraphifyIntegration(unittest.TestCase):
    def test_real_graph_invalidates_and_rebuilds_after_spec_change(self):
        from graphify.build import build_from_json
        from graphify.export import to_json
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
        import freshness
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.sdd').mkdir()
            (root / 'specs').mkdir()
            (root / '.sdd/freshness.json').write_text(
                json.dumps({'version': 1, 'roots': ['specs']}), encoding='utf-8')
            policy = root / 'specs/policy.md'
            policy.write_text('Inventory limit is 10.', encoding='utf-8')
            def call(command, **kwargs):
                return freshness.run(argparse.Namespace(root=root, command=command, **kwargs))
            output = root / '.sdd/runtime/graphify-out/graph.json'
            output.parent.mkdir(parents=True)
            def build(label):
                # Explicit extraction fixture: this tests integration, not LLM extraction accuracy.
                graph = build_from_json({'nodes': [{'id': 'policy', 'label': label,
                    'type': 'concept', 'source_file': 'specs/policy.md'}], 'edges': []},
                    directed=True, root=root)
                to_json(graph, {0: list(graph.nodes)}, str(output))
            first = call('publish')['hash']
            call('ack', session='reader', hash=first)
            build('Inventory limit 10')
            call('graph-record', hash=first, graph=output.relative_to(root).as_posix())
            self.assertTrue(call('graph-status')['current_for_published_spec'])
            self.assertEqual(first, call('audit')['hash'])
            policy.write_text('Inventory limit is 20.', encoding='utf-8')
            second = call('audit')['hash']
            self.assertNotEqual(first, second)
            self.assertTrue(call('check', session='reader')['reread_required'])
            self.assertFalse(call('graph-status')['current_for_published_spec'])
            with self.assertRaises(ValueError):
                call('graph-record', hash=first, graph=output.relative_to(root).as_posix())
            build('Inventory limit 20')
            call('graph-record', hash=second, graph=output.relative_to(root).as_posix())
            self.assertTrue(call('graph-status')['current_for_published_spec'])
            self.assertEqual(second, call('audit')['hash'])
            output.write_text('{}', encoding='utf-8')
            self.assertFalse(call('graph-status')['current_for_published_spec'])

    def test_build_query_and_path_with_source_evidence(self):
        from graphify.build import build_from_json
        from graphify.export import to_json
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'policy.md').write_text('Inventory quantity must not be negative. The API implements this policy.', encoding='utf-8')
            (root / 'api.md').write_text('Inventory API rejects negative quantity, as required by policy.md.', encoding='utf-8')
            extraction = {'nodes': [
                {'id': 'policy', 'label': 'Inventory policy', 'type': 'concept', 'source_file': 'policy.md'},
                {'id': 'api', 'label': 'Inventory API', 'type': 'concept', 'source_file': 'api.md'}],
                'edges': [{'source': 'api', 'target': 'policy', 'relation': 'implements',
                           'confidence': 'EXTRACTED', 'source_file': 'api.md', 'weight': 1.0}]}
            graph = build_from_json(extraction, directed=True, root=root)
            self.assertEqual(graph.number_of_nodes(), 2)
            output = root / 'graph.json'
            to_json(graph, {0: list(graph.nodes)}, str(output))
            self.assertTrue(output.is_file())
            env = {**os.environ, 'GRAPHIFY_QUERY_LOG_DISABLE': '1', 'PYTHONIOENCODING': 'utf-8'}
            for command in (['query', 'Inventory'], ['path', 'api', 'policy'], ['explain', 'policy']):
                result = subprocess.run([sys.executable, '-m', 'graphify', *command, '--graph', str(output)],
                                        cwd=root, env=env, capture_output=True, text=True, encoding='utf-8')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('Inventory', result.stdout)


if __name__ == '__main__': unittest.main()
