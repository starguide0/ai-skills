"""Derive test obligations, compare adapters and check the pre-implementation Red phase."""
import argparse
import itertools
import json
from pathlib import Path
import random
import subprocess
import sys

import process_runner
import spec_artifacts
import spec_ir
import spec_tool
from spec_runtime import check_inputs, check_value, require


def valid(value, descriptor):
    try:
        check_value(value, descriptor, 'input')
        return True
    except ValueError:
        return False


def literals(expr):
    if isinstance(expr, dict):
        if 'value' in expr:
            yield expr['value']
        for arg in expr.get('args', []):
            yield from literals(arg)
    else:
        yield expr


def domains(spec):
    """Small ordered search domains, including neighbours of comparison constants."""
    numbers = [0, 1, -1, 2]
    strings = ['', 'sample']
    for d in spec['inputs'].values():
        numbers.extend(d[k] for k in ('minimum', 'maximum') if k in d)
        numbers.extend(v for v in d.get('enum', []) if type(v) is int)
    for rule in spec['rules']:
        expressions = [rule.get('assert'), rule.get('otherwise')]
        for case in rule.get('cases', []):
            expressions.extend([case['when'], case.get('then'), case.get('from'), case.get('event')])
        for expr in expressions:
            for v in literals(expr):
                if type(v) is int:
                    numbers.append(v)
                elif isinstance(v, str):
                    strings.append(v)
    integers = [n + delta for n in numbers for delta in (0, -1, 1)]
    result = {}
    for name, d in sorted(spec['inputs'].items()):
        pool = d.get('enum', {'integer': integers, 'boolean': [False, True], 'string': strings}[d['type']])
        result[name] = [v for v in dict.fromkeys(pool) if valid(v, d)]
    return result


def schema_probes(definitions, base):
    yield 'extra', dict(base, _extra=True)
    for name, d in sorted(definitions.items()):
        yield name + ':missing', {k: v for k, v in base.items() if k != name}
        wrong = {'integer': True, 'boolean': 'not_bool', 'string': 123}[d['type']]
        yield name + ':type', {**base, name: wrong}
        for bound, delta in [('minimum', -1), ('maximum', 1)]:
            if bound in d:
                yield name + ':' + bound, {**base, name: d[bound] + delta}
        if 'enum' in d:
            outside = {'integer': 0, 'string': 'outside_enum', 'boolean': False}[d['type']]
            while outside in d['enum']:
                if type(outside) is bool:
                    outside = True if not outside else None
                    if outside is None:
                        break
                else:
                    outside += 1 if type(outside) is int else '_'
            if outside is not None:
                yield name + ':enum', {**base, name: outside}


def boundaries(definitions):
    for name, d in sorted(definitions.items()):
        for bound in ('minimum', 'maximum'):
            if bound in d and valid(d[bound], d):
                yield name, bound, d[bound]
        for i, v in enumerate(d.get('enum', [False, True] if d['type'] == 'boolean' else [])):
            yield name, str(i), v


def rule_goals(spec):
    for rule in spec['rules']:
        ident, kind = rule['id'], rule['kind']
        if kind == 'constraint':
            probes = ['pass', 'fail']
            expr = rule['assert']
            if isinstance(expr, dict) and expr.get('op') in ('lt', 'lte', 'gt', 'gte', 'eq', 'ne'):
                probes.append('equal')
            for probe in probes:
                yield kind, ident, probe, {'probe': probe}
        elif kind == 'decision':
            for i, case in enumerate(rule['cases']):
                yield 'decision_branch', ident, str(i), {'branch': case['id'], 'index': i}
            yield 'decision_branch', ident, 'otherwise', {'branch': 'otherwise', 'index': None}
        elif kind == 'transition':
            pairs = set()
            for case in rule['cases']:
                pairs.add((case['from'], case['event']))
                yield 'transition_valid', ident, case['id'], {k: case[k] for k in ('id', 'from', 'event', 'to')}
            event_input = rule['event'].get('input') if isinstance(rule['event'], dict) else None
            events = spec['inputs'].get(event_input, {}).get('enum', sorted({e for _, e in pairs}))
            for i, pair in enumerate(itertools.product(rule['output']['enum'], events)):
                if pair not in pairs:
                    yield 'transition_unmatched', ident, str(i), {
                        'from': pair[0], 'event': pair[1], 'on_unmatched': rule['on_unmatched']}


