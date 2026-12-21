"""Whole-request LangGraph benchmark host. Never authors candidate source or canonical IR."""
import argparse
import ast
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import tempfile

import series
import collaboration_lifecycle_regression
import langgraph_checks as checks
import payment_later_regression
import payment_request_regression
REPO=Path(__file__).resolve().parents[2]
SCRIPTS=REPO/'skills/spec-guided-development/scripts'
sys.path.insert(0,str(SCRIPTS))
import workflow
import workflow_worker
import workflow_graph
import process_runner
import pipeline
import codex_review
from langgraph_workflow import BenchmarkWorkflow
from retry_policy import RetryController, RetryStopped, DEFAULT as RETRY_DEFAULT, load_policy

DOMAINS=('payment','inventory','collaboration')
PARENT_CLARIFICATIONS={}
SCENARIO_CLARIFICATIONS={'inventory':{'reference':'benchmark-author:inventory-v1:order-reserved',
    'statement':'In order responses, reserved is the nonnegative integer count of that order\'s currently outstanding reserved units. Stock.reserved is the aggregate outstanding reserved quantity for the selected stock.',
    'basis':'Explicit definition of the original fixture contract; original requests, answers, activities and oracle outcomes are preserved. This is not a new user-selected business policy.'}}
PAYMENT_CLARIFICATION=Path(__file__).with_name('payment_fixture_clarification.json')
VERIFICATION_OWNERSHIP={
    'domain-suite':'Frozen behavior/regression/migration oracle. Its spec-policy component evaluates input-free policy-* decision rules directly from canonical IR; no service API exports those values.',
    'syntax-and-boundary':'Host AST syntax and selected static execution boundaries.',
    'semantic-assertions':'Supplement approved public service behavior, failures and state preservation. Do not invent a service policy API or require unrelated check-maintenance changes.',
    payment_request_regression.CHECK_NAME:'Wallet regression: invalid requests raise ValueError and leave the entire stored wallet unchanged.',
    payment_later_regression.CHECK_NAME:'Wallet stages 5–8: additional edge cases for fee caps, exact prior history, malformed mileage, expiry, allocation order and purchases.',
    collaboration_lifecycle_regression.CHECK_NAME:'Office stages 7–8: exact soft deletion, restoration, retained access, purge retention and audit.'}
CODEX=Path('C:/Users/Administrator/AppData/Local/Programs/OpenAI/Codex/bin/codex.exe')
EXECUTION_AUTHORIZATION=(
    'This is a delegated execution step in an already approved task, not a new request for DEEP approval. '
    'The parent user explicitly authorized: "기존 시험 실행기를 LangGraph에 연결하고, 실행기 버전을 고정해서 '
    '핀테크·물류·오피스 각 8단계, 총 24단계부터 검증해줘. 서비스 코드는 직접 고치지 말고 SDD 절차로 수정되도록 해줘." '
    'The parent has completed the planning/approval interaction. Follow the authorized-continuation exception '
    '(승인 후 후속 응답에는 기존 분석을 반복하지 않는다). Execute this verification-output phase now. '
    'Return only the final schema JSON; do not ask the human to approve execution again, read skills, or call tools. '
    'Unsettled business policy is separate: report essential missing meaning in the requested structured field; '
    'this authorization never permits inventing policy, editing application files or installing anything. ')


def save(path,value):series.save(path,value)
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def manifest(paths):return {str(Path(p).resolve()):digest(p) for p in sorted(paths)}
def require_manifest(value):
    for name,expected in value.items():
        if not Path(name).is_file() or digest(name)!=expected:raise RuntimeError('Frozen input changed: '+name)


def require_writable(paths):
    if any(name!='service.py' for name in paths):raise ValueError('Implementation scope may contain only service.py')


def commit_activity(root,stage,payload):
    """Stage evidence is durable before the authoritative carried state advances."""
    save(root/'states'/(str(stage)+'.json'),payload)
    target=root/'state.json'
    with tempfile.NamedTemporaryFile(dir=root,delete=False) as handle:
        temporary=Path(handle.name);handle.write(json.dumps(payload['state'],ensure_ascii=False,indent=2).encode('utf-8'))
    try:temporary.replace(target)
    finally:temporary.unlink(missing_ok=True)


def repair_context(context):
    value=copy.deepcopy(context)
    private=lambda name:name.startswith(('.sdd/review-evidence/','.sdd/runtime/manual/'))
    value['originals']=[row for row in value.get('originals',[]) if not private(row['path'])]
    request=value.get('request',{})
    request['prior_tests']={k:v for k,v in request.get('prior_tests',{}).items() if not private(k)}
    return value


def candidate_readiness_findings(value):
    candidates=value.get('candidates',{})
    if isinstance(candidates,list):candidates={row['path']:row['content'] for row in candidates}
    findings=[]
    for name,body in candidates.items():
        if not isinstance(body,str):continue
        try:
            spec=json.loads(body)
            for index,decision in enumerate(spec.get('knowledge',{}).get('decisions',[])):
                if decision.get('status')=='proposed' and any(target.startswith('rule:policy-') for target in decision.get('applies_to',[])):
                    findings.append({'path':name,'pointer':'/knowledge/decisions/'+str(index)+'/status',
                        'message':'Current policy decision is still proposed. For a settled outcome, the pending candidate must describe its accepted state AFTER exact approval; this does not approve or install it now. If meaning is genuinely unresolved, ask instead.'})
        except (ValueError,AttributeError,TypeError):continue # The core IR validator owns malformed structures.
    return findings


