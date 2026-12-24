"""Derive test obligations, compare adapters and check the pre-implementation Red phase."""
import argparse
from datetime import date
from decimal import Decimal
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
from spec_runtime import VALUE_TYPES, scalar, check_inputs, check_value, require


def valid(value, descriptor):
    try:
        check_value(value, descriptor, 'input')
        return True
    except ValueError:
        return False


def literals(expr):
    if isinstance(expr, dict):
        if pair := spec_ir.literal(expr):
            yield pair[0]
        if 'value' in expr:
            yield expr['value']
        for arg in expr.get('args', []):
            yield from literals(arg)
    else:
        yield expr


def ticks(value, d):
    """Discrete positions for inclusive bounds, neighbours and sampling."""
    if d['type'] == 'date':
        return date.fromisoformat(value).toordinal()
    if d['type'] == 'decimal':
        return int(check_value(value, {'type': 'decimal', 'scale': d['scale']}, 'tick').replace('.', ''))
    return value


def wire(n, d):
    if d['type'] == 'date':
        return date.fromordinal(n).isoformat()
    if d['type'] == 'decimal':
        digits = tuple(map(int, str(abs(n))))
        return format(Decimal((int(n < 0), digits, -d['scale'])), 'f')
    return n


def limits(d, span=1000):
    if d['type'] == 'date':
        return (ticks(d.get('minimum', '0001-01-01'), d), ticks(d.get('maximum', '9999-12-31'), d))
    low = ticks(d['minimum'], d) if 'minimum' in d else None
    high = ticks(d['maximum'], d) if 'maximum' in d else None
    if low is None:
        low = min(-span, high - span) if high is not None else -span
    return low, high if high is not None else max(span, low + span)


def decimal_limits(d, rng, scale_ticks):
    if 'maximum' not in d and rng.random() < .5:
        return limits(d, min(max(1000, scale_ticks * 2), 10**12))
    return limits(d)


