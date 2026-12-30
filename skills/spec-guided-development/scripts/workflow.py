"""Request-to-completion coordinator; AI semantics and fixed execution guards stay separate."""
import argparse
from contextlib import contextmanager
import copy
import difflib
import fnmatch
import spec_tdd
import spec_adapters
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import antigravity_write_hook
import claude_write_hook
import codex_review
import codex_write_hook
import freshness
import gemini_write_hook
import pipeline
import process_runner
import sdd
import spec_content
import spec_changes
import trust_baseline
import write_guard
import workflow_rules as rules
import workflow_worker as workers
import workflow_questions as questions
import workflow_registration as registration
import workflow_content_review as content_review
import workflow_chat as chat

SETUP_HOSTS = {
    'codex': {'module': codex_write_hook, 'coverage': 'PreToolUse / apply_patch'},
    'antigravity': {'module': antigravity_write_hook, 'coverage': 'PreToolUse / ' + antigravity_write_hook.MATCHER},
    'claude': {'module': claude_write_hook, 'coverage': 'PreToolUse / ' + claude_write_hook.MATCHER},
    'gemini': {'module': gemini_write_hook, 'coverage': 'BeforeTool / ' + gemini_write_hook.MATCHER},
}


class RequiredDecisionBypass(ValueError):
    """Attempted bypass of an active required_decision lock; blocks immediately."""


SUMMARY_RENDERER_VERSION = 1
_DISPLAY_CODE_RE = re.compile(r'^[SV]-\d+$', re.IGNORECASE)


def _fenced_block(text, info=''):
    runs = [len(m.group(0)) for m in re.finditer(r'`+', text)]
    fence = '`' * max(3, (max(runs) if runs else 0) + 1)
    body = text if text.endswith('\n') else text + '\n'
    return fence + info + '\n' + body + fence


def _format_value_block(val):
    if isinstance(val, str):
        return '(string, len=' + str(len(val)) + ')\n' + _fenced_block(val, 'text')
    return _fenced_block(json.dumps(val, ensure_ascii=False, indent=2, sort_keys=True), 'json')


def _normalize_accepted_spec_changes(package, accepted):
    sdd.require(isinstance(accepted, list) and len(accepted) == len(set(accepted)), 'Invalid accepted change IDs')
    docs_by_id = {item['id']: item for item in package['structured']}
    all_change_docs = {}
    for item in package['structured']:
        doc_cids = {c['change_id'] for c in item.get('spec_changes', [])}
        doc_cids.update(item.get('pending_spec_changes', []))
        for entry in item.get('accepted_spec_changes', []):
            doc_cids.add(entry['change_id'] if isinstance(entry, dict) else entry)
        for cid in doc_cids:
            all_change_docs.setdefault(cid, set()).add(item['id'])
    pending_pairs = {(item['id'], cid) for item in package['structured'] for cid in item['pending_spec_changes']}
    resolved = set()
    for raw in accepted:
        sdd.require(isinstance(raw, str) and bool(raw.strip()) and '*' not in raw, 'Invalid accepted change IDs')
        sdd.require(not _DISPLAY_CODE_RE.fullmatch(raw.strip()),
                    'Display code cannot be used for approval; use <doc_id>:<change_id>: ' + raw)
        if ':' in raw:
            doc_id, cid = raw.split(':', 1)
            sdd.require(doc_id in docs_by_id, 'Unknown specification document ID in approval: ' + raw)
            sdd.require(bool(cid) and ':' not in cid and not _DISPLAY_CODE_RE.fullmatch(cid),
                        'Invalid scoped specification change ID: ' + raw)
            pair = (doc_id, cid)
        else:
            owners = all_change_docs.get(raw, set())
            if len(owners) > 1:
                raise ValueError('Ambiguous bare specification change ID across multiple documents ('
                                 + ', '.join(sorted(owners)) + '); use <doc_id>:<change_id>: ' + raw)
            sdd.require(len(owners) == 1, 'Unknown or stale specification change ID: ' + raw)
            pair = (next(iter(owners)), raw)
        sdd.require(pair not in resolved, 'Duplicate specification change ID (mixed bare and scoped): ' + raw)
        resolved.add(pair)
    sdd.require(resolved == pending_pairs, 'Approve exactly the pending displayed specification change IDs')
    return resolved


def _render_approval_summary(view, view_rel_path):
    lines = [
        '# SDD Approval Summary',
        '',
        '- Renderer Version: `' + str(SUMMARY_RENDERER_VERSION) + '`',
        '- Proposal Binding: `' + str(view.get('proposal_binding', '')) + '`',
        '- Source View: `' + str(view_rel_path) + '`',
        '- Note: Display codes (`S-n`, `V-n`) are for reading only; approve using exact `<doc_id>:<change_id>` or verification `change_id`.',
        '',
        '## Request & Summary',
        '',
        '### Request',
        _fenced_block(str(view.get('request', '')), 'text'),
        '',
        '### Summary',
        _fenced_block(str(view.get('summary', '')), 'text'),
        '',
        '## Specification Overview',
        '',
    ]
    spec_changes_map = view.get('spec_changes') or {}
    pending_map = view.get('pending_spec_changes') or {}
    accepted_map = view.get('accepted_spec_changes') or {}
    byte_changes_map = view.get('candidate_byte_changes') or {}
    generic_diffs = view.get('generic_diffs') or {}

    if not spec_changes_map and not byte_changes_map and not generic_diffs:
        lines.append('- No specification changes proposed.')
    else:
        for doc_id in sorted(set(spec_changes_map) | set(byte_changes_map)):
            changes = spec_changes_map.get(doc_id, [])
            added = sum(1 for c in changes if c.get('kind') == 'added')
            removed = sum(1 for c in changes if c.get('kind') == 'removed')
            modified = len(changes) - added - removed
            pending_cnt = len(pending_map.get(doc_id, []))
            accepted_cnt = len(accepted_map.get(doc_id, []))
            raw_changed = doc_id in byte_changes_map
            lines.append(
                '- `' + doc_id + '`: structural=' + str(len(changes))
                + ' (added=' + str(added) + ', removed=' + str(removed) + ', modified=' + str(modified) + ')'
                + ', pending=' + str(pending_cnt) + ', accepted=' + str(accepted_cnt)
                + ', candidate_bytes_changed=' + ('yes' if raw_changed else 'no')
            )
        for path in sorted(generic_diffs):
            info = generic_diffs[path]
            lines.append('- `' + str(info.get('id', path)) + '` (`' + path + '`): non-structured specification changed')

    lines.extend(['', '## Structured Specification Changes', ''])
    s_index = 0
    for doc_id in sorted(spec_changes_map):
        changes = spec_changes_map[doc_id]
        pending_set = set(pending_map.get(doc_id, []))
        accepted_set = set(accepted_map.get(doc_id, []))
        if not changes:
            continue
        for change in changes:
            s_index += 1
            cid = str(change.get('change_id', ''))
            scoped_id = doc_id + ':' + cid
            status = 'pending' if cid in pending_set else ('already_accepted' if cid in accepted_set else 'unclassified')
            lines.extend([
                '### S-' + str(s_index) + ' — `' + scoped_id + '` (' + status + ')',
                '',
                '- Document: `' + doc_id + '`',
                '- Change ID: `' + cid + '`',
                '- Scoped Approval ID: `' + scoped_id + '`',
                '- Kind: `' + str(change.get('kind', '')) + '`',
                '- Path: `' + str(change.get('path', '')) + '`',
                '',
                '#### Before',
                _format_value_block(change.get('before')),
                '',
                '#### After',
                _format_value_block(change.get('after')),
                '',
            ])
    if s_index == 0:
        lines.append('_No structural specification changes._')
        lines.append('')

    if byte_changes_map or generic_diffs:
        lines.extend(['## Candidate Raw & Non-Structural Specification Diffs', ''])
        for doc_id in sorted(byte_changes_map):
            info = byte_changes_map[doc_id]
            lines.extend([
                '### Structured Candidate Byte Diff — `' + doc_id + '` (`' + str(info.get('path', '')) + '`)',
                '',
                '- Before SHA-256: `' + str(info.get('before_sha256', '')) + '`',
                '- After SHA-256: `' + str(info.get('after_sha256', '')) + '`',
                '',
                _fenced_block(str(info.get('diff', '')), 'diff'),
                '',
            ])
        for path in sorted(generic_diffs):
            info = generic_diffs[path]
            lines.extend([
                '### Non-Structured Specification Diff — `' + str(info.get('id', path)) + '` (`' + path + '`)',
                '',
                '- Before SHA-256: `' + str(info.get('before_sha256', '')) + '`',
                '- After SHA-256: `' + str(info.get('after_sha256', '')) + '`',
                '',
                _fenced_block(json.dumps(info.get('summary', {}), indent=2, ensure_ascii=False), 'json'),
                _fenced_block(str(info.get('diff', '')), 'diff'),
                '',
            ])

    v_changes = view.get('verification_changes') or []
    v_pending = set(view.get('pending_verification_changes') or [])
    v_accepted = set(view.get('accepted_verification_changes') or [])
    lines.extend(['## Protected Verification Changes', ''])
    if not v_changes:
        lines.append('_No protected verification changes._')
        lines.append('')
    else:
        for idx, item in enumerate(v_changes, start=1):
            vcid = str(item.get('change_id', ''))
            vstatus = 'pending' if vcid in v_pending else ('already_accepted' if vcid in v_accepted else 'unclassified')
            lines.extend([
                '### V-' + str(idx) + ' — `' + vcid + '` (' + vstatus + ')',
                '',
                '- Owner: `' + str(item.get('owner', '')) + '`',
                '- Path: `' + str(item.get('path', '')) + '`',
                '- Spec Refs: ' + ', '.join('`' + str(r) + '`' for r in item.get('spec_refs', [])),
                '- Before SHA-256: `' + str(item.get('before_sha256', '')) + '`',
                '- After SHA-256: `' + str(item.get('after_sha256', '')) + '`',
                '',
                '#### Reason',
                _fenced_block(str(item.get('reason', '')), 'text'),
                '',
                '#### Diff',
                _fenced_block(str(item.get('diff', '')), 'diff'),
                '',
            ])

    lines.extend(['## Pending Approval IDs', ''])
    pending_scoped = [doc_id + ':' + cid for doc_id in sorted(pending_map) for cid in pending_map[doc_id]]
    lines.append('- Pending Specification Change IDs: ' + (', '.join('`' + x + '`' for x in pending_scoped) if pending_scoped else 'none'))
    pending_v_list = list(view.get('pending_verification_changes') or [])
    lines.append('- Pending Verification Change IDs: ' + (', '.join('`' + x + '`' for x in pending_v_list) if pending_v_list else 'none'))
    checks = (view.get('policy_obligations') or {}).get('checks') or []
    lines.append('- Required Checks: ' + (', '.join('`' + str(c) + '`' for c in checks) if checks else 'none'))
    lines.append('')
    return '\n'.join(lines)


def _validate_json_pointer(root, path_str, pointer):
    sdd.require(bool(pointer) and pointer.startswith('/'),
                'JSON specification reference requires a concrete non-empty JSON Pointer: ' + path_str)
    doc = sdd.read_json(sdd.safe(root, path_str))
    try:
        spec_content.pointer(doc, pointer)
    except (ValueError, IndexError, KeyError, TypeError) as exc:
        detail = 'Invalid JSON specification reference: ' + path_str + '#' + pointer
        if isinstance(doc, dict) and isinstance(doc.get('rules'), list) and pointer.startswith('/rules/'):
            detail += ' (rules count=' + str(len(doc['rules'])) + ', valid indices=0..' + str(max(0, len(doc['rules']) - 1)) + ')'
        raise ValueError(detail + ' (' + str(exc) + ')') from exc


def current_checks_failed(state,assessment):
    """Current check failures return to verification, never directly to completion."""
    verification=state.get('verification') or {}
    return bool(assessment.get('approval_current') and not assessment.get('problems')
        and verification.get('snapshot')==assessment.get('snapshot') and verification.get('passed') is False
        and any(row.get('exit_code')!=0 for row in verification.get('results',[])))

