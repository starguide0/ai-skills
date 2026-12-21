"""Execute private Node.js assertions against a read-only candidate mount."""
import json
from pathlib import Path
import subprocess
import sys
import uuid

carry, project, stage, _context = sys.argv[1:]
carry, project = Path(carry), Path(project)
data = json.loads(carry.read_text(encoding='utf-8')) if carry.is_file() else {'seats': []}
image = 'sha256:0d29e5fdc64f8397cd502223e0c4679f1e60877ca0fd2db4f2e2e0028e4271af'
name = 'sdd-portable-node-' + uuid.uuid4().hex[:12]
script = Path(__file__).with_name('cases.mjs')
prior = data['seats']
operation = 'reserve' if stage == 'reserve' else 'release'
inputs = [{'operation': operation, 'seats': prior, 'seat': 'B12'},
          {'operation': operation, 'seats': ['B12'], 'seat': 'B12' if stage == 'reserve' else 'b12'},
          {'operation': 'reserve', 'seats': ['A1'], 'seat': 'a1'}]
expected = [['B12'] if stage == 'reserve' else [], ['B12'], ['A1', 'a1']]
if not (project / 'reservations.mjs').is_file():
    print(json.dumps({'results': {criterion: {'status': 'fail', 'evidence': 'Required implementation file is missing'}
                                  for criterion in ('behavior', 'preservation')}}))
    sys.exit(0)
argv = ['docker', 'run', '--rm', '-i', '--name', name, '--network', 'none', '--read-only', '--cap-drop', 'ALL',
        '--security-opt', 'no-new-privileges', '--user', '1000:1000', '--cpus', '1', '--memory', '256m', '--pids-limit', '64',
        '--mount', f'type=bind,source={project},target=/app,readonly',
        '--entrypoint', 'node', image, '--input-type=module', '-e', script.read_text(encoding='utf-8')]
try:
    result = subprocess.run(argv, input=json.dumps(inputs), text=True, encoding='utf-8',
                            capture_output=True, timeout=30)
except subprocess.TimeoutExpired:
    subprocess.run(['docker', 'rm', '-f', name], timeout=10, capture_output=True)
    raise
if result.returncode:
    if 'SyntaxError' not in result.stderr and 'ERR_MODULE_NOT_FOUND' not in result.stderr:
        sys.exit(result.stderr)
    print(json.dumps({'results': {criterion: {'status': 'fail', 'evidence': 'Candidate module could not load'}
                                  for criterion in ('behavior', 'preservation')}}))
else:
    observed = json.loads(result.stdout)
    passed = [type(value) is dict and value.get('observed') == answer and value.get('distinct') is True
              and value.get('prior') == request['seats']
              for value, answer, request in zip(observed, expected, inputs, strict=True)]
    def criterion(ok, indexes):
        return {'status': 'pass' if ok else 'fail', 'evidence': json.dumps([
            {'expected': expected[i], 'actual': observed[i]} for i in indexes])}

    print(json.dumps({'results': {'behavior': criterion(all(passed[:2]), [0, 1]),
        'preservation': criterion(passed[2] and prior == ([] if stage == 'reserve' else ['B12']), [2])},
        'carry': {'seats': observed[0].get('observed', []) if isinstance(observed[0], dict) else []}}))
