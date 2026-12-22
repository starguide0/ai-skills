"""Versioned scalar specification language: strict validation and reference semantics.

Descriptions explain rules; only supported expressions carry executable meaning.
No arbitrary code, implicit coercion, floating point or external I/O is supported.
"""
import hashlib
import json
import re

from spec_runtime import check_inputs, check_value, choose, divide, require, transition
import project_context

VERSION = 1
LANGUAGE = 'sdd-ir/1'
ID = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\Z')
NAME = re.compile(r'[A-Za-z][A-Za-z0-9_]*\Z')
OPS = {'eq': 2, 'ne': 2, 'lt': 2, 'lte': 2, 'gt': 2, 'gte': 2,
       'add': 2, 'subtract': 2, 'multiply': 2, 'floor_divide': 2,
       'and': 2, 'or': 2, 'not': 1, 'if': 3}


def strict_object(value, required, optional=(), label='object'):
    require(isinstance(value, dict), label + ': expected object')
    require(set(required) <= set(value), label + ': missing fields ' + str(sorted(set(required) - set(value))))
    require(set(value) <= set(required) | set(optional), label + ': unknown fields ' + str(sorted(set(value) - set(required) - set(optional))))


def text(value, label):
    require(isinstance(value, str) and bool(value.strip()), label + ': expected nonempty string')


def signature(descriptor):
    return descriptor['type'], descriptor.get('unit')


def validate_type(descriptor, label):
    strict_object(descriptor, {'type'}, {'unit', 'minimum', 'maximum', 'enum', 'description'}, label)
    require(descriptor['type'] in ('integer', 'boolean', 'string'), label + ': unsupported type')
    if 'description' in descriptor:
        text(descriptor['description'], label + ' description')
    if 'unit' in descriptor:
        require(descriptor['type'] == 'integer', label + ': unit requires integer')
        text(descriptor['unit'], label + ' unit')
    for key in ('minimum', 'maximum'):
        if key in descriptor:
            require(descriptor['type'] == 'integer' and type(descriptor[key]) is int, label + ': invalid bound')
    if 'minimum' in descriptor and 'maximum' in descriptor:
        require(descriptor['minimum'] <= descriptor['maximum'], label + ': inconsistent bounds')
    if 'enum' in descriptor:
        values = descriptor['enum']
        require(isinstance(values, list) and bool(values), label + ': enum must be nonempty array')
        without_enum = {key: value for key, value in descriptor.items() if key != 'enum'}
        for value in values:
            check_value(value, without_enum, label + ' enum')
        require(len(set(values)) == len(values), label + ': duplicate enum values')
    return signature(descriptor)


def expression_type(expr, inputs, outputs, refs, depth=0):
    require(depth <= 64, 'Expression nesting exceeds 64')
    primitives = {int: 'integer', bool: 'boolean', str: 'string'}
    if type(expr) in primitives:
        return primitives[type(expr)], None
    require(isinstance(expr, dict), 'Unsupported expression; use a typed literal, reference or operator')
    if set(expr) == {'input'}:
        name = expr['input']
        require(isinstance(name, str) and name in inputs, 'Unknown input reference')
        return signature(inputs[name])
    if set(expr) == {'rule'}:
        name = expr['rule']
        require(isinstance(name, str) and name in outputs, 'Unknown/non-executable rule reference')
        refs.add(name)
        return outputs[name]
    if set(expr) == {'value', 'unit'}:
        require(type(expr['value']) is int, 'Unit-bearing literal requires integer')
        text(expr['unit'], 'literal unit')
        return 'integer', expr['unit']
    strict_object(expr, {'op', 'args'}, label='expression')
    op, args = expr['op'], expr['args']
    require(isinstance(op, str) and op in OPS, 'Unsupported operator')
    require(isinstance(args, list) and len(args) == OPS[op], 'Incorrect operator arity')
    types = [expression_type(arg, inputs, outputs, refs, depth + 1) for arg in args]
    if op in ('and', 'or', 'not'):
        require(all(t == ('boolean', None) for t in types), 'Boolean operator needs booleans')
        return 'boolean', None
    if op == 'if':
        require(types[0] == ('boolean', None) and types[1] == types[2], 'if branches must have the same type/unit')
        return types[1]
    if op in ('eq', 'ne', 'lt', 'lte', 'gt', 'gte'):
        require(types[0] == types[1], 'Comparison type/unit mismatch')
        require(op in ('eq', 'ne') or types[0][0] == 'integer', 'Ordered comparison requires integers')
        return 'boolean', None
    require(all(t[0] == 'integer' for t in types), 'Arithmetic requires integers')
    left, right = types[0][1], types[1][1]
    if op in ('add', 'subtract'):
        require(left == right, 'Arithmetic unit mismatch')
        return types[0]
    if op == 'multiply':
        require(left is None or right is None, 'Multiplication supports at most one unit')
        return 'integer', left or right
    require(right is None or left == right, 'Division unit mismatch')
    return 'integer', left if right is None else None