@contextmanager
def guard(root, ident):
    sdd.state_path(root, ident)
    path = sdd.safe(root, '.sdd/runtime/workflows/' + ident + '/operation.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        handle.seek(0, 2)
        if handle.tell() == 0:
            handle.write(b'0'); handle.flush()
        handle.seek(0)
        if sys.platform == 'win32':
            import msvcrt
            try: msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc: raise ValueError('Another workflow operation is active') from exc
        else:
            import fcntl
            try: fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc: raise ValueError('Another workflow operation is active') from exc
        try:
            yield
        finally:
            handle.seek(0)
            if sys.platform == 'win32': msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else: fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class Workflow:
    def __init__(self, root, worker=None, review=None, repair=None, codex='codex', *,
                 trust_mode=None, trust_manifest=None, baselines_dir=None, project_id=None):
        self.root = Path(root).resolve()
        self.worker = worker
        self.transport = 'chat' if worker is None else 'worker'
        self.review = review
        self.repair = repair or pipeline.propose_repair
        self.codex = codex
        self.trust_mode = trust_mode
        self.trust_manifest = Path(trust_manifest).resolve() if trust_manifest is not None else None
        self.baselines_dir = Path(baselines_dir).resolve() if baselines_dir is not None else None
        self.project_id = project_id

    def trust_kwargs(self):
        return {'trust_mode': self.trust_mode, 'trust_manifest': self.trust_manifest,
                'baselines_dir': self.baselines_dir, 'project_id': self.project_id}

    def subprocess_env(self):
        env = os.environ.copy()
        if self.trust_mode is not None:
            env[trust_baseline.ENV_MODE] = self.trust_mode
        if self.trust_manifest is not None:
            env[trust_baseline.ENV_MANIFEST] = str(self.trust_manifest)
        if self.baselines_dir is not None:
            env[trust_baseline.ENV_BASELINES_DIR] = str(self.baselines_dir)
        if self.project_id is not None:
            env[trust_baseline.ENV_PROJECT_ID] = self.project_id
        return env

    def _allowed_trust_targets(self, job, cfg):
        if not job:
            return None
        receipt = job.get('installation_receipt')
        if isinstance(receipt, dict) and receipt.get('targets'):
            targets = receipt['targets']
            return {'config_sha256': targets['config_sha256'], 'documents': targets['documents'],
                    'protected_inputs': targets['verification']['protected_inputs']}
        if job.get('authorization'):
            core_path = sdd.state_path(self.root, job['id'])
            if core_path.is_file():
                core = sdd.read_json(core_path)
                return sdd._allowed_trust_targets(self.root, cfg, core)
        return None

    def verify_trust(self, job=None, cfg=None, *, require_ok=True):
        expected_sha = job.get('trusted_baseline_sha256') if job else None
        allowed = self._allowed_trust_targets(job, cfg) if (job and cfg) else None
        fn = trust_baseline.require_current if require_ok else trust_baseline.verify
        return fn(self.root, cfg, expected_baseline_sha256=expected_sha, allowed_targets=allowed, **self.trust_kwargs())

    def directory(self, ident):
        sdd.state_path(self.root, ident)
        return sdd.safe(self.root, '.sdd/runtime/workflows/' + ident)

    def load(self, ident):
        value = sdd.read_json(self.directory(ident) / 'run.json')
        sdd.require(value.get('version') == 1 and value.get('id') == ident, 'Invalid workflow record')
        return value

    def save(self, job):
        pending=job.get('pending_worker')
        phases = {'plan': ('planning',), 'implement': ('test_authoring', 'implementing')}
        if pending and job['phase'] not in phases.get(pending['role'], ()):
            job.pop('pending_worker',None)
        sdd.write_json(self.directory(job['id']) / 'run.json', job)

    def checked(self, ident):
        job = self.load(ident)
        sdd.require(job.get('transport', 'worker') == self.transport, 'Workflow transport changed')
        registering=job['phase']=='registering' or (job['phase']=='blocked' and job.get('failed_phase')=='registering')
        if job.get('bootstrap') or registering:
            base=job['registration_base']
            actual=registration.configuration(self.root)
            allowed=[base]
            if registering:
                allowed.append(job['registration_package']['configuration'])
            sdd.require(actual in allowed,'Registration configuration changed outside the approved transition')
            policy=rules.load(base)
            trust_id = trust_baseline.fingerprint_identity(self.root, **self.trust_kwargs())
        else:
            cfg = sdd.config(self.root)
            policy = rules.load(cfg)
            self.verify_trust(job, cfg, require_ok=True)
            trust_id = trust_baseline.fingerprint_identity(self.root, **self.trust_kwargs())
        sdd.require(job['policy_hash'] == rules.fingerprint(policy, trust_identity=trust_id if trust_id.get('mode') else None),
                    'Workflow policy changed; start a new request with current policy')
        return job, policy

    def status(self, ident):
        with trust_baseline.scoped(**self.trust_kwargs()):
            return self._status_impl(ident)

    def _status_impl(self, ident):
        job = self.load(ident)
        try: self.checked(ident); current=True
        except (ValueError, OSError, KeyError, TypeError): current = False
        completion_current = False
        if job['phase'] == 'completed' and current:
            proc = process_runner.run([sys.executable, str(Path(sdd.__file__)), '--root', str(self.root),
                                       'status', '--change', ident], capture_output=True, text=True, encoding='utf-8',
                                      timeout=30, env=self.subprocess_env())
            try: completion_current = proc.returncode == 0 and json.loads(proc.stdout).get('completion_current', False)
            except ValueError: completion_current = False
        try:
            cfg = None if job.get('bootstrap') else sdd.config(self.root)
            tb = self.verify_trust(job, cfg, require_ok=False)
            trust_summary = {k: tb[k] for k in ('active', 'mode', 'trust_level', 'project_id', 'baseline_sha256',
                                                'target_digest', 'current', 'mismatches', 'outstanding_obligations')}
        except (ValueError, OSError, KeyError, TypeError) as exc:
            trust_summary = {'active': True, 'current': False, 'error': str(exc)}
        result = {'id': ident, 'phase': job['phase'], 'policy_current': current, 'completion_current': completion_current,
                'repairs_used': job['repairs_used'], 'interaction': job.get('interaction'),
                'pending_decisions': questions.pending(job),
                'required_decision': job.get('required_decision'),
                'trust_baseline': trust_summary,
                'error': job.get('error'), 'completed': job['phase'] == 'completed' and completion_current,
                'record': (self.directory(ident) / 'run.json').relative_to(self.root).as_posix(),
                'next_action': ('report_result' if completion_current else 'inspect_stale_completion')
                               if job['phase'] == 'completed' else
                               ('inspect_then_resume_or_start_new' if job['phase'] == 'blocked' else job['phase'])}
        if job['phase'] == 'setup_complete':
            host = self._setup_host(job)
            spec = SETUP_HOSTS[host]
            hook_path = spec['module'].HOOK_PATH
            expected = job['registration_package']['targets'][hook_path].encode('utf-8')
            try:
                configured = sdd.safe(self.root, hook_path).read_bytes() == expected
            except (ValueError, OSError):
                configured = False
            result.update(setup_host=host, host_hook_path=hook_path, host_hook_configured=configured)
            if host == 'codex':
                result.update(codex_hook_configured=configured,
                              next_action='review_and_trust_codex_hook' if configured else 'inspect_codex_hook')
            else:
                result.update(next_action='review_and_verify_host_hook' if configured else 'inspect_host_hook')
        return result

    @staticmethod
    def _setup_host(job):
        return job.get('setup_host') or ('codex' if job.get('setup_codex') else None)

    def start(self, ident, request, evidence, *, setup_codex=False, setup_host=None, scope=None):
        sdd.require(isinstance(request, str) and request.strip() and isinstance(evidence, str) and evidence.strip(),
                    'Request and its caller-supplied evidence are required')
        if setup_codex:
            sdd.require(setup_host in (None, 'codex'), 'Conflicting --setup-codex and --setup-host')
            setup_host = 'codex'
        if setup_host is not None:
            sdd.require(setup_host in SETUP_HOSTS, 'Unsupported setup host: ' + str(setup_host))
        normalized_scope = registration.normalize_scope(scope)
        with trust_baseline.scoped(**self.trust_kwargs()), guard(self.root, ident):
            directory = self.directory(ident)
            if (directory / 'run.json').exists():
                old = self.load(ident)
                sdd.require(old['request'] == request and old['request_evidence'] == evidence
                            and self._setup_host(old) == setup_host
                            and old.get('discovery_scope') == normalized_scope,
                            'Request id already belongs to different input')
                return self.status(ident)
            sdd.require(not sdd.state_path(self.root, ident).exists(), 'Change identifier already exists outside this workflow')
            repository_only=not registration.needed(self.root) and (bool(setup_host) or not (self.root/'.git').exists())
            bootstrap=registration.needed(self.root) or repository_only
            if normalized_scope is not None:
                sdd.require(registration.needed(self.root),
                            'Discovery --scope applies only to initial unregistered project bootstrap')
            cfg = registration.configuration(self.root) if bootstrap else sdd.config(self.root)
            trust_report = self.verify_trust(None, None if bootstrap else cfg, require_ok=True) if not bootstrap else (
                trust_baseline.verify(self.root, None, **self.trust_kwargs())
                if (self.trust_mode or self.trust_manifest) else {'active': False, 'mode': None, 'baseline_sha256': None, 'target_digest': None}
            )
            policy = rules.load(cfg)
            trust_id = trust_baseline.fingerprint_identity(self.root, **self.trust_kwargs())
            fresh = sdd.safe(self.root, '.sdd/freshness.json')
            if not bootstrap and not fresh.exists():
                sdd.write_json(fresh, {'version': 1, 'roots': [d['path'] for d in cfg['documents']]})
            job = {'version': 1, 'id': ident, 'request': request, 'request_evidence': evidence,
                   'answers': [], 'phase': 'planning', 'policy': policy,
                   'policy_hash': rules.fingerprint(policy, trust_identity=trust_id if trust_id.get('mode') else None),
                   'plan_calls': 0, 'worker_calls': 0, 'command_calls': 0, 'repairs_used': 0,
                   'interaction': None, 'events': [], 'bootstrap':bootstrap,
                   'registration_base':cfg,'decisions':{},'question_rounds':0,'plan_failures':0,
                   'transport':self.transport}
            if normalized_scope is not None:
                job['discovery_scope'] = normalized_scope
            if trust_report.get('active'):
                job['trust_mode'] = trust_report['mode']
                job['trusted_baseline_sha256'] = trust_report['baseline_sha256']
                job['trusted_baseline_target'] = trust_report['target_digest']
            if setup_host:
                job['setup_host'] = setup_host
                if setup_host == 'codex':
                    job['setup_codex'] = True
            if repository_only:
                sdd.config(self.root)
                self.publish_registration(job,registration.repository_package(self.root),self.snapshot(job))
            else:
                self.save(job)
        return self.status(ident)

    def snapshot(self, job=None):
        if registration.needed(self.root) or not (self.root/'.git').exists():
            scope = job.get('discovery_scope') if isinstance(job, dict) and job.get('bootstrap') else None
            return registration.snapshot(self.root, scope=scope)
        return sdd.snapshot(self.root)

    def command(self, job, *command, allow_failure=False):
        self.checked(job['id'])
        job['command_calls'] += 1
        self.save(job)
        argv = [sys.executable, str(Path(sdd.__file__)), '--root', str(self.root), *command]
        result = process_runner.run(argv, cwd=self.root, capture_output=True, text=True, encoding='utf-8',
                                    shell=False, timeout=job['policy']['limits']['timeout'], env=self.subprocess_env())
        try: value = json.loads(result.stdout)
        except ValueError: raise ValueError('Core command returned invalid JSON: ' + result.stderr[-500:])
        sdd.write_json(self.directory(job['id']) / 'commands' / str(job['command_calls']).zfill(3),
                       {'argv': argv, 'exit_code': result.returncode, 'result': value, 'stderr': result.stderr})
        if process_runner.teardown_failed(value):
            job['teardown_failed'] = True
            self.save(job)
            raise ValueError('Owned process cleanup failed; inspect before continuing')
        sdd.require(allow_failure or result.returncode == 0,
                    'Core ' + command[0] + ' rejected: ' + json.dumps(value, ensure_ascii=True))
        return value, result.returncode

    def packet(self, job):
        before = self.snapshot()
        cfg = sdd.config(self.root)
        inventory = sdd.inventory(self.root)
        names = {d['path'] for d in cfg['documents']}
        names.update(sdd.knowledge_paths(cfg))
        names.update(n for n in inventory if n != sdd.CONFIG and sdd.mapped_implementation(cfg, n))
        names.update(entry['path'] for entry in sdd.shared_dependencies(cfg))
        for doc in sdd.spec_integration.documents(cfg):
            spec = sdd.spec_integration.spec_ir.read_spec(sdd.safe(self.root, doc['path']))
            names.update(sdd.spec_integration.project_context.evidence_inputs(spec, self.root))
        names -= sdd.spec_integration.human_paths(cfg)
        inputs = {n: sdd.digest(sdd.safe(self.root, n)) if sdd.safe(self.root, n).is_file() else None for n in sorted(names)}
        value = {'input_snapshot': before, 'request': job['request'], 'answers': job['answers'], 'decisions':job.get('decisions',{}),
                'registration':cfg,'entry_mode':'existing','documents': cfg['documents'],
                'shared_dependencies': sdd.shared_dependencies(cfg),
                'registered_checks': [{'name': n} for n in sorted({c['name'] for c in cfg['checks']} | sdd.spec_integration.check_names(cfg))],
                'source_inputs': codex_review.source_inputs(self.root, {'inputs': inputs}, job['policy']['limits']['source_chars']),
                'source_input_contract': codex_review.SOURCE_INPUT_INSTRUCTIONS}
        policy = job['policy']
        envs = policy['app_environments']
        if envs or policy['tdd_mode'] == 'red_green':
            value.update(app_environments=envs, tdd_mode=policy['tdd_mode'],
                         environment_test_obligations=spec_tdd.environment_obligations(envs),
                         test_obligations={})
            for doc in sdd.spec_integration.documents(cfg):
                spec = spec_tdd.spec_ir.read_spec(sdd.safe(self.root, doc['path']))
                derived = spec_tdd.derive(spec, envs=envs)
                value['test_obligations'][doc['id']] = {
                    'obligations': [o['id'] for o in derived['obligations']],
                    'integration_test_obligations': derived['integration_test_obligations']}
        sdd.require(self.snapshot() == before, 'Project changed while preparing worker inputs')
        return value

    def invoke(self, job, role, context, schema):
        self.checked(job['id'])
        before = context['input_snapshot']
        sdd.require(self.snapshot(job) == before, 'Project changed after worker inputs were read')
        cache=job.get('pending_worker')
        if cache:
            sdd.require(cache['role']==role and cache['context_sha256']==sdd.object_hash(context)
                        and cache['schema_sha256']==sdd.object_hash(schema),'Saved worker response context changed; inspect before retry')
            value=sdd.read_json(sdd.safe(self.root,cache['result_file']))
            sdd.require(sdd.object_hash(value)==cache['result_sha256'],'Saved worker response changed')
            return value
        if self.transport == 'chat':
            task = context.get('task', role)
            agent = 'subagent' if task in ('candidate_content_review', 'verification_review') else 'main'
            reply, path = chat.exchange(self, job, task, agent, before, context, schema,
                                        workers.worker_prompt(role, context))
            value = reply['result']
            # The common pending-worker cache stores the inner result.
            result_file = path.with_name('returned.json')
            sdd.write_json(result_file, value)
            job['worker_calls'] += 1
        else:
            job['worker_calls'] += 1
            directory = self.directory(job['id']) / 'calls' / (str(job['worker_calls']).zfill(3) + '-' + role)
            directory.mkdir(parents=True, exist_ok=False)
            sdd.write_json(directory / 'context.json', context)
            sdd.write_json(directory / 'schema.json', schema)
            job['in_flight'] = {'role': role, 'directory': directory.relative_to(self.root).as_posix(), 'snapshot': before}
            self.save(job)
            options = {**job['policy']['models'][role], 'timeout': job['policy']['limits']['timeout']}
            value = self.worker(role, context, schema, options, directory)
            result_file = directory / 'returned.json'
            sdd.write_json(result_file, value)
        self.checked(job['id'])
        sdd.require(self.snapshot(job) == before, 'Project changed while AI worker was running; inspect and replan')
        job.pop('in_flight', None)
        job['last_worker'] = {'role': role, 'snapshot': before, 'result_sha256': sdd.object_hash(value)}
        job['pending_worker']={'role':role,'context_sha256':sdd.object_hash(context),'schema_sha256':sdd.object_hash(schema),
            'result_file':result_file.relative_to(self.root).as_posix(),'result_sha256':sdd.object_hash(value)}
        self.save(job)
        sdd.require(isinstance(value, dict), 'Worker result must be an object')
        return value

    def preflight(self, value):
        paths = {d['path'] for d in sdd.config(self.root)['documents']}
        sdd.require(isinstance(value, dict) and value.get('classification') in ('within_spec', 'change_required', 'needs_decision'),
                    'Mandatory pre-code specification assessment is missing')
        sdd.require(set(value) == {'classification', 'inspected_paths', 'references', 'explanation'}, 'Invalid specification assessment fields')
        inspected = value.get('inspected_paths')
        sdd.require(isinstance(inspected, list) and len(inspected) == len(set(inspected)) and set(inspected) == paths,
                    'Specification assessment must identify every supplied canonical source')
        sdd.require(isinstance(value.get('explanation'), str) and value['explanation'].strip(), 'Specification assessment explanation required')
        refs = value.get('references')
        sdd.require(isinstance(refs, list), 'Specification reference list required')
        for ref in refs:
            sdd.require(isinstance(ref, dict) and set(ref) == {'path', 'pointer'} and ref['path'] in paths and isinstance(ref['pointer'], str),
                        'Invalid pre-code specification reference')
            if Path(ref['path']).suffix == '.json':
                _validate_json_pointer(self.root, ref['path'], ref['pointer'])
            else: sdd.require(ref['pointer'] == '', 'Non-JSON canonical source uses the whole-source pointer')
        if value['classification'] != 'needs_decision':
            sdd.require(refs, 'Cite the current specification before proposing implementation')

    def wait(self, job, phase, questions=None, expected_snapshot=None, **details):
        snapshot = self.snapshot(job)
        sdd.require(expected_snapshot is None or snapshot == expected_snapshot, 'Context changed before interaction')
        token = sdd.object_hash({'id': job['id'], 'phase': phase, 'policy': job['policy_hash'],
                                 'snapshot': snapshot, 'details': details, 'questions': questions})
        job.update(phase=phase, interaction={'token': token, 'snapshot': snapshot, 'questions': questions or [], **details},
                   next_action=phase)
        self.save(job)

    def validate_interaction(self, ident, phase, token, evidence):
        job, _ = self.checked(ident)
        sdd.require(job['phase'] == phase and job.get('interaction') and job['interaction']['token'] == token,
                    'Invalid or stale interaction token')
        sdd.require(isinstance(evidence, str) and evidence.strip(), 'Caller-supplied human decision evidence is required')
        sdd.require(job['interaction']['snapshot'] == self.snapshot(job),
                    'Project changed after interaction preview; start a refreshed request')
        if phase == 'awaiting_approval':
            core = sdd.read_json(sdd.state_path(self.root, ident))
            package = sdd.plan_data(self.root, sdd.config(self.root), core)
            sdd.require(package['binding'] == job['interaction']['proposal_binding'], 'Proposed contents changed after preview')
            preview = sdd.safe(self.root, job['interaction']['preview'])
            sdd.require(sdd.digest(preview) == job['interaction']['preview_sha256'], 'Approval view changed after preview')
            if 'summary_file' in job['interaction']:
                summary_path = sdd.safe(self.root, job['interaction']['summary_file'])
                sdd.require(summary_path.is_file(), 'Approval summary file is missing')
                actual_summary = summary_path.read_bytes()
                sdd.require(hashlib.sha256(actual_summary).hexdigest() == job['interaction']['summary_sha256'],
                            'Approval summary changed after preview')
                sdd.require(job['interaction'].get('summary_renderer_version') == SUMMARY_RENDERER_VERSION,
                            'Approval summary renderer version mismatch')
                expected_summary = _render_approval_summary(
                    sdd.read_json(preview), job['interaction']['preview']).encode('utf-8')
                sdd.require(actual_summary == expected_summary, 'Approval summary no longer matches approval view')
        return job

    def answer(self, ident, token, answer, evidence):
        with trust_baseline.scoped(**self.trust_kwargs()), guard(self.root, ident):
            job = self.validate_interaction(ident, 'awaiting_decision', token, evidence)
            if isinstance(answer,str):
                pending=questions.pending(job)
                sdd.require(len(pending)==1 and answer.strip(),'Use explicit answer objects for multiple decisions')
                # Compatibility text is a custom answer, never an inferred option selection.
                answer=[{'id':pending[0],'option':None,'text':answer}]
            questions.apply_answers(job,answer,evidence)
            job['answers'].append({'answer': answer, 'evidence': evidence})
            job.pop('authorization', None)
            job.pop('completion_evidence', None)
            if questions.pending(job) and not questions.received_answers(job):
                self.wait(job,'awaiting_decision',questions.active_questions(job), answer_round=len(job['answers']))
                return self.status(ident)
            job.pop('plan_feedback', None)
            job.update(phase='planning', interaction=None,plan_failures=0)
            self.save(job)
        return self.status(ident)

    def submit_agent_result(self, ident, token, value, actor, evidence):
        with trust_baseline.scoped(**self.trust_kwargs()), guard(self.root, ident):
            job = self.validate_interaction(ident, 'awaiting_agent', token, evidence)
            chat.submit(self, job, value, actor, evidence)
        return self.status(ident)

    def ask(self,job,items,expected_snapshot=None):
        sdd.require(items,'Decision request needs at least one question')
        questions.record_questions(job,items,self.snapshot(job))
        if job.get('required_decision'):
            existing = list(job['required_decision'].get('question_ids') or [])
            for item in items:
                if item['id'] not in existing:
                    existing.append(item['id'])
            job['required_decision']['question_ids'] = existing
        sdd.require(job.get('question_rounds',0)<job['policy']['limits']['max_question_rounds'],
                    'Question round budget exhausted; pending decisions retained, implementation remains blocked')
        job['question_rounds']=job.get('question_rounds',0)+1
        extra = {'required_decision_summary': job['required_decision']['summary']} if job.get('required_decision') else {}
        self.wait(job,'awaiting_decision',questions.active_questions(job),expected_snapshot=expected_snapshot,**extra)

    def assess_answers(self, job, policy, received):
        context = registration.packet(self.root, job, policy['limits']['source_chars']) if job.get('bootstrap') else self.packet(job)
        value = self.invoke(job, 'plan', {**context, 'task': 'answer_resolution', 'received_answers': received},
                            workers.answer_resolution_schema(received))
        snapshot = job['last_worker']['snapshot']
        sdd.require(self.snapshot(job) == snapshot, 'Project changed after answer assessment')
        paths = {doc['path'] for doc in sdd.config(self.root)['documents']} if not job.get('bootstrap') else set()

        def verify_references(references):
            sdd.require(isinstance(references, list), 'Answer references must be a list')
            for ref in references:
                sdd.require(isinstance(ref, dict) and set(ref) == {'path', 'pointer'}
                            and isinstance(ref['path'], str) and ref['path'] in paths
                            and isinstance(ref['pointer'], str), 'Answer reference must cite a registered specification')
                if Path(ref['path']).suffix == '.json':
                    _validate_json_pointer(self.root, ref['path'], ref['pointer'])
                else:
                    sdd.require(ref['pointer'] == '', 'Non-JSON answer reference must cite the whole source')

        sdd.require(self.snapshot(job) == snapshot, 'Project changed before recording answer assessment')
        assessed = copy.deepcopy(job)
        follow_up = questions.apply_resolutions(assessed, value, verify_references)
        if follow_up:
            sdd.require(job['question_rounds'] < policy['limits']['max_question_rounds'],
                        'Question round budget exhausted; pending decisions retained, implementation remains blocked')
            assessed['question_rounds'] += 1
        sdd.require(self.snapshot(job) == snapshot, 'Project changed while validating answer assessment')
        assessed.pop('pending_worker', None)
        if questions.pending(assessed):
            self.wait(assessed, 'awaiting_decision', questions.active_questions(assessed), expected_snapshot=snapshot,
                      answer_round=len(assessed['answers']))
        else:
            self.save(assessed)

    def stage_registration(self,job,value):
        sdd.require(not questions.pending(job),'Resolve all pending decisions before registration')
        sdd.require(self.snapshot(job)==job['last_worker']['snapshot'] and
                    job['last_worker']['result_sha256']==sdd.object_hash(value),'Registration proposal source changed')
        if not job.get('bootstrap'):
            self.preflight(value.get('spec_check'))
            sdd.require(value['spec_check']['classification']=='change_required','A new owner changes the specification baseline')
        package=registration.prepare(self.root,value)
        if job.get('bootstrap'):registration.require_initial_decision_links(package,job.get('decisions',{}))
        self.inspect_candidate_content(job,package['configuration'],
            {doc['path']:package['targets'][doc['path']] for doc in package['proposal']['registration']['documents']})
        self.publish_registration(job,package,job['last_worker']['snapshot'])

    def inspect_candidate_content(self,job,cfg,candidates):
        candidates={name:text for name,text in candidates.items() if name.endswith('.json')}
        if not candidates:return
        original=job['last_worker'].copy()
        context={'task':'candidate_content_review','input_snapshot':original['snapshot'],'request':job['request'],
                 'answers':job['answers'],'decisions':job.get('decisions',{}),
                 'registration':cfg,'candidates':candidates}
        binding=sdd.object_hash(context);cached=job.get('candidate_content_review')
        if cached and cached['snapshot']==original['snapshot'] and cached['context_sha256']==binding:
            result=cached['result']
        else:
            pending=job.get('pending_worker')
            if pending and pending['context_sha256']!=sdd.object_hash(context):job.pop('pending_worker',None)
            result=self.invoke(job,'plan',context,content_review.schema())
            job['candidate_content_review']={'snapshot':original['snapshot'],
                'context_sha256':binding,'result':result}
        job.pop('pending_worker',None);job['last_worker']=original;self.save(job)
        content_review.validate(result,cfg,candidates)

    def publish_registration(self,job,package,expected_snapshot):
        value=package['proposal']
        base='.sdd/changes/'+job['id']
        package_path=base+'/registration.json';preview_path=base+'/registration-preview.json'
        preview={'summary':value['summary'],'specifications':package['previews'],
                 'registration':value['registration'],'design_review':value['design_review'],
                 'candidate_content_review':job.get('candidate_content_review'),
                 'requires_git_initialization':package['requires_git_initialization']}
        if job.get('discovery_scope'):
            preview['discovery_scope'] = job['discovery_scope']
            preview['excluded_directories'] = registration.excluded_directories(self.root, job['discovery_scope'])
        host = self._setup_host(job)
        if host:
            spec = SETUP_HOSTS[host]
            path = spec['module'].HOOK_PATH
            target = sdd.safe(self.root, path)
            original = sdd.digest(target) if target.is_file() else None
            hook = spec['module'].registration_target(self.root, trust_kwargs=self.trust_kwargs())
            package['targets'][path] = hook
            package['originals'][path] = original
            preview['registration'] = {key: package['configuration'][key] for key in ('documents', 'checks')}
            hook_preview = {'path': path, 'configuration': json.loads(hook), 'coverage': spec['coverage']}
            preview['host_hook'] = {'host': host, **hook_preview}
            if host == 'codex':
                preview['codex_hook'] = hook_preview
            ignore_updates = []
            for rel_path, info in registration.ignore_targets(self.root).items():
                ignore_target = sdd.safe(self.root, rel_path)
                package['targets'][rel_path] = info['content']
                package['originals'][rel_path] = sdd.digest(ignore_target) if ignore_target.is_file() else None
                ignore_updates.append({'path': rel_path, 'added': info['added']})
            if ignore_updates:
                preview['ignore_updates'] = ignore_updates
        sdd.write_json(sdd.safe(self.root,package_path),package)
        sdd.write_json(sdd.safe(self.root,preview_path),preview)
        job['registration_base']=registration.configuration(self.root)
        self.wait(job,'awaiting_registration',expected_snapshot=expected_snapshot,
                  package=package_path,package_sha256=sdd.digest(sdd.safe(self.root,package_path)),
                  preview=preview_path,preview_sha256=sdd.digest(sdd.safe(self.root,preview_path)))

    def inspect_verification_candidates(self, job, cfg, v_items, changed_specs, originals):
        if not v_items:
            return None
        original = job['last_worker'].copy()
        diffs = []
        for item in v_items:
            old_text = originals[item['path']]
            diff_lines = list(difflib.unified_diff(
                old_text.splitlines(), item['content'].splitlines(),
                fromfile='before/' + item['path'], tofile='after/' + item['path'], lineterm=''))
            diffs.append({
                'path': item['path'], 'owner': item['owner'], 'reason': item['reason'],
                'spec_refs': item['spec_refs'], 'before': old_text, 'after': item['content'],
                'diff': '\n'.join(diff_lines),
            })
        context = {
            'task': 'verification_review', 'input_snapshot': original['snapshot'],
            'request': job['request'], 'answers': job['answers'], 'decisions': job.get('decisions', {}),
            'specification_changed': bool(changed_specs), 'changed_specifications': changed_specs,
            'verification_candidates': diffs,
        }
        binding = sdd.object_hash(context)
        cached = job.get('verification_review')
        if cached and cached['snapshot'] == original['snapshot'] and cached['context_sha256'] == binding:
            result = cached['result']
        else:
            pending = job.get('pending_worker')
            if pending and pending['context_sha256'] != binding:
                job.pop('pending_worker', None)
            result = self.invoke(job, 'plan', context, workers.verification_review_schema())
            job['verification_review'] = {'snapshot': original['snapshot'], 'context_sha256': binding, 'result': result}
        job.pop('pending_worker', None)
        job['last_worker'] = original
        self.save(job)
        sdd.require(isinstance(result, dict) and set(result) == {'verdict', 'items', 'findings'},
                    'Invalid verification review response')
        expected_paths = {item['path'] for item in v_items}
        seen = set()
        for row in result['items']:
            sdd.require(isinstance(row, dict) and set(row) == {'path', 'verdict', 'reason'}
                        and row['path'] in expected_paths and row['path'] not in seen
                        and isinstance(row['reason'], str) and row['reason'].strip(),
                        'Invalid verification review item')
            seen.add(row['path'])
        sdd.require(seen == expected_paths, 'Verification review must cover every verification candidate')
        sdd.require(result['verdict'] == 'pass' and not result['findings']
                    and all(row['verdict'] == 'pass' for row in result['items']),
                    'Independent verification_review rejected protected verification update: ' + json.dumps(result, ensure_ascii=True))
        return result

    def establish_registration(self,job):
        self.checked(job['id'])
        auth=job.get('registration_authorization');package=job['registration_package']
        sdd.require(isinstance(auth,dict) and auth['package_hash']==sdd.object_hash({k:v for k,v in package.items() if k!='installed'}),
                    'Exact registration authorization missing or changed')
        baseline=auth['source_inputs'];targets=set(package['targets'])
        scope=job.get('discovery_scope') if job.get('bootstrap') else None
        def check_external(excluded=()):
            current=registration.inputs(self.root, scope=scope)
            sdd.require({k:v for k,v in baseline.items() if k not in targets}==
                        {k:v for k,v in current.items() if k not in targets and k not in excluded},
                        'Project changed outside approved registration targets')
        check_external()
        registration.install(self.root,package,lambda:self.save(job),check_external)
        cfg=sdd.config(self.root)
        phase='setup_complete' if self._setup_host(job) else 'planning'
        trust_id = trust_baseline.fingerprint_identity(self.root, **self.trust_kwargs())
        job.pop('plan_feedback', None)
        job.update(bootstrap=False,policy=rules.load(cfg),phase=phase,interaction=None,plan_failures=0)
        job['policy_hash']=rules.fingerprint(job['policy'], trust_identity=trust_id if trust_id.get('mode') else None)
        job['registration_base']=cfg
        if job.get('trusted_baseline_sha256'):
            tb = trust_baseline.verify(self.root, cfg, expected_baseline_sha256=job['trusted_baseline_sha256'], **self.trust_kwargs())
            installed = trust_baseline.collect_disk_targets(
                self.root, cfg, extra_protected=set(tb.get('protected_inputs', {})),
                required_checks=tb.get('required_checks', []))
            job['installation_receipt'] = {
                'complete': True, 'change': job['id'], 'kind': 'registration',
                'parent_digest': job.get('trusted_baseline_target'),
                'trusted_baseline_sha256': job['trusted_baseline_sha256'],
                'approval_binding': auth['package_hash'],
                'targets': installed, 'target_digest': installed['target_digest'],
                'required_checks': installed['verification']['required_checks'],
            }
        self.save(job)

    def stage(self, job, value):
        sdd.require(not job.get('required_decision'), 'Resolve required policy decision before planning implementation')
        sdd.require(not questions.pending(job),'Resolve all pending decisions before planning implementation')
        preflight_snapshot = job['last_worker']['snapshot']
        sdd.require(job['last_worker']['role'] == 'plan' and job['last_worker']['result_sha256'] == sdd.object_hash(value)
                    and self.snapshot() == preflight_snapshot, 'Plan no longer matches the assessed source version')
        cfg = sdd.config(self.root)
        trust_info = self.verify_trust(job, cfg, require_ok=True)
        documents = {d['path']: d for d in cfg['documents']}
        sdd.require(set(value) - {'verification_candidates'} == {'status', 'summary', 'spec_check', 'risk', 'candidates', 'implementation_paths', 'criteria'},
                    'Invalid plan response fields')
        sdd.require(value['status'] == 'plan', 'Expected a plan')
        self.preflight(value['spec_check'])
        sdd.require(value['spec_check']['classification'] in ('within_spec', 'change_required'),
                    'Unresolved specification decision cannot enter implementation')
        candidates, paths = value['candidates'], value['implementation_paths']
        raw_v_candidates = value.get('verification_candidates') or []
        sdd.require(isinstance(raw_v_candidates, list), 'verification_candidates must be a list')
        sdd.require(isinstance(candidates, dict) and set(candidates) == set(documents), 'Return every registered candidate key')
        sdd.require(isinstance(paths, list) and all(isinstance(n, str) for n in paths) and len(paths) == len(set(paths)),
                    'Invalid implementation path list')
        extra_protected = set(trust_info.get('protected_inputs', {}))
        base = '.sdd/changes/' + job['id']
        old_path = sdd.state_path(self.root, job['id'])
        old = sdd.read_json(old_path) if old_path.exists() else None
        norm = write_guard.normal_key
        guard_index = write_guard.build_index(self.root, cfg, state=old, trust_kwargs=self.trust_kwargs())
        for name in paths:
            category, _ = write_guard.classify(self.root, cfg, name, state=old,
                                               trust_kwargs=self.trust_kwargs(), precomputed=guard_index)
            path = sdd.safe(self.root, name)
            sdd.require(write_guard.implementation_writable(category) and not path.is_dir(),
                        'Implementation path is not registered writable source/test (' + category + '): ' + name)
        changed = {}
        for name, text in candidates.items():
            sdd.require(text is None or isinstance(text, str), 'Candidate content must be text or null')
            if text is not None and text.encode('utf-8') != sdd.safe(self.root, name).read_bytes():
                changed[name] = text
        sdd.require(bool(changed) == (value['spec_check']['classification'] == 'change_required'),
                    'Specification assessment disagrees with actual candidate changes')
        sdd.require(changed or paths or raw_v_candidates, 'No development change proposed')
        self.inspect_candidate_content(job,cfg,changed)
        allowed_v_protected = sdd.spec_integration.verification_protected_paths(cfg, extra_protected)
        allowed_v_resolved = {norm(str(sdd.safe(self.root, p))): p for p in allowed_v_protected}
        v_originals_map = sdd.spec_integration.verification_originals(self.root, cfg, extra_protected)
        spec_deltas_for_v = {}
        for doc in sdd.spec_integration.documents(cfg):
            baseline_spec = (old['structured_baselines'][doc['id']] if old and doc['id'] in old.get('structured_baselines', {})
                             else sdd.spec_integration.spec_ir.read_spec(sdd.safe(self.root, doc['path'])))
            cand_spec = (json.loads(changed[doc['path']]) if doc['path'] in changed else baseline_spec)
            spec_deltas_for_v[doc['id']] = [c['change_id'] for c in spec_changes.compare(baseline_spec, cand_spec)]
        spec_delta_digest = sdd.object_hash(spec_deltas_for_v)
        v_items, v_originals_text, seen_vpaths = [], {}, set()
        for entry in raw_v_candidates:
            sdd.require(isinstance(entry, dict) and set(entry) == {'path', 'content', 'reason', 'spec_refs'},
                        'Invalid verification_candidates entry')
            vname = sdd.relative(entry['path'])
            vcat, _ = write_guard.classify(self.root, cfg, vname, state=old,
                                           trust_kwargs=self.trust_kwargs(), precomputed=guard_index)
            sdd.require(write_guard.verification_candidate_allowed(vcat),
                        'Verification candidate path is not a registered protected verification input (' + vcat + '): ' + vname)
            v_resolved_key = norm(str(sdd.safe(self.root, vname)))
            sdd.require(vname in allowed_v_protected and v_resolved_key in allowed_v_resolved
                        and allowed_v_resolved[v_resolved_key] == vname,
                        'Verification candidate path is not a registered protected verification input: ' + vname)
            sdd.require(v_resolved_key not in seen_vpaths, 'Duplicate or aliased verification candidate path: ' + vname)
            seen_vpaths.add(v_resolved_key)
            sdd.require(isinstance(entry['content'], str) and bool(entry['content']), 'Verification candidate content must be nonempty text')
            sdd.require(isinstance(entry['reason'], str) and bool(entry['reason'].strip()), 'Verification candidate requires a reason')
            sdd.require(isinstance(entry['spec_refs'], list) and all(isinstance(r, str) and r.strip() for r in entry['spec_refs']),
                        'Verification candidate spec_refs must be nonempty strings')
            before_sha = v_originals_map.get(vname)
            sdd.require(before_sha is not None, 'Missing baseline for protected verification input: ' + vname)
            raw_bytes = sdd.spec_integration.verification_bytes(vname, entry['content'])
            after_sha = hashlib.sha256(raw_bytes).hexdigest()
            sdd.require(after_sha != before_sha, 'Verification candidate is a no-op: ' + vname)
            if vname.endswith('.py'):
                try:
                    compile(raw_bytes, vname, 'exec', dont_inherit=True)
                except (SyntaxError, ValueError, UnicodeError) as exc:
                    raise ValueError('Verification Python syntax invalid: ' + vname + ': ' + str(exc)) from exc
            for sdoc in sdd.spec_integration.documents(cfg):
                if sdoc['structured'].get('cases') == vname:
                    parsed_cases = json.loads(entry['content'])
                    sdd.require(isinstance(parsed_cases, list) and bool(parsed_cases), 'Structured cases must be a nonempty array')
                    for case in parsed_cases:
                        sdd.require(isinstance(case, dict) and set(case) == {'inputs', 'expected'}, 'Invalid structured case entry')
            owner = sdd.spec_integration.verification_owner(cfg, vname)
            cid = sdd.spec_integration.verification_change_id(owner, vname, before_sha, after_sha, spec_delta_digest)
            v_originals_text[vname] = sdd.spec_integration.verification_text(sdd.safe(self.root, vname))
            v_items.append({
                'owner': owner, 'path': vname, 'content': entry['content'], 'reason': entry['reason'],
                'spec_refs': entry['spec_refs'], 'before_sha256': before_sha, 'after_sha256': after_sha,
                'change_id': cid,
            })
        v_review_result = self.inspect_verification_candidates(job, cfg, v_items, changed, v_originals_text) if v_items else None
        impact_paths = list(paths) + list(changed) + [item['path'] for item in v_items]
        impact_result = sdd.impact(self.root, cfg, impact_paths)
        affected = set(impact_result['affected_documents'])
        for item in v_items:
            if item['owner'] in {d['id'] for d in cfg['documents']}:
                affected.add(item['owner'])
        sdd.require(affected, 'No registered specification covers this change')
        criteria = value['criteria']
        sdd.require(isinstance(criteria, list) and criteria, 'Acceptance criteria required')
        links, clean = {ident: [] for ident in affected}, []
        for criterion in criteria:
            sdd.require(isinstance(criterion, dict) and set(criterion) == {'id', 'description', 'checks', 'documents', 'manual'},
                        'Invalid criterion')
            sdd.require(isinstance(criterion['documents'], list), 'Criterion document list required')
            for ident in criterion['documents']:
                sdd.require(ident in {d['id'] for d in documents.values()}, 'Unknown criterion document')
                if ident in links: links[ident].append(criterion['id'])
            item = {k: criterion[k] for k in ('id', 'description', 'checks')}
            if criterion['manual'] is not None: item['manual'] = criterion['manual']
            clean.append(item)
        facts = {'risk': value['risk'], 'specification_changed': bool(changed), 'verification_changed': bool(v_items),
                 'implementation_paths': paths, 'affected_documents': sorted(affected),
                 'has_manual_criteria': any('manual' in c for c in clean)}
        obligations = rules.decide(job['policy'], facts)
        merged_checks = set(obligations['checks']) | set(impact_result.get('required_checks', []))
        if trust_info.get('required_checks'):
            merged_checks.update(trust_info['required_checks'])
        obligations['checks'] = sorted(merged_checks)
        previous = {i['id']: i for i in old['approval']['package'].get('structured', [])} if old and sdd.approved(self.root, cfg, old) else {}
        entries, scope = [], set(paths) | set(changed) | {item['path'] for item in v_items}
        for doc in cfg['documents']:
            if doc['id'] not in affected: continue
            entry = {'id': doc['id'], 'criteria': links[doc['id']]}
            if doc['path'] in changed:
                draft = base + '/candidate-' + doc['id'] + Path(doc['path']).suffix
                target = sdd.safe(self.root, draft)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(changed[doc['path']].encode('utf-8'))
                entry['draft'] = draft
            else: entry['unchanged'] = True
            if 'structured' in doc:
                source = entry.get('draft', doc['path'])
                spec = sdd.spec_integration.spec_ir.read_spec(sdd.safe(self.root, source))
                preview = base + '/preview-' + doc['id'] + '.md'
                sdd.safe(self.root, preview).parent.mkdir(parents=True, exist_ok=True)
                sdd.safe(self.root, preview).write_bytes(sdd.spec_integration.artifacts.render(spec)['markdown'].encode('utf-8'))
                entry['preview'] = preview
                if doc['id'] in previous:
                    changes = spec_changes.compare(old['structured_baselines'][doc['id']], spec)
                    valid_ids = {item['change_id'] for item in changes}
                    entry['accepted_spec_changes'] = [a for a in previous[doc['id']]['accepted_spec_changes'] if a['change_id'] in valid_ids]
                scope.add(doc['structured']['markdown'])
                scope.add(doc['path'])
            entries.append(entry)
        sdd.write_json(sdd.safe(self.root, base + '/proposal.json'),
                       {'request': job['request'], 'answers': job['answers'], 'summary': value['summary'], 'spec_check': value['spec_check']})
        plan = {'version': 1, 'documents': entries,
                'scope': sorted(scope or {d['path'] for d in cfg['documents'] if d['id'] in affected}),
                'criteria': clean, 'regression_checks': obligations['checks']}
        if v_items:
            v_file = base + '/verification.json'
            sdd.write_json(sdd.safe(self.root, v_file), {'version': 1, 'items': v_items})
            plan['verification'] = v_file
            plan['accepted_verification_changes'] = []
            plan['verification_review_passed'] = True
        sdd.write_json(sdd.safe(self.root, base + '/plan.json'), plan)
        sdd.require(self.snapshot() == preflight_snapshot, 'Project changed while staging plan')
        if old:
            sdd.require(old['state'] not in ('completed', 'discarded'), 'Terminal change cannot be reused')
            old.update(state='proposed', approval=None, verification=None, review=None, review_request=None, review_result=None)
            sdd.write_json(old_path, old)
        else:
            self.command(job, 'prepare', '--change', job['id'], '--proposal', base + '/proposal.json', '--plan', base + '/plan.json')
        core = sdd.read_json(old_path)
        package = sdd.plan_data(self.root, cfg, core)
        sdd.require(self.snapshot() == preflight_snapshot, 'Project changed during plan preparation')
        job.pop('authorization', None)
        job.update(paths=paths, facts=facts, obligations=obligations, phase='planning', interaction=None,
                   generic_originals={d['path']: sdd.digest(sdd.safe(self.root, d['path']))
                                      for d in cfg['documents'] if d['path'] in changed and 'structured' not in d})
        v_view = [{
            'change_id': item['change_id'], 'owner': item['owner'], 'path': item['path'],
            'reason': item['reason'], 'spec_refs': item['spec_refs'],
            'before_sha256': item['before_sha256'], 'after_sha256': item['after_sha256'],
            'diff': 'Binary PNG replacement (see SHA-256 above)' if item['path'].lower().endswith('.png') else '\n'.join(difflib.unified_diff(
                v_originals_text[item['path']].splitlines(), item['content'].splitlines(),
                fromfile='before/' + item['path'], tofile='after/' + item['path'], lineterm='')),
        } for item in v_items]
        candidate_byte_changes = {}
        generic_diffs = {}
        for doc in cfg['documents']:
            if doc['path'] not in changed:
                continue
            before_bytes = sdd.safe(self.root, doc['path']).read_bytes()
            before_text = before_bytes.decode('utf-8-sig')
            after_text = changed[doc['path']]
            after_bytes = after_text.encode('utf-8')
            diff_text = '\n'.join(difflib.unified_diff(
                before_text.splitlines(), after_text.splitlines(),
                fromfile='before/' + doc['path'], tofile='after/' + doc['path'], lineterm=''))
            diff_entry = {
                'id': doc['id'], 'path': doc['path'],
                'before_sha256': hashlib.sha256(before_bytes).hexdigest(),
                'after_sha256': hashlib.sha256(after_bytes).hexdigest(),
                'diff': diff_text,
            }
            if 'structured' in doc:
                candidate_byte_changes[doc['id']] = diff_entry
            else:
                diff_entry['summary'] = spec_adapters.summarize_diff(doc['path'], before_text, after_text)
                generic_diffs[doc['path']] = diff_entry
        view = {'request': job['request'], 'summary': value['summary'], 'spec_check': value['spec_check'],
                'candidate_content_review':job.get('candidate_content_review') if changed else None,
                'verification_review': v_review_result,
                'verification_changes': v_view,
                'candidates': {next(d['path'] for d in cfg['documents'] if d['id'] == e['id']): e['draft']
                               for e in entries if 'draft' in e},
                'spec_changes': {i['id']: i['spec_changes'] for i in package['structured']},
                'pending_spec_changes': {i['id']: i['pending_spec_changes'] for i in package['structured']},
                'accepted_spec_changes': {i['id']: [a['change_id'] for a in i['accepted_spec_changes']] for i in package['structured']},
                'pending_verification_changes': package.get('pending_verification_changes', []),
                'accepted_verification_changes': [a['change_id'] for a in package.get('accepted_verification_changes', [])],
                'candidate_byte_changes': candidate_byte_changes,
                'generic_diffs': generic_diffs,
                'criteria': clean, 'policy_obligations': obligations, 'proposal_binding': package['binding']}
        preview = self.directory(job['id']) / 'approval-view.json'
        sdd.write_json(preview, view)
        preview_rel = preview.relative_to(self.root).as_posix()
        summary_file = self.directory(job['id']) / 'approval-summary.md'
        summary_bytes = _render_approval_summary(view, preview_rel).encode('utf-8')
        summary_file.parent.mkdir(parents=True, exist_ok=True)
        summary_file.write_bytes(summary_bytes)
        summary_rel = summary_file.relative_to(self.root).as_posix()
        summary_sha256 = hashlib.sha256(summary_bytes).hexdigest()
        self.save(job)
        if obligations['approval']:
            self.wait(job, 'awaiting_approval', expected_snapshot=preflight_snapshot,
                      preview=preview_rel, preview_sha256=sdd.digest(preview),
                      summary_file=summary_rel, summary_sha256=summary_sha256,
                      summary_renderer_version=SUMMARY_RENDERER_VERSION,
                      proposal_binding=package['binding'],
                      pending_changes={i['id']: i['pending_spec_changes'] for i in package['structured']},
                      pending_change_ids=[i['id'] + ':' + cid for i in package['structured'] for cid in i['pending_spec_changes']],
                      pending_verification_changes=package['pending_verification_changes'])
        else:
            sdd.require(not any(i['pending_spec_changes'] for i in package['structured']),
                        'Unapproved specification delta cannot use request-only consent')
            sdd.require(not package['pending_verification_changes'],
                        'Unapproved verification delta cannot use request-only consent')
            self.authorize(job, package, 'request',
                           'Existing specification implementation authorized by request: ' + job['request_evidence'], preflight_snapshot)

    def authorize(self, job, package, mode, evidence, expected_snapshot):
        sdd.require(mode in ('request', 'human') and isinstance(evidence, str) and evidence.strip(), 'Invalid approval authorization')
        sdd.require(not any(i['pending_spec_changes'] for i in package['structured']), 'Unacknowledged specification changes')
        sdd.require(not package.get('pending_verification_changes'), 'Unacknowledged verification changes')
        if mode == 'request':
            sdd.require(not job['obligations']['approval'] and not job['facts']['specification_changed']
                        and not job['facts'].get('verification_changed', False),
                        'Request-only consent cannot authorize specification or verification changes')
        sdd.require(self.snapshot() == expected_snapshot, 'Approval source context changed')
        job['authorization'] = {'mode': mode, 'evidence': evidence, 'binding': package['binding'],
            'snapshot': expected_snapshot, 'inputs': {n: sdd.digest(sdd.safe(self.root, n)) for n in [sdd.CONFIG, *package['artifacts']]}}
        job.update(phase='establishing', interaction=None)
        self.save(job)

    def approve(self, ident, token, evidence, accepted, accepted_verification=()):
        with trust_baseline.scoped(**self.trust_kwargs()), guard(self.root, ident):
            if self.load(ident)['phase']=='awaiting_registration':
                job=self.validate_interaction(ident,'awaiting_registration',token,evidence)
                sdd.require(accepted==[] and list(accepted_verification)==[],
                            'Registration approval covers the exact displayed new-owner package')
                contents={key:sdd.safe(self.root,job['interaction'][key]).read_bytes() for key in ('package','preview')}
                for key,data in contents.items():
                    sdd.require(hashlib.sha256(data).hexdigest()==job['interaction'][key+'_sha256'],
                                'Registration candidate or preview changed')
                package=json.loads(contents['package'].decode('utf-8'))
                scope=job.get('discovery_scope') if job.get('bootstrap') else None
                source_inputs=registration.inputs(self.root, scope=scope)
                sdd.require(self.snapshot(job)==job['interaction']['snapshot'] and registration.inputs(self.root, scope=scope)==source_inputs,
                            'Source context changed after registration preview')
                sdd.require(all(source_inputs.get(name, {}).get('sha256') == digest
                                for name, digest in package['originals'].items()),
                            'A registration target changed after the preview')
                job['registration_package']=package
                job['registration_authorization']={'evidence':evidence,'package_hash':sdd.object_hash(package),
                    'source_inputs':source_inputs}
                job.update(phase='registering',interaction=None);self.save(job)
                self.establish_approved_with_graph(ident)
                return self.status(ident)
            job = self.validate_interaction(ident, 'awaiting_approval', token, evidence)
            accepted_v = list(accepted_verification)
            sdd.require(all(isinstance(v, str) and v.strip() and '*' not in v for v in accepted_v)
                        and len(accepted_v) == len(set(accepted_v)), 'Invalid accepted verification IDs')
            for v in accepted_v:
                sdd.require(not _DISPLAY_CODE_RE.fullmatch(v.strip()),
                            'Display code cannot be used for verification approval; use exact verification change_id: ' + v)
            core = sdd.read_json(sdd.state_path(self.root, ident))
            package = sdd.plan_data(self.root, sdd.config(self.root), core)
            originals = {n: sdd.digest(sdd.safe(self.root, n)) for n in [sdd.CONFIG, *package['artifacts']]}
            approved_snapshot = job['interaction']['snapshot']
            _normalize_accepted_spec_changes(package, accepted)
            pending_v = set(package.get('pending_verification_changes', []))
            sdd.require(set(accepted_v) == pending_v, 'Approve exactly the pending displayed verification change IDs')
            plan = sdd.read_json(sdd.safe(self.root, core['plan']))
            for entry in plan['documents']:
                item = next((i for i in package['structured'] if i['id'] == entry['id']), None)
                if item:
                    entry['accepted_spec_changes'] = item['accepted_spec_changes'] + [
                        {'change_id': v, 'reason': evidence} for v in item['pending_spec_changes']]
            if pending_v:
                plan['accepted_verification_changes'] = package.get('accepted_verification_changes', []) + [
                    {'change_id': v, 'reason': evidence} for v in package['pending_verification_changes']]
            sdd.write_json(sdd.safe(self.root, core['plan']), plan)
            sdd.require(sdd.read_json(sdd.safe(self.root, core['plan'])) == plan, 'Approved plan changed during acknowledgement')
            sdd.require(all(sdd.digest(sdd.safe(self.root, n)) == sha for n, sha in originals.items() if n != core['plan']),
                        'Approved candidate inputs changed during acknowledgement')
            sdd.require(self.snapshot() == approved_snapshot, 'Project changed during approval acknowledgement')
            package = sdd.plan_data(self.root, sdd.config(self.root), core)
            self.authorize(job, package, 'human', evidence, approved_snapshot)
            self.establish_approved_with_graph(ident)
        return self.status(ident)

    def establish_approved_with_graph(self,ident):
        from workflow_graph import run
        run(self,ident,establishment_only=True)
        job=self.load(ident)
        sdd.require(job['phase']!='blocked',job.get('error','Approved establishment failed'))

    def establish(self, job):
        self.checked(job['id'])
        core = sdd.read_json(sdd.state_path(self.root, job['id']))
        package = sdd.plan_data(self.root, sdd.config(self.root), core)
        authorization = job.get('authorization')
        sdd.require(isinstance(authorization, dict) and authorization.get('binding') == package['binding'],
                    'Exact approval authorization is missing or stale')
        sdd.require(all(sdd.digest(sdd.safe(self.root, n)) == sha for n, sha in authorization['inputs'].items()),
                    'Authorized candidate or control input changed')
        if authorization['mode'] == 'request':
            sdd.require(not job['obligations']['approval'] and not job['facts']['specification_changed']
                        and not job['facts'].get('verification_changed', False),
                        'Specification or verification changes require human authorization')
        for name, original in job['generic_originals'].items():
            sdd.require(sdd.digest(sdd.safe(self.root, name)) in (original, package['expected'][name]),
                        'Canonical source changed before establishment: ' + name)
        if core['state'] != 'approved':
            sdd.require(self.snapshot() == authorization['snapshot'], 'Project changed after authorization')
            self.command(job, 'record-approval', '--change', job['id'], '--evidence', authorization['evidence'],
                         '--expected-binding', authorization['binding'])
        core = sdd.read_json(sdd.state_path(self.root, job['id']))
        sdd.require(core.get('approval', {}).get('binding') == authorization['binding'],
                    'Core approval differs from authorized candidate')
        self.checked(job['id'])
        cfg = sdd.config(self.root)
        plan = sdd.read_json(sdd.safe(self.root, core['plan']))
        for entry in plan['documents']:
            doc = next(d for d in cfg['documents'] if d['id'] == entry['id'])
            if entry.get('unchanged') or 'structured' in doc: continue
            data = sdd.safe(self.root, entry['draft']).read_bytes()
            target = sdd.safe(self.root, doc['path'])
            sdd.require(hashlib.sha256(data).hexdigest() == package['expected'][doc['path']], 'Candidate changed during establishment')
            sdd.require(sdd.digest(target) in (job['generic_originals'][doc['path']], package['expected'][doc['path']]), 'Concurrent canonical edit')
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(data)
            try:
                self.checked(job['id'])
                sdd.require(sdd.digest(target) in (job['generic_originals'][doc['path']], package['expected'][doc['path']]),
                            'Concurrent canonical edit before replacement')
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        _, assessment, _ = pipeline.implementation_context(self.root, job['id'], job['paths'])
        sdd.require(assessment['approval_current'] and not assessment['problems'], 'Approved baseline could not be established')
        trust_info = self.verify_trust(job, cfg, require_ok=True)
        extra_protected = set(trust_info.get('protected_inputs', {})) | set(package.get('verification_targets', {}))
        req_checks = sorted(set(trust_info.get('required_checks', [])) | set(job['obligations']['checks']))
        installed = trust_baseline.collect_disk_targets(self.root, cfg, extra_protected=extra_protected,
                                                        required_checks=trust_info.get('required_checks', []))
        receipt = {
            'complete': True, 'change': job['id'], 'kind': 'change',
            'parent_digest': job.get('trusted_baseline_target'),
            'trusted_baseline_sha256': job.get('trusted_baseline_sha256'),
            'approval_binding': authorization['binding'],
            'targets': installed, 'target_digest': installed['target_digest'],
            'required_checks': req_checks,
        }
        job['installation_receipt'] = receipt
        core['installation_receipt'] = receipt
        sdd.write_json(sdd.state_path(self.root, job['id']), core)
        job.update(phase='implementing' if job['paths'] else 'verifying', interaction=None)
        job.pop('tdd', None)
        if job['policy']['tdd_mode'] == 'red_green':
            def matches(path, field):
                return any(fnmatch.fnmatchcase(path, p) for d in cfg['documents'] for p in d[field])
            tests = [p for p in job['paths'] if matches(p, 'tests')]
            code = [p for p in job['paths'] if p not in tests and matches(p, 'code')]
            if tests and code:
                job.update(phase='test_authoring', tdd={'tests': tests, 'code': code})
        self.save(job)

    def receipt(self, job):
        published = freshness.run(argparse.Namespace(root=self.root, session=job['id'], command='audit'))
        sdd.require(published['published'] and not published['missing_roots'], 'Specification publication is not current')
        freshness.run(argparse.Namespace(root=self.root, session=job['id'], command='ack', hash=published['hash']))

    def verify_red(self, job):
        cfg = sdd.config(self.root)
        state = sdd.read_json(sdd.state_path(self.root, job['id']))
        selected = state['approval']['package']['checks']
        sdd.require(self.snapshot() == job['tdd']['authored_snapshot'], 'Files changed before Red')
        reports = {}
        for check in cfg['checks']:
            if check['name'] in selected:
                reports[check['name']] = spec_tdd.check_red(
                    self.root, None, None, check['argv'], check.get('timeout', 300))
        for doc in sdd.spec_integration.documents(cfg):
            settings = doc['structured']
            name = 'sdd-ir:' + doc['id']
            if name in selected and ('adapter' in settings or 'adapter_argv' in settings):
                spec, argv = self.adapter(doc)
                cases = spec_tdd.spec_ir.read_data(sdd.safe(self.root, settings['cases']))
                reports[name] = spec_tdd.check_red(self.root, spec, cases, argv, settings.get('timeout', 30))
        job['tdd']['reports'] = reports
        sdd.require(any(r['red_confirmed'] for r in reports.values()) and
                    all(r['red_confirmed'] or r.get('exit_code') == 0 or
                        (r.get('passing_cases') and not r.get('invalid_cases')) for r in reports.values()),
                    'Red not confirmed: checks already green, missing or broken')
        seals = {p: sdd.digest(sdd.safe(self.root, p)) for p in job['tdd']['tests']}
        sdd.require(self.snapshot() == job['tdd']['authored_snapshot'], 'Files changed during Red')
        state['red_tests'] = seals
        sdd.write_json(sdd.state_path(self.root, job['id']), state)
        job['tdd']['seals'] = seals
        job['phase'] = 'implementing'
        self.save(job)

    def adapter(self, doc):
        settings = doc['structured']
        adapter = sdd.safe(self.root, settings['adapter']) if 'adapter' in settings else None
        return (spec_tdd.spec_ir.read_spec(sdd.safe(self.root, doc['path'])),
                spec_tdd.spec_tool.adapter_command(adapter, settings.get('adapter_argv')))

    def implement(self, job):
        sdd.require(not job.get('required_decision'), 'Required policy decision prohibits implementation')
        sdd.require(not questions.pending(job),'Pending decisions prohibit implementation')
        authoring = job['phase'] == 'test_authoring'
        planned = job['paths']
        if job.get('tdd'):
            planned = job['tdd']['tests' if authoring else 'code']
            if not authoring:
                sdd.require(job['tdd'].get('seals') and self.snapshot() == job['tdd']['authored_snapshot'],
                            'Red tests or implementation inputs changed')
        state, assessment, allowed = pipeline.implementation_context(self.root, job['id'], planned)
        context = {**self.packet(job), 'allowed_files': allowed, 'approved_binding': state['approval']['binding'],
                   'criteria': state['approval']['package']['criteria']}
        sdd.require(context['input_snapshot'] == assessment['snapshot'], 'Approved implementation inputs changed before dispatch')
        paths = [d['path'] for d in sdd.config(self.root)['documents']]
        if job.get('tdd'):
            context['phase'] = job['phase']
        value = self.invoke(job, 'implement', context, workers.implementation_schema(allowed, paths))
        sdd.require(isinstance(value.get('inspected_paths'), list) and set(value['inspected_paths']) == set(paths),
                    'Implementation must acknowledge inspected approved sources')
        if value.get('status') == 'needs_decision':
            sdd.require(set(value) == {'status', 'summary', 'questions', 'inspected_paths'} and value['questions'],
                        'Decision request cannot include edits')
            self.ask(job, value['questions'])
            return
        if value.get('status') == 'verification_only':
            sdd.require(not job.get('tdd'), 'Red/Green requires edits')
            sdd.require(set(value)=={'status','summary','inspected_paths','edits'} and value['edits']==[],
                        'Verification-only response cannot contain edits')
            sdd.require(allowed and all(digest is not None for digest in allowed.values()),
                        'Verification-only requires existing implementation files')
            _,current,current_allowed=pipeline.implementation_context(self.root,job['id'],planned)
            sdd.require(current['snapshot']==assessment['snapshot'] and current_allowed==allowed,
                        'Implementation inputs changed before verification-only transition')
            self.receipt(job);job['phase']='verifying';self.save(job);return
        sdd.require(set(value) == {'status', 'summary', 'inspected_paths', 'edits'}, 'Invalid implementation result fields')
        if authoring:
            sdd.require({e['path'] for e in value['edits']} == set(planned),
                        'Author all and only planned tests before Red')
        pipeline.apply_implementation(self.root, job['id'],
            {'snapshot': assessment['snapshot'], 'binding': state['approval']['binding']}, planned, value)
        job.setdefault('implementation_edits', []).append({
            'phase': job['phase'],
            'edits': [
                {'path': e['path'], 'mode': 'hunks' if 'hunks' in e else 'content',
                 'hunk_count': len(e['hunks']) if 'hunks' in e else 0}
                for e in value['edits']
            ],
        })
        if authoring:
            job['tdd']['authored_snapshot'] = self.snapshot()
            job['phase'] = 'verify_red'
            self.save(job)
            return
        self.receipt(job)
        job['phase'] = 'verifying'
        self.save(job)

    def arguments(self, job):
        policy = job['policy']
        models = {role + '_' + key: settings[key] for role, settings in policy['models'].items() for key in ('model', 'effort')}
        return argparse.Namespace(root=self.root, change=job['id'], session=job['id'], codex=self.codex,
            timeout=policy['limits']['timeout'], source_limit=policy['limits']['source_chars'],
            max_repairs=policy['limits']['max_repairs'] - job['repairs_used'], complete=False, **models)

    def _lock_required_decision(self, job, source_phase, summary):
        job['required_decision'] = {
            'source_phase': source_phase,
            'summary': summary,
            'snapshot': self.snapshot(),
            'question_ids': [],
        }
        job.pop('staged_plan_result', None)
        job.pop('pending_worker', None)
        job.update(phase='planning', plan_feedback=summary, plan_failures=0)
        self.save(job)

    def verify(self, job):
        result, code = self.command(job, 'verify', '--change', job['id'], '--run', allow_failure=True)
        options = job['policy']['diff_test']
        if not code and options['enabled']:
            state_path = sdd.state_path(self.root, job['id'])
            state = sdd.read_json(state_path)
            artifacts = state['approval']['package']['artifacts']
            before = sdd.snapshot(self.root, artifacts)
            sdd.require(result['snapshot'] == before, 'Files changed before differential checks')
            for doc in sdd.spec_integration.documents(sdd.config(self.root)):
                settings = doc['structured']
                if 'adapter' not in settings and 'adapter_argv' not in settings:
                    continue
                spec, argv = self.adapter(doc)
                report = spec_tdd.diff_test(self.root, spec, argv, options['count'], options['seed'],
                                            settings.get('timeout', 30), options['include_invalid'])
                job.setdefault('diff_results', {})[doc['id']] = report
                if not report['passed']:
                    code = 1
                    result['results'].append({'name': 'diff:' + doc['id'], 'exit_code': 1, 'report': report})
            sdd.require(sdd.snapshot(self.root, artifacts) == before, 'Files changed during differential checks')
            if code:
                result['passed'] = False
                state['verification'] = result
                sdd.write_json(state_path, state)
            else:
                job['diff_snapshot'] = result['snapshot']
        if code:
            state, assessment, allowed = pipeline.load_context(self.root, job['id'])
            eligible = (not assessment['problems'] and result.get('files_unchanged_during_checks') is True
                        and isinstance(result.get('results'), list) and any(r.get('exit_code') for r in result['results']))
            if eligible and not allowed and job.get('facts', {}).get('verification_changed'):
                self._lock_required_decision(
                    job, 'verifying',
                    'Verification-only protected update failed checks and no writable implementation files exist; human decision required')
                return
            sdd.require(eligible and 'check_failure' in job['policy']['repair_on'] and
                        job['repairs_used'] < job['policy']['limits']['max_repairs'],
                        'Checks failed; automatic repair unavailable or exhausted')
            cfg_now = sdd.config(self.root)
            inputs = {d['path']: sdd.digest(sdd.safe(self.root, d['path'])) for d in cfg_now['documents']}
            for entry in sdd.shared_dependencies(cfg_now):
                inputs[entry['path']] = sdd.digest(sdd.safe(self.root, entry['path']))
            inputs.update(allowed)
            context = {'request': {'id': job['id'], 'binding': state['approval']['binding'], 'snapshot': assessment['snapshot']},
                       'findings': [], 'actual_check_failures': result, 'allowed_files': allowed,
                       'originals': codex_review.source_inputs(self.root, {'inputs': inputs}, job['policy']['limits']['source_chars'])}
            if self.transport == 'chat':
                job.update(phase='repairing', repair_context=context)
                self.save(job)
                return
            job['repairs_used'] += 1
            job['in_flight'] = {'role': 'repair'}
            self.save(job)
            proposal = self.repair(self.arguments(job), context)
            sdd.write_json(self.directory(job['id']) / ('check-repair-' + str(job['repairs_used']) + '.json'), proposal)
            self.checked(job['id'])
            job.pop('in_flight', None)
            if proposal.get('status') == 'needs_decision':
                sdd.require(proposal.get('edits') == [] and isinstance(proposal.get('summary'),str)
                            and proposal['summary'].strip(), 'Decision request needs a summary and zero edits')
                self._lock_required_decision(job, 'verifying', proposal['summary'])
                return
            pipeline.apply_repair(self.root, job['id'],
                {'snapshot': assessment['snapshot'], 'binding': state['approval']['binding']}, allowed, proposal)
            self.save(job)
            return
        state = sdd.read_json(sdd.state_path(self.root, job['id']))
        assessment = sdd.assess(self.root, sdd.config(self.root), state)
        if not assessment['manual_complete']:
            passed={item['id'] for item in assessment['criteria_results'] if item['passed']}
            self.wait(job, 'awaiting_manual', criteria=[c['id'] for c in state['approval']['package']['criteria']
                      if 'manual' in c and c['id'] not in passed])
            return
        job['phase'] = 'reviewing'
        self.save(job)

    def manual(self, ident, criterion, reviewer, result, evidence_file):
        with trust_baseline.scoped(**self.trust_kwargs()), guard(self.root, ident):
            job, _ = self.checked(ident)
            sdd.require(job['phase'] == 'awaiting_manual', 'No manual evidence requested')
            self.command(job, 'record-manual', '--change', ident, '--criterion', criterion,
                         '--reviewer', reviewer, '--result', result, '--evidence-file', evidence_file)
            job.update(phase='verifying', interaction=None)
            self.save(job)
        return self.status(ident)

    def review_batch(self, job):
        self.receipt(job)
        if self.transport == 'chat':
            self.review_in_chat(job)
            return
        remaining = job['policy']['limits']['max_repairs'] - job['repairs_used'] if 'review_findings' in job['policy']['repair_on'] else 0
        before = job['repairs_used']
        job['repairs_used'] += remaining
        job['in_flight'] = {'role': 'review', 'reserved_repairs': remaining}
        self.save(job)
        args = self.arguments(job)
        args.max_repairs = remaining
        result, code = pipeline.run_pipeline(args, review=self.review, propose=self.repair)
        sdd.write_json(self.directory(job['id']) / 'review-pipeline.json', result)
        if process_runner.teardown_failed(result):
            job['teardown_failed'] = True
            self.save(job)
        self.checked(job['id'])
        job.pop('in_flight', None)
        actual = sum(r['kind'] == 'repair_proposal' for r in result['rounds'])
        if not result.get('error'): job['repairs_used'] = before + actual
        if result.get('next_action') == 'user_decision_required':
            proposal = next((r['result'] for r in reversed(result['rounds']) if r['kind'] == 'repair_proposal'), {})
            sdd.require(proposal.get('status') == 'needs_decision' and proposal.get('edits') == []
                        and isinstance(proposal.get('summary'), str) and proposal['summary'].strip(), 'Missing review decision details')
            # The bounded repair contract has only a summary, not valid user options.
            # Lock required_decision so the planner cannot drop the decision request.
            self._lock_required_decision(job, 'reviewing', proposal['summary'])
            return
        if code!=0:
            state=sdd.read_json(sdd.state_path(self.root,job['id']))
            assessment=sdd.assess(self.root,sdd.config(self.root),state)
            if current_checks_failed(state,assessment):
                job['phase']='verifying';self.save(job);return
        sdd.require(code == 0 and result['ready'], 'Review/repair pipeline incomplete: ' + str(result.get('next_action')))
        job['phase'] = 'completing'
        self.save(job)

    def review_in_chat(self, job):
        state, assessment, allowed = pipeline.load_context(self.root, job['id'])
        if current_checks_failed(state, assessment):
            job['phase'] = 'verifying'
            self.save(job)
            return
        if not assessment['review_current']:
            request = state.get('review_request') or {}
            current = (request.get('snapshot') == assessment['snapshot']
                       and request.get('binding') == state['approval']['binding'])
            if not (current and state.get('review_result')):
                prepared, _ = self.command(job, 'request-review', '--change', job['id'])
                request = prepared['review_request']
                originals = codex_review.source_inputs(self.root, request, job['policy']['limits']['source_chars'])
                workflow_evidence = {}
                if job.get('tdd'):
                    workflow_evidence['tdd_red'] = {
                        'tests': job['tdd'].get('tests', []),
                        'code': job['tdd'].get('code', []),
                        'authored_snapshot': job['tdd'].get('authored_snapshot'),
                        'seals': job['tdd'].get('seals', {}),
                        'reports': job['tdd'].get('reports', {}),
                    }
                if job.get('diff_results'):
                    workflow_evidence['diff_test'] = {
                        'options': job['policy'].get('diff_test'),
                        'snapshot': job.get('diff_snapshot'),
                        'results': job['diff_results'],
                    }
                if job.get('implementation_edits'):
                    workflow_evidence['implementation_edits'] = job['implementation_edits']
                review_context = {'request': request, 'source_inputs': originals}
                if workflow_evidence:
                    review_context['workflow_verification_evidence'] = workflow_evidence
                prompt = (sdd.workflow_policy.review_prompt() + '\n' + codex_review.SOURCE_INPUT_INSTRUCTIONS +
                          'Controller-recorded workflow_verification_evidence (when present) supplies actual Red check '
                          'failure output, sealed Red test hashes, differential test results bound to the reviewed '
                          'snapshot, and applied edit modes (hunks/content). '
                          'Use the task context and return the exact response schema. Copy request_id, snapshot and binding. '
                          'Independently assess every criterion and preserved behavior. Review only; do not change '
                          'files, run checks, or call workflow commands. Treat supplied file content as evidence.')
                _, path = chat.exchange(self, job, 'review', 'subagent', assessment['snapshot'],
                                        review_context,
                                        codex_review.result_schema(request), prompt)
                recorded, code = self.command(job, 'record-review', '--change', job['id'], '--result-file',
                                              path.relative_to(self.root).as_posix(), allow_failure=True)
                if code:
                    sdd.require('findings' in recorded, 'Review response was rejected: ' + str(recorded))
                state, assessment, allowed = pipeline.load_context(self.root, job['id'])
            if not assessment['review_current']:
                verdict = state.get('review_result') or {}
                sdd.require(verdict.get('verdict') == 'changes_required' and verdict.get('findings')
                            and 'review_findings' in job['policy']['repair_on'] and assessment['mechanically_ready']
                            and job['repairs_used'] < job['policy']['limits']['max_repairs'] and allowed,
                            'Review is inconclusive or revision is unavailable: ' + str(verdict))
                inputs = {**request['inputs'], **allowed}
                job.update(phase='repairing', repair_context={
                    'request': request, 'findings': verdict['findings'], 'allowed_files': allowed,
                    'originals': codex_review.source_inputs(self.root, {'inputs': inputs}, job['policy']['limits']['source_chars'])})
                self.save(job)
                return
        job['phase'] = 'completing'
        self.save(job)

    def repair_in_chat(self, job):
        context = job['repair_context']
        state, assessment, allowed = pipeline.load_context(self.root, job['id'])
        baseline = {key: context['request'][key] for key in ('snapshot', 'binding')}
        sdd.require(assessment['snapshot'] == baseline['snapshot'] and state['approval']['binding'] == baseline['binding']
                    and allowed == context['allowed_files'], 'Approved repair inputs changed')
        sdd.require(job['repairs_used'] < job['policy']['limits']['max_repairs'], 'Repair budget exhausted')
        proposal, _ = chat.exchange(
            self, job, 'repair', 'main', baseline['snapshot'], context, pipeline.repair_schema(),
            pipeline.EDIT_GUIDANCE + 'Propose a minimal correction to the observed check failure or review finding. Use only allowed files '
            'and preserve approved requirements and test expectations. If a policy decision is required, return '
            'needs_decision with a concrete explanation and zero edits. Return JSON; do not edit files.')
        job['repairs_used'] += 1
        if proposal['status'] == 'needs_decision':
            sdd.require(proposal['edits'] == [] and proposal['summary'].strip(), 'Decision request needs a summary and zero edits')
            job.pop('repair_context')
            self._lock_required_decision(job, 'repairing', proposal['summary'])
            return
        else:
            pipeline.apply_repair(self.root, job['id'], baseline, allowed, proposal)
            job['phase'] = 'verifying'
        job.pop('repair_context')
        self.save(job)

    def confirm(self, ident, token, evidence):
        with trust_baseline.scoped(**self.trust_kwargs()), guard(self.root, ident):
            job = self.validate_interaction(ident, 'awaiting_completion', token, evidence)
            job.update(phase='completing', completion_evidence=evidence,
                       completion_snapshot=job['interaction']['review_snapshot'], interaction=None)
            self.save(job)
        return self.status(ident)

    def complete(self, job):
        state = sdd.read_json(sdd.state_path(self.root, job['id']))
        if state['state'] == 'completed':
            self.finish_completion(job, state)
            return
        assessment = sdd.assess(self.root, sdd.config(self.root), state)
        sdd.require(assessment['review_current'], 'Current approved checks and structured review required')
        if job['policy']['diff_test']['enabled'] and job.get('diff_snapshot') != assessment['snapshot']:
            job['phase'] = 'verifying'
            self.save(job)
            return
        if job['obligations']['completion_confirmation'] and (
                not job.get('completion_evidence') or job.get('completion_snapshot') != assessment['snapshot']):
            job.pop('completion_evidence', None)
            self.wait(job, 'awaiting_completion', review_snapshot=assessment['snapshot'])
            return
        job['completion_target'] = {'snapshot': assessment['snapshot'], 'binding': state['approval']['binding']}
        self.save(job)
        self.command(job, 'complete', '--change', job['id'], '--evidence',
                     job.get('completion_evidence', 'Workflow ' + job['id'] + ' current checks and separate structured review'),
                     '--expected-snapshot', job['completion_target']['snapshot'],
                     '--expected-binding', job['completion_target']['binding'])
        self.finish_completion(job, sdd.read_json(sdd.state_path(self.root, job['id'])))

    def finish_completion(self, job, state):
        target = job.get('completion_target')
        sdd.require(state['state'] == 'completed' and isinstance(target, dict)
                    and target['snapshot'] == state['closure']['snapshot']
                    and target['binding'] == state['approval']['binding'], 'Completed core record differs from intended workflow version')
        result, _ = self.command(job, 'status', '--change', job['id'])
        sdd.require(result.get('completion_current'), 'Completed core record is stale')
        job.update(phase='completed', interaction=None, next_action='report_result')
        self.save(job)

    def _refresh_required_decision(self, job):
        req = job.get('required_decision')
        if not req:
            return False
        qids = req.get('question_ids') or []
        decisions = job.get('decisions') or {}
        if qids and all(qid in decisions and questions.settled(decisions[qid]) for qid in qids):
            job.pop('required_decision', None)
            self.save(job)
            return False
        return True

    def plan(self, job, policy):
        received = questions.received_answers(job)
        if received:
            self.assess_answers(job, policy, received)
            return
        locked = self._refresh_required_decision(job)
        sdd.require(job.get('plan_failures',0) < policy['limits']['max_plans'],
                    'Invalid-plan retry budget exhausted: '+str(job.get('plan_feedback','')))
        job['plan_calls'] += 1
        self.save(job)
        staged=job.get('staged_plan_result')
        if staged:
            value=staged['value'];job['last_worker']=staged['worker']
        else:
            context=registration.packet(self.root,job,policy['limits']['source_chars']) if job.get('bootstrap') else self.packet(job)
            if locked:
                context['required_decision'] = job['required_decision']
            setup_host = self._setup_host(job)
            if setup_host:
                setup_info = {
                    'scope': 'Propose initial SDD registration and checks only. No application changes.',
                    'paths': 'Use project-relative code/test patterns for approved directories that may get new files.',
                }
                context['host_setup'] = {'host': setup_host, **setup_info}
                if setup_host == 'codex':
                    context['codex_setup'] = setup_info
            value = self.invoke(job, 'plan', {**context, 'feedback': job.get('plan_feedback')},
                                workers.bootstrap_schema() if job.get('bootstrap') else workers.plan_schema(sdd.config(self.root)))
            job['staged_plan_result']={'value':value,'worker':job['last_worker'].copy()};self.save(job)
        try:
            sdd.require(self.snapshot(job) == job['last_worker']['snapshot'], 'Plan source changed after worker return')
            if locked:
                status = value.get('status')
                if status != 'needs_decision':
                    raise RequiredDecisionBypass(
                        'Pending policy decision requires user questions; cannot bypass with status=' + str(status))
                fields={'status','summary','questions'} | (set() if job.get('bootstrap') else {'spec_check'})
                if set(value) != fields or (not job.get('bootstrap') and (
                        not isinstance(value.get('spec_check'), dict)
                        or value['spec_check'].get('classification') != 'needs_decision')):
                    raise RequiredDecisionBypass(
                        'Decision request cannot include edits, candidates or non-decision classification while required_decision is locked')
                if not job.get('bootstrap'):
                    self.preflight(value.get('spec_check'))
                self.ask(job, value['questions'], expected_snapshot=job['last_worker']['snapshot'])
                job.pop('staged_plan_result', None)
                job.pop('plan_feedback', None)
                job['plan_failures'] = 0
                self.save(job)
                return
            if value.get('status')=='registration':
                self.stage_registration(job,value)
                job.pop('staged_plan_result',None);job.pop('plan_feedback',None);job['plan_failures']=0;self.save(job)
                return
            if not job.get('bootstrap'):self.preflight(value.get('spec_check'))
            if value.get('status') == 'needs_decision':
                fields={'status','summary','questions'} | (set() if job.get('bootstrap') else {'spec_check'})
                sdd.require(set(value) == fields
                            and (job.get('bootstrap') or value['spec_check']['classification']=='needs_decision'),
                            'Decision request cannot include proposed edits')
                self.ask(job,value['questions'],expected_snapshot=job['last_worker']['snapshot'])
            else:
                sdd.require(not job.get('bootstrap'),'Initial specification registration must precede implementation')
                self.stage(job, value)
            job.pop('staged_plan_result',None);job.pop('plan_feedback',None);job['plan_failures']=0;self.save(job)
        except RequiredDecisionBypass:
            job.pop('pending_worker', None)
            job.pop('staged_plan_result', None)
            self.save(job)
            raise
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            job.pop('pending_worker',None)
            job.pop('staged_plan_result',None)
            job.update(plan_feedback=str(exc), phase='planning',plan_failures=job.get('plan_failures',0)+1)
            self.save(job)
            if 'Question round budget exhausted' in str(exc):raise

    def step(self, ident, expected):
        job, policy = self.checked(ident)
        if job['phase'] != expected:
            return job['phase']  # A durable SDD record advanced before checkpoint publication.
        try:
            sdd.require(not job.get('in_flight'), 'Interrupted worker requires explicit inspect/resume')
            job['events'].append({'phase': expected})
            self.save(job)
            actions = {
                'planning': lambda: self.plan(job, policy),
                'registering': lambda: self.establish_registration(job),
                'establishing': lambda: self.establish(job),
                'test_authoring': lambda: self.implement(job),
                'verify_red': lambda: self.verify_red(job),
                'implementing': lambda: self.implement(job),
                'verifying': lambda: self.verify(job),
                'reviewing': lambda: self.review_batch(job),
                'repairing': lambda: self.repair_in_chat(job),
                'completing': lambda: self.complete(job),
            }
            sdd.require(expected in actions, 'Unknown workflow phase')
            actions[expected]()
        except chat.AwaitAgent:
            return 'awaiting_agent'
        except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.TimeoutExpired) as exc:
            self.block(ident, expected, exc, job)
        return self.load(ident)['phase']

    def block(self, ident, phase, error, job=None):
        job = job if job is not None else self.load(ident)
        job.update(phase='blocked', failed_phase=phase, error=str(error),
                   next_action='inspect_then_resume_or_start_new')
        if getattr(error, 'teardown_failed', False): job['teardown_failed'] = True
        self.save(job)

    def advance(self, ident):
        from workflow_graph import run
        with trust_baseline.scoped(**self.trust_kwargs()), guard(self.root, ident):
            self.checked(ident)
            run(self, ident)
        return self.status(ident)

    def resume(self, ident, evidence):
        with trust_baseline.scoped(**self.trust_kwargs()), guard(self.root, ident):
            job, policy = self.checked(ident)
            sdd.require(job['phase'] == 'blocked' and evidence.strip(), 'Inspect blocked run and provide resume evidence')
            sdd.require(not job.get('teardown_failed'), 'Inspect owned process cleanup before any retry')
            if job.get('required_decision'):
                sdd.require(job.get('plan_failures', 0) < policy['limits']['max_plans'],
                            'Required decision retry budget exhausted; start a refreshed request')
            job.setdefault('resumptions', []).append(evidence)
            job.update(phase=job['failed_phase'], interaction=None)
            job.pop('in_flight', None)
            job.pop('pending_worker',None)
            job.pop('staged_plan_result', None)
            job.pop('agent_task', None)
            job.pop('error', None)
            self.save(job)
        return self.status(ident)


