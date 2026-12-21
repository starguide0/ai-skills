"""Staged canonical-owner registration; no application edits or check execution."""
import copy
import json
import os
from pathlib import Path
import shutil
import tempfile

import sdd
import spec_artifacts
import spec_content
import spec_ir
import workflow_questions
from spec_runtime import require


def configuration(root):
    path=sdd.safe(root,sdd.CONFIG)
    return sdd.read_json(path) if path.exists() else {'version':1,'documents':[],'checks':[]}


def needed(root):
    return not configuration(root).get('documents')


def inputs(root):
    """Bootstrap observation without assuming a Git repository or approved config."""
    root=Path(root).resolve(); result={}
    excluded={'.git','node_modules','.venv','venv','__pycache__'}
    for parent,dirs,files in os.walk(root,followlinks=False):
        dirs[:]=[d for d in dirs if d not in excluded and not (Path(parent)==root/'.sdd' and d in ('runtime','changes'))]
        for entry in [*(Path(parent)/d for d in dirs),*(Path(parent)/f for f in files)]:
            require(not entry.is_symlink(),'Bootstrap symlink inputs need separate inspection')
        for name in files:
            path=Path(parent)/name;relative=path.relative_to(root).as_posix()
            result[relative]={'sha256':sdd.digest(path),'mode':path.stat().st_mode}
            require(len(result)<=10000,'Bootstrap discovery exceeds 10000 files; select a bounded project root')
    return result


def snapshot(root):return sdd.object_hash(inputs(root))


def repository_package(root):
    cfg=configuration(root);targets={}
    needs_git=not (Path(root)/'.git').exists()
    fresh=sdd.safe(root,'.sdd/freshness.json')
    if not fresh.exists():targets['.sdd/freshness.json']=json.dumps({'version':1,'roots':[d['path'] for d in cfg['documents']]})+'\n'
    return {'proposal':{'summary':('Initialize the repository for the existing registered specification'
                                    if needs_git else 'Use the existing registered specifications and checks'),
            'registration':{'documents':[],'checks':[]},'design_review':{
                'purpose':'Enable version-bound verification without changing existing policies',
                'edge_cases':'Preserve all existing canonical and application files',
                'verification':'Run registered checks only after the normal implementation phase'}},
            'configuration':cfg,'targets':targets,'originals':{name:None for name in targets},'previews':{},
            'requires_git_initialization':needs_git}


def packet(root,job,source_limit):
    before=inputs(root); sources={};size=0
    reviewer_only={name for check in configuration(root)['checks'] for name in check.get('evidence_files',[])}
    for name,item in before.items():
        if name in reviewer_only:continue
        path=sdd.safe(root,name)
        if path.name.startswith('.env') or path.suffix.lower() not in {
                '.py','.js','.ts','.tsx','.jsx','.json','.md','.yaml','.yml','.toml','.sql','.rs','.go','.java','.cs','.html','.css'}:
            continue
        try: body=path.read_text(encoding='utf-8')
        except UnicodeError:continue
        size+=len(body)
        require(size<=source_limit,'Bootstrap source bundle exceeds configured limit; narrow the project scope')
        require(sdd.digest(path)==item['sha256'],'Source changed during initial discovery')
        sources[name]={'sha256':item['sha256'],'content':body,'evidence_kind':'observed-not-approved'}
    require(inputs(root)==before,'Project changed during initial discovery')
    return {'entry_mode':'initial','input_snapshot':sdd.object_hash(before),'request':job['request'],
            'answers':job['answers'],'decisions':job.get('decisions',{}),'source_inputs':sources,
            'registration':configuration(root),'feedback':job.get('plan_feedback')}


def _target(root,name):
    path=sdd.safe(root,name)
    require(not any(p.startswith('.') for p in Path(name).parts) and Path(name).name!='AGENTS.md',
            'Specification and generated paths cannot overwrite control files')
    return path