def validate(spec):
    strict_object(spec, {'version', 'id', 'title', 'inputs', 'rules'}, {'knowledge'})
    require(type(spec['version']) is int and spec['version'] == VERSION, 'Unsupported specification version')
    require(isinstance(spec['id'], str) and ID.fullmatch(spec['id']), 'Invalid specification id')
    text(spec['title'], 'title')
    require(isinstance(spec['inputs'], dict), 'inputs must be an object')
    for name, descriptor in spec['inputs'].items():
        require(isinstance(name, str) and NAME.fullmatch(name), 'Invalid input name')
        validate_type(descriptor, 'input ' + name)
    rules = spec['rules']
    require(isinstance(rules, list) and 0 < len(rules) <= 1000, 'rules must contain 1..1000 rules')
    by_id, outputs = {}, {}
    for rule in rules:
        require(isinstance(rule, dict), 'Rule must be object')
        ident, kind = rule.get('id'), rule.get('kind')
        require(isinstance(ident, str) and ID.fullmatch(ident) and ident not in by_id, 'Invalid/duplicate rule id')
        require(kind in ('constraint', 'decision', 'transition', 'review'), 'Unsupported rule kind; record unsupported requirements as review rules')
        required = {'id', 'kind', 'title', 'depends_on'}
        required |= {'constraint': {'assert'}, 'decision': {'output', 'hit_policy', 'cases', 'otherwise'},
                     'transition': {'state', 'event', 'output', 'cases', 'on_unmatched'}, 'review': {'description'}}[kind]
        strict_object(rule, required, {'description', 'source_refs', 'concept_refs'}, 'rule ' + ident)
        text(rule['title'], 'rule title')
        if 'description' in rule:
            text(rule['description'], 'rule description')
        if 'source_refs' in rule:
            require(isinstance(rule['source_refs'], list), 'source_refs must be array')
            for ref in rule['source_refs']:
                text(ref, 'source reference')
        deps = rule['depends_on']
        require(isinstance(deps, list) and all(isinstance(d, str) for d in deps)
                and len(set(deps)) == len(deps), 'depends_on must be distinct rule IDs')
        if kind == 'constraint':
            outputs[ident] = 'boolean', None
        elif kind != 'review':
            outputs[ident] = validate_type(rule['output'], 'output ' + ident)
        by_id[ident] = rule
    ordered, visiting, visited = [], set(), set()

    def visit(ident):
        require(ident in by_id, 'Unknown rule dependency: ' + ident)
        require(ident not in visiting, 'Rule dependency cycle: ' + ident)
        if ident in visited:
            return
        visiting.add(ident)
        for dep in sorted(by_id[ident]['depends_on']):
            visit(dep)
        visiting.remove(ident)
        visited.add(ident)
        ordered.append(by_id[ident])

    for ident in sorted(by_id):
        visit(ident)
    for rule in ordered:
        refs = set()

        def typed(expr, expected):
            require(expression_type(expr, spec['inputs'], outputs, refs) == expected,
                    rule['id'] + ': expression type/unit mismatch')

        kind = rule['kind']
        if kind == 'constraint':
            typed(rule['assert'], ('boolean', None))
        elif kind in ('decision', 'transition'):
            require(isinstance(rule['cases'], list), 'cases must be array')
            seen = set()
            for case in rule['cases']:
                fields = {'id', 'when', 'then'} if kind == 'decision' else {'id', 'from', 'event', 'when', 'to'}
                strict_object(case, fields, label='case')
                ident = case['id']
                require(isinstance(ident, str) and ID.fullmatch(ident) and ident not in seen, 'Invalid/duplicate case id')
                seen.add(ident)
                typed(case['when'], ('boolean', None))
                if kind == 'decision':
                    typed(case['then'], outputs[rule['id']])
                else:
                    check_value(case['from'], rule['output'], 'transition from')
                    check_value(case['to'], rule['output'], 'transition to')
                    text(case['event'], 'transition event')
            if kind == 'decision':
                require(rule['hit_policy'] in ('unique', 'first'), 'Invalid hit_policy')
                typed(rule['otherwise'], outputs[rule['id']])
            else:
                require(rule['output']['type'] == 'string' and 'enum' in rule['output'], 'Transition output needs string enum')
                typed(rule['state'], ('string', None))
                typed(rule['event'], ('string', None))
                require(rule['on_unmatched'] in ('reject', 'stay'), 'Invalid on_unmatched')
        require(refs <= set(rule['depends_on']), rule['id'] + ': undeclared rule reference')
    project_context.validate_knowledge(spec)
    return ordered


