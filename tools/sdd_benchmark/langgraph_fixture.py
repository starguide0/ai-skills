"""Verification-owner preparation; never edits application, canonical IR or oracle."""
import copy
import hashlib
import json
from pathlib import Path
import langgraph_checks as checks
import series
import sdd
import workflow_worker as worker
from langgraph_verification import canonical_inputs


def sha(text):return hashlib.sha256(text.encode('utf-8')).hexdigest()


def prepare(bridge,args):
    project=bridge.project;path=sdd.safe(project,'.sdd/runtime/semantic-probe.json')
    value=series.load_json(path);cfg=series.load_json(project/'.sdd/config.json')
    if value.get('unresolved'):return # The ordinary checker must report unresolved meaning.
    hashes={d['path']:sdd.digest(project/d['path']) for d in cfg['documents']}
    if value.get('canonical_hashes')!=hashes or value.get('source_sha256')!=sdd.digest(project/'service.py'):
        raise ValueError('Verification preparation inputs are stale')
    canonical_rows=canonical_inputs(project,cfg)
    observed=sdd.safe(project,'evidence/prior-state.json');observed_hash=sdd.digest(observed)
    protected={'.sdd/config.json':sdd.digest(project/'.sdd/config.json'),'service.py':value['source_sha256'],
        'evidence/prior-state.json':observed_hash,**hashes,**{row['path']:row['sha256'] for row in canonical_rows}}
    artifacts=[('base',value)]+[(str(i),item) for i,item in enumerate(value.get('extensions',[]))]
    key=sdd.object_hash({'protected_inputs':protected,'scripts':[(name,sha(checks.fixture_script(item))) for name,item in artifacts]})
    cache=bridge.report.setdefault('verification_preparations',{})
    if key in cache:return
    target=None
    for name,item in artifacts:
        execution=checks.execute_probe(project,checks.fixture_script(item))
        if execution['exit_code']:
            target=(name,item,execution);break
    if target is None:
        cache[key]={'status':'passed','stage':bridge.stage};bridge.persist();return
    name,item,execution=target
    return bridge.correct('test_fixture',{'artifact':name,'failure':execution},
        lambda:amend(bridge,args,value,cfg,hashes,canonical_rows,observed,observed_hash,protected,key,name,item,execution))


