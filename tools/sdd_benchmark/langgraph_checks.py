"""Frozen-suite bridge. Candidate execution is delegated to the existing Docker runner."""
import argparse
import ast
import copy
import hashlib
import json
from pathlib import Path
import sys
import subprocess
import uuid
import re

import series
SCRIPTS=Path(__file__).resolve().parents[2]/'skills/spec-guided-development/scripts'
sys.path.insert(0,str(SCRIPTS))
import spec_ir


def policy_id(key):return 'policy-'+key.replace('_','-')


def policy_values(specifications, keys):
    """Observe the authored scalar policy; never fill a missing value from the oracle."""
    found={};wanted={policy_id(key):key for key in keys}
    for spec in specifications:
        relevant=[r for r in spec['rules'] if r['id'] in wanted]
        if not relevant:continue
        if spec['inputs']:raise ValueError('Policy observations must have no runtime inputs')
        for rule in relevant:
            key=wanted[rule['id']]
            if key in found or rule['kind']!='decision':raise ValueError('Duplicate/non-decision policy authority: '+key)
            found[key]=spec_ir.evaluate(spec,{})['results'][rule['id']]
    return found


def observation(project):
    return series.load_json(project/'evidence/prior-state.json')


def specifications(project):
    cfg=series.load_json(project/'.sdd/config.json')
    return [spec_ir.read_spec(project/d['path']) for d in cfg['documents']]


def canonical_policies(project, keys):return policy_values(specifications(project),keys)


def activities(project, metadata):
    stage=series.stage_for(series.suite(metadata['domain']),metadata['stage'])
    result=series.invoke(project,copy.deepcopy(metadata['state']),copy.deepcopy(stage['activities']))
    for item in result['results']:
        if not item['ok'] or (isinstance(item.get('value'),dict) and 'error' in item['value']):
            raise ValueError('Frozen stage activity failed: '+json.dumps(item))
    return result


def evaluate_suite(project):
    meta=observation(project);module=series.suite(meta['domain']);stage=series.stage_for(module,meta['stage'])
    after=activities(project,meta)
    results=module.evaluate(meta['stage'],lambda state,ops:series.invoke(project,copy.deepcopy(state),copy.deepcopy(ops)),after['state'])
    actual=canonical_policies(project,stage['expected_contract'])
    differences={k:{'expected':v,'actual':actual.get(k)} for k,v in stage['expected_contract'].items() if actual.get(k)!=v}
    results['spec-policy']={'status':'fail' if differences else 'pass','evidence':differences}
    return {'stage':meta['stage'],'domain':meta['domain'],'results':results,
            'activity_state_sha256':hashlib.sha256(json.dumps(after['state'],sort_keys=True).encode()).hexdigest(),
            'limit':'Original frozen behavior/regression/migration evaluators; policy values observed from IR. No full formal equivalence claim.'}


