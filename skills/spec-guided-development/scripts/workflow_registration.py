"""Staged canonical-owner registration; no application edits or check execution."""
import copy
import fnmatch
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

EXCLUDED_DIRS = frozenset({'.git', 'node_modules', '.venv', 'venv', '__pycache__'})
SKILL_DIRS = ('.agents/skills', '.claude/skills', '.gemini/skills', '.codex/skills')
SOURCE_EXTENSIONS = frozenset({
    '.py', '.js', '.ts', '.tsx', '.jsx', '.json', '.md', '.yaml', '.yml',
    '.toml', '.sql', '.rs', '.go', '.java', '.cs', '.html', '.css',
})
CONTROL_SCOPED_FILES = frozenset({
    '.sdd/config.json', '.sdd/freshness.json',
    '.codex/hooks.json', '.agents/hooks.json', '.claude/settings.json', '.gemini/settings.json',
    '.gitignore',
})


def _is_skill_dir(rel_dir):
    return any(rel_dir == prefix or rel_dir.startswith(prefix + '/') for prefix in SKILL_DIRS)


def _is_excluded_dir(root, parent, rel_parent, name):
    if name in EXCLUDED_DIRS or (Path(parent) == root / '.sdd' and name in ('runtime', 'changes')):
        return True
    rel_dir = (rel_parent / name).as_posix() if rel_parent.parts else name
    return _is_skill_dir(rel_dir)


def normalize_scope(scope):
    if scope is None:
        return None
    require(isinstance(scope, (list, tuple)), 'Bootstrap scope must be a list of project-relative patterns')
    if not scope:
        return None
    normalized = []
    for raw in scope:
        require(isinstance(raw, str) and bool(raw.strip()), 'Bootstrap scope entry must be a nonempty string')
        cleaned = raw.strip().replace('\\', '/')
        while cleaned.startswith('./'):
            cleaned = cleaned[2:]
        cleaned = cleaned.rstrip('/')
        sdd.relative(cleaned)
        parts = Path(cleaned).parts
        require(not any(p.startswith('.') for p in parts),
                'Bootstrap scope cannot target hidden or control directories: ' + raw)
        normalized.append(cleaned)
    return sorted(set(normalized))


def _matches_scope(rel_path, patterns):
    for pat in patterns:
        if rel_path == pat or rel_path.startswith(pat + '/') or fnmatch.fnmatchcase(rel_path, pat):
            return True
    return False


def _dir_may_match(rel_dir, patterns):
    if rel_dir in ('.sdd', '.codex', '.agents', '.claude', '.gemini'):
        return True
    for pat in patterns:
        parts = pat.split('/')
        lit_parts = []
        for part in parts:
            if any(ch in part for ch in '*?['):
                break
            lit_parts.append(part)
        if not lit_parts:
            return True
        lit = '/'.join(lit_parts)
        if rel_dir == lit or rel_dir.startswith(lit + '/') or lit.startswith(rel_dir + '/'):
            return True
        if fnmatch.fnmatchcase(rel_dir, pat):
            return True
    return False