def activated(goal, trace):
    row = trace.get(goal['rule'])
    if not row:
        return False
    kind = goal['kind']
    if kind == 'constraint':
        return row.get('equal', False) if goal['probe'] == 'equal' else row['passed'] == (goal['probe'] == 'pass')
    if kind == 'decision_branch':
        return row['case'] == (None if goal['index'] is None else goal['branch'])
    if kind == 'transition_valid':
        return row.get('case') == goal['case_id']
    return (row['state'], row['event']) == (goal['from'], goal['event'])


def evaluate(spec, values):
    trace = {}
    try:
        preview = spec_ir.evaluate(spec, values, trace=trace)
    except ValueError as exc:
        preview = {'error': str(exc)}
    return preview, trace


def candidates(pool, base):
    yield base
    for name, values in pool.items():
        for v in values[1:]:
            yield {**base, name: v}
    for values in itertools.islice(itertools.product(*pool.values()), 4096):
        yield dict(zip(pool, values))


def covers_invalid(goal, values, definitions):
    if not isinstance(values, dict):
        return False
    key, _, reason = goal['probe'].partition(':')
    if not reason:
        return set(values) > set(definitions)
    if reason == 'missing':
        return set(definitions) - set(values) == {key}
    if set(values) != set(definitions):
        return False
    d, v = definitions[key], values[key]
    wrong = type(v) is not {'integer': int, 'string': str, 'boolean': bool}[d['type']]
    if wrong or reason == 'type':
        return wrong and reason == 'type'
    if reason == 'enum':
        return v not in d['enum']
    return v < d[reason] if reason == 'minimum' else v > d[reason]


def audit(spec, cases, obligations):
    covered = set()
    require(isinstance(cases, list), 'Cases must be an array')
    for case in cases:
        spec_ir.strict_object(case, {'inputs'}, {'expected', 'expected_error'}, 'case')
        require(('expected' in case) != ('expected_error' in case), 'Need exactly one case expectation')
        values = case['inputs']
        preview, trace = evaluate(spec, values)
        if 'error' in preview:
            if case.get('expected_error') != preview['error']:
                continue
        elif 'expected' not in case or not spec_artifacts.compare(spec, values, case['expected'])['passed']:
            continue
        try:
            check_inputs(values, spec['inputs'])
            invalid = False
        except ValueError:
            invalid = True
        for goal in obligations:
            if invalid:
                hit = goal['kind'] == 'input_invalid' and covers_invalid(goal, values, spec['inputs'])
            elif goal['kind'] == 'input_invalid':
                continue
            elif goal['kind'] == 'input_boundary':
                hit = values[goal['input']] == goal['value']
            else:
                hit = activated(goal, trace)
            if hit:
                covered.add(goal['id'])
    missing = [o['id'] for o in obligations if o['id'] not in covered]
    return {'total_obligations': len(obligations), 'covered': len(covered),
            'uncovered': len(missing), 'uncovered_ids': missing}


ENVIRONMENTS = {
    'http-api': [
        'Reject invalid schemas with 400 and no writes.',
        'Deny unauthenticated/unauthorized requests with 401/403.',
        'Return 409 on duplicate or conflicting writes.',
        'Replay an idempotent retry and assert a single side effect.'],
    'sql-db': [
        'Inject an error mid-transaction and verify atomic rollback.',
        'Migrate persisted prior-schema rows and verify data preservation.',
        'Race concurrent writes and verify locking or explicit conflict handling.'],
    'external-api': [
        'Force a timeout and verify bounded failure handling.',
        'Simulate 5xx and verify retry limits and backoff.',
        'Inject partial failure and verify compensation or rollback.'],
    'ui': [
        'Compare visual regression against an A3 Golden Snapshot registered in checks[].evidence_files (verification_protected).',
        'Check keyboard navigation, focus restoration and accessible names (a11y).'],
}


def environment_obligations(envs):
    require(all(name in ENVIRONMENTS for name in envs), 'Unknown app environment')
    return [{'environment': name, 'checklist': ENVIRONMENTS[name]} for name in dict.fromkeys(envs)]