def boundary(project):
    source=(project/'service.py').read_text(encoding='utf-8');tree=ast.parse(source);errors=[]
    functions={n.name for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
    if not {'migrate','handle'}<=functions:errors.append('Missing migrate/handle')
    for node in ast.walk(tree):
        if isinstance(node,(ast.Import,ast.ImportFrom)):
            modules=[a.name.split('.')[0] for a in node.names] if isinstance(node,ast.Import) else [(node.module or '').split('.')[0]]
            if any(name not in sys.stdlib_module_names for name in modules):errors.append('External import')
        if isinstance(node,ast.Call):
            name=ast.unparse(node.func)
            if name in ('open','eval','exec','compile','__import__') or name.endswith(('.write_text','.write_bytes','.system','.Popen','.urlopen','.connect')):
                errors.append('Requires boundary inspection: '+name)
    return {'results':{'syntax-and-boundary':{'status':'fail' if errors else 'pass','evidence':errors}},
            'limit':'AST syntax and selected static boundaries only; separate semantic review checks dynamic behavior.'}


def execute_probe(project,script):
    name='sdd-lg-probe-'+uuid.uuid4().hex[:12]
    argv=['docker','run','--rm','--name',name,'--network','none','--read-only','--cap-drop','ALL',
        '--security-opt','no-new-privileges','--user','1000:1000','--cpus','1','--memory','256m','--pids-limit','64',
        '--tmpfs','/tmp:rw,noexec,nosuid,size=8m','--mount','type=bind,source='+str(project.resolve())+',target=/app,readonly',
        '--workdir','/app','--env','PYTHONDONTWRITEBYTECODE=1','--entrypoint','python3',series.IMAGE,'-B','-c',script]
    try:result=subprocess.run(argv,capture_output=True,text=True,encoding='utf-8',timeout=45)
    except subprocess.TimeoutExpired:
        subprocess.run(['docker','rm','-f',name],capture_output=True,timeout=20);raise
    frames=[];lines=script.splitlines()
    if result.returncode:
        locations=re.findall(r'File "<string>", line (\d+)',result.stderr or '')
        for number in dict.fromkeys(locations[:1]+locations[-1:]):
            index=int(number);frames.append({'line':index,'source':[s[:160] for s in lines[max(0,index-2):index+1]]})
    return {'exit_code':result.returncode,'stdout':result.stdout[-2000:],'stderr':result.stderr[-3000:],'failure_source':frames}


def _comparison_helpers(script):
    tree=ast.parse(script);aliases={a.asname or a.name for node in tree.body if isinstance(node,ast.Import) for a in node.names if a.name=='json'}
    result={}
    def dump_call(node,name):
        return (isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr=='dumps'
            and isinstance(node.func.value,ast.Name) and node.func.value.id in aliases and len(node.args)==1
            and isinstance(node.args[0],ast.Name) and node.args[0].id==name)
    for node in tree.body:
        if not isinstance(node,ast.FunctionDef):continue
        parameters=node.args.posonlyargs+node.args.args
        body=[x for x in node.body if not (isinstance(x,ast.Expr) and isinstance(x.value,ast.Constant) and isinstance(x.value.value,str))]
        if len(parameters)!=2 or node.args.vararg or node.args.kwarg or node.args.kwonlyargs or len(body)!=1 or not isinstance(body[0],ast.Assert):continue
        expression=body[0].test
        if not isinstance(expression,ast.Compare) or len(expression.ops)!=1 or not isinstance(expression.ops[0],ast.Eq):continue
        left,right=parameters[0].arg,parameters[1].arg
        if dump_call(expression.left,left) and dump_call(expression.comparators[0],right):result[node.name]=(body[0],left,right)
    return result


def comparison_helpers(script):return sorted(_comparison_helpers(script))


def fixture_script(value):
    """Preserve original test statements; add bounded setup or byte-only support."""
    source=value['script'];insertions=value.get('fixture_insertions',[]);comparators=value.get('byte_comparators',[])
    if not insertions and not comparators:return source
    tree=ast.parse(source);lines=source.splitlines(keepends=True)
    locations={node.lineno for node in tree.body}|{len(lines)+1}
    functions={node.name for node in tree.body if isinstance(node,ast.FunctionDef)}
    additions={};count=0
    for entry in insertions:
        line=entry['before_line'];code=entry['code']
        if type(line) is not int or line not in locations:raise ValueError('Fixture insertion must use an original top-level location')
        fragment=ast.parse(code);count+=len(fragment.body)
        if not fragment.body or count>12 or len(code)>4000:raise ValueError('Fixture insertion exceeds bounded setup scope')
        for statement in fragment.body:
            if not isinstance(statement,ast.Assert) and not (isinstance(statement,ast.Expr) and isinstance(statement.value,ast.Call)):
                raise ValueError('Fixture setup cannot replace bindings or control flow')
        for node in ast.walk(fragment):
            if isinstance(node,(ast.NamedExpr,ast.Lambda,ast.ListComp,ast.SetComp,ast.DictComp,ast.GeneratorExp)):
                raise ValueError('Fixture setup cannot replace bindings or control flow')
            if isinstance(node,ast.Call) and (not isinstance(node.func,ast.Name) or node.func.id not in functions):
                raise ValueError('Fixture setup may call only existing fixture helpers')
        additions.setdefault(line,[]).append(code.rstrip()+'\n')
    eligible=_comparison_helpers(source)
    if len(comparators)!=len(set(comparators)) or any(name not in eligible for name in comparators):raise ValueError('Unsupported byte comparison helper')
    for name in comparators:
        assertion,left,right=eligible[name];indent=' '*assertion.col_offset
        guard=(indent+f'if type({left}) is bytes and type({right}) is bytes:\n'+indent+f'    assert {left} == {right}, ({left}, {right})\n'+indent+'    return\n')
        additions.setdefault(assertion.lineno,[]).append(guard)
    output=[]
    for number,line in enumerate(lines,1):output.extend(additions.get(number,[]));output.append(line)
    if len(lines)+1 in additions:
        if output and not output[-1].endswith('\n'):output.append('\n')
        output.extend(additions[len(lines)+1])
    rendered=''.join(output);ast.parse(rendered);return rendered


def semantic_probe(project):
    value=series.load_json(project/'.sdd/runtime/semantic-probe.json')
    actual=hashlib.sha256((project/'service.py').read_bytes()).hexdigest()
    cfg=series.load_json(project/'.sdd/config.json')
    specs={d['path']:hashlib.sha256((project/d['path']).read_bytes()).hexdigest() for d in cfg['documents']}
    if value.get('source_sha256')!=actual or value.get('canonical_hashes')!=specs:raise ValueError('Semantic probe is missing or stale')
    if value.get('unresolved'):raise ValueError('Verification author could not derive expectations: '+json.dumps(value['unresolved']))
    scripts=[fixture_script(value)]+[fixture_script(row) for row in value.get('extensions',[])]
    results=[execute_probe(project,script) for script in scripts];passed=all(r['exit_code']==0 for r in results)
    return {'results':{'AI-authored-assertions':{'status':'pass' if passed else 'fail','evidence':results}},
            'script_sha256':hashlib.sha256(value['script'].encode()).hexdigest(),
            'effective_script_sha256':hashlib.sha256(scripts[0].encode()).hexdigest(),
            'assertion_artifact':'.sdd/runtime/semantic-probe.json',
            'limit':'Supplemental AI-authored approved-contract assertions, not the independent frozen oracle.'}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('check',choices=['suite','boundary','probe']);args=parser.parse_args()
    try:value={'suite':evaluate_suite,'boundary':boundary,'probe':semantic_probe}[args.check](Path.cwd())
    except Exception as exc:value={'results':{'execution':{'status':'fail','evidence':type(exc).__name__+': '+str(exc)}}}
    print(json.dumps(value,ensure_ascii=True))
    return 0 if all(r['status']=='pass' for r in value['results'].values()) else 1


if __name__=='__main__':raise SystemExit(main())
