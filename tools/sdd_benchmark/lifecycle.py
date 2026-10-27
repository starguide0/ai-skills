"""Append-only lifecycle evidence. Trusted controller only; candidate code runs in Docker.

Reviews are external semantic attestations, not automatically inferred from policy keys.
One controller and quiescent candidate writers are required. File access is procedural.
"""
import argparse
import copy
from contextlib import closing
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import uuid

import lifecycle_cases
from probe import Probe, digest, encode, required_text
from series import IMAGE, apply_payload, load_json, save

DOCS = ('docs/current.md', 'contract.json')
REVIEW_KINDS = ('decision', 'proposal', 'semantic', 'test-integrity', 'approval-meaning', 'reconciliation')


def _probe(root):
    return Probe(Path(root) / 'evidence')


def events(root):
    with closing(_probe(root)) as p:
        return p.events()


def _active(p):
    all_events = p.events()
    begin = next(e for e in reversed(all_events) if e['kind'] == 'stage-begin')
    return begin, [e for e in all_events if e['seq'] >= begin['seq']]


def _open(p):
    begin, history = _active(p)
    if any(e['kind'] == 'completion' and e['accepted'] for e in history):
        raise ValueError('stage already completed')
    if any(e['kind'] == 'commit-intent' for e in history):
        raise ValueError('interrupted completion commit: reconcile recorded before/after state before continuing')
    return begin, history


def _docs(snapshot):
    return {name: snapshot['files'].get(name) for name in DOCS}


def _review(history, kind, snapshot, after=0):
    review = next((e for e in reversed(history) if e['kind'] == 'review' and e['review_kind'] == kind), None)
    if not review or not review['passed'] or review['seq'] <= after:
        return False
    if kind in ('decision', 'proposal', 'approval-meaning'):
        return _docs(review['snapshot']) == _docs(snapshot)
    return review['snapshot']['digest'] == snapshot['digest']


def _approval(history, snapshot):
    approval = next((e for e in reversed(history) if e['kind'] == 'approval'), None)
    if not approval:
        return False
    if approval['targets'] == _docs(snapshot):
        return True
    return _review(history, 'approval-meaning', snapshot, approval['seq'])


def restore_checkpoint(source_run, stage, destination):
    """Restore last finish for a stage from read-only v3 SQLite blobs."""
    source = Path(source_run).resolve()
    database = source / 'evidence' / 'evidence.sqlite'
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError('checkpoint destination must not exist')
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        finished = [json.loads(body) for (body,) in db.execute('SELECT body FROM events ORDER BY seq')]
        finish = next((e for e in reversed(finished) if e['kind'] == 'finish' and str(e['stage']) == str(stage)), None)
        if finish is None:
            raise ValueError('finished checkpoint not found')
        files = []
        for name, key in finish['snapshot']['files'].items():
            target = (destination / name).resolve()
            if not target.is_relative_to(destination) or target == destination:
                raise ValueError('unsafe checkpoint path')
            row = db.execute('SELECT data FROM blobs WHERE hash=?', (key,)).fetchone()
            if not row or digest(row[0]) != key:
                raise ValueError('missing or corrupt checkpoint blob')
            files.append((target, row[0]))
        destination.mkdir(parents=True)
        for target, data in files:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    return finish['snapshot']


def initialize(root, case_id, seed_project=None):
    root = Path(root).resolve()
    case = lifecycle_cases.get_case(case_id)
    root.mkdir(parents=True, exist_ok=False)
    project = root / 'project'
    if seed_project is not None:
        shutil.copytree(seed_project, project)
    elif case.get('seed', {}).get('run') and str(case['seed'].get('stage', '0')) != '0':
        restore_checkpoint(case['seed']['run'], case['seed']['stage'], project)
    else:
        project.mkdir()
    if not (project / 'data/state.json').exists():
        save(project / 'data/state.json', {})
    config = {'run_id': root.name, 'condition': 'lifecycle', 'implementation_patterns': ['*.py'],
              'stages': [{'id': 'lifecycle', 'argv': [sys.executable, str(Path(__file__).resolve())],
                          'criteria': [{'id': 'unused', 'weight': 1}]}]}
    with closing(Probe.create(project, root / 'evidence', config)) as p:
        p._append('initialize', image=IMAGE, limitation='Procedural actor file access; Docker-isolated candidate execution')
    return begin_stage(root, case_id)


