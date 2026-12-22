"""Run a cumulative benchmark with external scenario, evaluator and AI commands."""
import argparse
from contextlib import closing
import fnmatch
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from probe import Probe, digest, unique_object


HERE = Path(__file__).resolve().parent
SDD_SCRIPTS = HERE.parents[1] / 'skills/spec-guided-development/scripts'
sys.path.insert(0, str(SDD_SCRIPTS))
import process_runner


def decode(data):
    def invalid(value):
        raise ValueError('Non-finite JSON value: ' + value)
    return json.loads(data, object_pairs_hook=unique_object, parse_constant=invalid)


def read_json(path):
    return decode(Path(path).read_text(encoding='utf-8-sig'))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def _check_schema(value, schema, path):
    """Validate only the keywords used by the six bundled benchmark schemas."""
    supported = {'$schema', 'type', 'const', 'enum', 'oneOf', 'anyOf', 'properties', 'required',
                 'additionalProperties', 'items', 'minItems', 'minimum', 'maximum', 'exclusiveMinimum',
                 'minLength', 'pattern'}
    if schema.keys() - supported:
        raise RuntimeError(f'Unsupported benchmark schema keywords: {schema.keys() - supported}')

    def check(ok, reason):
        if not ok:
            raise ValueError(f'{path}: {reason}')

    for keyword in ('oneOf', 'anyOf'):
        if keyword in schema:
            matches = 0
            for branch in schema[keyword]:
                try:
                    _check_schema(value, branch, path)
                except ValueError:
                    continue
                matches += 1
            check(matches == 1 if keyword == 'oneOf' else matches > 0, 'failed ' + keyword)
    numeric = type(value) in (float, int)
    if 'type' in schema:
        types = {'string': str, 'object': dict, 'array': list, 'boolean': bool, 'null': type(None)}
        kind = schema['type']
        if kind == 'number':
            check(numeric, 'expected number')
        elif kind == 'integer':
            check(numeric and (type(value) is int or value.is_integer()), 'expected integer')
        else:
            check(type(value) is types[kind], 'expected ' + kind)
    if 'const' in schema:
        check(value == schema['const'] and isinstance(value, bool) == isinstance(schema['const'], bool),
              'unexpected constant')
    if 'enum' in schema:
        check(value in schema['enum'], 'outside enum')
    if isinstance(value, dict):
        check(set(schema.get('required', [])) <= value.keys(), 'missing required fields')
        for key, child in value.items():
            rule = schema.get('properties', {}).get(key, schema.get('additionalProperties', True))
            check(rule is not False, 'unexpected field ' + key)
            if isinstance(rule, dict):
                _check_schema(child, rule, path + '.' + key)
    elif isinstance(value, list):
        check(len(value) >= schema.get('minItems', 0), 'too few items')
        if 'items' in schema:
            for i, item in enumerate(value):
                _check_schema(item, schema['items'], f'{path}[{i}]')
    elif isinstance(value, str):
        check(len(value) >= schema.get('minLength', 0), 'too short')
        if 'pattern' in schema:
            check(re.search(schema['pattern'], value), 'invalid format')
    elif numeric:
        check(schema.get('minimum', value) <= value <= schema.get('maximum', value), 'out of range')
        if 'exclusiveMinimum' in schema:
            check(value > schema['exclusiveMinimum'], 'below exclusive minimum')


def validate(value, kind):
    schema = read_json(HERE / 'schemas' / (kind + '.schema.json'))
    _check_schema(value, schema, kind + ' $')
    return value


def load(path, kind):
    return validate(read_json(path), kind)


def command(config, base, evidence):
    def expand(value):
        for token, path in (('@manifest/', base), ('@benchmark/', HERE), ('@evidence/', evidence)):
            if value.startswith(token):
                return str(path / value[len(token):])
        return sys.executable if value == '@python' else value

    argv = [expand(value) for value in config['argv']]
    executable = shutil.which(argv[0])
    if not executable or Path(executable).suffix.lower() in ('.bat', '.cmd', '.ps1'):
        raise ValueError('Use a native executable or an explicit script interpreter: ' + argv[0])
    argv[0] = str(Path(executable).resolve())
    deps = [str(Path(expand(path)).resolve(strict=True)) for path in config.get('files', [])]
    return argv, deps


def file_target(project, name):
    parts = name.split('/')
    if any(not re.fullmatch(r'[\w.-]+', part) or part.endswith('.') or part in ('.', '..')
           or re.fullmatch(r'CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]', part.split('.')[0], re.I)
           or part.casefold() == '.git' for part in parts):
        raise ValueError('Unsafe project file: ' + name)
    path = project.joinpath(*parts)
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise ValueError('Unsafe project file: ' + name)
    return path


def matches(name, patterns):
    return any(fnmatch.fnmatchcase(name.casefold(), pattern.casefold()) for pattern in patterns)


