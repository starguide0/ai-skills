"""Optional real Graphify build/query test; host extraction fixture is explicitly supplied."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(importlib.util.find_spec('graphify'), 'Graphify optional dependency not installed')
class GraphifyIntegration(unittest.TestCase):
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
