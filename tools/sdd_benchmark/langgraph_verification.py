"""Bounded evidence-only follow-up; never returns a fabricated reviewer verdict."""
import ast
import copy
import json
from pathlib import Path

import codex_review
import sdd
import workflow_worker
import langgraph_checks


def projection_inputs(root,cfg,expected=None):
    """Provide exact registered generated interfaces, never infer them from IR."""
    root=Path(root).resolve()
    inputs={}
    for doc in cfg['documents']:
        if not doc.get('structured'):continue
        name=doc['structured']['python']
        if expected is not None:
            if name not in expected or expected[name] is None:raise ValueError('Projection missing from bound review inputs: '+name)
            inputs[name]=expected[name]
        else:
            path=sdd.safe(root,name)
            if not path.is_file():raise FileNotFoundError('Generated projection missing: '+name)
            inputs[name]=sdd.digest(path)
    return codex_review.source_inputs(root,{'inputs':inputs})


def append_assertions(previous,reply,call_id):
    if reply['action']!='append_checks' or reply['unresolved']:raise ValueError('Evidence extension requires settled approved meaning')
    tree=ast.parse(reply['additional_script'])
    if not any(isinstance(n,ast.Assert) for n in ast.walk(tree)):raise ValueError('Additional checks require explicit assertions')
    result=copy.deepcopy(previous)
    result.setdefault('extensions',[]).append({'script':reply['additional_script'],'reason':reply['reason'],
        'criteria':reply['criterion_ids'],'generation_call':call_id,'author':'actual verification AI'})
    return result


def review_with_evidence(bridge,args):
    first,code=codex_review.dispatch(args)
    if code==0:return first,code
    state=sdd.read_json(sdd.state_path(bridge.project,args.change))
    verdict=state.get('review_result') or {}
    if verdict.get('verdict')!='inconclusive':return first,code
    cfg=sdd.config(bridge.project);assessment=sdd.assess(bridge.project,cfg,state)
    if not assessment['approval_current'] or not assessment['mechanically_ready'] or assessment['problems']:return first,code
    path=bridge.project/'.sdd/runtime/semantic-probe.json';old=sdd.read_json(path)
    if old.get('source_sha256')!=sdd.digest(bridge.project/'service.py'):return first,code
    if old.get('canonical_hashes')!={d['path']:sdd.digest(bridge.project/d['path']) for d in cfg['documents']}:return first,code
    return bridge.correct('test_evidence',{'findings':verdict['findings']},
        lambda:extend_evidence(bridge,args,first,code,state,cfg,old))


def extend_evidence(bridge,args,first,code,state,cfg,old):
    verdict=state['review_result']
    rounds=bridge.report.setdefault('evidence_rounds',{})
    rounds[args.change]=rounds.get(args.change,0)+1;bridge.persist()
    criteria=state['approval']['package']['criteria'];ids=[c['id'] for c in criteria]
    schema=workflow_worker.obj({'result':workflow_worker.obj({
        'action':{'type':'string','enum':['append_checks','needs_policy','insufficient_context']},
        'additional_script':{'type':'string'},'reason':{'type':'string'},
        'criterion_ids':{'type':'array','items':{'type':'string','enum':ids}},
        'unresolved':{'type':'array','items':{'type':'string'}}})})
    context={'review_findings':verdict['findings'],'criteria':criteria,'canonical':langgraph_checks.specifications(bridge.project),
        'registered_projection_inputs':projection_inputs(bridge.project,cfg,state['review_request']['inputs']),
        'verification_ownership':bridge.freeze.get('verification_ownership',{}),
        'source':(bridge.project/'service.py').read_text(encoding='utf-8'),'existing_assertions':old,
        'prior_actual_data':sdd.read_json(bridge.project/'evidence/prior-state.json'),
        'current_stage_activities':bridge.current_activities()}
    prompt=('You are an independent verification-evidence author. The actual reviewer returned inconclusive. '
        'Determine whether missing execution evidence can be supplied from already approved rules. '
        'For a coverage gap, return append_checks with a self-contained Python script using explicit assertions, '
        'sys.path.insert(0,"/app") and import service. It runs separately in read-only Docker AFTER all existing scripts. '
        'Do not rewrite or weaken existing assertions, edit application/specifications, or infer expected outcomes from code. '
        'For an approved criterion about generated policy execution, use the supplied version-bound registered_projection_inputs to learn its public callable interface and verify that original version before evaluating it. Expected policy values still come from canonical rules. '
        'Exercise the exact missing state profiles, including migrated real prior data combined with current-stage activities '
        'when the criterion concerns mixed old/new data. Use public operations and preserve the contract clock. '
        'Return needs_policy when essential business meaning is unsettled, insufficient_context when original evidence is '
        'unavailable; do not invent a policy or new requirement merely to satisfy a finding. '
        'No tools or host execution. Return only the schema result.\n'+json.dumps(context,ensure_ascii=True))
    reply=bridge.verification_reply('semantic-evidence-author',prompt,schema)
    if reply['action']!='append_checks' or reply['unresolved']:
        bridge.report.setdefault('evidence_stops',[]).append({'change':args.change,'reply':reply});bridge.persist()
        bridge.retry_stop('unresolved_evidence',reply)
    if not reply['criterion_ids'] or not set(reply['criterion_ids'])<=set(ids):raise ValueError('Unknown evidence criterion')
    value=append_assertions(old,reply,len(bridge.calls))
    sdd.write_json(path,value)
    sdd.write_json(bridge.root/'evidence-extensions'/(str(len(bridge.calls))+'.json'),
        {'change':args.change,'before_script':old['script'],'reply':reply,'source_unchanged':True,'canonical_unchanged':True})
    # Preparation reruns real registered checks. A new failing assertion is handled
    # by the Workflow's guarded verification node, not by editing a review result.
    second,code=codex_review.dispatch(args)
    return second,code