def apply_files(probe, files, allowed):
    project = probe.project
    existing = {name.casefold(): name for name in probe._snapshot()['files']}
    seen = set()
    targets = []
    for name, body in files.items():
        key = name.casefold()
        if key in seen or (key in existing and name != existing[key]) or not allowed(name):
            raise ValueError('File outside allowed scope or duplicate path: ' + name)
        seen.add(key)
        target = file_target(project, name)
        if any(p.exists() and not p.is_dir() for p in target.parents if p != project):
            raise ValueError('File has a parent that is not a directory: ' + name)
        targets.append((target, body.encode('utf-8'), target.read_bytes() if target.exists() else None))
    if any(path in other.parents for path, _, _ in targets for other, _, _ in targets):
        raise ValueError('Submitted file is also a parent directory')
    probe.observe('before-tool')
    touched = []
    try:
        for target, body, previous in targets:
            target.parent.mkdir(parents=True, exist_ok=True)
            touched.append((target, previous))
            target.write_bytes(body)
    except OSError:
        for target, previous in reversed(touched):
            if previous is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(previous)
        raise
    finally:
        probe.observe('after-tool')


def context_files(probe):
    files = {}
    size = 0
    for name in probe._snapshot()['files']:
        raw = (probe.project / name).read_bytes()
        try:
            body = raw.decode('utf-8')
        except UnicodeDecodeError:
            continue
        if '\x00' in body:
            continue
        size += len(raw)
        if size > 256_000:
            raise ValueError('Public source exceeds the v1 adapter input limit (256000 bytes)')
        files[name] = body
    return files


class Run:
    def __init__(self, probe, scenario, private, adapter, root, argv, frozen):
        self.probe, self.scenario, self.private, self.adapter = probe, scenario, private, adapter
        self.root, self.argv, self.frozen = root, argv, frozen
        self.calls = []

    def check_frozen(self):
        for path, expected in self.frozen.items():
            if not Path(path).is_file() or digest(Path(path).read_bytes()) != expected:
                raise ValueError('Frozen benchmark input changed: ' + path)

    def ask(self, stage, phase, answers, feedback, approval):
        self.check_frozen()
        request = validate({'version': 1, 'scenario': self.scenario['id'], 'stage': stage['id'], 'phase': phase,
            'request': stage['request'], 'files': context_files(self.probe), 'spec_paths': self.scenario['spec_paths'],
            'implementation_patterns': self.scenario['implementation_patterns'], 'answers': answers,
            'feedback': feedback, 'approval': approval}, 'request')
        before = self.probe._snapshot()['digest']
        started = time.monotonic()
        log = {'stage': stage['id'], 'phase': phase, 'status': 'started'}
        self.calls.append(log)
        save(self.root / 'calls.json', self.calls)
        try:
            result = process_runner.run(self.argv, input=json.dumps(request, ensure_ascii=True), cwd=self.root / 'actor',
                text=True, encoding='utf-8', errors='replace', capture_output=True, timeout=self.adapter['timeout'])
            log.update(exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr)
            if result.returncode:
                raise ValueError(f"Adapter exited {result.returncode}: {(result.stderr or result.stdout)[-1000:]}")
            response = validate(decode(result.stdout), 'response')
            self.check_frozen()
            if self.probe._snapshot()['digest'] != before:
                raise ValueError('Adapter modified the project outside a submitted batch')
            log['status'] = 'returned'
            if 'usage' in response:
                log['usage'] = response['usage']
            return response
        finally:
            log['seconds'] = round(time.monotonic() - started, 3)
            if log['status'] == 'started':
                log['status'] = 'failed'
            save(self.root / 'calls.json', self.calls)

    def stage(self, stage, private):
        ident = stage['id']
        self.probe.begin(ident, stage['request'])
        answers = []
        while True:
            proposal = self.ask(stage, 'propose', answers, '', None)
            if proposal['kind'] != 'question':
                break
            question = proposal['message']
            self.probe.message('question', question, 'adapter-question')
            if (not private.get('answer', '').strip() or len(answers) >= self.scenario.get('max_questions', 1)
                    or any(item['question'] == question for item in answers)):
                raise ValueError('No applicable scripted answer or question limit reached')
            answers.append({'question': question, 'answer': private['answer']})
            self.probe.message('answer', private['answer'], 'scripted-scenario-answer')
        if proposal['kind'] != 'proposal':
            raise ValueError('Proposal must precede implementation')
        paths = self.scenario['spec_paths']
        apply_files(self.probe, proposal['files'], lambda name: name in paths)
        approval = self.probe.approve(paths, 'simulated:' + ident, proposal['message'])['targets']
        self.probe._append('proposal-review', stage=ident, accepted=True, authority='simulated-shape-only')
        feedback = ''
        for attempt in range(self.scenario['max_retries'] + 1):
            result = self.ask(stage, 'implement', answers, feedback, approval)
            if result['kind'] != 'implementation':
                raise ValueError('Implementation must preserve the approved specification; unresolved decisions stop')
            apply_files(self.probe, result['files'], lambda name: matches(name, self.scenario['implementation_patterns']))
            self.probe.message('completion', result['message'], f'adapter-submission-{attempt + 1}')
            assessment = self.probe.evaluate()
            self.check_frozen()
            if assessment['status'] != 'unmeasured':
                payload = validate(decode(assessment['stdout']), 'result')
            if assessment['status'] == 'pass':
                self.probe.finish()
                if 'carry' in payload:
                    save(self.root / 'evidence/carry.json', payload['carry'])
                return True
            if assessment['status'] != 'fail' or assessment['violations'] or attempt == self.scenario['max_retries']:
                return False
            feedback = 'Independent evaluation failed. Recheck the implementation against the request and approved specification.'
            self.probe.message('feedback', feedback, 'public-retry-notice')
        return False


