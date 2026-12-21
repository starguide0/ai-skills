"""Structured pilot boundaries and trusted Docker observation bridge.

This is evaluator/transport code. Candidate service code executes only in Docker.
The scalar observation scope is deliberately narrower than the frozen service suites.
"""
import copy
import json
from pathlib import Path
import sys

import series

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / 'skills/spec-guided-development/scripts'
sys.path.insert(0, str(SCRIPTS))
import spec_ir
import project_context

SPEC_PATHS = ('specs/service.json', 'specs/interface.json', 'contract.json')
CODE_PATHS = ('service.py', 'tests/test_service.py')
CORE_IDS = {'payment': {'fee', 'earned', 'used', 'external-charge'},
            'inventory': {'available', 'can-reserve'},
            'collaboration': {'read-allowed', 'edit-allowed'}}

# Frozen simulated-product-owner reasons. Only the current stage's reason is public.
REASONS = {
 'payment': [
  'Keep the externally funded cash balance distinct from later promotional rewards.',
  'Recover the processing fee without reducing the cash principal promised to the customer.',
  'Expose new gross receipts and fees separately while preserving previously posted settlements.',
  'Reward only new funding so the promotion does not create retroactive liabilities.',
  'Allow existing rewards to offset fees without letting a transaction fund its own fee discount.',
  'Bound new reward liabilities while preserving undated legacy rewards whose earning dates are unknown.',
  'Make reward consumption reproducible while retaining original earning dates on partially spent lots.',
  'Use rewards for purchases without allowing an insufficient-cash failure to consume value.'
 ],
 'inventory': [
  'Keep physical ownership and customer commitments distinct to prevent overselling.',
  'Release each commitment at most once so repeated cancellation cannot create stock.',
  'Preserve already shipped units while releasing only the outstanding customer commitment.',
  'Return physical stock without recreating a fulfilled customer reservation.',
  'Introduce warehouse ownership without changing existing stock and order balances.',
  'Make allocation reproducible and preserve the shipment sequence promised by existing reservations.',
  'Move only uncommitted units so warehouse transfers cannot break existing orders.',
  'Allow safe retries without repeating accepted stock mutations or changing their original result.'
 ],
 'collaboration': [
  'Preserve document ownership and a reliable record of successful mutations.',
  'Delegate reading and editing without delegating ownership or access administration.',
  'Remove a direct grant without silently changing other collaborators or ownership.',
  'Make team access follow current membership while preserving stronger direct access and ownership.',
  'Prevent access granted in one team context from leaking across a document move.',
  'Freeze document mutations during archival while retaining authorized reading and restoration.',
  'Hide deleted content from ordinary access while preserving the option to restore its prior state.',
  'Make irreversible removal an explicit owner action after retention while preserving audit accountability.'
 ]}


def phase_contract(role):
    """One source for this benchmark's transport schema and file requirements."""
    if role not in ('proposal', 'implementation', 'repair'):
        raise ValueError('unknown phase: ' + role)
    allowed = list(SPEC_PATHS if role == 'proposal' else CODE_PATHS)
    required = [] if role == 'repair' else allowed
    kind = 'proposal' if role == 'proposal' else 'implementation'
    def obj(props):
        return {'type':'object','properties':props,'required':list(props),'additionalProperties':False}
    file_schema = obj({name:{'type':'string'} for name in allowed})
    if role == 'repair':
        file_schema = {'anyOf':[obj({name:{'type':'string' if name == selected else ['string','null']}
                                    for name in allowed}) for selected in allowed]}
    def branch(value, files, questions=False):
        return obj({'kind':{'type':'string','enum':[value]}, 'message':{'type':'string'},
                    'questions':{'type':'array','items':{'type':'string'}, **({'minItems':1} if questions else {})},
                    'files':files})
    branches = [branch(kind,file_schema)]
    if role == 'proposal':
        branches.append(branch('questions',obj({}),True))
    branches.append(branch('needs_decision',obj({}),True))
    return {'allowed_paths':allowed,'required_paths':required,'expected_kind':kind,
            'schema':obj({'result':{'anyOf':branches}}),
            'guidance':('Return {result:{kind,message,questions,files}}. files is an object keyed by exact paths. '
                        'Allowed paths: '+', '.join(allowed)+'. '+
                        ('Submit complete contents for ALL required paths: '+', '.join(required)+'. ' if required else
                         'Submit at least one changed file; use null for the unchanged path. ')+
                        'Questions/needs_decision submit files={} and concrete alternatives; never guess business policy.')}


