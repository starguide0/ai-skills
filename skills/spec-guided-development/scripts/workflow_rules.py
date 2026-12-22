"""Small typed project policy; obligations are additive and lifecycle gates are fixed."""
import copy
import fnmatch
import hashlib
import json
from pathlib import Path

from spec_runtime import require
from spec_ir import read_data

DEFAULTS = Path(__file__).resolve().parents[1]/'assets/workflow-defaults.json'
FACT_TYPES = {'risk':str,'specification_changed':bool,'verification_changed':bool,'implementation_paths':list,
              'affected_documents':list,'has_manual_criteria':bool}
REQUIRED_FACTS = {'risk','specification_changed','implementation_paths','affected_documents','has_manual_criteria'}
CHECKPOINTS = {'approval','completion_confirmation'}
LIMITS = {'max_plans':(1,5),'max_question_rounds':(1,100),'max_repairs':(0,10),'timeout':(1,1800),'source_chars':(1,2_000_000)}


def condition(value, facts=None, depth=0):
    require(depth<=16,'Workflow condition nesting exceeds 16')
    require(isinstance(value,dict) and bool(value),'Invalid condition')
    if set(value) in ({'all'},{'any'}):
        op=next(iter(value));items=value[op]
        require(isinstance(items,list) and 0<len(items)<=32,'Condition needs 1..32 operands')
        results=[condition(item,facts,depth+1) for item in items]
        return all(results) if op=='all' else any(results)
    if set(value)=={'not'}:
        return not condition(value['not'],facts,depth+1)
    require(set(value) in ({'fact','equals'},{'fact','contains'},{'fact','matches'}),'Unknown condition operator')
    name=value['fact'];require(isinstance(name,str) and name in FACT_TYPES,'Unknown workflow fact')
    op=next(k for k in value if k!='fact');expected=FACT_TYPES[name];operand=value[op]
    if op=='equals':
        require(expected in (str,bool) and type(operand) is expected,'Condition type mismatch')
        if name=='risk':require(operand in ('low','medium','high'),'Unknown risk')
    elif op=='contains':
        require(expected is list and isinstance(operand,str) and bool(operand),'contains needs list/string')
    else:
        require(expected is list and isinstance(operand,list) and 0<len(operand)<=32 and
                all(isinstance(s,str) and bool(s) for s in operand),'matches needs list/patterns')
    if facts is None:return False
    require(name in facts and type(facts[name]) is expected,'Missing or invalid workflow fact: '+name)
    actual=facts[name]
    if op=='equals':return actual==operand
    if op=='contains':return operand in actual
    return any(fnmatch.fnmatchcase(item,pattern) for item in actual for pattern in operand)