def amend(bridge,args,value,cfg,hashes,canonical_rows,observed,observed_hash,protected,key,name,item,execution):
    project=bridge.project;path=sdd.safe(project,'.sdd/runtime/semantic-probe.json')
    cache=bridge.report.setdefault('verification_preparations',{})
    documents=[{'path':d['path'],'sha256':hashes[d['path']],'content':spec} for d,spec in zip(cfg['documents'],checks.specifications(project))]
    references=[d['path']+'#/rules/'+str(i) for d in documents for i,_ in enumerate(d['content']['rules'])]
    references.append('verification:read-only-original-evidence')
    schema=worker.obj({'result':worker.obj({'status':{'type':'string','enum':['verification_support_defect','implementation_defect','unresolved']},
        'reason':{'type':'string'},'normative_references':worker.strings(references),
        'insertions':{'type':'array','items':worker.obj({'before_line':{'type':'integer'},'code':{'type':'string'}})},
        'byte_comparators':worker.strings(checks.comparison_helpers(item['script']))})})
    context={'canonical':documents,'source':(project/'service.py').read_text(encoding='utf-8'),
        'source_role':'Observation only; derive expected behavior from canonical rules.',
        'registered_canonical_inputs':canonical_rows,'verification_artifact':item,
        'retained_data_original':{'path':'evidence/prior-state.json','sha256':observed_hash,'content':series.load_json(observed),'role':'Observation, not policy'},
        'failure':execution,'artifact':name,'comparison_helpers':checks.comparison_helpers(item['script']),
        'workflow_contract':{'verification:read-only-original-evidence':'Original retained-state evidence is read-only. File-byte equality is evidence integrity, not a public service response.'}}
    proposal=bridge.verification_reply('verification-fixture-author',
        'Classify this failed supplemental test against the approved specification. Return implementation_defect if application behavior violates it, '
        'or unresolved if no safe conclusion is justified. Never change application, specifications, expected answers or existing test statements. '
        'For a verification_support_defect you may ONLY add at most 12 top-level fixture calls/assertions before original statement line numbers '
        '(use existing fixture helper functions, no assignments/imports/rebinding/control flow), or select an eligible byte comparator. '
        'A byte comparator adds a deterministic bytes-only equality branch to a pure JSON equality helper, retaining its original JSON assertion. '
        'Do not select it for business-response values. For a fixture missing a precondition, preserve the original case intent and every independent cause of its expected outcome. '
        'Check relevant unchanged and changed cases without introducing another invalid precondition. Cite actual normative references. '
        'If the test needs different assertions or helper rewrites beyond these operations, return unresolved. No tools.\n'+json.dumps(context,ensure_ascii=True),schema)
    if proposal['status']!='verification_support_defect':
        if proposal['insertions'] or proposal['byte_comparators']:raise ValueError('Non-amendment classification contains edits')
        if proposal['status']=='unresolved':bridge.retry_stop('unresolved_test_meaning',proposal['reason'])
        cache[key]={'status':proposal['status'],'stage':bridge.stage,'reason':proposal['reason']};bridge.persist();return
    if not proposal['normative_references'] or not set(proposal['normative_references'])<=set(references):raise ValueError('Verification amendment has no valid normative basis')
    if proposal['insertions'] and not any(r.startswith('specs/') for r in proposal['normative_references']):raise ValueError('Fixture changes require service-rule evidence')
    candidate=copy.deepcopy(value);artifact=candidate if name=='base' else candidate['extensions'][int(name)]
    artifact['fixture_insertions']=item.get('fixture_insertions',[])+proposal['insertions']
    artifact['byte_comparators']=sorted(set(item.get('byte_comparators',[]))|set(proposal['byte_comparators']))
    rendered=checks.fixture_script(artifact)
    if rendered==checks.fixture_script(item):raise ValueError('Verification amendment is a no-op')
    binding=sdd.object_hash({'protected_inputs':protected,'original_script':sha(item['script']),'proposal':proposal})
    review_schema=worker.obj({'result':worker.obj({'verdict':{'type':'string','enum':['pass','reject','inconclusive']},
        'binding':{'type':'string','enum':[binding]},'reason':{'type':'string'},'normative_references':worker.strings(references)})})
    review_context={**context,'binding':binding,'proposal':proposal,'python_constraints':{
        'original_script_sha256':sha(item['script']),'original_statements_preserved':True,
        'allowed':'Setup insertions and deterministic byte-only compatibility; original expected answers remain unchanged.'}}
    review=bridge.verification_reply('verification-fixture-reviewer',
        'Independently review this verification-support proposal. Approve only if canonical rules justify the exact setup or byte-compatibility change, '
        'the old test intent and coverage are preserved, and the proposal does not hide an implementation defect or change business expectations. '
        'Reject workarounds selected merely because current code passes. A source-based implementation defect must stay a failure. '
        'Track all relevant state and independent preconditions across the whole fixture, rather than assuming one changed condition determines the result. Do not edit or execute anything.\n'+json.dumps(review_context,ensure_ascii=True),review_schema)
    if review['verdict']!='pass' or review['binding']!=binding or not review['normative_references']:
        raise ValueError('Verification support amendment was not independently approved: '+review['reason'])
    if proposal['insertions'] and not any(r.startswith('specs/') for r in review['normative_references']):raise ValueError('Reviewer omitted the service-rule basis')
    trial=checks.execute_probe(project,rendered)
    record={'stage':bridge.stage,'change':args.change,'artifact':name,'binding':binding,'proposal':proposal,'review':review,
        'source_sha256':value['source_sha256'],'canonical_hashes':hashes,'original_script_sha256':sha(item['script']),
        'effective_script_sha256':sha(rendered),'execution':trial,'previous_revision':item.get('fixture_revision')}
    series.save(bridge.root/'fixture-amendments'/(binding+'.json'),record)
    # Approval depends on canonical meaning, not on making this implementation pass.
    # A stronger corrected fixture may expose an application defect; ordinary
    # registered verification and source repair must handle that failure.
    if any(sdd.digest(sdd.safe(project,name))!=digest for name,digest in protected.items()):
        raise ValueError('Approved inputs changed during verification preparation')
    artifact['fixture_revision']={k:record[k] for k in ('binding','proposal','review','original_script_sha256','effective_script_sha256')}
    sdd.write_json(path,candidate)
    bridge.report.setdefault('fixture_amendments',[]).append({k:record[k] for k in ('stage','change','binding','artifact','original_script_sha256','effective_script_sha256')})
    cache[key]={'status':'amended','stage':bridge.stage};bridge.persist()