def directory_summary(root, max_entries=30):
    """Return lightweight directory counts and source-char sizes for autonomous LLM scoping."""
    root = Path(root).resolve()
    buckets = {}
    total_files = 0
    total_chars = 0
    symlinks = 0
    top_has_subdirs = set()
    for parent, dirs, _ in os.walk(root, followlinks=False):
        rel_parent = Path(parent).relative_to(root)
        dirs[:] = [d for d in sorted(dirs) if not _is_excluded_dir(root, parent, rel_parent, d)]
        if len(rel_parent.parts) == 1 and dirs:
            top_has_subdirs.add(rel_parent.parts[0])
    for parent, dirs, files in os.walk(root, followlinks=False):
        rel_parent = Path(parent).relative_to(root)
        dirs[:] = [d for d in sorted(dirs) if not _is_excluded_dir(root, parent, rel_parent, d)]
        for d in list(dirs):
            if (Path(parent) / d).is_symlink():
                symlinks += 1
                dirs.remove(d)
        for name in sorted(files):
            path = Path(parent) / name
            rel = path.relative_to(root).as_posix()
            if _is_skill_dir(rel):
                continue
            if path.is_symlink():
                symlinks += 1
                continue
            parts = Path(rel).parts
            if len(parts) == 1:
                bucket = '.'
            elif parts[0] in top_has_subdirs and len(parts) >= 3:
                bucket = parts[0] + '/' + parts[1]
            else:
                bucket = parts[0]
            chars = 0
            if not path.name.startswith('.env') and path.suffix.lower() in SOURCE_EXTENSIONS:
                try:
                    raw_size = path.stat().st_size
                    chars = raw_size if raw_size > 2_000_000 else len(path.read_text(encoding='utf-8'))
                except (OSError, UnicodeError):
                    chars = 0
            count, prev_chars = buckets.get(bucket, (0, 0))
            buckets[bucket] = (count + 1, prev_chars + chars)
            total_files += 1
            total_chars += chars
    ranked = sorted(buckets.items(), key=lambda item: (-item[1][1], -item[1][0], item[0]))
    return {
        'total_files': total_files,
        'total_source_chars': total_chars,
        'symlinks_skipped': symlinks,
        'directories': [
            {'path': bucket, 'files': count, 'source_chars': chars}
            for bucket, (count, chars) in ranked[:max_entries]
        ],
    }


def excluded_directories(root, scope):
    """List non-hidden directories left outside an active bootstrap scope for preview transparency."""
    patterns = normalize_scope(scope)
    if not patterns:
        return []
    root = Path(root).resolve()
    excluded = []
    for child in sorted(root.iterdir(), key=lambda p: p.name):
        if (not child.is_dir() or child.is_symlink() or child.name in EXCLUDED_DIRS
                or child.name.startswith('.') or _is_skill_dir(child.name)):
            continue
        rel = child.name
        if _matches_scope(rel, patterns):
            continue
        if _dir_may_match(rel, patterns):
            for sub in sorted(child.iterdir(), key=lambda p: p.name):
                sub_rel = rel + '/' + sub.name
                if (not sub.is_dir() or sub.is_symlink() or sub.name in EXCLUDED_DIRS
                        or sub.name.startswith('.') or _is_skill_dir(sub_rel)):
                    continue
                if not _matches_scope(sub_rel, patterns) and not _dir_may_match(sub_rel, patterns):
                    excluded.append(sub_rel)
        else:
            excluded.append(rel)
    return excluded


def configuration(root):
    path=sdd.safe(root,sdd.CONFIG)
    return sdd.read_json(path) if path.exists() else {'version':1,'documents':[],'checks':[]}


def needed(root):
    return not configuration(root).get('documents')


def inputs(root, scope=None):
    """Bootstrap observation without assuming a Git repository or approved config."""
    root=Path(root).resolve(); result={}
    patterns=normalize_scope(scope)
    matched_non_control=0
    for parent,dirs,files in os.walk(root,followlinks=False):
        rel_parent=Path(parent).relative_to(root)
        next_dirs=[]
        for d in sorted(dirs):
            if _is_excluded_dir(root, parent, rel_parent, d):
                continue
            rel_dir=(rel_parent/d).as_posix() if rel_parent.parts else d
            if patterns is not None and not _dir_may_match(rel_dir, patterns):
                continue
            require(not (Path(parent)/d).is_symlink(),'Bootstrap symlink inputs need separate inspection')
            next_dirs.append(d)
        dirs[:]=next_dirs
        for name in sorted(files):
            path=Path(parent)/name;relative=path.relative_to(root).as_posix()
            if _is_skill_dir(relative):
                continue
            if patterns is not None:
                in_scope=_matches_scope(relative, patterns)
                if not in_scope and relative not in CONTROL_SCOPED_FILES:
                    continue
                if in_scope:
                    matched_non_control+=1
            require(not path.is_symlink(),'Bootstrap symlink inputs need separate inspection')
            result[relative]={'sha256':sdd.digest(path),'mode':path.stat().st_mode}
            if len(result)>10000:
                raise ValueError('Bootstrap discovery exceeds 10000 files; select a narrower domain with --scope. '
                                 + json.dumps({'scope': patterns, 'directory_summary': directory_summary(root)}, ensure_ascii=True))
    if patterns is not None and matched_non_control==0:
        raise ValueError('Bootstrap scope matched no files; inspect directory_summary and adjust --scope. '
                         + json.dumps({'scope': patterns, 'directory_summary': directory_summary(root)}, ensure_ascii=True))
    return result