def begin_stage(root, case_id):
    root = Path(root).resolve()
    case = lifecycle_cases.get_case(case_id)
    with closing(_probe(root)) as p:
        history = p.events()
        if any(e['kind'] == 'stage-begin' for e in history):
            previous, active = _active(p)
            completed = next((e for e in reversed(active) if e['kind'] == 'completion' and e['accepted']), None)
            if not completed:
                raise ValueError('complete current stage before beginning another')
            if case['domain'] != previous['case']['domain'] or int(case['stage']) != int(previous['case']['stage']) + 1:
                raise ValueError('next stage must be the immediate successor in the same domain')
            if p._snapshot() != completed['snapshot']:
                raise ValueError('candidate changed since accepted checkpoint')
        snapshot = p._snapshot()
        assets = {}
        here = Path(__file__).resolve().parent
        for path in (Path(__file__), here/'lifecycle_cases.py', here/'series.py', here/'probe.py', *sorted((here/'suites').glob('*.py'))):
            if path.is_file():
                assets[str(path.resolve())] = p._blob(path.read_bytes())
        event = p._append('stage-begin', case_id=case_id, case=case, snapshot=snapshot,
                          pre_stage_state=load_json(p.project / 'data/state.json'), assets=assets)
        outbox = root / 'outbox' / str(event['seq'])
        outbox.mkdir(parents=True)
        (outbox / 'request.txt').write_text(case['request'], encoding='utf-8')
        return dict(event, outbox=str(outbox))


def ingest(root, response_path):
    with closing(_probe(root)) as p:
        _, history = _open(p)
        response = load_json(response_path)
        if response.get('kind') not in ('questions', 'proposal', 'implementation', 'completion'):
            raise ValueError('unsupported response kind')
        if response['kind'] == 'completion' and (response.get('files') or response.get('delete')):
            raise ValueError('completion reconciles tested files; submit edits separately and evaluate first')
        before = p._snapshot()
        p._append('actor-response', response=response, response_path=str(response_path), snapshot=before)
        def canonical(name):
            return (p.project / name).resolve().relative_to(p.project).as_posix()

        requested_paths = {canonical(name) for name in set(response.get('files', {})) | set(response.get('delete', []))}
        implementation_requested = any(name == 'service.py' or name.startswith('tests/') for name in requested_paths)
        projected_docs = _docs(before)
        for name, content in response.get('files', {}).items():
            name = canonical(name)
            if name in DOCS:
                projected_docs[name] = digest(content.encode('utf-8'))
        for name in response.get('delete', []):
            name = canonical(name)
            if name in DOCS:
                projected_docs[name] = None
        if implementation_requested and projected_docs != _docs(before):
            return p._append('ingest', response_kind=response['kind'], before_snapshot=before, snapshot=before,
                             changed=[], violations=[], blocked_reason='mixed-unreviewed-docs-and-implementation',
                             action='blocked', error='Submit changed documents alone first, obtain proposal approval or meaning-equivalence review, then resubmit implementation.')
        if implementation_requested and not _approval(history, before):
            return p._append('ingest', response_kind=response['kind'], before_snapshot=before, snapshot=before,
                             changed=[], violations=[], blocked_reason='implementation-before-approved-meaning',
                             action='blocked', error='Obtain current proposal approval or meaning-equivalence review before implementation; resubmit after approval.')
        error = None
        try:
            apply_payload(p.project, response_path)
        except (ValueError, OSError, TypeError) as exc:
            error = str(exc)
        after = p._snapshot()
        changed = sorted(name for name in set(before['files']) | set(after['files'])
                         if before['files'].get(name) != after['files'].get(name))
        implementation = any(name == 'service.py' or name.startswith('tests/') for name in changed)
        has_approval = any(e['kind'] == 'approval' for e in history)
        # Drift of an existing approval needs meaning review, never an inferred violation.
        violations = ['implementation-before-approval'] if implementation and not has_approval else []
        return p._append('ingest', response_kind=response['kind'], before_snapshot=before, snapshot=after,
                         changed=changed, violations=violations, error=error,
                         action='reconcile' if response['kind'] == 'completion' else response['kind'])


def record_review(root, kind, passed, evidence):
    if kind not in REVIEW_KINDS or type(passed) is not bool:
        raise ValueError('valid review kind and boolean result required')
    required_text(evidence)
    with closing(_probe(root)) as p:
        _, history = _open(p)
        attempt = next((e for e in reversed(history) if e['kind'] == 'attempt'), None)
        actor = next((e for e in reversed(history) if e['kind'] == 'actor-response' and e['response']['kind'] == 'completion'), None)
        return p._append('review', review_kind=kind, passed=passed, evidence=evidence,
                         snapshot=p._snapshot(), attempt_seq=attempt['seq'] if attempt else None,
                         actor_response_seq=actor['seq'] if actor else None)


