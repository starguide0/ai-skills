"""Controller-side observations for sequential SDD benchmarks (Python 3.10+).

This is not a sandbox, agent transport, semantic judge or approval authenticator.
Use one trusted controller per evidence store and quiesce writers at snapshots.
"""
import argparse
from contextlib import closing
import fnmatch
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import sqlite3
import subprocess
import time


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def required_text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('nonempty text required')
    return value


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key: ' + key)
        result[key] = value
    return result


class Probe:
    @classmethod
    def create(cls, project, store, config):
        project, store = Path(project).resolve(), Path(store).resolve()
        if not project.is_dir() or store == project or store.is_relative_to(project) or project.is_relative_to(store):
            raise ValueError('project and evidence store must be separate trees')
        config = json.loads(encode(config))
        required_text(config['run_id'])
        required_text(config['condition'])
        if not config.get('implementation_patterns') or not all(isinstance(p, str) and p for p in config['implementation_patterns']):
            raise ValueError('implementation patterns required')
        stages = config.get('stages', [])
        if not stages or len({s['id'] for s in stages}) != len(stages):
            raise ValueError('unique ordered stages required')
        for stage in stages:
            required_text(stage['id'])
            argv = stage['argv']
            if not isinstance(argv, list) or len(argv) < 2 or not all(isinstance(a, str) and a for a in argv):
                raise ValueError('evaluator command must include executable and script')
            # A file-backed evaluator makes its entry point observable and replayable.
            script = Path(argv[1]).resolve()
            if not Path(argv[0]).is_absolute() or not script.is_file() or script.is_relative_to(project):
                raise ValueError('absolute executable and external evaluator script required')
            argv[1] = str(script)
            timeout = stage.get('timeout', 60)
            if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
                raise ValueError('positive finite timeout required')
            criteria = stage['criteria']
            if not criteria or len({c['id'] for c in criteria}) != len(criteria):
                raise ValueError('unique criteria required')
            for criterion in criteria:
                required_text(criterion['id'])
                weight = criterion['weight']
                if type(weight) not in (int, float) or not math.isfinite(weight) or weight <= 0:
                    raise ValueError('positive finite weight required')
                if type(criterion.get('critical', False)) is not bool:
                    raise ValueError('critical must be boolean')
        if store.exists():
            raise ValueError('evidence store already exists')
        store.mkdir(parents=True)
        with closing(sqlite3.connect(store / 'evidence.sqlite')) as db, db:
            db.executescript('CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);'
                             'CREATE TABLE events (seq INTEGER PRIMARY KEY, body TEXT NOT NULL);'
                             'CREATE TABLE blobs (hash TEXT PRIMARY KEY, data BLOB NOT NULL);')
            db.execute('INSERT INTO metadata VALUES (?, ?)', ('config', encode(config)))
            db.execute('INSERT INTO metadata VALUES (?, ?)', ('project', str(project)))
        return cls(store)

    def __init__(self, store):
        self.store = Path(store).resolve()
        path = self.store / 'evidence.sqlite'
        self.db = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)
        meta = dict(self.db.execute('SELECT key,value FROM metadata'))
        self.config = json.loads(meta['config'])
        self.project = Path(meta['project'])

    def close(self):
        self.db.close()

    def events(self):
        return [dict(json.loads(body), seq=seq) for seq, body in self.db.execute('SELECT seq,body FROM events ORDER BY seq')]

    def _append(self, kind, **data):
        event = dict(kind=kind, time_ns=time.time_ns(), **data)
        with self.db:
            cursor = self.db.execute('INSERT INTO events(body) VALUES (?)', (encode(event),))
        return dict(event, seq=cursor.lastrowid)

    def _blob(self, data):
        key = digest(data)
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO blobs VALUES (?, ?)', (key, data))
        return key

    def _scan(self):
        if not self.project.is_dir():
            raise ValueError('candidate project directory is missing')
        manifest = {}
        for path in sorted(self.project.rglob('*')):
            relative = path.relative_to(self.project)
            if any(part in ('.git', '__pycache__') for part in relative.parts):
                continue
            if path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()):
                raise ValueError('linked candidate paths are not supported')
            if path.is_dir():
                continue
            if not path.is_file() or not path.resolve().is_relative_to(self.project):
                raise ValueError('unsupported candidate file')
            manifest[relative.as_posix()] = self._blob(path.read_bytes())
        return manifest

    def _snapshot(self):
        manifest = self._scan()
        if manifest != self._scan():
            raise ValueError('candidate changed during snapshot; quiesce writers and retry')
        return {'digest':digest(encode(manifest).encode()), 'files':manifest}

    def _evaluator_files(self):
        paths = {s['argv'][1] for s in self.config['stages']}
        paths.update(p for s in self.config['stages'] for p in s.get('evaluator_files', []))
        result = {}
        for name in sorted(paths):
            path = Path(name).resolve()
            if path.is_relative_to(self.project) or not path.is_file():
                raise ValueError('evaluator inputs must be external files')
            result[str(path)] = self._blob(path.read_bytes())
        return result

    def _active(self):
        events = self.events()
        begins = [e for e in events if e['kind'] == 'begin']
        if not begins:
            raise ValueError('begin a stage first')
        begin = begins[-1]
        current = [e for e in events if e['seq'] >= begin['seq']]
        if any(e['kind'] == 'finish' for e in current):
            raise ValueError('stage is already closed')
        return begin, current

    def begin(self, stage, request):
        required_text(request)
        events = self.events()
        finished = [e for e in events if e['kind'] == 'finish']
        begun = [e for e in events if e['kind'] == 'begin']
        index = len(finished)
        if len(begun) != index or index >= len(self.config['stages']) or self.config['stages'][index]['id'] != stage:
            raise ValueError('stages must begin and close in configured order')
        snapshot = self._snapshot()
        if finished and finished[-1]['snapshot']['digest'] != snapshot['digest']:
            raise ValueError('candidate changed between stages')
        evaluators = self._evaluator_files()
        if begun and evaluators != begun[0]['evaluators']:
            raise ValueError('frozen evaluator inputs changed')
        return self._append('begin', stage=stage, request=request, snapshot=snapshot, evaluators=evaluators)

    def _capture(self, boundary):
        begin, events = self._active()
        try:
            snapshot = self._snapshot()
        except (OSError, ValueError) as exc:
            self._append('observation-error', stage=begin['stage'], boundary=boundary, error=str(exc))
            raise
        previous = next(e['snapshot'] for e in reversed(events) if 'snapshot' in e)
        changed = sorted(p for p in set(previous['files']) | set(snapshot['files']) if previous['files'].get(p) != snapshot['files'].get(p))
        approval = next((e for e in reversed(events) if e['kind'] == 'approval'), None)
        valid = approval and all(snapshot['files'].get(p) == h for p, h in approval['targets'].items())
        implementation = [p for p in changed if any(fnmatch.fnmatchcase(p, pat) for pat in self.config['implementation_patterns'])]
        violations = ['implementation-before-approval'] if implementation and not valid else []
        observations = [e for e in events if e['kind'] == 'observation' and e['boundary'] in ('before-tool', 'after-tool')]
        inside_tool = observations and observations[-1]['boundary'] == 'before-tool'
        issues = ['change-outside-tool-observation'] if changed and not (inside_tool and boundary == 'after-tool') else []
        return self._append('observation', stage=begin['stage'], boundary=boundary, snapshot=snapshot,
                            changed=changed, implementation_changed=implementation, violations=violations, issues=issues)

    def observe(self, boundary):
        if boundary not in ('before-tool', 'after-tool', 'checkpoint'):
            raise ValueError('unsupported observation boundary')
        return self._capture(boundary)

    def run_tool(self, argv, timeout=60):
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
            raise ValueError('nonempty argv required')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('positive finite timeout required')
        before = self.observe('before-tool')
        started = time.monotonic()
        code, output, errors, failure = None, '', '', None
        try:
            result = subprocess.run(argv, cwd=self.project, shell=False, timeout=timeout,
                                    capture_output=True, text=True, encoding='utf-8', errors='replace')
            code, output, errors = result.returncode, result.stdout, result.stderr
        except subprocess.TimeoutExpired as exc:
            failure = 'timeout'
            output = exc.stdout.decode('utf-8', errors='replace') if isinstance(exc.stdout, bytes) else (exc.stdout or '')
            errors = exc.stderr.decode('utf-8', errors='replace') if isinstance(exc.stderr, bytes) else (exc.stderr or '')
        except OSError as exc:
            failure = str(exc)
        event = self._append('tool-result', stage=before['stage'], argv=argv, exit_code=code,
                             stdout=output, stderr=errors, error=failure, duration_seconds=time.monotonic()-started,
                             observation_source='runner-subprocess')
        self.observe('after-tool')
        return event

    def message(self, role, text, reference):
        if role not in ('question', 'answer', 'completion', 'feedback'):
            raise ValueError('unsupported message role')
        required_text(text)
        required_text(reference)
        observed = self._capture('message')
        return self._append('message', stage=observed['stage'], role=role, text=text, reference=reference,
                            snapshot=observed['snapshot'])

    def approve(self, paths, reference, text):
        required_text(reference)
        required_text(text)
        if not paths or len(set(paths)) != len(paths):
            raise ValueError('unique approval target files required')
        observed = self._capture('before-approval')
        targets = {}
        for path in paths:
            if not isinstance(path, str) or PurePosixPath(path).as_posix() != path or path not in observed['snapshot']['files']:
                raise ValueError('approval target must be an existing project-relative file')
            targets[path] = observed['snapshot']['files'][path]
        return self._append('approval', stage=observed['stage'], reference=reference, text=text, targets=targets)

    def evaluate(self):
        observed = self._capture('evaluation')
        begin, events = self._active()
        stage = next(s for s in self.config['stages'] if s['id'] == begin['stage'])
        issues = sorted({v for e in events if e['kind'] == 'observation' for v in e.get('issues', [])})
        if any(e['kind'] == 'observation-error' for e in events):
            issues.append('observation-error')
        violations = sorted({v for e in events for v in e.get('violations', [])})
        approval = next((e for e in reversed(events) if e['kind'] == 'approval'), None)
        if not approval:
            violations.append('missing-approval')
        elif any(observed['snapshot']['files'].get(p) != h for p, h in approval['targets'].items()):
            violations.append('approval-target-changed')
        depth, pairs = 0, 0
        for event in events:
            boundary = event.get('boundary')
            if boundary == 'before-tool':
                if depth:
                    issues.append('nested-tool-observation')
                depth += 1
            elif boundary == 'after-tool':
                if depth != 1:
                    issues.append('unmatched-tool-observation')
                else:
                    pairs += 1
                depth = 0
        if depth or not pairs:
            issues.append('missing-tool-observation')
        completions = [e for e in events if e.get('role') == 'completion']
        if not completions or completions[-1]['snapshot']['digest'] != observed['snapshot']['digest']:
            issues.append('missing-or-stale-completion')
        attempts = [e for e in events if e['kind'] == 'evaluation-start']
        phase = 'revision' if attempts or any(e.get('role') == 'feedback' for e in events) else 'initial'
        attempt_start = self._append('evaluation-start', stage=begin['stage'], attempt=len(attempts)+1,
                                     phase=phase, snapshot=observed['snapshot'])
        output, errors, code, results = '', '', None, {}
        started = time.monotonic()
        try:
            if self._evaluator_files() != begin['evaluators']:
                raise ValueError('frozen evaluator inputs changed')
            context_path = self.store / f'evaluation-context-{observed["seq"]}.json'
            context = encode({'stage':stage, 'events':events, 'snapshot':observed['snapshot']})
            with context_path.open('x', encoding='utf-8') as stream:
                stream.write(context)
            self._blob(context.encode('utf-8'))
            # Evaluation commands are trusted controller code, not candidate commands.
            completed = subprocess.run(stage['argv'] + [str(self.project), begin['stage'], str(context_path)],
                                       cwd=self.store, capture_output=True, text=True, encoding='utf-8',
                                       errors='replace', timeout=stage.get('timeout', 60), shell=False)
            output, errors, code = completed.stdout, completed.stderr, completed.returncode
            if code != 0:
                raise ValueError('evaluator exited unsuccessfully')
            payload = json.loads(output, object_pairs_hook=unique_object)
            candidate_results = payload['results']
            if not isinstance(candidate_results, dict) or set(candidate_results) != {c['id'] for c in stage['criteria']}:
                raise ValueError('evaluator criterion coverage mismatch')
            for result in candidate_results.values():
                if not isinstance(result, dict) or result.get('status') not in ('pass', 'fail', 'unmeasured'):
                    raise ValueError('invalid criterion status')
                required_text(result['evidence'])
            results = candidate_results
            if any(r['status'] == 'unmeasured' for r in results.values()):
                issues.append('criterion-unmeasured')
        except subprocess.TimeoutExpired as exc:
            output = (exc.stdout or b'').decode('utf-8', errors='replace') if isinstance(exc.stdout, bytes) else (exc.stdout or '')
            errors = (exc.stderr or b'').decode('utf-8', errors='replace') if isinstance(exc.stderr, bytes) else (exc.stderr or '')
            issues.append('evaluator-timeout')
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            issues.append(str(exc))
        after = None
        try:
            after = self._snapshot()
            if after['digest'] != observed['snapshot']['digest']:
                issues.append('candidate-changed-during-evaluation')
            if self._evaluator_files() != begin['evaluators']:
                issues.append('evaluator-changed-during-evaluation')
        except (OSError, ValueError) as exc:
            issues.append('post-evaluation-observation-error: ' + str(exc))
        total = sum(c['weight'] for c in stage['criteria'])
        score = None if issues else round(100 * sum(c['weight'] for c in stage['criteria'] if results[c['id']]['status'] == 'pass') / total, 2)
        critical = [c['id'] for c in stage['criteria'] if c.get('critical') and results.get(c['id'], {}).get('status') == 'fail']
        status = 'unmeasured' if issues else ('fail' if violations or any(r['status'] != 'pass' for r in results.values()) else 'pass')
        return self._append('assessment', stage=begin['stage'], attempt=len(attempts)+1,
                            phase=phase, evaluation_start_seq=attempt_start['seq'],
                            snapshot=observed['snapshot'], after_snapshot=after, status=status, score=score,
                            violations=violations, critical_failures=critical, issues=issues, results=results,
                            stdout=output, stderr=errors, exit_code=code, duration_seconds=time.monotonic()-started)

    def finish(self):
        begin, events = self._active()
        assessment = next((e for e in reversed(events) if e['kind'] == 'assessment'), None)
        snapshot = self._snapshot()
        if not assessment or events[-1]['seq'] != assessment['seq'] or snapshot['digest'] != assessment['snapshot']['digest']:
            raise ValueError('close only the latest assessed unchanged candidate')
        # Failed stages may continue for diagnosis; their failure is never cleared.
        return self._append('finish', stage=begin['stage'], assessment_seq=assessment['seq'], snapshot=snapshot)

    def report(self):
        events = self.events()
        assessments = [e for e in events if e['kind'] == 'assessment']
        initial = [e for e in assessments if e['phase'] == 'initial']
        finished = [e for e in events if e['kind'] == 'finish']
        recorded = {e['evaluation_start_seq'] for e in assessments}
        interrupted = [e for e in events if e['kind'] == 'evaluation-start' and e['seq'] not in recorded]
        return {'run_id':self.config['run_id'], 'condition':self.config['condition'],
                'config_digest':digest(encode(self.config).encode()), 'assessments':assessments,
                'snapshots':sorted({e['snapshot']['digest'] for e in events if 'snapshot' in e}),
                'completed_stages':len(finished), 'planned_stages':len(self.config['stages']),
                'interrupted_evaluations':interrupted,
                'initial_full_success':len(initial) == len(self.config['stages']) and len(finished) == len(initial) and all(e['status'] == 'pass' for e in initial),
                'observation_scope':'controller-supplied tool boundaries; no OS isolation or semantic attestation'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--store', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init')
    init.add_argument('--project', required=True)
    init.add_argument('--config', required=True)
    begin = commands.add_parser('begin')
    begin.add_argument('--stage', required=True)
    begin.add_argument('--request-file', required=True)
    observe = commands.add_parser('observe')
    observe.add_argument('--boundary', choices=['before-tool','after-tool','checkpoint'], required=True)
    message = commands.add_parser('message')
    message.add_argument('--role', required=True)
    message.add_argument('--text-file', required=True)
    message.add_argument('--reference', required=True)
    approval = commands.add_parser('approve')
    approval.add_argument('--target', action='append', required=True)
    approval.add_argument('--text-file', required=True)
    approval.add_argument('--reference', required=True)
    run = commands.add_parser('run-tool')
    run.add_argument('--timeout', type=float, default=60)
    run.add_argument('argv', nargs=argparse.REMAINDER)
    for name in ('evaluate', 'finish', 'report', 'events'):
        commands.add_parser(name)
    args = parser.parse_args()
    probe = None
    try:
        if args.command == 'init':
            probe = Probe.create(args.project, args.store, json.loads(Path(args.config).read_text(encoding='utf-8')))
            result = {'status':'created'}
        else:
            probe = Probe(args.store)
            if args.command == 'begin':
                result = probe.begin(args.stage, Path(args.request_file).read_text(encoding='utf-8'))
            elif args.command == 'observe':
                result = probe.observe(args.boundary)
            elif args.command == 'message':
                result = probe.message(args.role, Path(args.text_file).read_text(encoding='utf-8'), args.reference)
            elif args.command == 'approve':
                result = probe.approve(args.target, args.reference, Path(args.text_file).read_text(encoding='utf-8'))
            elif args.command == 'run-tool':
                argv = args.argv[1:] if args.argv[:1] == ['--'] else args.argv
                result = probe.run_tool(argv, args.timeout)
            else:
                result = getattr(probe, args.command)()
        print(encode(result))
        if args.command == 'run-tool':
            return 2 if result['error'] or result['exit_code'] != 0 else 0
        return 2 if args.command == 'evaluate' and result['status'] != 'pass' else 0
    except (ValueError, OSError, sqlite3.Error, KeyError) as exc:
        print(encode({'status':'error', 'error':str(exc)}))
        return 1
    finally:
        if probe is not None:
            probe.close()


if __name__ == '__main__':
    raise SystemExit(main())