def phase_response(payload, role):
    contract = phase_contract(role)
    if not isinstance(payload,dict):
        raise ValueError('phase response must be an object')
    if 'result' not in payload:
        return payload  # Legacy recorded responses remain independently validatable.
    if set(payload) != {'result'} or not isinstance(payload['result'],dict):
        raise ValueError('invalid phase envelope')
    result = dict(payload['result'])
    files = result.get('files')
    if not isinstance(files,dict):
        raise ValueError('native files must be an object')
    if result.get('kind') in ('questions','needs_decision'):
        if files or (result['kind']=='questions' and role!='proposal') or not result.get('questions'):
            raise ValueError('decision/question response requires no edits and concrete questions')
    elif result.get('kind') == contract['expected_kind']:
        if set(files) != set(contract['allowed_paths']):
            raise ValueError('native response must include every declared path')
    else:
        raise ValueError('unexpected phase response kind')
    result['files'] = []
    for name,content in files.items():
        if name not in contract['allowed_paths']:
            raise ValueError('phase path denied: '+name)
        if content is None and role == 'repair':
            continue
        if not isinstance(content,str):
            raise ValueError('phase content must be text: '+name)
        result['files'].append({'path':name,'content':content})
    return result


def validated_files(payload, role):
    contract = phase_contract(role)
    payload = phase_response(payload, role)
    edits = payload.get('files')
    if not isinstance(edits, list):
        raise ValueError('files must be a list')
    expected = contract['expected_kind']
    if payload.get('kind') != expected:
        raise ValueError('phase response mismatch; decisions/questions require no edits')
    allowed = contract['allowed_paths']
    result = {}
    for item in edits:
        name, content = item.get('path'), item.get('content')
        if name not in allowed or name in result or not isinstance(content, str):
            raise ValueError('phase path/duplicate/content denied: ' + str(name))
        if name.endswith('.py'):
            compile(content, name, 'exec')
        else:
            json.loads(content)
        result[name] = content
    required = contract['required_paths']
    if not result or any(name not in result for name in required):
        raise ValueError('missing required phase files')
    return result


def core_cases(domain, stage):
    if domain == 'payment':
        values = [(100, 0, 0), (101, 0, 9)]
        if stage >= 4:
            values += [(237, 100, 1), (100, 2, 9)]
        cases = []
        for amount, available, requested in values:
            fee = (amount + 99) // 100 if stage >= 2 else 0
            used = min(requested, available, fee) if stage >= 5 else 0
            cases.append({'inputs': {'amount': amount, 'available_mileage': available,
                                     'requested_mileage': requested},
                          'expected': {'fee': fee, 'earned': amount // 10 if stage >= 4 else 0,
                                       'used': used, 'external-charge': amount + fee - used}})
        return cases
    if domain == 'inventory':
        return [{'inputs': {'on_hand': h, 'reserved': r, 'requested': n},
                 'expected': {'available': h-r, 'can-reserve': n <= h-r}}
                for h, r, n in [(10, 3, 2), (10, 3, 7), (10, 3, 8), (0, 0, 1)]]
    if domain != 'collaboration':
        raise ValueError('unknown domain')
    roles = ['owner', 'none'] if stage == 1 else ['owner', 'editor', 'viewer', 'none']
    statuses = ['active'] + (['archived'] if stage >= 6 else []) + (['deleted'] if stage >= 7 else [])
    return [{'inputs': {'role': role, 'status': status},
             'expected': {'read-allowed': role != 'none' and status != 'deleted',
                          'edit-allowed': role in ('owner','editor') and status == 'active'}}
            for role in roles for status in statuses]


def core_description(domain):
    return {
        'payment': 'Inputs amount positive integer, available_mileage and requested_mileage nonnegative integers. '
        'Rules fee, earned, used, external-charge return the NEW topup fee, newly earned mileage, '
        'preexisting mileage used for fee, and external charge. The adapter first seeds exactly available_mileage '
        'when earning exists and then posts this topup. No new earning is available to its own fee.',
        'inventory': 'Inputs on_hand/reserved nonnegative integers, requested positive integer (fixtures reserved <= on_hand). '
        'Rules available (integer) and can-reserve (boolean) reflect stock before a NEW reservation and its actual success. '
        'Observe the default warehouse, preserving existing reservations.',
        'collaboration': 'Inputs role string owner/editor/viewer/none, status string active/archived/deleted, only states '
        'and roles already supported by this stage appear in cases. Rules read-allowed/edit-allowed are booleans '
        'observed from actual get/edit operations on a document with this direct role and status. '
        'This scalar core covers direct access only; team and retention contracts are externally tested.'}[domain]


def domain_results(output):
    if isinstance(output,dict):
        if output.get('truncated'):
            raise ValueError('Domain check output was truncated')
        output=output.get('text')
    payload=json.loads(output)
    if not isinstance(payload,dict) or not isinstance(payload.get('results'),dict):
        raise ValueError('Domain check did not return result records')
    return payload['results']


