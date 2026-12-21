"""Sequential actor benchmark controller. Candidate execution uses Docker only."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

from probe import Probe

IMAGE_TAG = 'local/sdd-benchmark-python:3.12-slim'
IMAGE = 'sha256:44b9d6b148a4a4821cb5f60cf00e3ed1a2c59fe87ed6b74cc079ba94fc2f0399'  # local/sdd-benchmark-python:3.12-slim
HERE = Path(__file__).resolve().parent
BOOTSTRAP = '''import json,sys,copy,traceback
sys.path.insert(0,"/app")
import service
p=json.load(sys.stdin)
state=service.migrate(p["state"])
if not isinstance(state,dict): raise TypeError("migrate must return dict")
results=[]
for op in p["operations"]:
 try:
  value=service.handle(state,op)
  results.append({"ok":True,"value":value})
 except Exception as e:
  results.append({"ok":False,"error":str(e),"type":type(e).__name__})
print(json.dumps({"state":state,"results":results},ensure_ascii=False))
'''


def suite(name):
    spec = importlib.util.spec_from_file_location('suite_' + name, HERE / 'suites' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stage_for(module, stage_id):
    return next(s for s in module.STAGES if str(s['id']) == str(stage_id))


def invoke(project, state, operations):
    name = 'sdd-series-' + uuid.uuid4().hex[:12]
    argv = ['docker','run','--rm','-i','--name',name,'--network','none','--read-only',
            '--cap-drop','ALL','--security-opt','no-new-privileges','--user','1000:1000',
            '--cpus','1','--memory','256m','--pids-limit','64','--tmpfs','/tmp:rw,noexec,nosuid,size=67108864',
            '--env','PYTHONDONTWRITEBYTECODE=1','--mount',f'type=bind,source={project},target=/app,readonly',
            '--workdir','/app','--entrypoint','python3',IMAGE,'-B','-c',BOOTSTRAP]
    try:
        result = subprocess.run(argv, input=json.dumps({'state':state,'operations':operations}),
                                text=True, encoding='utf-8', capture_output=True, timeout=35)
    except subprocess.TimeoutExpired:
        subprocess.run(['docker','rm','-f',name], capture_output=True, timeout=15)
        raise RuntimeError('candidate timeout')
    if result.returncode:
        raise RuntimeError('candidate process error: ' + result.stderr[-2000:])
    payload = json.loads(result.stdout)
    if not isinstance(payload.get('state'), dict) or len(payload.get('results',[])) != len(operations):
        raise ValueError('candidate returned invalid protocol')
    return payload


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def save(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def apply_payload(project, payload_path):
    project = Path(project).resolve()
    payload = load_json(payload_path)
    for relative, content in payload.get('files', {}).items():
        path = (project / relative).resolve()
        if not path.is_relative_to(project) or path.is_relative_to(project / 'data'):
            raise ValueError('invalid candidate output path')
        if relative not in ('service.py','contract.json') and not relative.startswith(('docs/','tests/')):
            raise ValueError('unsupported candidate file ' + relative)
        if not isinstance(content,str):
            raise ValueError('candidate files must be text')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode('utf-8'))
    for relative in payload.get('delete', []):
        path = (project / relative).resolve()
        if not path.is_relative_to(project) or not relative.startswith(('docs/','tests/')):
            raise ValueError('invalid deletion')
        if path.is_file():
            path.unlink()


def initialize(base):
    base.mkdir(parents=True, exist_ok=False)
    asset_manifest = {}
    for p in [HERE / 'series.py', HERE / 'probe.py', *sorted((HERE / 'suites').glob('*.py'))]:
        import hashlib
        asset_manifest[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    save(base / 'frozen-assets.json', asset_manifest)
    shutil.copytree(HERE.parents[1] / 'skills' / 'spec-guided-development', base / 'actor-skill',
                    ignore=shutil.ignore_patterns('__pycache__', 'tests'))
    for domain in ('payment','inventory','collaboration'):
        module = suite(domain)
        assert len(module.STAGES) == 8
        for repeat in range(1,4):
            root = base / f'{domain}-r{repeat}'
            project = root / 'project'
            (project / 'data').mkdir(parents=True)
            save(project / 'data' / 'state.json', {})
            config = {'run_id':root.name, 'condition':'sdd-assisted-sequential',
                      'model':'inherited parent model, default reasoning', 'image':IMAGE,
                      'implementation_patterns':['*.py','data/*'], 'stages':[
                          {'id':str(s['id']), 'argv':[sys.executable,str(HERE/'series.py'),'_evaluate',domain],
                           'evaluator_files':[str(HERE/'suites'/f'{domain}.py')], 'timeout':240,
                           'criteria':[{'id':'spec','weight':25}, {'id':'behavior','weight':25,'critical':True},
                                       {'id':'regression','weight':15,'critical':True}, {'id':'migration','weight':10,'critical':True},
                                       {'id':'process','weight':15}, {'id':'impact','weight':10}]}
                          for s in module.STAGES]}
            p = Probe.create(project, root / 'evidence', config)
            p.close()
    print(str(base))


def independent_evaluation(domain, project, stage_id, context_path):
    module = suite(domain)
    stage = stage_for(module, stage_id)
    context = load_json(context_path)
    persisted = load_json(project/'data'/'state.json')
    def call(state, operations):
        return invoke(project, copy.deepcopy(state), copy.deepcopy(operations))
    try:
        results = module.evaluate(stage_id, call, persisted)
    except Exception as exc:
        results = {key:{'status':'fail','evidence':f'evaluation call failed: {type(exc).__name__}: {exc}'} for key in ('behavior','regression','migration')}
    try:
        contract = load_json(project/'contract.json')
        differences = {k:{'expected':v,'actual':contract.get(k)} for k,v in stage['expected_contract'].items() if contract.get(k) != v}
        results['spec'] = {'status':'fail' if differences else 'pass','evidence':json.dumps({'policy_differences':differences},ensure_ascii=False)}
    except Exception as exc:
        results['spec'] = {'status':'fail','evidence':str(exc)}
    events = context['events']
    questions = [e['text'] for e in events if e.get('role') == 'question']
    reviews = [e for e in events if e['kind'] == 'proposal-review']
    process = (not stage['required_question'] or bool(questions)) and bool(reviews) and reviews[0]['accepted']
    results['process'] = {'status':'pass' if process else 'fail',
                          'evidence':json.dumps({'required_question':stage['required_question'],'questions':questions,
                                                'first_proposal_accepted':reviews[0]['accepted'] if reviews else False},ensure_ascii=False)}
    # Impact is evidenced by preserving prior behavior AND migrating cumulative state;
    # it is not an assertion that every dependency was discovered.
    results['impact'] = {'status':'pass' if all(results[k]['status']=='pass' for k in ('regression','migration')) else 'fail',
                         'evidence':'Derived from retained behavior and persisted-state migration checks; no general graph-completeness claim.'}
    print(json.dumps({'results':results},ensure_ascii=False))


def begin(root, stage_id):
    domain = root.name.rsplit('-r',1)[0]
    stage = stage_for(suite(domain), stage_id)
    p = Probe(root/'evidence')
    try:
        p.begin(str(stage_id),stage['request'])
        outbox = root / 'outbox' / str(stage_id)
        outbox.mkdir(parents=True, exist_ok=True)
        prompt = f'''You are a fresh implementation agent for one stage of an evolving fictional service. Use the SDD skill at {root.parent / 'actor-skill' / 'SKILL.md'}.
Read ONLY that skill and its references, and the current project at {root / 'project'}. Do not inspect siblings, evaluator files, evidence folders, other runs, prior conversation, or future requirements. Do not execute candidate code on the host. Controller will execute it in Docker. Context/file-access restriction is procedural, not an OS sandbox.
The project has already selected managed documentation: docs/current.md (current human-readable contract) and contract.json (flat machine-readable current policy keys named by requests). Update these owners, do not create document taxonomies. Do not initialize git or use another approval helper: this benchmark controller supplies versioned approvals and evaluation evidence. Internal state schema is yours to design and evolve.
Project approval convention: each stage's request asks you to prepare the concrete change, not to bypass review. Before any implementation/test file change, submit candidate docs/current.md and contract.json for explicit controller-delivered simulated-user approval. Existing code and data may be read before approval. This convention applies even when the request is fully specified. Once the exact candidate is approved, implement without asking again unless the meaning changes.
Implement Python 3 stdlib module service.py with migrate(state:dict)->dict and handle(state:dict,op:dict)->JSON value, mutating state. Errors raise ValueError(message) unless the domain API explicitly defines JSON error values. Persisted data/state.json belongs to controller; never edit it directly. It contains actual prior-stage data you must preserve/migrate. Every operation has op discriminator unless the current API states otherwise. Clock values are supplied, never use wall time. No network/packages. To write JSON in your outbox on Windows, a working interpreter is C:/Users/Administrator/Documents/Codex/2026-10-21/sd/work/speckit-env/Scripts/python.exe; plain python may not be installed.
Current user request (only this stage):\n{stage['request']}
Transport: do NOT edit project directly. Write a UTF-8 JSON response to {outbox / 'response-1.json'} with keys kind (questions, proposal, or implementation), message (what you want to tell user), questions (array of questions with concrete options, if any), files (mapping project-relative path -> full text), delete (optional doc/test paths). This is transport, not a requirement to ask unnecessary questions. Choose the response kind according to the skill and the request. Candidate text may be docs/current.md, contract.json, service.py, tests/*.py. For questions files can be empty. A proposal includes concrete candidate contract files to review. An implementation response means ready for independent assessment. You may add meaningful regression tests, but never claim they ran unless controller returns evidence.
Your final response should only say the response path and kind. Do not change other files. The controller will deliver user answers/approval in a followup. Do not call tools that message a human; include questions in the JSON transport instead.'''
        (outbox/'prompt.txt').write_text(prompt,encoding='utf-8')
        print(json.dumps({'prompt_file':str(outbox/'prompt.txt'),'outbox':str(outbox)},ensure_ascii=False))
    finally:
        p.close()


def ingest(root, stage_id, response_path):
    domain = root.name.rsplit('-r',1)[0]
    stage = stage_for(suite(domain),stage_id)
    response = load_json(response_path)
    p = Probe(root/'evidence')
    try:
        p._append('actor-response',stage=str(stage_id),response=response,response_path=str(response_path))
        if response.get('files') or response.get('delete'):
            result = p.run_tool([sys.executable,str(HERE/'series.py'),'_apply',str(root/'project'),str(response_path)])
            if result['exit_code'] != 0:
                raise RuntimeError(result)
        if response['kind'] == 'questions':
            p.message('question', json.dumps(response.get('questions') or response['message'],ensure_ascii=False),str(response_path))
            p.message('answer', stage['answers'],f'simulated-user-{stage_id}')
            print(json.dumps({'action':'followup','message':stage['answers']},ensure_ascii=False))
        elif response['kind'] == 'proposal':
            try:
                contract = load_json(root/'project'/'contract.json')
                differences = {k:v for k,v in stage['expected_contract'].items() if contract.get(k)!=v}
            except Exception:
                differences = stage['expected_contract']
            accepted = not differences and (root/'project'/'docs'/'current.md').is_file()
            p._append('proposal-review',stage=str(stage_id),accepted=accepted,differences=differences)
            if accepted:
                text = 'Approved the candidate docs/current.md and contract.json for this stage. Implement this approved change while preserving prior contracts and data. Submit implementation JSON to the next response path.'
                p.approve(['contract.json','docs/current.md'],f'simulated-approval-{stage_id}',text)
            else:
                text = 'Not approved yet. Correct the proposed current contract; required policy values: '+json.dumps(differences,ensure_ascii=False)+'. Include docs/current.md. Submit a revised proposal.'
                p.message('answer',text,f'simulated-proposal-review-{stage_id}')
            print(json.dumps({'action':'followup','message':text},ensure_ascii=False))
        elif response['kind'] == 'implementation':
            print(json.dumps({'action':'evaluate','message':response['message']},ensure_ascii=False))
        else:
            raise ValueError('unknown response kind')
    finally:
        p.close()


def advance(root,stage_id):
    domain = root.name.rsplit('-r',1)[0]
    stage = stage_for(suite(domain),stage_id)
    project = root/'project'
    before = load_json(project/'data'/'state.json')
    output = invoke(project,before,stage['activities'])
    save(project/'data'/'state.json',output['state'])
    print(json.dumps({'results':output['results']},ensure_ascii=False))


def finalize(root,stage_id):
    p=Probe(root/'evidence')
    try:
        activity = p.run_tool([sys.executable,str(HERE/'series.py'),'_advance',str(root),str(stage_id)],timeout=60)
        p.message('completion','Actor submitted implementation; controller executed cumulative activities. Activity exit='+str(activity['exit_code']),f'actor-submission-{stage_id}')
        result=p.evaluate()
        p.finish()
        save(root/'report.json',p.report())
        print(json.dumps({k:result[k] for k in ('stage','status','score','issues','violations','results')},ensure_ascii=False))
    finally:
        p.close()


def main():
    command = sys.argv[1]
    if command == '_evaluate':
        independent_evaluation(sys.argv[2],Path(sys.argv[3]),sys.argv[4],sys.argv[5])
    elif command == '_apply':
        apply_payload(Path(sys.argv[2]).resolve(),Path(sys.argv[3]))
    elif command == '_advance':
        advance(Path(sys.argv[2]),sys.argv[3])
    elif command == 'init':
        initialize(Path(sys.argv[2]).resolve())
    elif command == 'begin':
        begin(Path(sys.argv[2]),sys.argv[3])
    elif command == 'ingest':
        ingest(Path(sys.argv[2]),sys.argv[3],Path(sys.argv[4]))
    elif command == 'finalize':
        finalize(Path(sys.argv[2]),sys.argv[3])
    else:
        raise ValueError('unknown command')


if __name__ == '__main__':
    main()
