'''Run independent keyword scenarios through a JSON stdin/stdout runner.'''
import argparse
import json
from pathlib import Path
import subprocess
import sys

import process_runner
import spec_artifacts
import spec_ir
from spec_runtime import require
from spec_tool import validate_argv


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def validate(data):
    spec_ir.strict_object(data, {'version', 'id', 'scenarios'}, label='scenario file')
    require(type(data['version']) is int and data['version'] == 1 and nonempty(data['id']), 'Invalid version/id')
    require(isinstance(data['scenarios'], list) and data['scenarios'], 'Expected scenarios')
    names = set()
    for item in data['scenarios']:
        spec_ir.strict_object(item, {'name', 'steps'}, label='scenario')
        require(nonempty(item['name']) and item['name'] not in names, 'Invalid or duplicate scenario name')
        names.add(item['name'])
        require(isinstance(item['steps'], list) and item['steps'], 'Expected steps')
        for step in item['steps']:
            spec_ir.strict_object(step, {'keyword', 'args'}, {'expect', 'expect_error'}, 'step')
            require(nonempty(step['keyword']) and isinstance(step['args'], dict), 'Invalid keyword/args')
            require(('expect' in step) != ('expect_error' in step), 'Specify exactly one expectation')
            if 'expect_error' in step:
                require(nonempty(step['expect_error']), 'Invalid expected error')


def matches(step, actual):
    expected = ({'ok': True, 'value': step['expect']} if 'expect' in step
                else {'ok': False, 'error': step['expect_error']})
    return json.dumps(expected, sort_keys=True) == json.dumps(actual, sort_keys=True)


def run(root, data, argv, timeout):
    reports = []
    for item in data['scenarios']:
        steps = item['steps']
        payload = {'scenario': item['name'], 'steps': [
            {'keyword': s['keyword'], 'args': s['args']} for s in steps]}
        report = {'name': item['name'], 'passed': False}
        reports.append(report)
        try:
            proc = process_runner.run(argv, cwd=root, input=json.dumps(payload), capture_output=True,
                                      text=True, encoding='utf-8', timeout=timeout)
            require(proc.returncode == 0, f'Runner exit {proc.returncode}: {proc.stderr[-500:]}')
            reply = spec_ir.parse_data(proc.stdout)
            spec_ir.strict_object(reply, {'results'}, label='runner response')
            rows = reply['results']
            require(isinstance(rows, list) and len(rows) == len(steps), 'Incorrect result count')
            failures = [i for i, (step, row) in enumerate(zip(steps, rows), 1) if not matches(step, row)]
            report.update(passed=not failures, failed_steps=failures)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            report['error'] = str(exc)
    return {'passed': all(r['passed'] for r in reports), 'scenarios': reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('validate', 'run'):
        sub = commands.add_parser(name)
        sub.add_argument('--root', type=Path, default=argparse.SUPPRESS)
        sub.add_argument('--scenario', required=True)
        if name == 'run':
            sub.add_argument('--runner-cmd', required=True)
            sub.add_argument('--timeout', type=int, default=30)
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        data = spec_ir.read_data(spec_artifacts.safe_output(root, args.scenario))
        validate(data)
        if args.command == 'validate':
            return {'passed': True, 'valid': True, 'id': data['id']}
        require(0 < args.timeout <= 86400, 'Invalid timeout')
        return run(root, data, validate_argv(json.loads(args.runner_cmd)), args.timeout)
    except (OSError, ValueError, RecursionError) as exc:
        return {'passed': False, 'scenarios': [], 'error': str(exc)}


if __name__ == '__main__':
    result = main()
    print(json.dumps(result, indent=2))
    sys.exit(int(not result['passed']))
