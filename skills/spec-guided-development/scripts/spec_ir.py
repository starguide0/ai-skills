"""Versioned specification language: strict validation and reference semantics.

Descriptions explain rules; only supported expressions carry executable meaning.
No arbitrary code, implicit coercion, floating point or external I/O is supported.
"""
from datetime import timedelta
from decimal import Decimal
from typing import NamedTuple
import hashlib
import json
import re

from spec_runtime import ROUNDING, checked, decimal_operation, external, scalar, check_inputs, check_value, choose, divide, require, transition
import project_context

VERSION = 1
SUPPORTED_VERSIONS = (1, 2)
LANGUAGE = 'sdd-ir/1'
ID = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\Z')
NAME = re.compile(r'[A-Za-z][A-Za-z0-9_]*\Z')
OPS = {'eq': 2, 'ne': 2, 'lt': 2, 'lte': 2, 'gt': 2, 'gte': 2,
       'add': 2, 'subtract': 2, 'multiply': 2, 'floor_divide': 2,
       'and': 2, 'or': 2, 'not': 1, 'if': 3}


V2_OPS = {'is_null': 1, 'coalesce': 2, 'multiply_decimal': 3, 'divide_decimal': 3,
          'days_between': 2, 'add_days': 2, 'len': 1, 'contains': 2, 'any_in': 2,
          'all_in': 2, 'sum': 1, 'min_of': 1, 'max_of': 1}


def language_for(spec):
    version = spec['version']
    require(type(version) is int and version in SUPPORTED_VERSIONS, 'Unsupported specification version')
    return f'sdd-ir/{version}'


def strict_object(value, required, optional=(), label='object'):
    require(isinstance(value, dict), label + ': expected object')
    require(set(required) <= set(value), label + ': missing fields ' + str(sorted(set(required) - set(value))))
    require(set(value) <= set(required) | set(optional), label + ': unknown fields ' + str(sorted(set(value) - set(required) - set(optional))))


def text(value, label):
    require(isinstance(value, str) and bool(value.strip()), label + ': expected nonempty string')


class Type(NamedTuple):
    kind: str
    unit: str = None
    scale: int = None
    items: 'Type' = None
    nullable: bool = False

    def base(self):
        return self._replace(nullable=False)


BOOL = Type('boolean')
INT = Type('integer')
NULL = Type('null', nullable=True)


def signature(d):
    return Type(d['type'], d.get('unit'), d.get('scale'),
                signature(d['items']) if 'items' in d else None, d.get('nullable', False))


def validate_type(d, label, version=1, *, item=False):
    require(isinstance(d, dict), label + ': expected object')
    kind = d.get('type')
    optional = {'description'}
    if version == 2:
        optional.add('nullable')
        require(type(d.get('nullable', False)) is bool, label + ': invalid nullable')
    if 'description' in d:
        text(d['description'], label + ' description')
    if item:
        require(not d.get('nullable') and kind != 'array', label + ': expected non-null scalar')
    if version == 2 and kind == 'array':
        strict_object(d, {'type', 'items'}, optional | {'min_items', 'max_items', 'unique_items'}, label)
        lo, hi = d.get('min_items', 0), d.get('max_items', 1000)
        require(type(lo) is int and type(hi) is int and 0 <= lo <= hi <= 1000, label + ': invalid array bounds')
        require(type(d.get('unique_items', False)) is bool, label + ': invalid unique_items')
        validate_type(d['items'], label + ' items', version, item=True)
        return signature(d)
    kinds = ('integer', 'boolean', 'string') + (('decimal', 'date') if version == 2 else ())
    require(kind in kinds, label + ': unsupported type')
    if kind in ('decimal', 'integer'):
        optional.add('unit')
        if 'unit' in d:
            text(d['unit'], label + ' unit')
    if kind in ('decimal', 'integer', 'date'):
        optional.update(('minimum', 'maximum'))
    if kind == 'decimal':
        optional.add('scale')
        require(type(d.get('scale')) is int and 0 <= d['scale'] <= 6, label + ': invalid scale')
    strict_object(d, {'type'}, optional | {'enum'}, label)
    bounds = [scalar(d[k], d, label) for k in ('minimum', 'maximum') if k in d]
    require(len(bounds) < 2 or bounds[0] <= bounds[1], label + ': inconsistent bounds')
    if 'enum' in d:
        values = d['enum']
        require(isinstance(values, list) and values, label + ': enum must be nonempty array')
        plain = {k: v for k, v in d.items() if k not in ('enum', 'nullable')}
        unique = {checked(v, plain, label + ' enum') for v in values}
        require(len(unique) == len(values), label + ': duplicate enum values')
    return signature(d)