def prepare(root,value):
    value=copy.deepcopy(value)
    if isinstance(value.get('candidates'),list):
        rows=value['candidates']
        require(all(isinstance(v,dict) and set(v)=={'path','content'} for v in rows),'Invalid candidate records')
        require(len({v['path'] for v in rows})==len(rows),'Duplicate candidate paths')
        value['candidates']={v['path']:v['content'] for v in rows}
    for doc in value.get('registration',{}).get('documents',[]):
        settings=doc.get('structured',{})
        for key in ('cases','adapter'):
            if key in settings and settings[key] is None:settings.pop(key)
    require(isinstance(value,dict) and set(value)-{'spec_check','verification_additions'}=={'status','summary','registration','candidates','design_review'}
            and value['status']=='registration','Invalid registration result')
    require(isinstance(value['summary'],str) and value['summary'].strip(),'Registration summary required')
    review=value['design_review']
    require(isinstance(review,dict) and set(review)=={'purpose','edge_cases','verification'} and
            all(isinstance(v,str) and v.strip() for v in review.values()),'Scope, edge-case and verification review required')
    addition=value['registration'];candidate=value['candidates'];base=configuration(root)
    v_adds=value.get('verification_additions') or []
    require(isinstance(v_adds,list),'verification_additions must be an array')
    require(isinstance(addition,dict) and set(addition)=={'documents','checks'} and
            isinstance(addition['documents'],list) and (addition['documents'] or v_adds) and isinstance(addition['checks'],list),
            'Registration needs new owners or initial verification bindings and explicit check declarations')
    require(isinstance(candidate,dict),'Initial candidates must be a path/content map')
    cfg=copy.deepcopy(base);cfg['documents']=copy.deepcopy(base['documents'])+addition['documents'];cfg['checks']=copy.deepcopy(base['checks'])+addition['checks']
    expected_candidates={d['path'] for d in addition['documents']}
    old_ids={d['id'] for d in base['documents']};old_paths={d['path'] for d in base['documents']}
    targets={};previews={}
    for doc in addition['documents']:
        require(doc['id'] not in old_ids and doc['path'] not in old_paths,'Registration may only add new owners')
        require('structured' in doc and Path(doc['path']).suffix=='.json','New canonical owners must be structured JSON')
        require(isinstance(candidate.get(doc['path']),str),'Candidate must contain exact JSON text')
        _target(root,doc['path']);targets[doc['path']]=candidate[doc['path']]
        for key in ('cases','adapter'):
            if key in doc['structured'] and doc['structured'][key] in candidate:
                vpath=doc['structured'][key]
                expected_candidates.add(vpath)
                _target(root,vpath);targets[vpath]=candidate[vpath]
    seen_v_owners=set()
    for vadd in v_adds:
        require(isinstance(vadd,dict) and set(vadd)=={'id','cases','adapter'},'Invalid verification_additions entry')
        owner_id=vadd['id']
        require(owner_id in old_ids and owner_id not in seen_v_owners,'Verification addition must target an existing owner once')
        seen_v_owners.add(owner_id)
        doc=next(d for d in cfg['documents'] if d['id']==owner_id)
        require('structured' in doc and 'cases' not in doc['structured'] and 'adapter' not in doc['structured'],
                'Existing owner must be structured and lack prior cases/adapter binding')
        for key in ('cases','adapter'):
            vpath=vadd[key]
            require(isinstance(vpath,str) and vpath in candidate and isinstance(candidate[vpath],str),
                    'Verification addition requires candidate content for '+key)
            path=_target(root,vpath)
            require(not path.exists(),'New verification file collides with an existing file: '+vpath)
            require(vpath not in targets,'Verification addition path collision: '+vpath)
            if key=='adapter':
                require(vpath.endswith('.py'),'Structured adapter must be a Python file')
                compile(candidate[vpath].encode('utf-8'),vpath,'exec',dont_inherit=True)
            else:
                parsed=json.loads(candidate[vpath])
                require(isinstance(parsed,list) and bool(parsed),'Structured cases must be a nonempty array')
            doc['structured'][key]=vpath
            expected_candidates.add(vpath)
            targets[vpath]=candidate[vpath]
    require(expected_candidates==set(candidate),'Every new owner and verification addition needs exact candidate content')
    with tempfile.TemporaryDirectory() as temporary:
        mirror=Path(temporary).resolve()
        for name in {name for check in cfg['checks'] for name in check.get('evidence_files',[])}:
            source=sdd.safe(root,name);target=sdd.safe(mirror,name)
            target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
        for entry in cfg.get('shared_dependencies', []):
            name=entry['path']
            source=sdd.safe(root,name);target=sdd.safe(mirror,name)
            target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
        for doc in cfg['documents']:
            names=[doc['path']]+[doc.get('structured',{})[k] for k in ('cases','adapter') if k in doc.get('structured',{})]
            for name in names:
                target=sdd.safe(mirror,name);target.parent.mkdir(parents=True,exist_ok=True)
                if name in candidate:target.write_text(candidate[name],encoding='utf-8')
                else:shutil.copyfile(sdd.safe(root,name),target)
        sdd.write_json(mirror/sdd.CONFIG,cfg);sdd.config(mirror)
        for doc in addition['documents']:
            spec=spec_ir.read_spec(sdd.safe(mirror,doc['path']))
            require(spec['id']==doc['id'],'Owner id must match canonical specification id')
            rendered=spec_artifacts.render(spec)
            for key in ('markdown','python'):
                name=doc['structured'][key];path=_target(root,name)
                require(not path.exists(),'New generated output collides with an existing file: '+name)
                require(name not in targets,'Registration output path collision')
                targets[name]=rendered[key]
            previews[doc['id']]=rendered['markdown']
        audit=spec_content.audit(mirror,cfg)
        require(not audit['errors'],'Registration content audit failed: '+json.dumps(audit['errors']))
    targets[sdd.CONFIG]=json.dumps(cfg,ensure_ascii=False,indent=2)+'\n'
    fresh_path=sdd.safe(root,'.sdd/freshness.json')
    fresh=sdd.read_json(fresh_path) if fresh_path.exists() else {'version':1,'roots':[]}
    fresh['roots']=sorted(set(fresh['roots'])|{d['path'] for d in cfg['documents']})
    targets['.sdd/freshness.json']=json.dumps(fresh,ensure_ascii=False,indent=2)+'\n'
    originals={name:sdd.digest(sdd.safe(root,name)) if sdd.safe(root,name).is_file() else None for name in targets}
    return {'proposal':value,'configuration':cfg,'targets':targets,'originals':originals,'previews':previews,
            'requires_git_initialization':not (Path(root)/'.git').exists()}