def frozen_files():
    skill=REPO/'skills/spec-guided-development'
    return [p for p in skill.rglob('*') if p.is_file() and '__pycache__' not in p.parts and 'tests' not in p.relative_to(skill).parts]+list(Path(__file__).parent.glob('*.py'))+list((Path(__file__).parent/'suites').glob('*.py'))+[RETRY_DEFAULT,PAYMENT_CLARIFICATION]


def prepare(root,retry_policy=None):
    retry_settings=load_policy(retry_policy)
    root=Path(root).resolve();root.mkdir(parents=True,exist_ok=False)
    cfg={'version':1,'documents':[],'checks':[
        {'name':'domain-suite','argv':[sys.executable,str(Path(checks.__file__).resolve()),'suite'],'timeout':360,
         'evidence_files':['.sdd/review-evidence/suite.py','.sdd/review-evidence/runner.py','.sdd/review-evidence/checks.py','evidence/prior-state.json']},
        {'name':'syntax-and-boundary','argv':[sys.executable,str(Path(checks.__file__).resolve()),'boundary'],'timeout':30,
         'evidence_files':['.sdd/review-evidence/checks.py']},
        {'name':'semantic-assertions','argv':[sys.executable,str(Path(checks.__file__).resolve()),'probe'],'timeout':90,
         'evidence_files':['.sdd/runtime/semantic-probe.json','.sdd/review-evidence/probe-baseline.json']}],
        'workflow':{'limits':{'max_plans':3,'max_question_rounds':3,'max_repairs':1,'timeout':600,'source_chars':200000},
          'baseline_checks':['domain-suite','syntax-and-boundary','semantic-assertions'],
          'rules':[{'id':'benchmark-exact-consent','when':{'any':[{'fact':'risk','equals':risk} for risk in ['low','medium','high']]},'checks':[],'require':['approval']}]}}
    for domain in DOMAINS:
        run=root/domain;project=run/'project';project.mkdir(parents=True)
        domain_config=copy.deepcopy(cfg)
        if domain=='payment':
            payment_request_regression.register(project,domain_config)
            payment_later_regression.register(project,domain_config)
        if domain=='collaboration':
            collaboration_lifecycle_regression.register(project,domain_config)
        save(project/'.sdd/config.json',domain_config);save(run/'initial-config.json',domain_config);save(run/'state.json',{})
        save(project/'.sdd/runtime/semantic-probe.json',{'status':'not-generated'})
        save(project/'.sdd/review-evidence/probe-baseline.json',{'status':'no-prior-stage-probe'})
        sources={'suite.py':Path(series.suite(domain).__file__),'runner.py':Path(series.__file__),'checks.py':Path(checks.__file__)}
        for name,path in sources.items():
            target=project/'.sdd/review-evidence'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
        save(run/'calls.json',[])
        save(run/'report.json',{'domain':domain,'status':'prepared','planned_stages':8,
            'stages':[{'stage':i,'status':'not_reached','attempts':[]} for i in range(1,9)]})
    save(root/'freeze.json',{'created':time.time(),'files':manifest(frozen_files()+([Path(retry_policy).resolve()] if retry_policy else [])),
        'runtime':workflow_graph.runtime_identity(),'python':sys.version,'image':series.IMAGE,
        'models':{'plan':'gpt-6.1-sol/medium','implement':'gpt-6.1-sol/medium','review':'gpt-6.1-sol/medium',
            'verification-author':'gpt-6.1-sol/medium','semantic-evidence-author':'gpt-6.1-sol/medium',
            'verification-fixture-author':'gpt-6.1-sol/medium','verification-fixture-reviewer':'gpt-6.1-sol/medium',
            'manual-verification':'gpt-6.1-sol/medium','repair':'gpt-6-luna/high'},
        'scope':'3 original domains x 8 stages x 1 run; candidate edits only through Workflow',
        'max_calls_per_service':120,'retry_policy':retry_settings,
        'parent_clarifications':PARENT_CLARIFICATIONS,'scenario_clarifications':SCENARIO_CLARIFICATIONS,
        'verification_ownership':VERIFICATION_OWNERSHIP})