def literal(expr):
    for kind in ('decimal', 'date', 'array'):
        if kind in expr:
            required = {'decimal': {'scale'}, 'array': {'items'}, 'date': set()}[kind]
            strict_object(expr, {kind} | required, {'unit'} if kind == 'decimal' else (), 'literal')
            return expr[kind], {'type': kind, **{k: v for k, v in expr.items() if k != kind}}


def expression_type(expr, inputs, outputs, refs, depth=0, version=1):
    require(depth <= 64, 'Expression nesting exceeds 64')
    primitives = {int: INT, bool: BOOL, str: Type('string')}
    if type(expr) in primitives:
        return primitives[type(expr)]
    if version == 2 and expr is None:
        return NULL
    require(isinstance(expr, dict), 'Unsupported expression; use a typed literal, reference or operator')
    if version == 2 and (pair := literal(expr)):
        value, d = pair
        result = validate_type(d, 'literal', version)
        check_value(value, d, 'literal')
        return result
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
        return Type('integer', expr['unit'])
    strict_object(expr, {'op', 'args'}, label='expression')
    op, args = expr['op'], expr['args']
    operators = OPS if version == 1 else OPS | V2_OPS
    require(isinstance(op, str) and op in operators, 'Unsupported operator')
    require(isinstance(args, list) and len(args) == operators[op], 'Incorrect operator arity')
    types = [expression_type(arg, inputs, outputs, refs, depth + 1, version) for arg in args]
    a, b = types[0], types[1] if len(types) > 1 else None
    if op == 'is_null':
        return BOOL
    if op == 'if':
        require(a == BOOL, 'if requires non-null boolean')
        a, b = types[1:]
    if op in ('if', 'eq', 'ne', 'coalesce'):
        require(NULL in (a, b) or a.base() == b.base(), 'Expression type/unit mismatch')
        if op in ('eq', 'ne'):
            return BOOL
        if op == 'coalesce':
            require(a.nullable, 'coalesce requires nullable first argument')
        return (b if a == NULL else a)._replace(nullable=b.nullable or (op == 'if' and a.nullable))
    require(not any(t.nullable for t in types), op + ': nullable operand')
    if op in ('and', 'or', 'not'):
        require(all(t == BOOL for t in types), 'Boolean operator needs booleans')
        return BOOL
    if op in ('lt', 'lte', 'gt', 'gte'):
        require(a == b and a.kind in ('integer', 'decimal', 'date'), 'Ordered comparison type/unit mismatch')
        return BOOL
    if op in ('days_between', 'add_days'):
        require(a == Type('date') and b == (INT if op == 'add_days' else a), 'Date type/unit mismatch')
        return a if op == 'add_days' else INT
    if op in ('len', 'contains', 'any_in', 'all_in', 'sum', 'min_of', 'max_of'):
        require(a.kind == 'array', op + ': array required')
        if op == 'len':
            return INT
        if b:
            require(b == (a.items if op == 'contains' else a), 'Array item type/unit mismatch')
            return BOOL
        require(a.items.kind in ('integer', 'decimal') or (op != 'sum' and a.items.kind == 'date'),
                'Invalid aggregate items')
        return a.items
    if op in ('multiply_decimal', 'divide_decimal'):
        require(a.kind == b.kind == 'decimal' and isinstance(args[2], str) and args[2] in ROUNDING,
                'Expected two decimals and literal rounding mode')
    elif op == 'floor_divide':
        require(a.kind == b.kind == 'integer', 'floor_divide requires integers')
    elif op == 'multiply':
        require({a.kind, b.kind} <= {'integer', 'decimal'} and 'integer' in (a.kind, b.kind),
                'multiply requires numeric operands including an integer')
    else:
        require(a == b and a.kind in ('integer', 'decimal'), 'Arithmetic type/unit mismatch')
        return a
    if op in ('multiply', 'multiply_decimal'):
        require(a.unit is None or b.unit is None, 'Multiplication supports at most one unit')
        return (b if a.kind == 'integer' else a)._replace(unit=a.unit or b.unit)
    require(b.unit is None or a.unit == b.unit, 'Division unit mismatch')
    return a._replace(unit=a.unit if b.unit is None else None)