def install(root,package,save_progress,check_external=lambda excluded=():None):
    """Reentrant only for exactly pinned installed files; config is published last."""
    targets=package['targets'];installed=package.setdefault('installed',[])
    names=[n for n in targets if n!=sdd.CONFIG]+([sdd.CONFIG] if sdd.CONFIG in targets else [])
    for name in names:
        check_external()
        target=sdd.safe(root,name);expected=__import__('hashlib').sha256(targets[name].encode('utf-8')).hexdigest()
        current=sdd.digest(target) if target.is_file() else None
        if name in installed:
            require(current==expected,'Installed registration file changed: '+name);continue
        require(current in (package['originals'][name],expected),'External edit before registration: '+name)
        target.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as handle:
            temporary=Path(handle.name);handle.write(targets[name].encode('utf-8'))
        try:
            check_external((temporary.relative_to(Path(root)).as_posix(),))
            require((sdd.digest(target) if target.is_file() else None)==current,'Concurrent registration write: '+name)
            temporary.replace(target)
        finally:temporary.unlink(missing_ok=True)
        installed.append(name);save_progress()
    if package['requires_git_initialization']:
        proc=sdd.process_runner.run(['git','-C',str(root),'init'],capture_output=True,text=True,timeout=30)
        require(proc.returncode==0,'Approved Git initialization failed')
    sdd.config(root)


def require_initial_decision_links(package,records):
    """Check exact decision IDs and actual answer provenance, not paraphrase meaning."""
    resolved={ident:record['answer'] for ident,record in records.items() if workflow_questions.settled(record)}
    linked=set()
    for doc in package['proposal']['registration']['documents']:
        spec=json.loads(package['targets'][doc['path']]);knowledge=spec.get('knowledge',{})
        sources={source['id']:source for source in knowledge.get('sources',[])}
        for decision in knowledge.get('decisions',[]):
            ident=decision['id']
            if ident in resolved and decision['status']=='accepted' and any(
                    sources[ref]['kind'] in ('approval','requirement') and sources[ref]['reference']==resolved[ident]['evidence']
                    for ref in decision['source_refs']):linked.add(ident)
    require(set(resolved)<=linked,'Initial specification omits answered policy decisions or their actual answer evidence: '+str(sorted(set(resolved)-linked)))
