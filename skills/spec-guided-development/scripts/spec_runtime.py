"""Primitive runtime for the reference evaluator."""


import re
from datetime import date
from decimal import Decimal, localcontext, ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_DOWN, ROUND_UP

ROUNDING = {'HALF_UP': ROUND_HALF_UP, 'HALF_EVEN': ROUND_HALF_EVEN, 'DOWN': ROUND_DOWN, 'UP': ROUND_UP}
VALUE_TYPES = {'integer': int, 'boolean': bool, 'string': str, 'decimal': str, 'date': str, 'array': list}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def scalar(value, descriptor, label):
    kind = descriptor['type']
    require(type(value) is VALUE_TYPES[kind], label + ': expected ' + kind)
    if kind == 'decimal':
        require(re.fullmatch(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?', value)
                and len(value.partition('.')[2]) <= descriptor['scale'], label + ': invalid decimal')
        return Decimal(value)
    if kind == 'date':
        require(re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value), label + ': invalid date')
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ValueError(label + ': invalid date') from None
    return value


def external(value):
    if isinstance(value, Decimal):
        return format(value if value else value.copy_abs(), 'f')
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list):
        return [external(v) for v in value]
    return value


class Array(list):
    """Keep the element scale available even for an empty sum."""
    def __init__(self, values, descriptor):
        super().__init__(values)
        self.scale = descriptor.get('scale')


def checked(value, descriptor, label):
    """Parse wire values into typed operands, preserving fixed-point scale."""
    if value is None and descriptor.get('nullable'):
        return None
    parsed = scalar(value, descriptor, label)
    if descriptor['type'] == 'array':
        require(len(value) >= descriptor.get('min_items', 0), label + ': violates min_items')
        require(len(value) <= descriptor.get('max_items', 1000), label + ': violates max_items')
        items = [checked(v, descriptor['items'], label + ' item') for v in value]
        require(not descriptor.get('unique_items') or len(set(items)) == len(items),
                label + ': violates unique_items')
        return Array(items, descriptor["items"])
    if 'enum' in descriptor:
        require(any(parsed == scalar(v, descriptor, label) for v in descriptor['enum']),
                label + ': value outside enum')
    for key, compare in [('minimum', lambda a, b: a >= b), ('maximum', lambda a, b: a <= b)]:
        if key in descriptor:
            require(compare(parsed, scalar(descriptor[key], descriptor, label)), label + ': violates ' + key)
    if isinstance(parsed, Decimal):
        return Decimal(format(parsed, f".{descriptor['scale']}f"))
    return parsed


def check_value(value, descriptor, label):
    return external(checked(value, descriptor, label))


def decimal_operation(op, left, right, mode=None):
    if op == 'divide_decimal':
        require(right != 0, 'divide_decimal by zero')
    with localcontext() as ctx:
        # Include denominator digits to resolve near-ties before quantization.
        ctx.prec = len(Decimal(left).as_tuple().digits) + len(Decimal(right).as_tuple().digits) + 20
        if op == 'add':
            return left + right
        if op == 'subtract':
            return left - right
        if op == 'multiply':
            return left * right
        ctx.rounding = ROUNDING[mode]
        value = left / right if op == 'divide_decimal' else left * right
        return value.quantize(Decimal(1).scaleb(left.as_tuple().exponent))


def check_inputs(inputs, definitions):
    require(isinstance(inputs, dict) and set(inputs) == set(definitions), 'Input fields must match specification exactly')
    return {key: checked(inputs[key], definitions[key], 'input ' + key) for key in sorted(definitions)}


def divide(left, right):
    require(right != 0, 'floor_divide by zero')
    return left // right


def choose(matches, fallback, policy, label):
    require(policy == 'first' or len(matches) <= 1, label + ': multiple matching cases')
    return matches[0]() if matches else fallback()


def transition(matches, state, unmatched, label):
    require(len(matches) <= 1, label + ': multiple matching transitions')
    require(matches or unmatched == 'stay', label + ': unmatched transition')
    return matches[0] if matches else state
