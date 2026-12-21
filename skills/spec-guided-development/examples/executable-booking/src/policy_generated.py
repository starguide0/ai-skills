# Generated from sdd-ir/1; edit the canonical specification.
import json
import sys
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

SPEC_SHA256 = '250e1cf312f28ba976697e8f5c980fc2ca00894031458db2cd7764d2b0b1283e'
TOOL_SHA256 = '1ab8a32e590291ca38dea0c785938529f966aed508e2842188a611c548c9a02b'
INPUTS = {'event': {'enum': ['confirm', 'wait'], 'type': 'string'}, 'requested': {'minimum': 1, 'type': 'integer', 'unit': 'seat'}, 'seats': {'minimum': 0, 'type': 'integer', 'unit': 'seat'}, 'state': {'enum': ['pending', 'confirmed'], 'type': 'string'}}

def evaluate(inputs):
    check_inputs(inputs, INPUTS)
    results = {}
    constraints = []
    results['capacity'] = (inputs['seats'] >= inputs['requested'])
    constraints.append(results['capacity'])
    matches = []
    if (results['capacity'] and ((inputs['event'] == 'confirm') and (inputs['state'] == 'pending'))):
        matches.append(lambda: True)
    results['accept'] = choose(matches, lambda: False, 'unique', 'accept')
    check_value(results['accept'], {'type': 'boolean'}, 'accept output')
    state = inputs['state']
    event = inputs['event']
    check_value(state, {'enum': ['pending', 'confirmed'], 'type': 'string'}, 'next-state current state')
    matches = []
    if state == 'pending' and event == 'confirm' and (results['accept']):
        matches.append('confirmed')
    results['next-state'] = transition(matches, state, 'stay', 'next-state')
    check_value(results['next-state'], {'enum': ['pending', 'confirmed'], 'type': 'string'}, 'next-state output')
    matches = []
    if results['accept']:
        matches.append(lambda: (inputs['seats'] - inputs['requested']))
    results['remaining'] = choose(matches, lambda: inputs['seats'], 'unique', 'remaining')
    check_value(results['remaining'], {'minimum': 0, 'type': 'integer', 'unit': 'seat'}, 'remaining output')
    return {'results': results, 'constraints_passed': all(constraints), 'unverified': []}

if __name__ == '__main__':
    try:
        result = evaluate(json.load(sys.stdin))
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except (ValueError, TypeError, KeyError) as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=True))
        sys.exit(1)
