"""Primitive runtime shared by the reference evaluator and emitted policy modules."""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_value(value, descriptor, label):
    expected = {'integer': int, 'boolean': bool, 'string': str}[descriptor['type']]
    require(type(value) is expected, label + ': expected ' + descriptor['type'])
    if 'enum' in descriptor:
        require(value in descriptor['enum'], label + ': value outside enum')
    for key, compare in [('minimum', lambda a, b: a >= b), ('maximum', lambda a, b: a <= b)]:
        if key in descriptor:
            require(compare(value, descriptor[key]), label + ': violates ' + key)
    return value


def check_inputs(inputs, definitions):
    require(isinstance(inputs, dict) and set(inputs) == set(definitions), 'Input fields must match specification exactly')
    for key in sorted(definitions):
        check_value(inputs[key], definitions[key], 'input ' + key)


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