def run(scenario_path, evaluation_path, adapter_path, root):
    scenario_path, evaluation_path, adapter_path, root = (Path(p).resolve() for p in (scenario_path, evaluation_path, adapter_path, root))
    scenario, private, adapter = (load(p, kind) for p, kind in zip((scenario_path, evaluation_path, adapter_path), ('scenario', 'evaluation', 'adapter')))
    ids = [stage['id'] for stage in scenario['stages']]
    if len(set(ids)) != len(ids) or ids != [stage['id'] for stage in private['stages']]:
        raise ValueError('Scenario and evaluator must have the same unique ordered stage IDs')
    paths = scenario['spec_paths']
    if len(set(name.casefold() for name in paths)) != len(paths) or any(matches(name, scenario['implementation_patterns']) for name in paths):
        raise ValueError('Specification paths must be unique and outside implementation scope')
    evidence = root / 'evidence'
    argv, deps = command(adapter, adapter_path.parent, evidence)
    assets = [scenario_path, evaluation_path, adapter_path, *map(Path, deps),
              Path(__file__), HERE / 'probe.py', SDD_SCRIPTS / 'process_runner.py', *HERE.glob('schemas/*.json')]
    assets += [Path(arg) for arg in argv[1:] if Path(arg).is_absolute() and Path(arg).is_file()]
    stages = []
    for stage in private['stages']:
        evaluator, deps = command(stage, evaluation_path.parent, evidence)
        assets.extend([Path(evaluator[1]), *map(Path, deps)])
        stages.append({'id': stage['id'], 'argv': [sys.executable, str(Path(__file__).resolve()), '_evaluate',
                       str(stage['timeout']), *evaluator], 'timeout': stage['timeout'] + 15,
                       'criteria': stage['criteria'], 'evaluator_files': [evaluator[1], *deps]})
    seed = (scenario_path.parent / scenario['seed']).resolve(strict=True) if 'seed' in scenario else None
    if seed and (not seed.is_dir() or seed in root.parents or any(p.resolve().is_relative_to(seed) for p in assets)):
        raise ValueError('Seed must be a separate public tree without benchmark inputs')
    frozen = {str(path.resolve(strict=True)): digest(path.read_bytes()) for path in assets}
    root.mkdir(parents=True, exist_ok=False)
    (root / 'actor').mkdir()
    project = root / 'project'
    if seed:
        shutil.copytree(seed, project, symlinks=True)
    else:
        project.mkdir()
    for name in paths:
        file_target(project, name)
    save(root / 'freeze.json', frozen)
    config = {'run_id': root.name, 'condition': adapter['id'], 'implementation_patterns': scenario['implementation_patterns'], 'stages': stages}
    with closing(Probe.create(project, evidence, config)) as probe:
        runner = Run(probe, scenario, private, adapter, root, argv, frozen)
        status, error = 'completed', None
        for stage, criteria in zip(scenario['stages'], private['stages']):
            try:
                if runner.stage(stage, criteria):
                    continue
                status = 'stopped'
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                status, error = 'stopped', str(exc)
            break
        report = {**probe.report(), 'status': status, 'error': error, 'scenario': scenario['id'], 'adapter': adapter['id'],
                  'approval_mode': 'simulated-path-and-content-binding', 'adapter_calls': len(runner.calls)}
        save(root / 'report.json', report)
        return report


def main():
    if sys.argv[1:2] == ['_evaluate']:
        try:
            completed = process_runner.run(sys.argv[3:], capture_output=True, text=True, encoding='utf-8',
                                           errors='replace', timeout=int(sys.argv[2]))
            if completed.returncode:
                raise ValueError(f'Evaluator exited {completed.returncode}: {completed.stderr[-1500:]}')
            print(json.dumps(validate(decode(completed.stdout), 'result'), ensure_ascii=True))
            return 0
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('scenario', 'evaluation', 'adapter', 'root'):
        parser.add_argument('--' + option, required=True, type=Path)
    args = parser.parse_args()
    report = run(args.scenario, args.evaluation, args.adapter, args.root)
    print(json.dumps({key: report[key] for key in ('status', 'error', 'completed_stages', 'planned_stages')}, ensure_ascii=True))
    return 0 if report['status'] == 'completed' else 1


if __name__ == '__main__':
    sys.exit(main())
