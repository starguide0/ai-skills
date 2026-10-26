"""Dependency-free SDD mechanics. Semantic correctness and human consent are external."""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile

CONFIG = '.sdd/config.json'
RUNTIME = '.sdd/runtime/'
CHANGE_INPUTS = '.sdd/changes/'
DOCUMENT_SUFFIXES = {'.md', '.txt', '.json', '.yaml', '.yml'}


def mapped_implementation(cfg, name):
    return any(fnmatch.fnmatchcase(name, pattern) for doc in cfg['documents'] for pattern in doc['code'] + doc['tests'])


def proposal_material(cfg, name):
    return (name.startswith(CHANGE_INPUTS) and Path(name).suffix.lower() in DOCUMENT_SUFFIXES
            and name not in {doc['path'] for doc in cfg['documents']} and not mapped_implementation(cfg, name))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def relative(value):
    require(isinstance(value, str) and value.strip(), 'Expected nonempty relative path')
    require('\\' not in value and ':' not in value, 'Use project-relative POSIX paths')
    path = PurePosixPath(value)
    require(not path.is_absolute() and '..' not in path.parts and value != '.', 'Path outside project')
    require(path.as_posix() == value, 'Use canonical relative paths without ./ or repeated separators')
    return value


def safe(root, value):
    path = (root / relative(value)).resolve()
    require(path.is_relative_to(root), 'Resolved path outside project')
    return path


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        tmp = Path(f.name)
    tmp.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def config(root):
    cfg = read_json(safe(root, CONFIG))
    require(isinstance(cfg, dict) and cfg.get('version') == 1, 'Unsupported config version')
    docs, checks = cfg.get('documents'), cfg.get('checks')
    require(isinstance(docs, list) and isinstance(checks, list), 'documents/checks must be arrays')
    ids, paths = set(), set()
    for doc in docs:
        require(isinstance(doc, dict), 'Invalid document')
        ident = doc.get('id')
        require(isinstance(ident, str) and re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', ident), 'Invalid document id')
        require(ident not in ids, 'Duplicate document id: ' + ident)
        ids.add(ident)
        path = safe(root, doc.get('path'))
        require(path.is_file(), 'Missing document: ' + str(path))
        require(path not in paths, 'Multiple canonical entries for same file')
        paths.add(path)
        require(isinstance(doc.get('kind'), str) and doc['kind'].strip(), 'Missing document kind')
        for key in ('depends_on', 'code', 'tests'):
            require(isinstance(doc.get(key), list) and all(isinstance(x, str) for x in doc[key]), key + ' must be string array')
        for pattern in doc['code'] + doc['tests']:
            relative(pattern)
    graph = {d['id']: d['depends_on'] for d in docs}
    visiting, visited = set(), set()

    def visit(ident):
        require(ident in ids, 'Unknown document reference: ' + ident)
        require(ident not in visiting, 'Dependency cycle at: ' + ident)
        if ident in visited:
            return
        visiting.add(ident)
        for dep in graph[ident]:
            visit(dep)
        visiting.remove(ident)
        visited.add(ident)

    for ident in ids:
        visit(ident)
    names = set()
    for check in checks:
        require(isinstance(check, dict), 'Invalid check')
        name, argv = check.get('name'), check.get('argv')
        require(isinstance(name, str) and name.strip() and name not in names, 'Missing/duplicate check name')
        names.add(name)
        require(isinstance(argv, list) and argv and all(isinstance(a, str) and a for a in argv), 'argv must be nonempty string array')
        timeout = check.get('timeout', 300)
        require(type(timeout) in (int, float) and 0 < timeout <= 86400, 'Invalid timeout')
    return cfg


def git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, check=False)
    require(result.returncode == 0, 'Git failed: ' + result.stderr.decode('utf-8', errors='replace').strip())
    return result.stdout


def git_root(root):
    actual = Path(git(root, 'rev-parse', '--show-toplevel').decode().strip()).resolve()
    require(actual == root, '--root must be Git repository root')