def load(cfg):
    default=read_data(DEFAULTS);value=cfg.get('workflow',{})
    require(isinstance(value,dict) and set(value)<=set(default),'Unknown workflow setting')
    result=copy.deepcopy(default)
    for key,items in value.items():
        if key in ('models','limits','diff_test'):
            require(isinstance(items,dict) and set(items)<=set(default[key]),'Unknown workflow '+key)
            if key=='models':
                for role,settings in items.items():
                    require(isinstance(settings,dict) and set(settings)<=set(default[key][role]),'Unknown role setting')
                    result[key][role].update(settings)
            else:result[key].update(items)
        else:result[key]=copy.deepcopy(items)
    require(type(result['version']) is int and result['version']==1 and type(result['enabled']) is bool,'Invalid workflow version/enabled')
    from spec_tdd import ENVIRONMENTS
    require(result['tdd_mode'] in ('off', 'red_green'), 'Invalid tdd_mode')
    envs = result['app_environments']
    require(isinstance(envs, list) and all(isinstance(e, str) and e in ENVIRONMENTS for e in envs)
            and len(envs) == len(set(envs)), 'Invalid app_environments')
    diff = result['diff_test']
    require(type(diff['enabled']) is bool and type(diff['include_invalid']) is bool
            and type(diff['count']) is int and diff['count'] >= 0 and type(diff['seed']) is int,
            'Invalid diff_test settings')
    for key,(low,high) in LIMITS.items():
        v=result['limits'][key];require(type(v) is int and low<=v<=high,'Invalid limit: '+key)
    for role,settings in result['models'].items():
        require(isinstance(settings['model'],str) and bool(settings['model'].strip()) and
                settings['effort'] in ('low','medium','high','xhigh'),'Invalid explicit role model: '+role)
    import spec_integration
    names={item['name'] for item in cfg['checks']} | spec_integration.check_names({'documents':cfg.get('documents',[])})
    if result['baseline_checks'] is None:result['baseline_checks']=sorted(names)
    def checks(values):
        require(isinstance(values,list) and all(isinstance(n,str) and n in names for n in values)
                and len(values)==len(set(values)),'Unknown/duplicate registered workflow check')
    checks(result['baseline_checks'])
    require(isinstance(result['repair_on'],list) and all(v in ('check_failure','review_findings') for v in result['repair_on']) and
            len(result['repair_on'])==len(set(result['repair_on'])),'Invalid repair_on')
    require(isinstance(result['rules'],list) and len(result['rules'])<=100,'Invalid workflow rules')
    ids=set()
    for rule in result['rules']:
        require(isinstance(rule,dict) and set(rule)=={'id','when','checks','require'},'Invalid workflow rule')
        require(isinstance(rule['id'],str) and bool(rule['id']) and rule['id'] not in ids,'Duplicate/invalid workflow rule')
        ids.add(rule['id']);condition(rule['when']);checks(rule['checks'])
        require(isinstance(rule['require'],list) and all(v in CHECKPOINTS for v in rule['require']) and
                len(rule['require'])==len(set(rule['require'])),'Unknown/duplicate checkpoint')
    result['registration_sha256']=hashlib.sha256(json.dumps(cfg,sort_keys=True,ensure_ascii=True).encode()).hexdigest()
    return result


def decide(policy,facts):
    normalized=dict(facts)
    if 'verification_changed' not in normalized:normalized['verification_changed']=False
    require(REQUIRED_FACTS<=set(normalized) and all(type(normalized[n]) is t for n,t in FACT_TYPES.items()),'Missing/invalid workflow facts')
    require(normalized['risk'] in ('low','medium','high'),'Invalid risk fact')
    require(all(isinstance(v,str) for n,t in FACT_TYPES.items() if t is list for v in normalized[n]),'Invalid list fact')
    selected=set(policy['baseline_checks']);required=set();matched=[]
    for rule in policy['rules']:
        if condition(rule['when'],normalized):
            matched.append(rule['id']);selected.update(rule['checks']);required.update(rule['require'])
    return {'checks':sorted(selected),
            'approval':normalized['specification_changed'] or normalized['verification_changed'] or 'approval' in required,
            'completion_confirmation':'completion_confirmation' in required,'matched_rules':matched}


def fingerprint(policy, trust_identity=None):
    folder=Path(__file__).parent
    names=('workflow_rules.py','workflow.py','workflow_graph.py','workflow_worker.py','workflow_chat.py','workflow_questions.py','workflow_registration.py','workflow_content_review.py','trust_baseline.py','write_guard.py','sdd.py','pipeline.py','codex_review.py','model_settings.py',
           'process_runner.py','freshness.py','hooks.py','spec_artifacts.py','spec_ir.py','spec_runtime.py','spec_tool.py','spec_tdd.py','spec_kdt.py','spec_adapters.py','sdd_ci.py',
           'spec_integration.py','spec_changes.py','spec_content.py','project_context.py')
    import workflow_policy
    import workflow_graph
    payload={'policy':policy,'operating_policy':workflow_policy.fingerprint(),
        'execution_runtime':workflow_graph.runtime_identity(),
        'requirements':hashlib.sha256((folder.parent/'requirements-workflow.txt').read_bytes()).hexdigest(),
        'worker_language_reference':hashlib.sha256((folder.parent/'references/executable-specifications.md').read_bytes()).hexdigest(),
        'engine':{name:hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in names}}
    if trust_identity is not None:
        payload['trust_identity']=trust_identity
    return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
