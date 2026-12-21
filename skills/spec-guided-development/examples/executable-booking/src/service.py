"""Example handwritten service integration around generated policy decisions."""
from policy_generated import evaluate


def reserve(values):
    decisions = evaluate(values)['results']
    stored = {'seats': values['seats'], 'state': values['state']}
    if decisions['accept']:
        stored['seats'] -= values['requested']
        stored['state'] = decisions['next-state']
    return {'accepted': decisions['accept'], 'capacity': decisions['capacity'], 'stored': stored}