def array_value(d, size, rng=None, scale_ticks=0, spec_strings=(), edges=()):
    items = d['items']
    if rng and size and 'enum' not in items:
        unique = d.get('unique_items')
        if items['type'] == 'string' and spec_strings:
            mode = rng.randrange(3)
            if mode == 0:
                size = min(size, len(spec_strings)) if unique else size
                size = max(size, d.get('min_items', 0))
            count = (size, max(1, size // 2), 0)[mode]
            values = (rng.sample(spec_strings, min(count, len(spec_strings))) if unique
                      else rng.choices(spec_strings, k=count))
            for i in itertools.count():
                if len(values) == size:
                    break
                if str(i) not in spec_strings:
                    values.append(str(i))
            rng.shuffle(values)
            return values
        if items['type'] == 'decimal' and edges and rng.random() < .25:
            row = array_value(d, max(1, d.get('min_items', 0)))
            row[0] = rng.choice(edges)
            if valid(row, d):
                return row
    if not d.get('unique_items'):
        if rng:
            return [random_value(items, rng, scale_ticks=scale_ticks) for _ in range(size)]
        return [next(v for v in scalar_pool(items) if valid(v, items))] * size
    if 'enum' in items or items['type'] == 'boolean':
        pool = items.get('enum', [False, True])
        size = min(size, len(pool))
        return rng.sample(pool, size) if rng else pool[:size]
    if items['type'] == 'string':
        values = [str(i) for i in range(size)]
    else:
        low, high = (decimal_limits(items, rng, scale_ticks)
                     if rng and items['type'] == 'decimal' else limits(items))
        size = min(size, high - low + 1)
        start = rng.randint(low, high - size + 1) if rng else low
        values = [wire(start + i, items) for i in range(size)]
    if rng:
        rng.shuffle(values)
    return values


def scalar_pool(d, integers=(0, 1), strings=('', 'sample')):
    if 'enum' in d:
        return d['enum']
    kind = d['type']
    if kind in ('integer', 'decimal', 'date'):
        bounds = [d[k] for k in ('minimum', 'maximum') if k in d]
        if kind == 'integer':
            return list(integers) + bounds
        seeds = bounds + (['2000-01-01'] if kind == 'date' else ['0', '1', '-1'])
        plain = {'type': kind}
        if kind == 'decimal':
            plain['scale'] = d['scale']
        seeds.extend(v for v in strings if valid(v, plain))
        positions = (ticks(v, d) for v in seeds)
        return [wire(n, d) for center in positions for n in (center, center - 1, center + 1)
                if kind != 'date' or 1 <= n <= date.max.toordinal()]
    return [False, True] if kind == 'boolean' else strings


def array_pool(d, integers, strings):
    lo, hi = d.get('min_items', 0), d.get('max_items', 1000)
    for size in dict.fromkeys([lo, min(hi, lo + 1), min(hi, lo + 2), hi]):
        yield array_value(d, size)
    if hi:
        # Let membership predicates see literal values, even with a minimum length.
        row = array_value(d, max(1, lo))
        for v in dict.fromkeys(scalar_pool(d['items'], integers, strings)):
            if valid(v, d['items']):
                yield [v, *row[1:]]


def constants(spec):
    numbers, strings, arrays = [], [], []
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
                elif isinstance(v, list):
                    arrays.append(v)
                    strings.extend(x for x in v if isinstance(x, str))
    return numbers, list(dict.fromkeys(strings)), arrays


def date_offsets(numbers):
    return sorted({abs(n) + delta for n in numbers if abs(n) <= 366 for delta in (-1, 0, 1)} | {0})


def domains(spec):
    """Small ordered search domains, including neighbours of comparison constants."""
    offsets, texts, arrays = constants(spec)
    strings = ['', 'sample', *texts]
    numbers = [0, 1, -1, 2, *offsets]
    for d in spec['inputs'].values():
        numbers.extend(d[k] for k in ('minimum', 'maximum') if k in d and d['type'] == 'integer')
        numbers.extend(v for v in d.get('enum', []) if type(v) is int)
    integers = [n + delta for n in numbers for delta in (0, -1, 1)]
    result = {}
    for name, d in sorted(spec['inputs'].items()):
        if d['type'] == 'array':
            pool = list(array_pool(d, integers, strings)) + arrays
        else:
            pool = list(dict.fromkeys(scalar_pool(d, integers, strings)))
        if d['type'] == 'date' and 'enum' not in d:
            anchors = [d[k] for k in ('minimum', 'maximum') if k in d]
            anchors += ['2024-02-28', *(v for v in texts if valid(v, {'type': 'date'}))]
            shifts = date_offsets(offsets)
            pool.extend(wire(pos, d) for anchor in anchors for shift in shifts for sign in (1, -1)
                        if 1 <= (pos := ticks(anchor, d) + sign * shift) <= date.max.toordinal())
            pool = dict.fromkeys(pool)
        result[name] = [v for v in pool if valid(v, d)]
        if d.get('nullable'):
            result[name].append(None)
        require(result[name], name + ': no valid input candidates')
    return result


def violations(d):
    kind = d['type']
    yield 'type', {'integer': True, 'boolean': 'not_bool', 'string': 123,
                   'decimal': 1.25, 'date': 123, 'array': 'not_array'}[kind]
    if not d.get('nullable'):
        yield 'null', None
    if kind == 'array':
        lo, hi = d.get('min_items', 0), d.get('max_items', 1000)
        item = array_value(d, 1)[0]
        if lo:
            yield 'min_items', array_value(d, lo - 1)
        yield 'max_items', [item] * (hi + 1)
        if hi:
            yield 'items', [None] + array_value(d, max(0, lo - 1))
        if d.get('unique_items') and hi >= 2:
            yield 'unique_items', [item] * max(2, lo)
        return
    if kind == 'decimal':
        yield 'scale', '0.' + '0' * d['scale'] + '1'
    if kind == 'date':
        yield 'date', '2025-02-29'
    for bound, delta in [('minimum', -1), ('maximum', 1)]:
        if bound in d:
            n = ticks(d[bound], d) + delta
            if kind != 'date' or 1 <= n <= date.max.toordinal():
                yield bound, wire(n, d)
    if 'enum' in d:
        plain = {k: v for k, v in d.items() if k != 'enum'}
        used = {check_value(v, plain, 'enum') for v in d['enum']}
        for i in range(len(used) + 1):
            if kind == 'boolean':
                if i > 1:
                    break
                v = bool(i)
            elif kind == 'string':
                v = 'outside_enum' + '_' * i
            else:
                if kind == 'date' and i >= date.max.toordinal():
                    break
                v = wire(i + 1, d)
            if v not in used:
                yield 'enum', v
                break


def invalid_random_value(d, rng):
    return rng.choice(list(violations(d)))[1]


def schema_probes(definitions, base, version=2):
    yield 'extra', dict(base, _extra=True)
    for name, d in sorted(definitions.items()):
        yield name + ':missing', {k: v for k, v in base.items() if k != name}
        for reason, value in violations(d):
            if version == 2 or reason != 'null':
                yield name + ':' + reason, {**base, name: value}


def boundaries(definitions):
    for name, d in sorted(definitions.items()):
        if d.get('nullable'):
            yield name, 'null', None
        if d['type'] == 'array':
            for label, size in [('min_items', d.get('min_items', 0)), ('max_items', d.get('max_items', 1000))]:
                v = array_value(d, size)
                if len(v) == size:
                    yield name, label, v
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
    # Exercise guarded branches before the bounded product fixes early fields.
    nullable = {k: None for k, values in pool.items() if None in values}
    if nullable:
        for name, values in pool.items():
            for v in values:
                yield {**base, **nullable, name: v}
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
    if v is None:
        return reason == 'null' and not d.get('nullable')
    if type(v) is not VALUE_TYPES[d['type']]:
        return reason == 'type'
    if d['type'] == 'array':
        if reason == 'min_items':
            return len(v) < d['min_items']
        if reason == 'max_items':
            return len(v) > d.get('max_items', 1000)
        if any(not valid(item, d['items']) for item in v):
            return reason == 'items'
        items = [check_value(item, d['items'], key) for item in v]
        return reason == 'unique_items' and len(set(items)) < len(items)
    try:
        parsed = scalar(v, d, key)
    except ValueError:
        return reason == 'date' or (reason == 'scale' and v.partition('.')[2].isdigit()
                                    and len(v.partition('.')[2]) > d['scale'])
    if reason == 'enum':
        return parsed not in [scalar(item, d, key) for item in d['enum']]
    if reason in ('minimum', 'maximum'):
        bound = scalar(d[reason], d, key)
        return parsed < bound if reason == 'minimum' else parsed > bound
    return False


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
                name = goal['input']
                d = spec['inputs'][name]
                actual, expected = values[name], goal['value']
                if d['type'] == 'array' and expected is not None:
                    hit = actual is not None and len(actual) == len(expected)
                else:
                    hit = check_value(actual, d, name) == check_value(expected, d, name)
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
    for probe, values in schema_probes(spec['inputs'], base, spec['version']):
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


def random_value(d, rng, scale=100, scale_ticks=0, spec_strings=(), edges=()):
    if d.get('nullable') and rng.randrange(2) == 0:
        return None
    if d['type'] == 'array':
        lo, hi = d.get('min_items', 0), d.get('max_items', 1000)
        value = array_value(d, rng.randint(lo, hi), rng, scale_ticks, spec_strings, edges)
        if len(value) < lo and d.get('nullable'):
            return None
        require(len(value) >= lo, 'Too few distinct items')
        return value
    if 'enum' in d:
        return rng.choice(d['enum'])
    if d['type'] in ('decimal', 'date'):
        if d['type'] == 'decimal':
            return wire(rng.randint(*decimal_limits(d, rng, scale_ticks)), d)
        return wire(rng.randint(*limits(d)), d)
    if d['type'] == 'boolean':
        return rng.choice([True, False])
    if d['type'] == 'string':
        if spec_strings and rng.random() < .5:
            return rng.choice(spec_strings)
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
    numbers, texts, _ = constants(spec)
    offsets = date_offsets(numbers)
    inputs = sorted(spec['inputs'].items())
    dates = [k for k, d in inputs if d['type'] == 'date']
    decimals = [d.get('items', d) for _, d in inputs if d.get('items', d)['type'] == 'decimal']
    scale_ticks = 0
    for d in decimals:
        plain = {'type': 'decimal', 'scale': d['scale']}
        seeds = [d[k] for k in ('minimum', 'maximum') if k in d] + list(d.get('enum', [])) + texts
        scale_ticks = max([scale_ticks] + [abs(ticks(v, d)) for v in seeds if valid(v, plain)])
    edges = {}
    for k, d in inputs:
        if d['type'] == 'array' and d['items']['type'] == 'decimal':
            item = d['items']
            edges[k] = [v for x in texts if valid(x, item) for delta in (0, -1, 1)
                        if valid(v := wire(ticks(x, item) + delta, item), item)]
    # Keep sum thresholds observable even when the base multiplier is zero.
    boundary = dict(base)
    for k, d in inputs:
        if d['type'] == 'decimal':
            boundary[k] = next((v for v in pool[k] if v is not None and ticks(v, d) > 0), base[k])
    if dates:
        anchor = base[dates[0]]
        for k in dates[1:]:
            if valid(anchor, spec['inputs'][k]):
                boundary[k] = anchor
    for k, values in edges.items():
        for value in dict.fromkeys(values):
            arr = array_value(spec['inputs'][k], max(1, spec['inputs'][k].get('min_items', 0)))
            if arr:
                arr[0] = value
                probe = {**boundary, k: arr}
                key = json.dumps(probe, sort_keys=True)
                if valid(arr, spec['inputs'][k]) and key not in seen:
                    seen.add(key)
                    yield probe
    rng = random.Random(seed)
    for _ in range(count):
        row = {k: random_value(d, rng, scales.get(k, 100), scale_ticks, texts, edges.get(k, ()))
               for k, d in inputs}
        if len(dates) >= 2 and rng.random() < .6:
            active = [k for k in dates if row[k] is not None]
            if active:
                start = date.fromisoformat(row[active[0]]).toordinal()
                for k in active[1:]:
                    shift = rng.choice(offsets) if rng.random() < .8 else rng.randint(0, max(offsets))
                    d = spec['inputs'][k]
                    for pos in (start + shift, start - shift):
                        if 1 <= pos <= date.max.toordinal() and valid(wire(pos, d), d):
                            row[k] = wire(pos, d)
                            break
        yield row
        if include_invalid and spec['version'] == 2 and row:
            key = rng.choice(sorted(row))
            yield {**row, key: invalid_random_value(spec['inputs'][key], rng)}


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