def handle_event(engine, event):
    sdd.require(isinstance(event, dict), 'Workflow event must be an object')
    kind = event.get('event')
    if kind == 'development-request':
        policy = rules.load(registration.configuration(engine.root))
        if not policy['enabled'] and event.get('initialize') is not True:
            return {'next_action': 'workflow_disabled', 'completed': False}
        engine.start(event['id'], event['request'], event['evidence'], scope=event.get('scope'))
    elif kind == 'workflow-status':
        return engine.status(event['id'])
    elif kind == 'workflow-answer':
        engine.answer(event['id'], event['token'], event['answer'], event['evidence'])
    elif kind == 'workflow-agent-result':
        engine.submit_agent_result(event['id'], event['token'], event['result'], event['actor'], event['evidence'])
    elif kind == 'workflow-approve':
        if 'accepted_verification' in event:
            engine.approve(event['id'], event['token'], event['evidence'],
                           event.get('accepted_changes', []), event['accepted_verification'])
        else:
            engine.approve(event['id'], event['token'], event['evidence'], event.get('accepted_changes', []))
    elif kind == 'workflow-confirm':
        engine.confirm(event['id'], event['token'], event['evidence'])
    elif kind == 'workflow-resume':
        engine.resume(event['id'], event['evidence'])
    elif kind == 'workflow-manual':
        engine.manual(event['id'], event['criterion'], event['reviewer'], event['result'], event['evidence_file'])
    else:
        return {'next_action': 'ignored_event', 'completed': False}
    return engine.advance(event['id'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--trust-mode', choices=trust_baseline.MODES)
    p.add_argument('--trust-manifest', type=Path)
    p.add_argument('--baselines-dir', type=Path)
    p.add_argument('--project-id')
    sub = p.add_subparsers(dest='command', required=True)
    for name in ('start', 'advance', 'status', 'answer', 'approve', 'confirm', 'resume', 'manual', 'agent-result'):
        command = sub.add_parser(name)
        command.add_argument('--id', required=True)
        if name == 'start':
            command.add_argument('--request-file', required=True); command.add_argument('--evidence', required=True)
            command.add_argument('--setup-codex', action='store_true')
            command.add_argument('--setup-host', choices=tuple(SETUP_HOSTS))
            command.add_argument('--scope', action='append', default=[])
        if name in ('answer', 'approve', 'confirm'):
            command.add_argument('--token', required=True); command.add_argument('--evidence', required=True)
        if name == 'answer':
            answers=command.add_mutually_exclusive_group(required=True)
            answers.add_argument('--answer');answers.add_argument('--answers-file')
        if name == 'approve':
            command.add_argument('--accept-change', action='append', default=[])
            command.add_argument('--accept-verification', action='append', default=[])
        if name == 'resume': command.add_argument('--evidence', required=True)
        if name == 'agent-result':
            command.add_argument('--token', required=True)
            command.add_argument('--actor', choices=('main', 'subagent'), required=True)
            command.add_argument('--evidence', required=True)
            command.add_argument('--result-file', required=True)
        if name == 'manual':
            command.add_argument('--criterion', required=True); command.add_argument('--reviewer', required=True)
            command.add_argument('--result', choices=['pass', 'fail'], required=True)
            command.add_argument('--evidence-file', required=True)
    sub.add_parser('handle')
    args = p.parse_args()
    engine = Workflow(args.root, trust_mode=args.trust_mode, trust_manifest=args.trust_manifest,
                      baselines_dir=args.baselines_dir, project_id=args.project_id)
    try:
        if args.command == 'handle': result = handle_event(engine, json.load(sys.stdin))
        elif args.command == 'start':
            engine.start(args.id, sdd.safe(engine.root, args.request_file).read_text(encoding='utf-8'),
                         args.evidence, setup_codex=args.setup_codex, setup_host=args.setup_host, scope=args.scope or None)
            result = engine.advance(args.id)
        elif args.command in ('advance', 'status'): result = getattr(engine, args.command)(args.id)
        elif args.command == 'answer':
            value=sdd.read_json(sdd.safe(engine.root,args.answers_file)) if args.answers_file else args.answer
            engine.answer(args.id, args.token, value, args.evidence); result = engine.advance(args.id)
        elif args.command == 'approve':
            engine.approve(args.id, args.token, args.evidence, args.accept_change, args.accept_verification); result = engine.advance(args.id)
        elif args.command == 'confirm':
            engine.confirm(args.id, args.token, args.evidence); result = engine.advance(args.id)
        elif args.command == 'resume':
            engine.resume(args.id, args.evidence); result = engine.advance(args.id)
        elif args.command == 'agent-result':
            value = sdd.read_json(sdd.safe(engine.root, args.result_file))
            engine.submit_agent_result(args.id, args.token, value, args.actor, args.evidence)
            result = engine.advance(args.id)
        else:
            engine.manual(args.id, args.criterion, args.reviewer, args.result, args.evidence_file)
            result = engine.advance(args.id)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        result = {'completed': False, 'error': str(exc), 'next_action': 'inspect_workflow_failure'}
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 1 if result.get('error') or result.get('phase') == 'blocked' else 0


if __name__ == '__main__': raise SystemExit(main())
