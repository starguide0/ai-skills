"""External/user trust baseline verification and explicit promotion for SDD."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

import process_runner
import sdd
import spec_integration
from spec_runtime import require

MODES = ('external-manifest', 'user-baseline')
ENV_MODE = 'SDD_TRUST_MODE'
ENV_MANIFEST = 'SDD_TRUST_BASELINE_MANIFEST'
ENV_BASELINES_DIR = 'SDD_USER_BASELINES_DIR'
ENV_PROJECT_ID = 'SDD_PROJECT_ID'
_SCOPED_CONTEXT = []


@contextmanager
def scoped(*, trust_mode=None, trust_manifest=None, baselines_dir=None, project_id=None):
    _SCOPED_CONTEXT.append({
        'trust_mode': trust_mode, 'trust_manifest': trust_manifest,
        'baselines_dir': baselines_dir, 'project_id': project_id,
    })
    try:
        yield
    finally:
        _SCOPED_CONTEXT.pop()


def _scoped_value(key, explicit):
    if explicit is not None:
        return explicit
    for frame in reversed(_SCOPED_CONTEXT):
        if frame.get(key) is not None:
            return frame[key]
    return None


def default_project_id(root):
    resolved = Path(root).resolve()
    slug = re.sub(r'[^a-z0-9]+', '-', resolved.name.lower()).strip('-') or 'project'
    suffix = hashlib.sha256(str(resolved).encode('utf-8')).hexdigest()[:12]
    return slug + '-' + suffix


def baselines_root(baselines_dir=None):
    baselines_dir = _scoped_value('baselines_dir', baselines_dir)
    if baselines_dir is not None:
        return Path(baselines_dir).resolve()
    override = os.environ.get(ENV_BASELINES_DIR, '').strip()
    if override:
        return Path(override).resolve()
    return (Path.home() / '.sdd' / 'baselines').resolve()


def resolve_context(root, *, trust_mode=None, trust_manifest=None, baselines_dir=None, project_id=None):
    resolved = Path(root).resolve()
    trust_mode = _scoped_value('trust_mode', trust_mode)
    trust_manifest = _scoped_value('trust_manifest', trust_manifest)
    baselines_dir = _scoped_value('baselines_dir', baselines_dir)
    project_id = _scoped_value('project_id', project_id)
    pid = (project_id or os.environ.get(ENV_PROJECT_ID, '').strip() or default_project_id(resolved))
    require(isinstance(pid, str) and bool(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', pid)),
            'Invalid trust project_id: ' + str(pid))
    raw_mode = trust_mode if trust_mode is not None else os.environ.get(ENV_MODE, '').strip() or None
    raw_manifest = trust_manifest if trust_manifest is not None else os.environ.get(ENV_MANIFEST, '').strip() or None
    if raw_mode is not None:
        require(raw_mode in MODES, 'Unsupported trust mode: ' + str(raw_mode))
    if raw_manifest is not None:
        require(raw_mode in (None, 'external-manifest'),
                'trust_manifest can only be used with external-manifest mode')
        mode = 'external-manifest'
        path = Path(raw_manifest).resolve()
        require(not path.is_relative_to(resolved),
                'external-manifest must live outside the managed project root')
        return {'mode': mode, 'project_id': pid, 'manifest_path': path, 'trust_level': 'external'}
    if raw_mode == 'external-manifest':
        raise ValueError('external-manifest mode requires an explicit manifest path outside the project')
    user_dir = baselines_root(baselines_dir)
    user_path = user_dir / (pid + '.json')
    if raw_mode == 'user-baseline' or user_path.exists():
        require(not user_path.is_relative_to(resolved),
                'user-baseline manifest must live outside the managed project root')
        return {'mode': 'user-baseline', 'project_id': pid, 'manifest_path': user_path, 'trust_level': 'T1-local'}
    return {'mode': None, 'project_id': pid, 'manifest_path': None, 'trust_level': 'none'}


def compute_target_digest(config_sha256, documents, verification):
    payload = {'config_sha256': config_sha256, 'documents': documents, 'verification': verification}
    return sdd.object_hash(payload)


def validate_manifest(data, expected_mode, expected_project_id):
    require(isinstance(data, dict) and data.get('version') == 1, 'Unsupported trust baseline manifest version')
    require(data.get('mode') == expected_mode, 'Trust baseline mode mismatch')
    require(data.get('project_id') == expected_project_id, 'Trust baseline belongs to another project')
    require(isinstance(data.get('config_sha256'), str) and len(data['config_sha256']) == 64,
            'Invalid trust baseline config_sha256')
    docs = data.get('documents')
    require(isinstance(docs, dict), 'Trust baseline documents must be an object')
    for ident, entry in docs.items():
        require(isinstance(ident, str) and isinstance(entry, dict) and set(entry) == {'path', 'sha256'},
                'Invalid trust baseline document entry: ' + str(ident))
        sdd.relative(entry['path'])
        require(isinstance(entry['sha256'], str) and len(entry['sha256']) == 64,
                'Invalid trust baseline document sha256: ' + ident)
    verification = data.get('verification')
    require(isinstance(verification, dict) and set(verification) == {'required_checks', 'protected_inputs'},
            'Invalid trust baseline verification section')
    req_checks = verification['required_checks']
    require(isinstance(req_checks, list) and all(isinstance(n, str) and n.strip() for n in req_checks)
            and len(req_checks) == len(set(req_checks)), 'Invalid trust baseline required_checks')
    protected = verification['protected_inputs']
    require(isinstance(protected, dict), 'Invalid trust baseline protected_inputs')
    for name, sha in protected.items():
        sdd.relative(name)
        require(isinstance(sha, str) and len(sha) == 64, 'Invalid protected_input sha256: ' + name)
    expected_digest = compute_target_digest(data['config_sha256'], docs, verification)
    require(data.get('target_digest') == expected_digest, 'Trust baseline target_digest mismatch')
    obligations = data.get('outstanding_obligations', [])
    require(isinstance(obligations, list), 'Invalid trust baseline outstanding_obligations')
    return data


def _normal_path(name):
    return name.casefold() if os.name == 'nt' else name


def collect_disk_targets(root, cfg, extra_protected=(), required_checks=()):
    resolved = Path(root).resolve()
    config_sha = sdd.digest(sdd.safe(resolved, sdd.CONFIG))
    documents = {
        doc['id']: {'path': doc['path'], 'sha256': sdd.digest(sdd.safe(resolved, doc['path']))}
        for doc in cfg['documents']
    }
    protected_names = sdd.knowledge_paths(cfg)
    for doc in spec_integration.documents(cfg):
        for key in ('cases', 'adapter'):
            if key in doc['structured']:
                protected_names.add(doc['structured'][key])
    for check in cfg['checks']:
        for name in check.get('evidence_files', []):
            if not name.startswith('.sdd/runtime/'):
                protected_names.add(name)
    for name in extra_protected:
        if name in protected_names:
            continue
        sdd.relative(name)
        path = sdd.safe(resolved, name)
        require(path.is_file() and not (resolved / name).is_symlink(),
                'Protected verification input must be an existing regular file: ' + name)
        require(not any(part.startswith('.') for part in Path(name).parts) and Path(name).name != 'AGENTS.md',
                'Control files cannot be registered as protected verification inputs: ' + name)
        protected_names.add(name)
    protected_inputs = {}
    for name in sorted(protected_names):
        path = sdd.safe(resolved, name)
        require(path.is_file() and not (resolved / name).is_symlink(),
                'Missing protected verification input: ' + name)
        protected_inputs[name] = sdd.digest(path)
    check_names = {c['name'] for c in cfg['checks']} | spec_integration.check_names(cfg)
    for name in required_checks:
        require(name in check_names, 'Unknown required check: ' + name)
    verification = {'required_checks': sorted(set(required_checks)), 'protected_inputs': protected_inputs}
    return {
        'config_sha256': config_sha,
        'documents': documents,
        'verification': verification,
        'target_digest': compute_target_digest(config_sha, documents, verification),
    }


def load_manifest(root, *, trust_mode=None, trust_manifest=None, baselines_dir=None, project_id=None):
    ctx = resolve_context(root, trust_mode=trust_mode, trust_manifest=trust_manifest,
                          baselines_dir=baselines_dir, project_id=project_id)
    if ctx['mode'] is None:
        return ctx, None, None
    path = ctx['manifest_path']
    require(path is not None and path.is_file(),
            'Trusted baseline manifest is missing for ' + ctx['mode'] + ': ' + str(path))
    data = validate_manifest(sdd.read_json(path), ctx['mode'], ctx['project_id'])
    return ctx, data, sdd.object_hash(data)


def protected_paths(root, *, trust_mode=None, trust_manifest=None, baselines_dir=None, project_id=None):
    ctx, data, _ = load_manifest(root, trust_mode=trust_mode, trust_manifest=trust_manifest,
                                 baselines_dir=baselines_dir, project_id=project_id)
    if data is None:
        return set()
    return set(data['verification']['protected_inputs'])


def required_checks(root, *, trust_mode=None, trust_manifest=None, baselines_dir=None, project_id=None):
    ctx, data, _ = load_manifest(root, trust_mode=trust_mode, trust_manifest=trust_manifest,
                                 baselines_dir=baselines_dir, project_id=project_id)
    if data is None:
        return set()
    return set(data['verification']['required_checks'])


def fingerprint_identity(root, *, trust_mode=None, trust_manifest=None, baselines_dir=None, project_id=None):
    ctx, data, digest = load_manifest(root, trust_mode=trust_mode, trust_manifest=trust_manifest,
                                      baselines_dir=baselines_dir, project_id=project_id)
    if ctx['mode'] is None:
        return {'mode': None}
    return {'mode': ctx['mode'], 'project_id': ctx['project_id'], 'baseline_sha256': digest}


def verify(root, cfg=None, *, trust_mode=None, trust_manifest=None, baselines_dir=None, project_id=None,
           expected_baseline_sha256=None, allowed_targets=None):
    resolved = Path(root).resolve()
    ctx, manifest, baseline_sha = load_manifest(
        resolved, trust_mode=trust_mode, trust_manifest=trust_manifest,
        baselines_dir=baselines_dir, project_id=project_id)
    if ctx['mode'] is None:
        require(expected_baseline_sha256 is None,
                'Trusted baseline disappeared after request started')
        return {
            'active': False, 'mode': None, 'trust_level': 'none',
            'project_id': ctx['project_id'], 'manifest_path': None,
            'baseline_sha256': None, 'target_digest': None, 'current': True,
            'mismatches': [], 'protected_inputs': {}, 'required_checks': [],
            'outstanding_obligations': [], 'manifest': None,
        }
    if expected_baseline_sha256 is not None:
        require(baseline_sha == expected_baseline_sha256,
                'Trusted baseline changed while request was active; refresh and re-approve')
    mismatches = []
    if cfg is None:
        try:
            cfg = sdd.config(resolved)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            mismatches.append({'path': sdd.CONFIG, 'reason': 'invalid_config', 'detail': str(exc)})
            return {
                'active': True, 'mode': ctx['mode'], 'trust_level': ctx['trust_level'],
                'project_id': ctx['project_id'], 'manifest_path': str(ctx['manifest_path']),
                'baseline_sha256': baseline_sha, 'target_digest': manifest['target_digest'],
                'current': False, 'mismatches': mismatches,
                'protected_inputs': manifest['verification']['protected_inputs'],
                'required_checks': manifest['verification']['required_checks'],
                'outstanding_obligations': manifest.get('outstanding_obligations', []),
                'manifest': manifest,
            }
    actual_cfg_sha = sdd.digest(sdd.safe(resolved, sdd.CONFIG))
    allowed_cfg = {manifest['config_sha256']}
    if allowed_targets and allowed_targets.get('config_sha256'):
        allowed_cfg.add(allowed_targets['config_sha256'])
    if actual_cfg_sha not in allowed_cfg:
        mismatches.append({'path': sdd.CONFIG, 'reason': 'config_modified'})

    actual_docs = {doc['id']: doc['path'] for doc in cfg['documents']}
    expected_docs = manifest['documents']
    allowed_docs = (allowed_targets or {}).get('documents') or {}
    expected_ids = set(expected_docs) | set(allowed_docs)
    for ident in sorted(set(actual_docs) - expected_ids):
        mismatches.append({'path': actual_docs[ident], 'reason': 'unapproved_document_added', 'id': ident})
    for ident in sorted(set(expected_docs) - set(actual_docs)):
        mismatches.append({'path': expected_docs[ident]['path'], 'reason': 'approved_document_removed', 'id': ident})
    for ident in sorted(set(actual_docs) & expected_ids):
        actual_path = actual_docs[ident]
        valid_entries = []
        if ident in expected_docs:
            valid_entries.append(expected_docs[ident])
        if ident in allowed_docs:
            valid_entries.append(allowed_docs[ident])
        if not any(entry['path'] == actual_path for entry in valid_entries):
            mismatches.append({'path': actual_path, 'reason': 'document_path_changed', 'id': ident})
            continue
        file_path = sdd.safe(resolved, actual_path)
        if not file_path.is_file() or (resolved / actual_path).is_symlink():
            mismatches.append({'path': actual_path, 'reason': 'document_missing_or_symlink', 'id': ident})
            continue
        actual_sha = sdd.digest(file_path)
        if not any(entry['path'] == actual_path and entry['sha256'] == actual_sha for entry in valid_entries):
            mismatches.append({'path': actual_path, 'reason': 'document_modified', 'id': ident})

    expected_protected = manifest['verification']['protected_inputs']
    allowed_protected = (allowed_targets or {}).get('protected_inputs') or {}
    for name, expected_sha in sorted(expected_protected.items()):
        valid_shas = {expected_sha}
        if name in allowed_protected:
            valid_shas.add(allowed_protected[name])
        file_path = sdd.safe(resolved, name)
        if not file_path.is_file() or (resolved / name).is_symlink():
            mismatches.append({'path': name, 'reason': 'protected_input_missing_or_symlink'})
            continue
        if sdd.digest(file_path) not in valid_shas:
            mismatches.append({'path': name, 'reason': 'protected_input_modified'})
    # Also ensure newly added structured cases/adapters or evidence_files are not silently outside manifest.
    current_auto_protected = sdd.knowledge_paths(cfg)
    for doc in spec_integration.documents(cfg):
        for key in ('cases', 'adapter'):
            if key in doc['structured']:
                current_auto_protected.add(doc['structured'][key])
    for check in cfg['checks']:
        current_auto_protected.update(name for name in check.get('evidence_files', [])
                                      if not name.startswith('.sdd/runtime/'))
    known_protected = set(expected_protected) | set(allowed_protected)
    for name in sorted(current_auto_protected - known_protected):
        mismatches.append({'path': name, 'reason': 'unapproved_protected_input_added'})
    for name, target_sha in sorted(allowed_protected.items()):
        if name in expected_protected:
            continue
        file_path = sdd.safe(resolved, name)
        if file_path.is_file() and sdd.digest(file_path) != target_sha:
            mismatches.append({'path': name, 'reason': 'protected_input_modified'})

    return {
        'active': True, 'mode': ctx['mode'], 'trust_level': ctx['trust_level'],
        'project_id': ctx['project_id'], 'manifest_path': str(ctx['manifest_path']),
        'baseline_sha256': baseline_sha, 'target_digest': manifest['target_digest'],
        'current': not mismatches, 'mismatches': mismatches,
        'protected_inputs': expected_protected,
        'required_checks': manifest['verification']['required_checks'],
        'outstanding_obligations': manifest.get('outstanding_obligations', []),
        'manifest': manifest,
    }


def require_current(root, cfg=None, **kwargs):
    report = verify(root, cfg, **kwargs)
    if report['active'] and not report['current']:
        details = '; '.join(m['reason'] + ':' + m['path'] for m in report['mismatches'])
        raise ValueError('Trusted baseline mismatch (' + report['mode'] + '): ' + details)
    return report


@contextmanager
def project_lock(manifest_path):
    lock_path = manifest_path.with_suffix('.lock')
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('a+b') as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        if sys.platform == 'win32':
            import msvcrt
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ValueError('Another baseline operation is active for this project') from exc
        else:
            import fcntl
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ValueError('Another baseline operation is active for this project') from exc
        try:
            yield
        finally:
            handle.seek(0)
            if sys.platform == 'win32':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _write_manifest(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write('\n')
        tmp = Path(handle.name)
    tmp.replace(path)


def init_baseline(root, *, confirm=False, protect=(), require_checks=(), baselines_dir=None, project_id=None,
                  trust_mode=None, trust_manifest=None):
    require(confirm is True, 'Explicit --confirm is required to initialize a trust baseline')
    resolved = Path(root).resolve()
    raw_mode = trust_mode if trust_mode is not None else os.environ.get(ENV_MODE, '').strip() or None
    raw_manifest = trust_manifest if trust_manifest is not None else os.environ.get(ENV_MANIFEST, '').strip() or None
    require(raw_mode != 'external-manifest' and raw_manifest is None,
            'Cannot initialize external-manifest from local CLI; external trust systems manage it')
    ctx = resolve_context(resolved, trust_mode='user-baseline', baselines_dir=baselines_dir, project_id=project_id)
    cfg = sdd.config(resolved)
    with project_lock(ctx['manifest_path']):
        require(not ctx['manifest_path'].exists(),
                'User baseline already exists; use promote to advance it')
        targets = collect_disk_targets(resolved, cfg, extra_protected=protect, required_checks=require_checks)
        manifest = {
            'version': 1,
            'project_id': ctx['project_id'],
            'mode': 'user-baseline',
            'parent_digest': None,
            'target_digest': targets['target_digest'],
            'config_sha256': targets['config_sha256'],
            'documents': targets['documents'],
            'verification': targets['verification'],
            'source_change': None,
            'approval_binding': None,
            'completion_ref': None,
            'outstanding_obligations': [],
        }
        _write_manifest(ctx['manifest_path'], manifest)
    return {
        'initialized': True, 'mode': 'user-baseline', 'trust_level': 'T1-local',
        'project_id': ctx['project_id'], 'manifest_path': str(ctx['manifest_path']),
        'baseline_sha256': sdd.object_hash(manifest), 'target_digest': manifest['target_digest'],
    }


def _check_completion_current(root, change_id, *, baselines_dir=None, project_id=None):
    env = os.environ.copy()
    if baselines_dir is not None:
        env[ENV_BASELINES_DIR] = str(Path(baselines_dir).resolve())
    if project_id is not None:
        env[ENV_PROJECT_ID] = project_id
    env[ENV_MODE] = 'user-baseline'
    proc = process_runner.run(
        [sys.executable, str(Path(sdd.__file__)), '--root', str(root), 'status', '--change', change_id],
        capture_output=True, text=True, encoding='utf-8', timeout=30, env=env)
    if proc.returncode != 0:
        return False, None
    try:
        payload = json.loads(proc.stdout)
    except ValueError:
        return False, None
    return bool(payload.get('state') == 'completed' and payload.get('completion_current')), payload


def promote_baseline(root, *, from_change, expect_target, accept_incomplete=False, baselines_dir=None,
                     project_id=None, trust_mode=None, trust_manifest=None):
    resolved = Path(root).resolve()
    raw_mode = trust_mode if trust_mode is not None else os.environ.get(ENV_MODE, '').strip() or None
    raw_manifest = trust_manifest if trust_manifest is not None else os.environ.get(ENV_MANIFEST, '').strip() or None
    require(raw_mode != 'external-manifest' and raw_manifest is None,
            'Cannot promote external-manifest from local CLI; external trust systems manage it')
    ctx = resolve_context(resolved, trust_mode='user-baseline', baselines_dir=baselines_dir, project_id=project_id)
    with project_lock(ctx['manifest_path']):
        require(ctx['manifest_path'].is_file(), 'User baseline does not exist; initialize it first')
        current = validate_manifest(sdd.read_json(ctx['manifest_path']), 'user-baseline', ctx['project_id'])
        current_sha = sdd.object_hash(current)
        run_path = sdd.safe(resolved, '.sdd/runtime/workflows/' + from_change + '/run.json')
        core_path = sdd.state_path(resolved, from_change)
        job = sdd.read_json(run_path) if run_path.is_file() else {}
        core = sdd.read_json(core_path) if core_path.is_file() else {}
        require(bool(job or core), 'Unknown change for promotion: ' + from_change)
        receipt = job.get('installation_receipt') or core.get('installation_receipt')
        require(isinstance(receipt, dict) and receipt.get('complete') is True,
                'Full installation completion receipt is required before promoting baseline')
        require(receipt.get('change') == from_change, 'Installation receipt belongs to another change')
        require(receipt.get('parent_digest') == current['target_digest']
                and receipt.get('trusted_baseline_sha256') == current_sha,
                'Baseline parent digest mismatch; concurrent promotion or stale receipt rejected')
        require(receipt.get('target_digest') == expect_target,
                'Expected target digest does not match installed receipt target')

        # Re-verify current disk against the exact installed receipt targets.
        cfg = sdd.config(resolved)
        expected_targets = receipt['targets']
        extra_protected = sorted(set(expected_targets['verification']['protected_inputs']))
        req_checks = expected_targets['verification']['required_checks']
        actual = collect_disk_targets(resolved, cfg, extra_protected=extra_protected, required_checks=req_checks)
        require(actual['config_sha256'] == expected_targets['config_sha256']
                and actual['documents'] == expected_targets['documents']
                and actual['verification'] == expected_targets['verification']
                and actual['target_digest'] == expect_target,
                'Current disk differs from approved installation receipt; post-approval tampering rejected')

        completed_ok, status_payload = _check_completion_current(
            resolved, from_change, baselines_dir=baselines_dir, project_id=ctx['project_id'])
        obligations = list(current.get('outstanding_obligations', []))
        if completed_ok:
            completion_ref = from_change
            obligations = [item for item in obligations if item.get('change') != from_change]
        else:
            require(accept_incomplete is True,
                    'Change is not completed; pass --accept-incomplete to explicitly assume unfinished verification obligations')
            completion_ref = None
            state_label = job.get('phase') or core.get('state') or 'incomplete'
            entry = {
                'change': from_change,
                'target_digest': expect_target,
                'state': state_label,
                'pending_checks': list(req_checks),
                'reason': 'incomplete_installation_accepted',
            }
            if not any(item.get('change') == from_change and item.get('target_digest') == expect_target
                       for item in obligations):
                obligations.append(entry)

        promoted = {
            'version': 1,
            'project_id': ctx['project_id'],
            'mode': 'user-baseline',
            'parent_digest': current['target_digest'],
            'target_digest': expect_target,
            'config_sha256': expected_targets['config_sha256'],
            'documents': expected_targets['documents'],
            'verification': expected_targets['verification'],
            'source_change': from_change,
            'approval_binding': receipt.get('approval_binding'),
            'completion_ref': completion_ref,
            'outstanding_obligations': obligations,
        }
        _write_manifest(ctx['manifest_path'], promoted)
    return {
        'promoted': True, 'mode': 'user-baseline', 'trust_level': 'T1-local',
        'project_id': ctx['project_id'], 'manifest_path': str(ctx['manifest_path']),
        'parent_digest': current['target_digest'], 'target_digest': expect_target,
        'baseline_sha256': sdd.object_hash(promoted),
        'completion_ref': completion_ref,
        'outstanding_obligations': obligations,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--baselines-dir', type=Path)
    parser.add_argument('--project-id')
    parser.add_argument('--trust-mode', choices=MODES)
    parser.add_argument('--trust-manifest', type=Path)
    sub = parser.add_subparsers(dest='command', required=True)

    p_init = sub.add_parser('init')
    p_init.add_argument('--confirm', action='store_true')
    p_init.add_argument('--protect', action='append', default=[])
    p_init.add_argument('--require-check', action='append', default=[])

    sub.add_parser('status')

    p_prom = sub.add_parser('promote')
    p_prom.add_argument('--from-change', required=True)
    p_prom.add_argument('--expect-target', required=True)
    p_prom.add_argument('--accept-incomplete', action='store_true')
    p_prom.add_argument('--then-start')
    p_prom.add_argument('--request-file')
    p_prom.add_argument('--evidence')

    args = parser.parse_args()
    common = {'baselines_dir': args.baselines_dir, 'project_id': args.project_id,
              'trust_mode': args.trust_mode, 'trust_manifest': args.trust_manifest}
    try:
        if args.command == 'init':
            result = init_baseline(args.root, confirm=args.confirm, protect=args.protect,
                                   require_checks=args.require_check, **common)
        elif args.command == 'status':
            result = verify(args.root, **common)
            result.pop('manifest', None)
        else:
            result = promote_baseline(args.root, from_change=args.from_change, expect_target=args.expect_target,
                                      accept_incomplete=args.accept_incomplete, **common)
            if args.then_start:
                require(args.request_file and args.evidence,
                        '--then-start requires --request-file and --evidence')
                wf_script = Path(__file__).resolve().parent / 'workflow.py'
                env = os.environ.copy()
                if args.baselines_dir:
                    env[ENV_BASELINES_DIR] = str(args.baselines_dir)
                if args.project_id:
                    env[ENV_PROJECT_ID] = args.project_id
                env[ENV_MODE] = 'user-baseline'
                proc = process_runner.run(
                    [sys.executable, str(wf_script), '--root', str(args.root.resolve()), 'start',
                     '--id', args.then_start, '--request-file', args.request_file, '--evidence', args.evidence],
                    cwd=args.root.resolve(), capture_output=True, text=True, encoding='utf-8',
                    timeout=120, env=env)
                try:
                    started = json.loads(proc.stdout)
                except ValueError:
                    started = {'error': proc.stderr.strip() or 'workflow start returned invalid JSON'}
                result['then_start'] = {'exit_code': proc.returncode, 'result': started}
                if proc.returncode != 0:
                    print(json.dumps(result, ensure_ascii=True, indent=2))
                    return 1
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=True, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0 if result.get('current', True) else 1


if __name__ == '__main__':
    raise SystemExit(main())
