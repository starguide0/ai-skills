"""Load the single deployed operating/phase/review policies from JSON assets."""
import hashlib
import json
from pathlib import Path

from spec_runtime import require

NAMES = ('operating-policy', 'phase-contracts', 'review-policy', 'content-policy', 'discovery-policy')
ASSETS = Path(__file__).resolve().parents[1] / 'assets'


def load(name):
    require(name in NAMES, 'Unknown operating policy')
    from spec_ir import read_data
    value = read_data(ASSETS / (name + '.json'))
    require(isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 1,
            'Unsupported operating policy version')
    if name == 'operating-policy':
        records = value.get('controls')
        require(isinstance(records, list) and bool(records), 'Operating controls are required')
        ids = set()
        for record in records:
            require(isinstance(record, dict) and isinstance(record.get('id'), str) and record['id'] not in ids,
                    'Invalid/duplicate control')
            ids.add(record['id'])
            require(record.get('enforcement') in ('agent', 'tool', 'mixed'), 'Unknown enforcement boundary')
            require(isinstance(record.get('requirement'), str) and record['requirement'].strip(), 'Control requirement missing')
            for path in record.get('mechanisms', []):
                target = (ASSETS.parent/path).resolve()
                require(target.is_relative_to(ASSETS.parent) and target.is_file(), 'Unknown policy mechanism')
    elif name == 'phase-contracts':
        require(set(value.get('phases', {})) == {'propose', 'approve', 'implement', 'review', 'repair', 'complete'}, 'Missing phase boundary')
        for phase in value['phases'].values():
            require(isinstance(phase.get('inputs'), list) and isinstance(phase.get('outputs'), list)
                    and isinstance(phase.get('writable_categories'), list), 'Invalid phase contract')
    elif name == 'review-policy':
        require(set(value.get('verdicts', {})) == {'pass', 'changes_required', 'inconclusive'}, 'Invalid review verdicts')
        require(isinstance(value.get('checks'), list) and bool(value['checks']), 'Review checks are required')
    elif name=='discovery-policy':
        require(isinstance(value.get('requirements'),list) and value['requirements'] and
                isinstance(value.get('sources'),list),'Discovery requirements and sources required')
    else:
        require(isinstance(value.get('categories'), dict) and 'workflow' in value['categories'], 'Missing content categories')
        require(isinstance(value.get('document_kinds'), dict) and isinstance(value.get('requirements'), list), 'Invalid content policy')
    return value


def fingerprint():
    payload = {'policies': {name: load(name) for name in NAMES},
               'loader_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def review_prompt():
    return json.dumps({'review_policy': load('review-policy'),
                       'content_policy': load('content-policy'),
                       'phase': load('phase-contracts')['phases']['review'],
                       'policy_sha256': fingerprint()}, ensure_ascii=True)


def allows(phase, categories):
    phases = load('phase-contracts')['phases']
    require(phase in phases, 'Unknown workflow phase')
    return bool(set(categories).intersection(phases[phase]['writable_categories']))