def snapshot(root, scope=None):return sdd.object_hash(inputs(root, scope=scope))


def _append_ignore_entries(path, header, entries):
    existing = path.read_text(encoding='utf-8') if path.is_file() else ''
    existing_entries = {
        line.strip()
        for line in existing.splitlines()
        if line.strip() and not line.strip().startswith('#')
    }
    added = []
    for entry in entries:
        if entry and entry not in existing_entries and entry not in added:
            added.append(entry)
    if not added:
        return None
    block = header + '\n' + '\n'.join(added) + '\n'
    prefix = '' if not existing else (existing if existing.endswith('\n') else existing + '\n')
    return {'content': prefix + block, 'added': added}


def ignore_targets(root):
    """Build approval-gated .gitignore updates for pure SDD local runtime paths."""
    root_path = Path(root).resolve()
    gitignore_update = _append_ignore_entries(
        sdd.safe(root_path, '.gitignore'),
        '# SDD local runtime',
        ['.sdd/runtime/', '.sdd/changes/'],
    )
    return {'.gitignore': gitignore_update} if gitignore_update is not None else {}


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
    scope=normalize_scope(job.get('discovery_scope'))
    before=inputs(root, scope=scope); sources={};size=0
    reviewer_only={name for check in configuration(root)['checks'] for name in check.get('evidence_files',[])}
    for name,item in before.items():
        if name in reviewer_only:continue
        path=sdd.safe(root,name)
        if path.name.startswith('.env') or path.suffix.lower() not in SOURCE_EXTENSIONS:
            continue
        try: body=path.read_text(encoding='utf-8')
        except UnicodeError:continue
        size+=len(body)
        if size>source_limit:
            raise ValueError('Bootstrap source bundle exceeds configured limit (' + str(source_limit)
                             + ' chars); select a narrower domain with --scope. '
                             + json.dumps({'scope': scope, 'directory_summary': directory_summary(root)}, ensure_ascii=True))
        require(sdd.digest(path)==item['sha256'],'Source changed during initial discovery')
        sources[name]={'sha256':item['sha256'],'content':body,'evidence_kind':'observed-not-approved'}
    require(inputs(root, scope=scope)==before,'Project changed during initial discovery')
    result={'entry_mode':'initial','input_snapshot':sdd.object_hash(before),'request':job['request'],
            'answers':job['answers'],'decisions':job.get('decisions',{}),'source_inputs':sources,
            'registration':configuration(root),'feedback':job.get('plan_feedback')}
    if scope is not None:
        result['discovery_scope']=scope
        result['excluded_directories']=excluded_directories(root, scope)
    return result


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
        for key in ('cases','adapter','adapter_argv'):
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
            if key=='adapter' and vpath.endswith('.py'):
                compile(candidate[vpath].encode('utf-8'),vpath,'exec',dont_inherit=True)
            elif key=='cases':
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
            name=doc['structured']['markdown'];path=_target(root,name)
            require(not path.exists(),'New generated output collides with an existing file: '+name)
            require(name not in targets,'Registration output path collision')
            targets[name]=rendered['markdown']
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