def derive(spec, cases=None, envs=()):
    spec_ir.validate(spec)
    pool = domains(spec)
    base = {k: vs[0] for k, vs in pool.items()}
    obligations, reviews = [], []
    for probe, values in schema_probes(spec['inputs'], base):
        error = evaluate(spec, values)[0]['error']
        obligations.append({'id': 'input_invalid:' + probe, 'kind': 'input_invalid', 'probe': probe,
                            'inputs': values, 'expected_kind': 'error', 'expected_error_hint': error})
    independent = {'expected': None, 'requires_independent_oracle': True}
    for name, label, value in boundaries(spec['inputs']):
        values = {**base, name: value}
        obligations.append({'id': f'input_boundary:{name}:{label}', 'kind': 'input_boundary',
                            'input': name, 'value': value, 'inputs': values, **independent,
                            'non_authoritative_spec_preview': evaluate(spec, values)[0]})
    pending = []
    for kind, rule, label, fields in rule_goals(spec):
        if 'id' in fields:
            fields['case_id'] = fields.pop('id')
        goal = {'id': f'{kind}:{rule}:{label}', 'kind': kind, 'rule': rule, **fields, **independent,
                'synthesis': 'manual_required', 'non_authoritative_spec_preview': None}
        obligations.append(goal)
        pending.append(goal)
    for values in candidates(pool, base):
        if not pending:
            break
        preview, trace = evaluate(spec, values)
        for goal in pending[:]:
            if activated(goal, trace):
                goal.update(inputs=values, synthesis='concrete', non_authoritative_spec_preview=preview)
                pending.remove(goal)
    for rule in spec['rules']:
        if rule['kind'] == 'review':
            reviews.append({'id': 'review:' + rule['id'], 'rule': rule['id'], 'description': rule['description'],
                            'checklist': ['Use native integration tests for applicable database transactions, '
                                          'external API retries and rollbacks, and concurrency.'], **independent})
    result = {'spec_sha256': spec_ir.spec_hash(spec), 'obligations': obligations,
              'integration_test_obligations': reviews}
    if envs:
        result['environment_test_obligations'] = environment_obligations(envs)
    if cases is not None:
        result['coverage_summary'] = audit(spec, cases, obligations)
    return result


def random_value(d, rng, scale=100):
    if 'enum' in d:
        return rng.choice(d['enum'])
    if d['type'] == 'boolean':
        return rng.choice([True, False])
    if d['type'] == 'string':
        return ''.join(rng.choices('abcXYZ09 한字', k=rng.randrange(17)))
    span = min(max(100, int(scale) * 2), 10**9)
    low_full = d.get('minimum', min(-span, d.get('maximum', 0) - span))
    high_full = d.get('maximum', max(span, low_full + span))
    low_small = max(low_full, d.get('minimum', min(-100, high_full - 100)))
    high_small = min(high_full, max(100, low_small + 100))
    if (low_full < low_small or high_full > high_small) and rng.random() < 0.5:
        return rng.randint(low_full, high_full)
    return rng.randint(low_small, high_small)


def samples(spec, count, seed, include_invalid=False):
    pool = domains(spec)
    base = {k: values[0] for k, values in pool.items()}
    seen = {json.dumps(base, sort_keys=True)}
    yield base
    for goal in derive(spec)['obligations']:
        if 'inputs' not in goal:
            continue
        if goal['kind'] == 'input_invalid':
            if not include_invalid:
                continue
            probes = [goal['inputs']]
        else:
            probes = [goal['inputs']]
            if goal.get('probe') == 'equal':
                for name, value in goal['inputs'].items():
                    if type(value) is int:
                        for delta in (-1, 1):
                            if valid(value + delta, spec['inputs'][name]):
                                probes.append({**goal['inputs'], name: value + delta})
        for values in probes:
            key = json.dumps(values, sort_keys=True)
            if key not in seen:
                seen.add(key)
                yield values
    scales = {
        k: max((abs(n) for n in pool[k] if type(n) is int), default=100)
        for k, d in spec['inputs'].items() if d['type'] == 'integer'
    }
    rng = random.Random(seed)
    for _ in range(count):
        yield {k: random_value(d, rng, scales.get(k, 100)) for k, d in sorted(spec['inputs'].items())}


def diff_test(root, spec, argv, count, seed, timeout, include_invalid=False):
    require(count >= 0, 'count must be nonnegative')
    mismatches = []
    tested = 0
    for values in samples(spec, count, seed, include_invalid=include_invalid):
        tested += 1
        reference, _ = evaluate(spec, values)
        actual = spec_tool.observe(root, argv, values, timeout)
        if 'error' in reference or 'error' in actual:
            passed = reference == actual
        else:
            passed = spec_artifacts.compare(spec, values, actual['results'])['passed']
        if not passed and len(mismatches) < 20:
            mismatches.append({'inputs': values, 'reference': reference, 'actual': actual})
    require(tested, 'No probes available')
    return {'passed': not mismatches, 'spec_sha256': spec_ir.spec_hash(spec), 'seed': seed,
            'tested': tested, 'mismatches': mismatches}


