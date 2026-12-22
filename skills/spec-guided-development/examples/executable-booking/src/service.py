"""Reservation service with independent input validation and state updates."""


def reserve(values):
    if not isinstance(values, dict) or set(values) != {'event', 'requested', 'seats', 'state'}:
        raise ValueError('Input fields must match specification exactly')
    for key in sorted(values):
        value = values[key]
        if key in ('requested', 'seats'):
            if type(value) is not int:
                raise ValueError(f'input {key}: expected integer')
            if value < (1 if key == 'requested' else 0):
                raise ValueError(f'input {key}: violates minimum')
        else:
            if not isinstance(value, str):
                raise ValueError(f'input {key}: expected string')
            allowed = ('pending', 'confirmed') if key == 'state' else ('confirm', 'wait')
            if value not in allowed:
                raise ValueError(f'input {key}: value outside enum')

    capacity = values['seats'] >= values['requested']
    accepted = capacity and values['state'] == 'pending' and values['event'] == 'confirm'
    stored = {'seats': values['seats'], 'state': values['state']}
    if accepted:
        stored['seats'] -= values['requested']
        stored['state'] = 'confirmed'
    return {'accepted': accepted, 'capacity': capacity, 'stored': stored}