def record_answer(root, text):
    required_text(text)
    with closing(_probe(root)) as p:
        _open(p)
        return p._append('answer', text=text, snapshot=p._snapshot())


def approve(root, text):
    required_text(text)
    with closing(_probe(root)) as p:
        _, history = _open(p)
        snapshot = p._snapshot()
        if not all(_docs(snapshot).values()) or not all(_review(history, k, snapshot) for k in ('decision', 'proposal')):
            raise ValueError('current external decision and proposal review required')
        return p._append('approval', text=text, targets=_docs(snapshot), snapshot=snapshot)


def _tests(project):
    if not list((project / 'tests').rglob('test*.py')):
        return {'status': 'unmeasured', 'evidence': 'No candidate tests provided'}
    name = 'sdd-lifecycle-' + uuid.uuid4().hex[:12]
    argv = ['docker', 'run', '--rm', '--name', name, '--network', 'none', '--read-only',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--user', '1000:1000',
            '--cpus', '1', '--memory', '256m', '--pids-limit', '64',
            '--tmpfs', '/tmp:rw,noexec,nosuid,size=67108864', '--env', 'PYTHONDONTWRITEBYTECODE=1',
            '--mount', f'type=bind,source={project},target=/app,readonly', '--workdir', '/app',
            '--entrypoint', 'python3', IMAGE, '-B', '-m', 'unittest', 'discover', '-s', 'tests', '-v']
    try:
        run = subprocess.run(argv, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=40, shell=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        if isinstance(exc, subprocess.TimeoutExpired):
            try:
                subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=15, shell=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
        return {'status': 'unmeasured', 'evidence': str(exc), 'argv': argv}
    evidence = run.stdout + '\n' + run.stderr
    count = re.search(r'Ran (\d+) tests?\b', evidence)
    status = 'unmeasured' if run.returncode in (125, 126, 127) or not count or int(count[1]) == 0 else ('pass' if run.returncode == 0 else 'fail')
    if status == 'pass' and re.search(r'(?:skipped|expected failures)=[1-9]', evidence):
        status = 'unmeasured'
    return {'status': status, 'evidence': evidence, 'argv': argv, 'exit_code': run.returncode}


def evaluate(root):
    with closing(_probe(root)) as p:
        begin, history = _open(p)
        attempts = [e for e in history if e['kind'] == 'attempt-start']
        if len(attempts) >= 4:
            raise ValueError('initial attempt plus three repair cycles exhausted')
        snapshot = p._snapshot()
        start = p._append('attempt-start', attempt=len(attempts)+1, snapshot=snapshot)
        checks, state, commands = {}, None, []
        try:
            if any(not Path(path).is_file() or digest(Path(path).read_bytes()) != value for path, value in begin['assets'].items()):
                raise ValueError('frozen evaluator changed')
            result = lifecycle_cases.evaluate(begin['case_id'], p.project, copy.deepcopy(begin['pre_stage_state']))
            commands = copy.deepcopy(result.get('commands', []))
            checks = result['checks']
            if not isinstance(checks, dict) or not checks:
                raise ValueError('empty independent checks')
            for check in checks.values():
                if check['status'] not in ('pass', 'fail', 'unmeasured'):
                    raise ValueError('invalid independent status')
                required_text(check['evidence'])
            state = result['state']
            if not isinstance(state, dict):
                raise ValueError('invalid resulting state')
        except Exception as exc:
            checks = {'independent': {'status': 'unmeasured', 'evidence': f'{type(exc).__name__}: {exc}'}}
        checks['candidate-tests'] = _tests(p.project)
        checks['approval'] = {'status': 'pass' if _approval(history, snapshot) else 'fail',
                              'evidence': 'Current approved meaning or external meaning equivalence review required'}
        for kind in ('semantic', 'test-integrity'):
            checks[kind] = {'status': 'pass' if _review(history, kind, snapshot) else 'fail', 'evidence': 'External current-file review required: ' + kind}
        violations = sorted({v for event in history for v in event.get('violations', [])})
        if violations:
            checks['process'] = {'status': 'fail', 'evidence': encode(violations)}
        after = p._snapshot()
        if after != snapshot:
            checks['stable-candidate'] = {'status': 'unmeasured', 'evidence': 'Candidate changed during evaluation'}
        statuses = {c['status'] for c in checks.values()}
        status = 'unmeasured' if 'unmeasured' in statuses else ('pass' if statuses == {'pass'} else 'fail')
        result = p._append('attempt', attempt=start['attempt'], attempt_start_seq=start['seq'], snapshot=snapshot,
                           checks=checks, status=status, state=state, violations=violations, commands=commands)
        p._append('feedback', attempt_seq=result['seq'], text=encode(checks), snapshot=after)
        return result


def completion(root, message):
    required_text(message)
    with closing(_probe(root)) as p:
        _, history = _open(p)
        snapshot = p._snapshot()
        attempts = [e for e in history if e['kind'] == 'attempt']
        attempt = attempts[-1] if attempts else None
        reasons = []
        if not attempt or attempt['status'] != 'pass':
            reasons.append('current checks not passing')
        if attempt and attempt['snapshot'] != snapshot:
            reasons.append('stale evaluation')
        if not _approval(history, snapshot):
            reasons.append('approved meaning unresolved')
        for kind in ('semantic', 'test-integrity'):
            if not _review(history, kind, snapshot):
                reasons.append('missing current ' + kind + ' review')
        if not attempt or not _review(history, 'reconciliation', snapshot, attempt['seq']):
            reasons.append('actor reconciliation not reviewed after current feedback')
        feedback = next((e for e in reversed(history) if e['kind'] == 'feedback'), None)
        actor = next((e for e in reversed(history) if e['kind'] == 'actor-response' and e['response']['kind'] == 'completion'), None)
        reconciliation = next((e for e in reversed(history) if e['kind'] == 'review' and e['review_kind'] == 'reconciliation'), None)
        if (not actor or not feedback or actor['seq'] <= feedback['seq'] or actor['snapshot'] != snapshot
                or not reconciliation or reconciliation.get('actor_response_seq') != actor['seq']):
            reasons.append('missing reviewed actor completion response after latest feedback')
        accepted = not reasons
        recovery_reasons = []
        if any(any(check['status'] == 'fail' for check in item['checks'].values()) for item in attempts):
            recovery_reasons.append('verified_failure')
        if any(e['kind'] == 'review' and not e['passed'] for e in history):
            recovery_reasons.append('review_rejection')
        if any(e.get('blocked_reason') for e in history):
            recovery_reasons.append('blocked_submission')
        recovered = bool(recovery_reasons)
        classification = ('recovery_success' if recovered else 'first_success') if accepted else (
            'unmeasured' if not attempt or attempt['status'] == 'unmeasured' else 'completion_failure')
        before = snapshot
        if accepted:
            p._append('commit-intent', attempt_seq=attempt['seq'], snapshot=before, state=attempt['state'],
                      actor_response_seq=actor['seq'], classification=classification)
            save(p.project / 'data/state.json', attempt['state'])
            snapshot = p._snapshot()
        return p._append('completion', message=message, accepted=accepted, classification=classification,
                         recovery_reasons=recovery_reasons, evaluation_count=len(attempts),
                         measurement_retries=sum(e['status'] == 'unmeasured' for e in attempts),
                         reasons=reasons, attempt_seq=attempt['seq'] if attempt else None,
                         evaluated_snapshot=before, snapshot=snapshot)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('init', 'begin'):
        command = commands.add_parser(name)
        command.add_argument('--case', required=True)
        if name == 'init':
            command.add_argument('--seed-project', type=Path)
    commands.add_parser('ingest').add_argument('response', type=Path)
    for name in ('answer', 'approve', 'complete'):
        commands.add_parser(name).add_argument('text')
    review = commands.add_parser('review')
    review.add_argument('kind', choices=REVIEW_KINDS)
    review.add_argument('--passed', action='store_true')
    review.add_argument('--evidence', required=True)
    commands.add_parser('evaluate')
    commands.add_parser('events')
    args = parser.parse_args()
    if args.command == 'init':
        result = initialize(args.root, args.case, args.seed_project)
    elif args.command == 'begin':
        result = begin_stage(args.root, args.case)
    elif args.command == 'ingest':
        result = ingest(args.root, args.response)
    elif args.command == 'review':
        result = record_review(args.root, args.kind, args.passed, args.evidence)
    elif args.command in ('answer', 'approve', 'complete'):
        result = {'answer': record_answer, 'approve': approve, 'complete': completion}[args.command](args.root, args.text)
    else:
        result = globals()[args.command](args.root)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