def split_paths(data):
    return [p.decode('utf-8') for p in data.split(b'\0') if p]


def inventory(root, excluded=()):
    git_root(root)
    names = set(split_paths(git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')))
    cfg = config(root)
    names.update(d['path'] for d in cfg['documents'])
    result = {}
    for name in sorted(names):
        if name.startswith(RUNTIME) or name in excluded or proposal_material(cfg, name):
            continue
        path = safe(root, name)
        require(not path.is_dir(), 'Submodules/directories require separate verification: ' + name)
        require(not (root / name).is_symlink(), 'Symlink inputs require separate verification: ' + name)
        if not path.exists():
            continue  # Absence is identical before and after git add -u.
        mode = '120000' if (root / name).is_symlink() else ('100755' if os.name != 'nt' and path.exists() and path.stat().st_mode & 0o111 else '100644')
        result[name] = {'content': digest(path), 'mode': path.stat().st_mode, 'index_mode': mode} if path.is_file() else None
    # Configuration must participate even if .sdd is ignored.
    result[CONFIG] = digest(safe(root, CONFIG))
    # Staging alone is not a behavior change. Include index modes for executable-bit changes.
    for record in git(root, 'ls-files', '--stage', '-z').split(b'\0'):
        if not record:
            continue
        metadata, name_bytes = record.split(b'\t', 1)
        name = name_bytes.decode('utf-8')
        if name in result and isinstance(result[name], dict):
            result[name]['index_mode'] = metadata.split()[0].decode()
    return result


def object_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def snapshot(root, excluded=()):
    return object_hash(inventory(root, excluded))


def changed(root, base):
    git_root(root)
    probe = subprocess.run(['git', '-C', str(root), 'rev-parse', '--verify', base + '^{commit}'], capture_output=True)
    if probe.returncode and base == 'HEAD':
        # An unborn repository has no committed baseline; all index/worktree paths are new.
        return sorted(n for n in set(split_paths(git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard'))) if not n.startswith(RUNTIME))
    require(probe.returncode == 0, 'Invalid base revision')
    ref = probe.stdout.decode().strip()
    names = set(split_paths(git(root, 'diff', '--name-only', '--no-renames', '-z', ref, '--')))
    names.update(split_paths(git(root, 'ls-files', '--others', '--exclude-standard', '-z')))
    return sorted(n for n in names if not n.startswith(RUNTIME))


def impact(root, cfg, paths):
    for path in paths:
        safe(root, path)
    affected = {d['id'] for d in cfg['documents'] if any(
        p == d['path'] or any(fnmatch.fnmatchcase(p, g) for g in d['code'] + d['tests']) for p in paths)}
    while True:
        extended = affected | {d['id'] for d in cfg['documents'] if affected.intersection(d['depends_on'])}
        if extended == affected:
            break
        affected = extended
    tests = set()
    for doc in cfg['documents']:
        if doc['id'] in affected:
            for name in split_paths(git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard')):
                if any(fnmatch.fnmatchcase(name, pattern) for pattern in doc['tests']):
                    if safe(root, name).is_file():
                        tests.add(name)
    unmatched = [p for p in paths if not any(p == d['path'] or any(fnmatch.fnmatchcase(p, g) for g in d['code'] + d['tests']) for d in cfg['documents'])]
    return {'changed_paths': paths, 'affected_documents': sorted(affected), 'test_candidates': sorted(tests),
            'unmapped_paths': unmatched, 'limit': 'Declared mappings only; semantic impact review required.'}


def state_path(root, ident):
    require(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', ident) is not None, 'Invalid change id')
    return safe(root, RUNTIME + ident + '.json')


def plan_data(root, cfg, state):
    plan = read_json(safe(root, state['plan']))
    require(isinstance(plan, dict) and plan.get('version') == 1, 'Unsupported plan version')
    docs = {d['id']: d for d in cfg['documents']}
    checks = {c['name'] for c in cfg['checks']}
    require(isinstance(plan.get('documents'), list) and plan['documents'], 'Plan requires affected documents')
    expected, ids, drafts = {}, set(), []
    for entry in plan['documents']:
        require(isinstance(entry, dict) and entry.get('id') in docs, 'Unknown planned document')
        ident = entry['id']
        require(ident not in ids, 'Duplicate planned document')
        ids.add(ident)
        path = docs[ident]['path']
        if entry.get('unchanged') is True:
            require('draft' not in entry, 'Choose draft or unchanged')
            expected[path] = digest(safe(root, path))
        else:
            draft = relative(entry.get('draft'))
            require(draft != path, 'Draft must be separate from canonical specification')
            drafts.append(draft)
            expected[path] = digest(safe(root, draft))
    scope = plan.get('scope')
    require(isinstance(scope, list) and scope, 'Plan requires explicit scope patterns')
    for pattern in scope:
        relative(pattern)
    criteria = plan.get('criteria')
    require(isinstance(criteria, list) and criteria, 'Acceptance criteria required')
    seen, selected = set(), set()
    for criterion in criteria:
        require(isinstance(criterion, dict), 'Invalid criterion')
        ident = criterion.get('id')
        require(isinstance(ident, str) and ident.strip() and ident not in seen, 'Missing/duplicate criterion id')
        seen.add(ident)
        require(isinstance(criterion.get('description'), str) and criterion['description'].strip(), 'Criterion description required')
        names = criterion.get('checks')
        require(isinstance(names, list) and all(isinstance(x, str) and x in checks for x in names), 'Criterion checks must reference existing executable checks')
        manual = criterion.get('manual')
        if 'manual' in criterion:
            require(isinstance(manual, dict) and isinstance(manual.get('procedure'), str) and manual['procedure'].strip(), 'Manual criterion requires a procedure')
        require(names or manual is not None, 'Each criterion needs executable checks or a manual procedure')
        selected.update(names)
    coverage = {}
    for entry in plan['documents']:
        links = entry.get('criteria')
        require(isinstance(links, list) and links and all(isinstance(x, str) and x in seen for x in links), 'Every affected document must link to acceptance/regression criteria')
        coverage[entry['id']] = links
    regressions = plan.get('regression_checks', [])
    require(isinstance(regressions, list) and all(isinstance(x, str) and x in checks for x in regressions), 'Invalid regression checks')
    selected.update(regressions)
    artifacts = [state['proposal'], state['plan'], *drafts]
    require(len(set(artifacts)) == len(artifacts), 'Change input files must be distinct')
    for name in artifacts:
        require(name != CONFIG and not name.startswith(RUNTIME) and name not in {d['path'] for d in docs.values()}, 'Change input overlaps canonical data')
        require(Path(name).suffix.lower() in DOCUMENT_SUFFIXES and not mapped_implementation(cfg, name), 'Change input must be documentation, not source/test material')
        require(safe(root, name).is_file(), 'Missing change input')
        require(safe(root, name) not in {safe(root, d['path']) for d in docs.values()}, 'Change input aliases a canonical document')
    # Bind unchanged context too: a new policy elsewhere requires an explicit reapproval.
    context = {d['path']: digest(safe(root, d['path'])) for d in docs.values() if d['id'] not in ids or next(x for x in plan['documents'] if x['id'] == d['id']).get('unchanged')}
    binding = object_hash({'inputs': {p: digest(safe(root, p)) for p in artifacts}, 'context': context, 'config': digest(safe(root, CONFIG))})
    return {'binding': binding, 'expected': expected, 'ids': sorted(ids), 'artifacts': artifacts,
            'checks': sorted(selected), 'criteria': criteria, 'scope': scope, 'coverage': coverage}


def approved(root, cfg, state):
    try:
        return bool(state.get('approval') and state['approval']['binding'] == plan_data(root, cfg, state)['binding'])
    except (ValueError, OSError, KeyError, TypeError):
        return False


def assess(root, cfg, state):
    current = approved(root, cfg, state)
    if not current:
        return {'approval_current': False, 'mechanically_ready': False, 'review_current': False, 'problems': ['Approval missing or approved inputs/context changed']}
    package = state['approval']['package']
    now = inventory(root, package['artifacts'])
    before = state['baseline']
    paths = sorted(p for p in set(now) | set(before) if now.get(p) != before.get(p) and p != CONFIG and p not in package['artifacts'])
    problems = []
    for path, expected in package['expected'].items():
        if not safe(root, path).is_file() or digest(safe(root, path)) != expected:
            problems.append('Canonical document differs from approved draft: ' + path)
    for path in paths:
        if not any(fnmatch.fnmatchcase(path, pattern) for pattern in package['scope']):
            problems.append('Unplanned changed path: ' + path)
    affected = impact(root, cfg, sorted(set(paths) | set(package['expected'])))
    missing = set(affected['affected_documents']) - set(package['ids'])
    if missing:
        problems.append('Affected documents absent from plan: ' + ', '.join(sorted(missing)))
    fingerprint = object_hash(now)
    verification = state.get('verification')
    ready = bool(not problems and verification and verification['passed'] and verification['snapshot'] == fingerprint)
    review = state.get('review')
    manual = state.get('manual', {})
    criteria_results = []
    for criterion in package['criteria']:
        evidence = manual.get(criterion['id'])
        manual_ok = 'manual' not in criterion
        if not manual_ok and evidence:
            try:
                manual_ok = (evidence['result'] == 'pass' and evidence['snapshot'] == fingerprint
                             and evidence['binding'] == state['approval']['binding']
                             and digest(safe(root, evidence['file'])) == evidence['digest'])
            except (OSError, ValueError, KeyError):
                manual_ok = False
        criteria_results.append({'id': criterion['id'], 'passed': bool(ready and manual_ok)})
    manual_complete = all(c['passed'] for c in criteria_results)
    reviewed = bool(ready and manual_complete and review and review['snapshot'] == fingerprint and review['binding'] == state['approval']['binding'])
    return {'approval_current': True, 'mechanically_ready': ready, 'review_current': reviewed,
            'problems': problems, 'changed_paths': paths, 'impact': affected, 'snapshot': fingerprint,
            'criteria_results': criteria_results, 'manual_complete': manual_complete}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('validate')
    p = sub.add_parser('impact')
    p.add_argument('--path', action='append')
    p.add_argument('--base', default='HEAD')
    p = sub.add_parser('prepare')
    p.add_argument('--change', required=True)
    p.add_argument('--proposal', required=True)
    p.add_argument('--plan', required=True)
    p = sub.add_parser('record-approval')
    p.add_argument('--change', required=True)
    p.add_argument('--evidence', required=True)
    p = sub.add_parser('verify')
    p.add_argument('--change', required=True)
    p.add_argument('--run', action='store_true', help='Explicitly execute reviewed configured commands')
    p = sub.add_parser('status')
    p.add_argument('--change', required=True)
    for command in ('record-review', 'complete', 'pause', 'resume', 'discard'):
        p = sub.add_parser(command)
        p.add_argument('--change', required=True)
        p.add_argument('--evidence', required=True)
    p = sub.add_parser('record-manual')
    p.add_argument('--change', required=True)
    p.add_argument('--criterion', required=True)
    p.add_argument('--reviewer', required=True)
    p.add_argument('--result', choices=('pass', 'fail'), required=True)
    p.add_argument('--evidence-file', required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    # Terminal records remain inspectable after their temporary inputs or config disappear.
    if args.command not in ('prepare', 'validate', 'impact'):
        path = state_path(root, args.change)
        state = read_json(path)
        require(state.get('version') == 2, 'Legacy change record: prepare a new change with a plan and obtain applicable approval')
        if state['state'] in ('completed', 'discarded'):
            require(args.command == 'status', 'Terminal record is immutable; prepare a new change')
            result = {'state': state['state'], 'closure': state['closure'], 'mechanically_ready': False}
            if state['state'] == 'completed':
                try:
                    result['completion_current'] = state['closure']['snapshot'] == snapshot(root, state['closure']['artifacts'])
                    for evidence in state['closure'].get('manual', {}).values():
                        result['completion_current'] = result['completion_current'] and digest(safe(root, evidence['file'])) == evidence['digest']
                except (OSError, ValueError, KeyError, TypeError):
                    result['completion_current'] = False
            return result, 0
        if args.command in ('pause', 'discard'):
            require(args.evidence.strip(), 'Evidence/reason required')
            state['review'] = state['verification'] = None
            if args.command == 'pause':
                state['state'] = 'paused'
                state['pause_reason'] = args.evidence
            else:
                state['state'] = 'discarded'
                state['closure'] = {'reason': args.evidence, 'notice': 'No files reverted; inspect existing changes before reuse'}
            write_json(path, state)
            return {'state': state['state']}, 0
    try:
        cfg = config(root)
    except (ValueError, OSError, KeyError, TypeError) as error:
        if args.command == 'status':
            return {'state': state['state'], 'approval_current': False, 'mechanically_ready': False, 'review_current': False, 'problems': [str(error)]}, 0
        raise
    if args.command == 'validate':
        return {'valid': True, 'documents': len(cfg['documents']), 'checks': len(cfg['checks'])}, 0
    if args.command == 'impact':
        return impact(root, cfg, args.path if args.path else changed(root, args.base)), 0
    path = state_path(root, args.change)
    if args.command == 'prepare':
        require(not path.exists(), 'Change already exists; retain its state and edit proposal in place')
        proposal = safe(root, args.proposal)
        require(proposal.is_file() and proposal.stat().st_size > 0, 'Missing/empty proposal')
        state = {'version': 2, 'state': 'proposed', 'proposal': relative(args.proposal), 'plan': relative(args.plan), 'approval': None, 'verification': None, 'review': None}
        package = plan_data(root, cfg, state)
        required = impact(root, cfg, list(package['expected']))['affected_documents']
        require(set(required) <= set(package['ids']), 'Plan must include affected consumers (draft or unchanged)')
        state['baseline'] = inventory(root, package['artifacts'])
        write_json(path, state)
        return {'change': args.change, 'state': 'proposed'}, 0
    state = read_json(path)
    if args.command == 'status':
        result = assess(root, cfg, state)
        result['state'] = state['state']
        if state['state'] == 'paused':
            result['mechanically_ready'] = result['review_current'] = False
        return result, 0
    require(args.command in ('verify', 'record-manual') or args.evidence.strip(), 'Evidence/reason required')
    if args.command == 'resume':
        require(state['state'] == 'paused', 'Change is not paused')
        state['state'] = 'approved' if approved(root, cfg, state) else 'proposed'
        state['resume_reason'] = args.evidence
        write_json(path, state)
        return {'state': state['state'], 'approval_current': approved(root, cfg, state)}, 0
    require(state['state'] != 'paused', 'Change paused; resume explicitly')
    if args.command == 'record-approval':
        package = plan_data(root, cfg, state)
        state['approval'] = {'binding': package['binding'], 'package': package, 'evidence': args.evidence}
        state['state'] = 'approved'
        state['verification'] = None
        state['review'] = None
        state['manual'] = {}
        write_json(path, state)
        return {'state': 'approval-recorded', 'limit': 'Caller supplied evidence; not authenticated human consent.'}, 0
    assessment = assess(root, cfg, state)
    if args.command == 'record-manual':
        require(assessment['mechanically_ready'], 'Run current structural/automated verification first')
        require(any(c['id'] == args.criterion and 'manual' in c for c in state['approval']['package']['criteria']), 'Criterion has no approved manual procedure')
        require(args.reviewer.strip(), 'Reviewer required')
        evidence = safe(root, args.evidence_file)
        require(evidence.is_file() and evidence.stat().st_size, 'Nonempty manual evidence file required')
        require(evidence != path, 'Evidence cannot be its own change record')
        state.setdefault('manual', {})[args.criterion] = {'reviewer': args.reviewer, 'result': args.result,
            'file': relative(args.evidence_file), 'digest': digest(evidence), 'snapshot': assessment['snapshot'], 'binding': state['approval']['binding']}
        state['review'] = None
        write_json(path, state)
        return {'recorded': True, 'result': args.result, 'limit': 'Caller-supplied review evidence, not authenticated human inspection'}, 0
    if args.command == 'record-review':
        require(assessment['mechanically_ready'], 'Run current checks and resolve plan mismatches before review')
        require(assessment['manual_complete'], 'Current passing manual evidence required for every manual criterion')
        state['review'] = {'snapshot': assessment['snapshot'], 'binding': state['approval']['binding'], 'evidence': args.evidence,
                           'criteria': [c['id'] for c in state['approval']['package']['criteria']]}
        write_json(path, state)
        return {'review_current': True, 'limit': 'Recorded reviewer assertion, not independent proof'}, 0
    if args.command == 'complete':
        require(assessment['review_current'], 'Current verification and alignment review required')
        state['state'] = 'completed'
        state['closure'] = {'snapshot': assessment['snapshot'], 'artifacts': state['approval']['package']['artifacts'],
                            'evidence': args.evidence, 'expected_documents': state['approval']['package']['expected'],
                            'criteria': assessment['criteria_results'], 'manual': state.get('manual', {}), 'coverage': state['approval']['package']['coverage'], 'review': state['review'],
                            'head': subprocess.run(['git', '-C', str(root), 'rev-parse', '--verify', 'HEAD'], capture_output=True, text=True).stdout.strip() or None}
        write_json(path, state)
        return {'state': 'completed', 'change_inputs_for_cleanup_review': state['closure']['artifacts']}, 0
    require(args.run, 'Review check commands, then pass --run to execute')
    require(assessment['approval_current'], 'Approval missing or approved inputs/context changed')
    require(not assessment['problems'], '; '.join(assessment['problems']))
    # Clear previous evidence before attempting execution, including interrupted runs.
    state['verification'] = None
    state['review'] = None
    write_json(path, state)
    package = state['approval']['package']
    before = snapshot(root, package['artifacts'])
    results = []
    for check in cfg['checks']:
        if check['name'] not in package['checks']:
            continue
        try:
            result = subprocess.run(check['argv'], cwd=root, capture_output=True,
                                    timeout=check.get('timeout', 300), shell=False)
            results.append({'name': check['name'], 'exit_code': result.returncode})
        except (OSError, subprocess.TimeoutExpired) as exc:
            results.append({'name': check['name'], 'exit_code': None, 'error': type(exc).__name__})
    after = snapshot(root, package['artifacts'])
    passed = all(r['exit_code'] == 0 for r in results) and before == after and approved(root, cfg, state)
    outcomes = {r['name']: r['exit_code'] == 0 for r in results}
    state['verification'] = {'passed': passed, 'snapshot': after, 'results': results, 'files_unchanged_during_checks': before == after,
                             'criteria': [{'id': c['id'], 'checks': c['checks'], 'passed': 'manual' not in c and all(outcomes.get(n, False) for n in c['checks'])} for c in package['criteria']],
                             'manual_pending': [c['id'] for c in package['criteria'] if 'manual' in c]}
    write_json(path, state)
    return state['verification'], 0 if passed else 1


if __name__ == '__main__':
    try:
        output, code = main()
    except (ValueError, OSError, KeyError, TypeError, RecursionError) as error:
        output, code = {'error': str(error)}, 1
    print(json.dumps(output, ensure_ascii=True, indent=2))
    sys.exit(code)