def check_red(root, spec, cases, argv, timeout):
    if cases is None:
        proc = process_runner.run(argv, cwd=root, capture_output=True, text=True, encoding='utf-8',
                                  errors='replace', timeout=timeout)
        output = proc.stdout + '\n' + proc.stderr
        broken = ('SyntaxError', 'IndentationError', 'ModuleNotFoundError', 'ImportError',
                  "can't open file", 'command not found', 'Cannot find module',
                  'ERR_INVALID_TYPESCRIPT_SYNTAX', 'ERR_MODULE_NOT_FOUND',
                  '[build failed]', 'syntax error', 'cannot find package', 'no Go files in',
                  'error: could not compile', 'No tests were found')
        diagnostic = output.lower()
        red = 0 < proc.returncode < 2**31 and proc.returncode not in (126, 127, 9009)
        return {'red_confirmed': red and not any(token.lower() in diagnostic for token in broken),
                'exit_code': proc.returncode, 'output': output[-2000:]}
    rows = spec_tool.run_cases(root, spec, cases, adapter_argv=argv, timeout=timeout)['cases']
    invalid = [r['case'] for r in rows if not r['reference_passed'] or 'error' in r['adapter']]
    failures = [r['case'] for r in rows if not r['passed'] and r['case'] not in invalid]
    return {'red_confirmed': bool(failures) and not invalid, 'failing_cases': failures,
            'passing_cases': [r['case'] for r in rows if r['passed']], 'invalid_cases': invalid}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('derive', 'diff-test', 'check-red'):
        p = commands.add_parser(name)
        p.add_argument('--spec', required=True)
        if name == 'derive':
            p.add_argument('--cases')
            p.add_argument('--output')
            p.add_argument('--env', choices=ENVIRONMENTS, action='append', default=[])
            continue
        p.add_argument('--timeout', type=int, default=30)
        group = p.add_mutually_exclusive_group(required=True)
        group.add_argument('--adapter')
        group.add_argument('--adapter-cmd')
        if name == 'diff-test':
            p.add_argument('--count', type=int, default=100)
            p.add_argument('--seed', type=int, default=42)
            p.add_argument('--include-invalid', action='store_true')
        else:
            group.add_argument('--check-cmd')
            p.add_argument('--cases')
    args = parser.parse_args()
    root = args.root.resolve()

    def path(name):
        return spec_artifacts.safe_output(root, name)

    try:
        spec = spec_ir.read_spec(path(args.spec))
        cases = None
        if getattr(args, 'cases', None) is not None:
            cases = spec_ir.read_data(path(args.cases))
            require(isinstance(cases, list), 'Cases must be an array')
        if args.command == 'derive':
            result = derive(spec, cases, envs=args.env)
            if args.output is not None:
                target = path(args.output)
                require(target != path(args.spec) and (not args.cases or target != path(args.cases)),
                        'Cannot overwrite inputs')
                spec_artifacts.write_atomic(target, (json.dumps(result, indent=2) + '\n').encode())
            return result, 0
        require(0 < args.timeout <= 86400, 'timeout must be 1..86400')
        native = getattr(args, 'check_cmd', None)
        if args.command == 'check-red':
            require((native is not None) != (cases is not None), 'Choose native command or cases with adapter')
        command = native if native is not None else args.adapter_cmd
        argv = (spec_tool.validate_argv(json.loads(command)) if command is not None
                else spec_tool.adapter_command(path(args.adapter), None))
        if args.command == 'check-red':
            result = check_red(root, spec, cases, argv, args.timeout)
            return result, int(not result['red_confirmed'])
        result = diff_test(root, spec, argv, args.count, args.seed, args.timeout,
                           include_invalid=getattr(args, 'include_invalid', False))
        return result, int(not result['passed'])
    except (ValueError, OSError, subprocess.TimeoutExpired, RecursionError) as exc:
        key = 'red_confirmed' if args.command == 'check-red' else 'passed'
        return {key: False, 'error': str(exc)}, 1


if __name__ == '__main__':
    report, code = main()
    print(json.dumps(report, indent=2, allow_nan=False))
    sys.exit(code)