class Bridge:
    def __init__(self,root,domain):
        self.base=Path(root).resolve();self.root=self.base/domain;self.project=self.root/'project';self.domain=domain
        self.freeze=series.load_json(self.base/'freeze.json');self.initial=series.load_json(self.root/'initial-config.json')
        self.freeze_hash=digest(self.base/'freeze.json')
        self.report=series.load_json(self.root/'report.json');self.calls=series.load_json(self.root/'calls.json');self.stage=0;self.role=''
        slot=int(os.environ.get('GIT_CONFIG_COUNT','0'));os.environ['GIT_CONFIG_COUNT']=str(slot+1)
        os.environ['GIT_CONFIG_KEY_'+str(slot)]='safe.directory';os.environ['GIT_CONFIG_VALUE_'+str(slot)]=str(self.project)
        self.original_run=process_runner.run;process_runner.run=self.audit
        self.native=workflow_worker.CodexWorker(str(CODEX));self.audit_operations=[]

    def check_frozen(self):
        if digest(self.base/'freeze.json')!=self.freeze_hash:raise RuntimeError('Frozen run settings changed')
        require_manifest(self.freeze['files'])
        if workflow_graph.runtime_identity()!=self.freeze['runtime']:raise RuntimeError('Frozen runtime changed')
        cfg=series.load_json(self.project/'.sdd/config.json')
        if cfg['checks']!=self.initial['checks'] or cfg.get('workflow')!=self.initial['workflow']:raise RuntimeError('Frozen registration changed')
        for name in ['suite.py','runner.py','checks.py']:
            original={'suite.py':Path(series.suite(self.domain).__file__),'runner.py':Path(series.__file__),'checks.py':Path(checks.__file__)}[name]
            if digest(self.project/'.sdd/review-evidence'/name)!=digest(original):raise RuntimeError('Reviewer evidence copy changed')

    def persist(self):save(self.root/'report.json',self.report);save(self.root/'calls.json',self.calls)

    def retry_inputs(self):
        self.check_frozen()
        cfg=series.load_json(self.project/'.sdd/config.json')
        names={'.sdd/config.json','evidence/prior-state.json'}|{d['path'] for d in cfg['documents']}
        result={name:digest(workflow.sdd.safe(self.project,name)) if workflow.sdd.safe(self.project,name).is_file() else None for name in names}
        probe=series.load_json(self.project/'.sdd/runtime/semantic-probe.json')
        if 'script' in probe:result['original_probe_script']=hashlib.sha256(probe['script'].encode()).hexdigest()
        return result

    def retries(self):
        if not hasattr(self,'_retries'):
            self._retries=RetryController(self.freeze['retry_policy'],self.report,self.persist,self.retry_inputs)
        return self._retries

    def correct(self,kind,failure,action):
        return self.retries().perform(self.stage,kind,failure,action)

    def retry_stop(self,reason,evidence=None):
        return self.retries().stop(self.stage,reason,evidence)

    def audit(self,argv,**kwargs):
        if str(argv[0]).lower()!=str(CODEX).lower() or 'exec' not in argv:return self.original_run(argv,**kwargs)
        if '--json' not in argv:argv=argv[:-1]+['--json',argv[-1]]
        original_target=Path(argv[argv.index('--output-last-message')+1])
        before=self.engine().snapshot()
        attempt=0
        while True:
            try:
                call=lambda:self.audit_once(argv,**kwargs)
                result=call() if attempt==0 else self.correct('transport',{'timeout':kwargs.get('timeout'),'role':self.role},call)
                target=Path(argv[argv.index('--output-last-message')+1])
                if target!=original_target and result.returncode==0 and target.is_file():
                    if self.engine().snapshot()!=before:raise RuntimeError('Inputs changed during timeout recovery')
                    shutil.copyfile(target,original_target)
                return result
            except subprocess.TimeoutExpired as exc:
                if getattr(exc,'teardown_failed',False):self.retry_stop('process_cleanup_unconfirmed',str(exc))
                if '--sandbox' not in argv or argv[argv.index('--sandbox')+1]!='read-only':raise
                self.check_frozen()
                if self.engine().snapshot()!=before:self.retry_stop('protected_input_changed','Inputs changed after timeout; recovery prohibited')
                attempt+=1
                argv=list(argv);argv[argv.index('--output-last-message')+1]=str(original_target.with_name(original_target.name+'.retry-'+str(len(self.calls))+'.json'))

    def audit_once(self,argv,**kwargs):
        self.check_frozen()
        if len(self.calls)>=self.freeze['max_calls_per_service']:raise RuntimeError('Frozen model call limit reached')
        directory=self.root/'calls'/str(len(self.calls)+1).zfill(3);directory.mkdir(parents=True)
        target=Path(argv[argv.index('--output-last-message')+1])
        role='review' if 'codex-review-' in str(target) else ('repair' if 'repair-' in str(target) else self.role)
        row={'stage':self.stage,'role':role,'argv':argv,'status':'running','started':time.time()}
        (directory/'prompt.txt').write_text(kwargs.get('input',''),encoding='utf-8');shutil.copyfile(argv[argv.index('--output-schema')+1],directory/'schema.json')
        self.calls.append(row);self.persist();started=time.monotonic()
        try:
            result=self.original_run(argv,**kwargs)
            for name,text in [('stdout.txt',result.stdout),('stderr.txt',result.stderr)]:
                (directory/name).write_text(text or '',encoding='utf-8')
            if target.exists():shutil.copyfile(target,directory/'response.json')
            tokens=re.findall(r'tokens used\s*\n\s*([\d,]+)',(result.stderr or '')+'\n'+(result.stdout or ''))
            row.update(status='returned',exit_code=result.returncode,seconds=round(time.monotonic()-started,3),
                cli_reported_tokens=int(tokens[-1].replace(',','')) if tokens else None)
            for line in (result.stdout or '').splitlines():
                try:event=json.loads(line)
                except ValueError:continue
                if isinstance(event,dict) and event.get('type')=='turn.completed':row['usage_event']=event.get('usage')
            return result
        except BaseException as exc:
            for name,body in [('stdout.txt',getattr(exc,'output',None)),('stderr.txt',getattr(exc,'stderr',None))]:
                if isinstance(body,bytes):body=body.decode('utf-8',errors='replace')
                (directory/name).write_text(body or '',encoding='utf-8')
            if target.is_file():shutil.copyfile(target,directory/'response.json')
            row.update(status='interrupted',error=type(exc).__name__+': '+str(exc),seconds=round(time.monotonic()-started,3),
                teardown_failed=bool(getattr(exc,'teardown_failed',False)));raise
        finally:self.persist()

    def worker(self,role,context,schema,options,directory):
        self.role='candidate-content-review' if context.get('task')=='candidate_content_review' else role
        observed=series.load_json(self.project/'evidence/prior-state.json')
        context={**context,'benchmark_observation':{'path':'evidence/prior-state.json','sha256':digest(self.project/'evidence/prior-state.json'),
            'content':observed,'authority':'Actual prior-stage state observation; not new policy; read-only'},
            'verification_ownership':self.freeze.get('verification_ownership',VERIFICATION_OWNERSHIP)}
        save(directory/'benchmark-context.json',context)
        call=lambda:self.native(role,context,schema,options,directory)
        value=self.correct('proposal',{'feedback':context['feedback']},call) if role=='plan' and context.get('feedback') and context.get('task')!='candidate_content_review' else call()
        if role=='plan' and context.get('task')!='candidate_content_review':
            findings=candidate_readiness_findings(value)
            if findings:
                feedback={**context,'candidate_validation':{'findings':findings,'previous_candidate':value,
                    'instruction':'Revise the proposal only. Preserve settled outcomes, sources, unrelated future ideas and all test expectations. Do not change code or claim actual approval.'}}
                save(directory/'candidate-validation.json',feedback['candidate_validation'])
                value=self.correct('proposal',{'findings':findings},lambda:self.native(role,feedback,schema,options,directory/'candidate-correction'))
                self.report.setdefault('candidate_corrections',[]).append({'stage':self.stage,'findings':findings,'call':len(self.calls)});self.persist()
        if role=='implement' and value.get('status')=='implementation':
            source=next(e['content'] for e in value['edits'] if e['path']=='service.py')
            self.ensure_probe(source)
        return value

    def repair(self,args,context):
        self.role='repair';filtered=repair_context(context)
        filtered['benchmark_observation']=series.load_json(self.project/'evidence/prior-state.json')
        save(self.root/'repair-inputs'/(str(len(self.calls)+1)+'.json'),filtered)
        value=self.correct('implementation',{'findings':filtered.get('findings'), 'checks':filtered.get('actual_check_failures')},lambda:pipeline.propose_repair(args,filtered))
        if value.get('status')=='repair':
            source=next((e['content'] for e in value['edits'] if e['path']=='service.py'),None)
            if source is not None:self.ensure_probe(source)
        return value

    def ensure_probe(self,source,ident=None):
        cfg=series.load_json(self.project/'.sdd/config.json');hashes={d['path']:digest(self.project/d['path']) for d in cfg['documents']}
        path=self.project/'.sdd/runtime/semantic-probe.json';old=series.load_json(path)
        if old.get('stage')==self.stage and old.get('canonical_hashes')==hashes:
            value=old
        else:
            self.role='semantic-verification-author';directory=self.root/'assertion-authors'/str(len(self.calls)+1);directory.mkdir(parents=True)
            schema=workflow_worker.obj({'result':workflow_worker.obj({'script':{'type':'string'},
                'scope':{'type':'string'},'changes_from_previous':{'type':'string'},'unresolved':{'type':'array','items':{'type':'string'}}})})
            save(directory/'schema.json',schema);response=directory/'response.json'
            core_path=self.project/'.sdd/runtime'/str((ident or getattr(self,'current_ident',''))+'.json')
            core=series.load_json(core_path) if core_path.is_file() else {}
            previous=old if old.get('script') else series.load_json(self.project/'.sdd/review-evidence/probe-baseline.json')
            record=self.root/'assertion-records'/(str(previous.get('generation_call'))+'.json')
            if record.is_file():
                original=series.load_json(record)
                if original.get('canonical_hashes')!=previous.get('canonical_hashes'):raise ValueError('Previous assertion canonical binding changed')
                if previous.get('canonical_context_sha256') and workflow.sdd.object_hash(original.get('canonical_specifications',[]))!=previous['canonical_context_sha256']:
                    raise ValueError('Previous assertion canonical context changed')
                previous={**previous,'canonical_specifications':original.get('canonical_specifications',[])}
            if previous.get('script'):
                previous={**previous,'script':checks.fixture_script(previous),'fixture_insertions':[],'byte_comparators':[],
                    'extensions':[{**entry,'script':checks.fixture_script(entry),'fixture_insertions':[],'byte_comparators':[]} for entry in previous.get('extensions',[])]}
            context={'canonical':checks.specifications(self.project),'candidate_source':source,
                'actual_prior_data':checks.observation(self.project),'source_role':'API/schema observation only, never expected truth',
                'acceptance_criteria':core.get('approval',{}).get('package',{}).get('criteria',[]),
                'current_stage_activities':series.stage_for(series.suite(self.domain),self.stage)['activities'],
                'previous_assertions':previous,'verification_ownership':VERIFICATION_OWNERSHIP,
                'actual_parent_clarification':self.freeze.get('parent_clarifications',{}).get(self.domain)}
            from langgraph_verification import projection_inputs
            context['registered_projection_inputs']=projection_inputs(self.project,cfg)
            prompt=(EXECUTION_AUTHORIZATION+'You are an independent verification-test author before a proposed implementation is installed. '
                'Use verification_ownership to distinguish checks. Scalar policy observation is performed directly against IR by domain-suite; do not require service.POLICY, policy functions or new operations for that. '
                'If an approved criterion additionally requires generated-policy execution, its exact public implementation and version are in registered_projection_inputs. Verify that version and evaluate that supplied interface; expected values remain canonical. '
                'Check an actual_parent_clarification against the canonical rules before deriving assertions. A contradiction is unresolved; never replace the parent decision with an oracle assumption. '
                'Return result with a self-contained Python script, scope and unresolved list. Derive expected behavior ONLY '
                'from approved canonical JSON, not from observed implementation results. Use service.migrate and service.handle '
                'through public APIs. The script runs in read-only network-disabled Docker; begin import sys; sys.path.insert(0,"/app"); '
                'import service. Use explicit assert statements and Python stdlib only. Cover valid behavior and important '
                'negative cases for every currently specified public operation: missing/invalid fields, nulls, booleans versus '
                'integers, zero/negative quantities, rejected operations preserving state, repeated operations and migration '
                'idempotence. Isolate one invalid input per otherwise valid operation; do not invent error precedence or '
                'unstated validation policies. Record unresolved only for an essential missing decision preventing verification '
                'of an explicit approved obligation. Exclude deliberately unspecified/out-of-contract behavior and describe it '
                'in scope rather than inventing new blocking policy. Preserve prior assertions that remain valid and explain '
                'replacements caused by approved changes in changes_from_previous. Prior scripts and canonical versions are supplied. '
                'Do not inspect private internal layout unless required to compare complete state before/after '
                'a failed call. Do not test legacy Markdown/flat JSON artifact presence. Do not edit service files or execute on host. '
                'Keep assertions focused; print a short success summary. These are supplemental AI tests, not independent oracle truth.\n'+json.dumps(context,ensure_ascii=True))
            argv=[str(CODEX),'exec','--model','gpt-6.1-sol','-c','model_reasoning_effort="medium"','--sandbox','read-only',
                '--ignore-user-config','--ignore-rules','--skip-git-repo-check','--ephemeral','--disable','hooks','-c','project_doc_max_bytes=0',
                '--output-schema',str(directory/'schema.json'),'--output-last-message',str(response),'-']
            proc=process_runner.run(argv,input=prompt,cwd=directory,capture_output=True,text=True,encoding='utf-8',timeout=600)
            if proc.returncode:raise RuntimeError('Verification author CLI failed')
            value=series.load_json(response)['result'];ast.parse(value['script'])
            if not value['unresolved'] and not any(isinstance(n,ast.Assert) for n in ast.walk(ast.parse(value['script']))):
                raise ValueError('Verification script has no assertions')
            value.update(stage=self.stage,canonical_hashes=hashes,canonical_specifications=context['canonical'],
                author='actual independent CLI AI',generation_call=len(self.calls))
        value['source_sha256']=hashlib.sha256(source.encode('utf-8')).hexdigest()
        value.setdefault('canonical_specifications',checks.specifications(self.project))
        value['canonical_context_sha256']=workflow.sdd.object_hash(value['canonical_specifications'])
        save(self.root/'assertion-records'/(str(value.get('generation_call',len(self.calls)))+'.json'),value)
        save(path,{k:v for k,v in value.items() if k!='canonical_specifications'})

    def current_activities(self):return series.stage_for(series.suite(self.domain),self.stage)['activities']

    def verification_reply(self,role,prompt,schema):
        self.role=role;directory=self.root/'evidence-authors'/str(len(self.calls)+1);directory.mkdir(parents=True)
        save(directory/'schema.json',schema);response=directory/'response.json'
        argv=[str(CODEX),'exec','--model','gpt-6.1-sol','-c','model_reasoning_effort="medium"','--sandbox','read-only',
            '--ignore-user-config','--ignore-rules','--skip-git-repo-check','--ephemeral','--disable','hooks','-c','project_doc_max_bytes=0',
            '--output-schema',str(directory/'schema.json'),'--output-last-message',str(response),'-']
        result=process_runner.run(argv,input=EXECUTION_AUTHORIZATION+prompt,cwd=directory,capture_output=True,text=True,encoding='utf-8',timeout=600)
        if result.returncode:raise RuntimeError('Evidence author CLI failed')
        return series.load_json(response)['result']

    def review(self,args):
        from langgraph_verification import review_with_evidence
        return review_with_evidence(self,args)

    def prepare_verification(self,args):
        from langgraph_fixture import prepare
        return prepare(self,args)

    def engine(self):return BenchmarkWorkflow(self.project,worker=self.worker,review=self.review,repair=self.repair,codex=str(CODEX),prepare_verification=self.prepare_verification)

    def probe(self):
        cfg=series.load_json(self.project/'.sdd/config.json');names=['service.py']+[d['path'] for d in cfg['documents']]
        return {name:digest(self.project/name) if (self.project/name).is_file() else None for name in names}

    def operation(self,method,*args):
        self.current_ident=args[0]
        self.check_frozen();before=self.probe();observation_hash=digest(self.project/'evidence/prior-state.json')
        value=getattr(self.engine(),method)(*args);after=self.probe();self.check_frozen()
        if digest(self.project/'evidence/prior-state.json')!=observation_hash:raise RuntimeError('Observed prior state was modified')
        if method!='approve' and any(before[n]!=after[n] for n in set(before)&set(after)-{'service.py'}):
            raise RuntimeError('Canonical source changed outside approval establishment')
        self.audit_operations.append({'stage':self.stage,'method':method,'before':before,'after':after,'result':value})
        save(self.root/'operations.json',self.audit_operations);return value

    def request(self,stage,feedback=''):
        keys=list(stage['expected_contract'])
        clarification=self.freeze.get('parent_clarifications',PARENT_CLARIFICATIONS).get(self.domain)
        parent=('\nActual parent-user clarification, separate from the unchanged frozen scenario: '+json.dumps(clarification,ensure_ascii=False)+
                '\nPreserve this approved business meaning in the SDD proposal and include an acceptance criterion id parent-clarification linked to semantic-assertions; the frozen oracle may conflict and must not be modified or ignored.\n') if clarification else ''
        scenario=self.freeze.get('scenario_clarifications',SCENARIO_CLARIFICATIONS).get(self.domain)
        if self.domain == 'payment':
            clarification = series.load_json(PAYMENT_CLARIFICATION)
            if stage['id'] == clarification['stage']:
                scenario = clarification
        addition=('\nTest author clarification of the original scenario contract: '+json.dumps(scenario,ensure_ascii=False)+'\n') if scenario else ''
        wallet_check = (
            'Link payment-invalid-requests to the criterion for invalid requests and unchanged state. '
            'On Wallet stages 5–8, also link payment-later-stage-regression to the applicable mileage, history and failure criteria. '
            if self.domain == 'payment' else ''
        )
        office_check = (
            'On Office stages 7–8, link collaboration-lifecycle-regression to deletion, restoration and applicable purge criteria. '
            if self.domain == 'collaboration' else ''
        )
        return ('Current-stage original user request (unchanged):\n'+stage['request']+
            parent+addition+
            '\n\nHOST FORMAT ADAPTATION: Keep the original business/API meaning, not its obsolete documentation transport. '
            'Canonical owners must be sdd-ir/1 JSON. Generated Markdown is a human view; do not create or edit a competing '
            'flat contract.json or docs/current.md authority. For each public legacy policy key '+json.dumps(keys)+
            ', define exactly one input-free decision rule policy-<key with underscores replaced by hyphens>, cases=[], '
            'hit_policy=unique and a literal otherwise with the correct output type. This preserves the old flat policy '
            'observation interface; it does not replace detailed API, data and business rules. Do not copy key/value '
            'transport directions or agent procedures into service invariants. Use an api-contract owner for API/behavior/data '
            'and separate any architecture constraints. Map application code service.py and generated Python to their owners. '
            'Generated files must be separate from service.py. Only service.py may be an implementation path; no project-local '
            'test suite is requested. Canonical paths must be under specs/, generated Python under generated/, and generated Markdown under docs/. '
            'Service execution is Python stdlib-only and state is passed to migrate/handle, no files/server/network. '
            'The benchmark_observation carries actual retained previous state; preserve and migrate it, never edit its evidence file. '
            'Use only the checks registered for this project. domain-suite independently checks '
            'current behavior, prior behavior, actual retained data migration and scalar policy values; boundary checks AST syntax '
            'and selected static boundaries. semantic-assertions executes separately authored approved-contract assertions, '
            'including failure paths; these supplement rather than replace the independent frozen suites. Use them in criteria. '
            + wallet_check + office_check +
            'Separate final AI review checks semantic coverage; manual criteria are only for essential obligations not established '
            'by these checks. Do not invent unspecified policy '
            'or decision reasons; ask the consequential unresolved choices before candidate approval. Do not re-register existing '
            'checks or owners. A current decision candidate must describe what becomes accepted upon exact approval, while '
            'retaining superseded history. No approval can be inferred from this request.\n'+feedback)

    def candidate(self,job):
        cfg=series.load_json(self.project/'.sdd/config.json')
        if job['phase']=='awaiting_registration':
            package=series.load_json(self.project/job['interaction']['package'])
            if package['configuration']['checks']!=self.initial['checks'] or package['configuration'].get('workflow')!=self.initial['workflow']:
                raise ValueError('Proposal changes frozen checks/workflow')
            for doc in package['configuration']['documents']:
                if not doc['path'].startswith('specs/') or not doc['structured']['python'].startswith('generated/') or not doc['structured']['markdown'].startswith('docs/'):
                    raise ValueError('Canonical/generated paths outside benchmark registration scope')
            return [json.loads(package['targets'][d['path']]) for d in package['configuration']['documents']]
        view=series.load_json(self.project/job['interaction']['preview'])
        require_writable(job['paths'])
        return [json.loads((self.project/view['candidates'].get(d['path'],d['path'])).read_text(encoding='utf-8')) for d in cfg['documents']]

    def approve(self,ident,stage,row):
        job=self.engine().load(ident);specs=self.candidate(job)
        if self.freeze.get('parent_clarifications',{}).get(self.domain) and job['phase']=='awaiting_approval':
            criteria=(job.get('plan') or {}).get('criteria',[])
            if not criteria:
                path=self.project/'.sdd/changes'/ident/'plan.json'
                criteria=series.load_json(path).get('criteria',[]) if path.is_file() else []
            if not any(c.get('id')=='parent-clarification' and 'semantic-assertions' in c.get('checks',[]) for c in criteria):
                raise ValueError('Actual parent clarification lacks a bound acceptance criterion')
        if stage['required_question'] and not row.get('questions'):raise ValueError('Frozen scenario requires policy clarification before approval')
        values=checks.policy_values(specs,stage['expected_contract'])
        differences={k:{'expected':v,'actual':values.get(k)} for k,v in stage['expected_contract'].items() if values.get(k)!=v}
        if differences:raise ValueError('Current known policy proposal differs: '+json.dumps(differences))
        for spec in specs:
            for decision in spec.get('knowledge',{}).get('decisions',[]):
                if decision['status']=='proposed' and any(t.startswith('rule:policy-') for t in decision['applies_to']):
                    raise ValueError('Current settled policy decision remains proposed; stage accepted decision in approved candidate')
        ids=list(job['interaction'].get('pending_change_ids') or sorted({v for values in job['interaction'].get('pending_changes',{}).values() for v in values}))
        result=self.operation('approve',ident,job['interaction']['token'],f'simulated-user:{self.domain}:{self.stage}:exact-candidate',ids)
        row.setdefault('approvals',[]).append({'id':ident,'hashes':self.probe(),'scope':ids,'authenticated_human':False});self.persist()
        if result['phase'] in ('implementing','verifying'):
            source=(self.project/'service.py').read_text(encoding='utf-8') if (self.project/'service.py').is_file() else ''
            self.ensure_probe(source,ident)
        return result

    def manual(self,ident,status,row):
        self.role='manual-verification';directory=self.root/'manual'/str(self.stage)/str(len(self.calls)+1);directory.mkdir(parents=True)
        state=series.load_json(self.project/'.sdd/runtime'/str(ident+'.json'));criteria=[c for c in state['approval']['package']['criteria'] if c['id'] in status['interaction']['criteria']]
        props=workflow_worker.obj
        schema=props({'result':props({'summary':{'type':'string'},'probe_script':{'type':'string'},
            'criteria':{'type':'array','items':props({'id':{'type':'string','enum':[c['id'] for c in criteria]},
                'result':{'type':'string','enum':['pass','fail','inconclusive']},'evidence':{'type':'string'}})}})})
        context={'request':row['effective_request'],'criteria':criteria,'canonical':checks.specifications(self.project),
            'source':(self.project/'service.py').read_text(encoding='utf-8'),'before_source':state.get('baseline_implementation',{}),
            'check_results':state['verification'],'prior_state':checks.observation(self.project),
            'answered_questions':row.get('questions',[]),'configuration':series.load_json(self.project/'.sdd/config.json'),
            'host_verification':{'frozen_sources_and_registry_unchanged':True,'active_stage':self.stage,
                 'scope':'Only active-stage assertions count; future branches do not authorize future policy.'},
            'reviewer_only_assertion_source':(self.project/'.sdd/review-evidence/suite.py').read_text(encoding='utf-8')}
        prompt=(EXECUTION_AUTHORIZATION+'You are an independent read-only manual-criterion verifier. Inspect every requested procedure against canonical '
            'JSON, current/pre-change code, actual check evidence and prior data. Return result envelope summary, criteria and '
            'a Python probe_script for any required executable exercises. The script runs ONLY inside read-only network-disabled '
            'Docker with service.py importable from /app; start sys.path.insert(0,"/app"); import service. Use explicit assertions '
            'against approved behavior, no copying current results as expectations. No host execution, code edits or policy invention. '
            'Include each criterion exactly once. Empty probe_script is allowed only for entirely static procedures. Mark unavailable '
            'evidence inconclusive rather than claiming it ran. These are AI observations, not authenticated human review.\n'+json.dumps(context,ensure_ascii=True))
        schema_path=directory/'schema.json';response=directory/'response.json';save(schema_path,schema)
        argv=[str(CODEX),'exec','--model','gpt-6.1-sol','-c','model_reasoning_effort="medium"','--sandbox','read-only',
            '--ignore-user-config','--ignore-rules','--skip-git-repo-check','--ephemeral','--disable','hooks','-c','project_doc_max_bytes=0',
            '--output-schema',str(schema_path),'--output-last-message',str(response),'-']
        proc=process_runner.run(argv,input=prompt,cwd=directory,capture_output=True,text=True,encoding='utf-8',timeout=600)
        if proc.returncode:raise RuntimeError('Manual verifier CLI failed')
        value=series.load_json(response)['result'];expected={c['id'] for c in criteria}
        if {c['id'] for c in value['criteria']}!=expected or len(value['criteria'])!=len(expected):raise ValueError('Manual result coverage mismatch')
        execution={'exit_code':0,'stdout':'static inspection only'}
        if value['probe_script'].strip():
            ast.parse(value['probe_script']);name='sdd-lg-manual-'+hashlib.sha256(str(self.root).encode()).hexdigest()[:8]+'-'+str(len(self.calls))
            argv=['docker','run','--rm','--name',name,'--network','none','--read-only','--cap-drop','ALL',
                '--security-opt','no-new-privileges','--user','1000:1000','--cpus','1','--memory','256m','--pids-limit','64',
                '--tmpfs','/tmp:rw,noexec,nosuid,size=8m','--mount','type=bind,source='+str(self.project)+',target=/app,readonly',
                '--workdir','/app','--env','PYTHONDONTWRITEBYTECODE=1','--entrypoint','python3',series.IMAGE,'-B','-c',value['probe_script']]
            try:result=self.original_run(argv,capture_output=True,text=True,encoding='utf-8',timeout=45)
            except subprocess.TimeoutExpired:
                self.original_run(['docker','rm','-f',name],capture_output=True,timeout=20)
                raise
            execution={'exit_code':result.returncode,'stdout':result.stdout[-16000:],'stderr':result.stderr[-16000:]}
        evidence={'reviewer':'actual-cli-manual-AI','authenticated_human_review':False,'source_sha256':digest(self.project/'service.py'),
            'returned':value,'execution':execution};path='.sdd/runtime/manual/'+ident+'.json';save(self.project/path,evidence)
        if execution['exit_code'] or any(c['result']!='pass' for c in value['criteria']):raise ValueError('Manual verification did not pass: '+json.dumps(evidence)[-2500:])
        result=status
        for item in value['criteria']:
            if result['phase']!='awaiting_manual':result=self.operation('advance',ident)
            result=self.operation('manual',ident,item['id'],'actual-cli-manual-AI','pass',path)
        return result

    def run(self):
        if self.report['status']!='prepared':raise RuntimeError('Run already started; inspect saved workflow and activity state before any explicit recovery')
        self.report['status']='running';self.persist()
        for stage in series.suite(self.domain).STAGES:
            self.stage=int(stage['id']);row=self.report['stages'][self.stage-1];row.update(status='running',request=stage['request'],questions=[])
            previous=series.load_json(self.project/'.sdd/runtime/semantic-probe.json')
            save(self.project/'.sdd/review-evidence/probe-baseline.json',previous)
            save(self.project/'evidence/prior-state.json',{'domain':self.domain,'stage':self.stage,'state':series.load_json(self.root/'state.json')})
            feedback='';success=False
            for attempt in range(1,self.freeze['retry_policy']['max_retries_per_stage']+2):
                ident=f'stage-{self.stage}-attempt-{attempt}';entry={'id':ident,'status':'running'};row['attempts'].append(entry);self.persist()
                print(self.domain,self.stage,ident,flush=True)
                try:
                    row['effective_request']=self.request(stage,feedback)
                    start=lambda:self.operation('start',ident,row['effective_request'],f'simulated-user:{self.domain}:{self.stage}:request')
                    if attempt>1:self.correct('request',{'error':feedback},start)
                    else:start()
                    status=self.operation('advance',ident)
                    for _ in range(24):
                        if status['phase']=='completed':break
                        if status['phase']=='blocked':raise RuntimeError(status.get('error','Blocked workflow'))
                        if status['phase']=='awaiting_decision':
                            questions=status['interaction']['questions'];text=stage['answers'] or 'Follow the stated current request; no other policy has been selected. Leave historical reasons unknown.'
                            answers=[{'id':q['id'],'option':None,'text':text} for q in questions]
                            evidence=f'simulated-user:{self.domain}:{self.stage}:answer:{len(row["questions"])+1}'
                            row['questions'].append({'questions':questions,'answer':text,'actor':'simulated user','evidence':evidence})
                            status=self.operation('answer',ident,status['interaction']['token'],answers,evidence)
                        elif status['phase'] in ('awaiting_registration','awaiting_approval'):status=self.approve(ident,stage,row)
                        elif status['phase']=='awaiting_manual':status=self.manual(ident,status,row)
                        elif status['phase']=='awaiting_completion':status=self.operation('confirm',ident,status['interaction']['token'],f'simulated-user:{self.domain}:{self.stage}:completion')
                        else:status=self.operation('advance',ident)
                    if not status.get('completion_current'):raise RuntimeError('No current completed closure')
                    self.check_frozen();after=checks.activities(self.project,checks.observation(self.project))
                    checkpoint=self.root/'checkpoints'/str(self.stage);checkpoint.mkdir(parents=True)
                    shutil.copyfile(self.project/'service.py',checkpoint/'service.py')
                    for doc in series.load_json(self.project/'.sdd/config.json')['documents']:
                        target=checkpoint/doc['path'];target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(self.project/doc['path'],target)
                    commit_activity(self.root,self.stage,after)
                    entry.update(status='completed',completion=status);row['status']='completed_after_recovery' if attempt>1 else 'completed'
                    row['repairs_used']=self.engine().load(ident)['repairs_used'];row['source_sha256']=digest(self.project/'service.py')
                    success=True;self.persist();break
                except Exception as exc:
                    entry.update(status='stopped',error=type(exc).__name__+': '+str(exc));self.persist()
                    if isinstance(exc,RetryStopped) or self.report.get('retries',{}).get(str(self.stage),{}).get('stopped'):break
                    feedback='\nCURRENT ATTEMPT FEEDBACK: '+entry['error']+'\nPrior frozen user answers already delivered in this stage: '+json.dumps(row['questions'],ensure_ascii=True)
                    job=self.engine().load(ident) if (self.project/'.sdd/runtime/workflows'/ident/'run.json').exists() else {}
                    if isinstance(exc,(OSError,TypeError)) or 'Frozen' in str(exc) or 'call limit' in str(exc) or 'clarify_or_inspect' in str(exc) or job.get('in_flight'):break
            if not success:
                row['status']='blocked';self.report['status']='stopped';self.persist();return
        self.report['status']='completed';self.persist()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['prepare','run','summary']);parser.add_argument('--root',type=Path,required=True);parser.add_argument('--domain',choices=DOMAINS);parser.add_argument('--retry-policy',type=Path)
    args=parser.parse_args()
    if args.action=='prepare':prepare(args.root,args.retry_policy)
    elif args.action=='run':
        if not args.domain:parser.error('--domain required')
        Bridge(args.root,args.domain).run()
    else:
        reports={d:series.load_json(args.root/d/'report.json') for d in DOMAINS};save(args.root/'summary.json',reports)
        print(json.dumps({d:{'status':r['status'],'stages':[s['status'] for s in r['stages']]} for d,r in reports.items()},indent=2))


if __name__=='__main__':main()