def canonical(spec):
    validate(spec)
    return json.dumps(spec, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)


def spec_hash(spec):
    return hashlib.sha256(canonical(spec).encode('utf-8')).hexdigest()


def read_data(path):
    return parse_data(path.read_text(encoding='utf-8-sig'))


def parse_data(data):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, 'Duplicate JSON key: ' + key)
            result[key] = value
        return result
    def constant(value):
        raise ValueError('Non-finite JSON number: ' + value)
    return json.loads(data, object_pairs_hook=pairs, parse_constant=constant)


def read_spec(path):
    spec = read_data(path)
    validate(spec)
    return spec


def eval_expression(expr, inputs, results):
    if type(expr) in (int, str, bool):
        return expr
    if 'input' in expr:
        return inputs[expr['input']]
    if 'rule' in expr:
        return results[expr['rule']]
    if 'value' in expr:
        return expr['value']
    op, args = expr['op'], expr['args']
    def value(index):
        return eval_expression(args[index], inputs, results)
    if op == 'and':
        return value(0) and value(1)
    if op == 'or':
        return value(0) or value(1)
    if op == 'not':
        return not value(0)
    if op == 'if':
        return value(1) if value(0) else value(2)
    left, right = value(0), value(1)
    functions = {'eq': lambda: left == right, 'ne': lambda: left != right,
                 'lt': lambda: left < right, 'lte': lambda: left <= right,
                 'gt': lambda: left > right, 'gte': lambda: left >= right,
                 'add': lambda: left + right, 'subtract': lambda: left - right,
                 'multiply': lambda: left * right, 'floor_divide': lambda: divide(left, right)}
    return functions[op]()


def evaluate(spec, inputs, *, trace=None):
    """Optionally record selected cases without changing the evaluation result."""
    ordered = validate(spec)
    check_inputs(inputs, spec['inputs'])
    results, unverified, constraints = {}, [], []
    for rule in ordered:
        ident, kind = rule['id'], rule['kind']
        def expr(value):
            return eval_expression(value, inputs, results)
        if kind == 'review':
            unverified.append(ident)
            continue
        if kind == 'constraint':
            result = expr(rule['assert'])
            constraints.append(result)
        elif kind == 'decision':
            matches = []
            selected = None
            for case in rule['cases']:
                if expr(case['when']):
                    selected = case['id']
                    matches.append(lambda case=case: expr(case['then']))
                    if rule['hit_policy'] == 'first':
                        break
            result = choose(matches, lambda: expr(rule['otherwise']), rule['hit_policy'], ident)
        else:
            state, event = expr(rule['state']), expr(rule['event'])
            check_value(state, rule['output'], ident + ' current state')
            if trace is not None:
                trace[ident] = {'state': state, 'event': event}
            matches = [case for case in rule['cases']
                       if state == case['from'] and event == case['event'] and expr(case['when'])]
            result = transition([case['to'] for case in matches], state, rule['on_unmatched'], ident)
            selected = matches[0]['id'] if matches else None
        if kind != 'constraint':
            check_value(result, rule['output'], ident + ' output')
        if trace is not None:
            if kind == 'constraint':
                trace[ident] = {'passed': result}
                assertion = rule['assert']
                if isinstance(assertion, dict) and assertion.get('op') in ('lt', 'lte', 'gt', 'gte', 'eq', 'ne'):
                    trace[ident]['equal'] = expr(assertion['args'][0]) == expr(assertion['args'][1])
            else:
                trace.setdefault(ident, {})['case'] = selected
        results[ident] = result
    return {'results': results, 'constraints_passed': all(constraints), 'unverified': sorted(unverified)}