def validate(spec):
    strict_object(spec, {'version', 'id', 'title', 'inputs', 'rules'}, {'knowledge'})
    language_for(spec)
    version = spec['version']
    require(isinstance(spec['id'], str) and ID.fullmatch(spec['id']), 'Invalid specification id')
    text(spec['title'], 'title')
    require(isinstance(spec['inputs'], dict), 'inputs must be an object')
    for name, descriptor in spec['inputs'].items():
        require(isinstance(name, str) and NAME.fullmatch(name), 'Invalid input name')
        validate_type(descriptor, 'input ' + name, version)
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
            outputs[ident] = BOOL
        elif kind != 'review':
            outputs[ident] = validate_type(rule['output'], 'output ' + ident, version if kind == 'decision' else 1)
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
            actual = expression_type(expr, spec['inputs'], outputs, refs, version=version)
            require(actual == expected or (expected.nullable and actual in (NULL, expected.base())),
                    rule['id'] + ': expression type/unit mismatch')

        kind = rule['kind']
        if kind == 'constraint':
            typed(rule['assert'], BOOL)
        elif kind in ('decision', 'transition'):
            require(isinstance(rule['cases'], list), 'cases must be array')
            seen = set()
            for case in rule['cases']:
                fields = {'id', 'when', 'then'} if kind == 'decision' else {'id', 'from', 'event', 'when', 'to'}
                strict_object(case, fields, label='case')
                ident = case['id']
                require(isinstance(ident, str) and ID.fullmatch(ident) and ident not in seen, 'Invalid/duplicate case id')
                seen.add(ident)
                typed(case['when'], BOOL)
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
                for field in ('state', 'event'):
                    source = rule[field]
                    typed(source, Type('string'))
                    if version == 2:
                        descriptor = {}
                        if isinstance(source, dict) and 'input' in source:
                            descriptor = spec['inputs'][source['input']]
                        elif isinstance(source, dict) and 'rule' in source:
                            descriptor = by_id[source['rule']]['output']
                        require('enum' in descriptor, 'Transition ' + field + ' needs string enum')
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
    if expr is None or type(expr) in (int, str, bool):
        return expr
    if pair := literal(expr):
        return checked(*pair, 'literal')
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
    left = value(0)
    if op == 'is_null':
        return left is None
    if op == 'coalesce':
        return value(1) if left is None else left
    if op == 'len':
        return len(left)
    if op == 'sum':
        if left.scale is None:
            return sum(left)
        total = Decimal((0, (0,), -left.scale))
        for item in left:
            total = decimal_operation('add', total, item)
        return total
    if op in ('min_of', 'max_of'):
        require(left, op + ' on empty array')
        return (min if op == 'min_of' else max)(left)
    right = value(1)
    if op == 'contains':
        return right in left
    if op in ('any_in', 'all_in'):
        members = set(right)
        return (any if op == 'any_in' else all)(v in members for v in left)
    if op == 'days_between':
        return (right - left).days
    if op == 'add_days':
        try:
            return left + timedelta(days=right)
        except OverflowError:
            raise ValueError('add_days out of range') from None
    if op in ('multiply_decimal', 'divide_decimal'):
        return decimal_operation(op, left, right, args[2])
    if op in ('add', 'subtract', 'multiply') and (isinstance(left, Decimal) or isinstance(right, Decimal)):
        return decimal_operation(op, left, right)
    functions = {'eq': lambda: left == right, 'ne': lambda: left != right,
                 'lt': lambda: left < right, 'lte': lambda: left <= right,
                 'gt': lambda: left > right, 'gte': lambda: left >= right,
                 'add': lambda: left + right, 'subtract': lambda: left - right,
                 'multiply': lambda: left * right, 'floor_divide': lambda: divide(left, right)}
    return functions[op]()


def evaluate(spec, inputs, *, trace=None):
    """Optionally record selected cases without changing the evaluation result."""
    ordered = validate(spec)
    inputs = check_inputs(inputs, spec['inputs'])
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
            result = checked(external(result), rule['output'], ident + ' output')
        if trace is not None:
            if kind == 'constraint':
                trace[ident] = {'passed': result}
                assertion = rule['assert']
                if isinstance(assertion, dict) and assertion.get('op') in ('lt', 'lte', 'gt', 'gte', 'eq', 'ne'):
                    trace[ident]['equal'] = expr(assertion['args'][0]) == expr(assertion['args'][1])
            else:
                trace.setdefault(ident, {})['case'] = selected
        results[ident] = result
    return {'results': {k: external(v) for k, v in results.items()}, 'constraints_passed': all(constraints), 'unverified': sorted(unverified)}