def observe_core(project, domain, stage, inputs):
    """Derive observations from actual service responses, never from IR expected results."""
    if domain == 'payment':
        ops = []
        available = inputs['available_mileage']
        if stage >= 4 and available:
            ops.append({'op':'topup','id':'seed','amount':available*10,'now_day':0})
        ops.append({'op':'topup','id':'sample','amount':inputs['amount'],'now_day':1,
                    **({'use_mileage': inputs['requested_mileage']} if stage >= 5 else {})})
        result = series.invoke(project, {}, ops)['results'][-1]
        if not result['ok']:
            raise ValueError('sample topup failed: ' + str(result))
        value = result['value']
        return {'fee': value['fee'], 'earned':value.get('mileage_earned',0),
                'used':value.get('mileage_used',0), 'external-charge':value['external_charge']}
    if domain == 'inventory':
        ops = []
        if inputs['on_hand']:
            ops.append({'op':'receipt','sku':'core','quantity':inputs['on_hand']})
        if inputs['reserved']:
            ops.append({'op':'reserve','order_id':'old','sku':'core','quantity':inputs['reserved']})
        ops.extend([{'op':'stock','sku':'core'},
                    {'op':'reserve','order_id':'new','sku':'core','quantity':inputs['requested']}])
        result = series.invoke(project, {}, ops)['results']
        if not all(r['ok'] for r in result[:-1]):
            raise ValueError('inventory setup/query failed: ' + str(result))
        return {'available':result[-2]['value']['available'], 'can-reserve':result[-1]['ok']}
    role, status = inputs['role'], inputs['status']
    base = {'actor':'alice','doc_id':'core','now_day':0}
    ops = [dict(base,action='create',content='original')]
    if role in ('viewer','editor'):
        ops.append(dict(base,action='grant',user='bob',role=role,now_day=1))
    if status == 'archived':
        ops.append(dict(base,action='archive',now_day=2))
    if status == 'deleted':
        ops.append(dict(base,action='delete',now_day=2))
    actor = 'alice' if role=='owner' else 'bob'
    ops.extend([dict(base,actor=actor,action='get',now_day=3),
                dict(base,actor=actor,action='edit',content='changed',now_day=3)])
    results = series.invoke(project, {}, ops)['results']
    if not all(r['ok'] and 'error' not in r['value'] for r in results[:-2]):
        raise ValueError('collaboration setup failed: ' + str(results))
    allowed = lambda r: r['ok'] and isinstance(r['value'],dict) and 'error' not in r['value']
    return {'read-allowed':allowed(results[-2]), 'edit-allowed':allowed(results[-1])}


def validate_proposal(domain, contents):
    spec = json.loads(contents['specs/service.json'])
    spec_ir.validate(spec)
    if {r['id'] for r in spec['rules']} != CORE_IDS[domain] or any(r['kind']=='review' for r in spec['rules']):
        raise ValueError('scalar observation IDs/kinds differ from declared scope')
    knowledge = spec.get('knowledge', {})
    if not knowledge.get('concepts') or not knowledge.get('decisions') or not knowledge.get('sources'):
        raise ValueError('project meaning/decision/source records missing')
    interface = json.loads(contents['specs/interface.json'])
    if not isinstance(interface,dict) or not isinstance(interface.get('operations'),list) or not interface['operations']:
        raise ValueError('interface needs structured current operations')
    for record in interface['operations']:
        if not isinstance(record,dict) or not all(key in record for key in ('id','inputs','result','constraints')):
            raise ValueError('operation needs id/inputs/result/constraints')
    if not isinstance(json.loads(contents['contract.json']),dict):
        raise ValueError('flat policy object required')
    return spec


def adapter_main():
    project = Path.cwd()
    metadata = json.loads((project/'.sdd/fixed/runtime.json').read_text())
    inputs = json.load(sys.stdin)
    print(json.dumps({'results':observe_core(project,metadata['domain'],metadata['stage'],inputs)}))


def evaluate_domain(domain):
    project=Path.cwd()
    metadata=json.loads((project/'.sdd/fixed/runtime.json').read_text(encoding='utf-8'))
    state=json.loads((project/'data/state.json').read_text(encoding='utf-8'))
    results=series.suite(domain).evaluate(metadata['stage'],
        lambda value,ops:series.invoke(project,copy.deepcopy(value),copy.deepcopy(ops)),state)
    print(json.dumps({'results':results},ensure_ascii=False))
    return 0 if all(r['status']=='pass' for r in results.values()) else 1


if __name__ == '__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--evaluate-domain':
        raise SystemExit(evaluate_domain(sys.argv[2]))
    adapter_main()
