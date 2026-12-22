"""Opt-in structured specifications in the existing SDD lifecycle."""
import base64
import fnmatch
import hashlib
import os
from pathlib import Path
import tempfile

import spec_artifacts as artifacts
import spec_ir
import spec_tool
import project_context
import spec_changes
from spec_runtime import require


def documents(cfg):
    return [doc for doc in cfg['documents'] if 'structured' in doc]


def derived_paths(cfg):
    return {doc['structured']['markdown'] for doc in documents(cfg)}


def human_paths(cfg):
    return derived_paths(cfg)


def verification_protected_paths(cfg, extra=()):
    paths = {doc['structured'][key] for doc in documents(cfg) for key in ('cases', 'adapter') if key in doc['structured']}
    paths.update(name for check in cfg.get('checks', []) for name in check.get('evidence_files', [])
                 if not name.startswith('.sdd/runtime/'))
    paths.update(extra)
    return paths


def protected_paths(cfg, extra=()):
    return derived_paths(cfg) | verification_protected_paths(cfg, extra)


def verification_owner(cfg, name):
    for doc in documents(cfg):
        settings = doc['structured']
        if name in (settings.get('cases'), settings.get('adapter')):
            return doc['id']
    for check in cfg.get('checks', []):
        if name in check.get('evidence_files', []):
            return 'check:' + check['name']
    return 'protected'


def verification_originals(root, cfg, extra=()):
    result = {}
    for name in sorted(verification_protected_paths(cfg, extra)):
        path = artifacts.safe_output(root, name)
        if path.is_file():
            result[name] = digest(path)
    return result


PNG_URI = 'data:image/png;base64,'
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'


def verification_bytes(name, content):
    if not name.lower().endswith('.png'):
        return content.encode('utf-8')
    require(content.startswith(PNG_URI), 'PNG candidates require a base64 PNG data URI')
    raw = base64.b64decode(content[len(PNG_URI):], validate=True)
    require(raw.startswith(PNG_SIGNATURE), 'Invalid PNG signature')
    return raw


def verification_text(path):
    if path.suffix.lower() == '.png':
        return PNG_URI + base64.b64encode(path.read_bytes()).decode('ascii')
    return path.read_text(encoding='utf-8-sig')


def verification_change_id(owner, path, before_sha, after_sha, spec_delta_digest):
    payload = {'owner': owner, 'path': path, 'before_sha256': before_sha,
               'after_sha256': after_sha, 'spec_delta_digest': spec_delta_digest}
    return hashlib.sha256(spec_changes.encoded(payload).encode('utf-8')).hexdigest()


def check_names(cfg):
    return {'sdd-ir:' + doc['id'] for doc in documents(cfg) if 'cases' in doc['structured']}


def validate_configuration(root, cfg):
    canonical = {artifacts.safe_output(root, d['path']) for d in cfg['documents']}
    outputs, reserved = set(), set(canonical)
    for doc in documents(cfg):
        settings = doc['structured']
        spec_ir.strict_object(settings, {'markdown'}, {'cases', 'adapter', 'adapter_argv', 'timeout'}, 'structured settings')
        if 'adapter' in settings or 'adapter_argv' in settings:
            require('cases' in settings, 'Adapters require independent cases')
        if 'adapter_argv' in settings:
            spec_tool.validate_argv(settings['adapter_argv'])
        spec_ir.read_spec(artifacts.safe_output(root, doc['path']))
        require(Path(doc['path']).suffix == '.json', 'Structured canonical specification must be JSON')
        targets = artifacts.output_paths(root, settings['markdown'])
        for key in ('cases', 'adapter'):
            if key not in settings: continue
            path = artifacts.safe_output(root, settings[key])
            require(path.is_file(), 'Missing structured ' + key + ': ' + settings[key])
            require(path not in canonical, 'Structured check input overlaps canonical source')
            reserved.add(path)
        if 'adapter' in settings:
            require(any(fnmatch.fnmatchcase(settings['adapter'], p) for p in doc['code']), 'Adapter must be mapped as code')
        if 'cases' in settings:
            require(any(fnmatch.fnmatchcase(settings['cases'], p) for p in doc['tests']), 'Independent cases must be mapped as tests')
        require(not any(fnmatch.fnmatchcase(settings['markdown'], p) for d in cfg['documents'] for p in d['code'] + d['tests']),
                'Human Markdown projection cannot be mapped as code or tests')
        require(all(not str(value).startswith('.sdd/runtime/') and not str(value).startswith('.sdd/changes/')
                    and value != '.sdd/config.json' for value in [settings[k] for k in ('markdown', 'cases', 'adapter') if k in settings]),
                'Structured outputs/checks cannot use SDD control or proposal paths')
        timeout = settings.get('timeout', 30)
        require(type(timeout) is int and 0 < timeout <= 86400, 'Structured timeout must be 1..86400')
        for path in targets.values():
            require(path not in outputs, 'Generated outputs must be distinct')
            outputs.add(path)
    require(not outputs.intersection(reserved), 'Generated output overlaps canonical specification or check input')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def binding_inputs(root, cfg, candidates=None, verification_before=None, verification_after=None):
    if not documents(cfg) and not verification_before and not verification_after:
        return {}
    candidates = candidates or {}
    before = dict(verification_before) if verification_before is not None else verification_originals(root, cfg)
    after = dict(verification_after) if verification_after is not None else dict(before)
    result = {'verification_before': before, 'verification_after': after}
    if documents(cfg):
        result['tool_sha256'] = artifacts.tool_hash()
        result['evidence'] = {
            doc['id']: project_context.evidence_inputs(
                spec_ir.read_spec(artifacts.safe_output(root, candidates.get(doc['id'], doc['path']))), root)
            for doc in documents(cfg)}
        result['cases'] = {
            doc['structured']['cases']: after.get(
                doc['structured']['cases'],
                digest(artifacts.safe_output(root, doc['structured']['cases'])))
            for doc in documents(cfg) if 'cases' in doc['structured']}
        result['adapters'] = {
            doc['structured']['adapter']: after.get(
                doc['structured']['adapter'],
                digest(artifacts.safe_output(root, doc['structured']['adapter'])))
            for doc in documents(cfg) if 'adapter' in doc['structured']}
    return result


def planned(root, doc, entry, baseline):
    candidate = doc['path'] if entry.get('unchanged') else entry['draft']
    spec = spec_ir.read_spec(artifacts.safe_output(root, candidate))
    preview = entry.get('preview')
    require(isinstance(preview, str), 'Structured plan requires generated human preview')
    require(artifacts.safe_output(root, preview).is_file(), 'Missing structured preview')
    require(artifacts.safe_output(root, preview).read_bytes() == artifacts.render(spec)['markdown'].encode('utf-8'),
            'Human preview differs from generated candidate specification')
    changes = spec_changes.compare(baseline, spec)
    acknowledgements = entry.get('accepted_spec_changes', [])
    pending = spec_changes.authorize(changes, acknowledgements)
    return {'id': doc['id'], 'source': doc['path'], 'candidate': candidate, 'preview': preview,
            'spec_changes': changes, 'accepted_spec_changes': acknowledgements,
            'pending_spec_changes': pending, **doc['structured']}


def target_digests(root, items):
    names = {item[key] for item in items for key in ('source', 'markdown')}
    return {name: digest(artifacts.safe_output(root, name)) if artifacts.safe_output(root, name).is_file() else None
            for name in sorted(names)}


def establish(root, package, originals):
    """Validate all payloads before writing; each replacement is atomic, not a global transaction."""
    require(originals == target_digests(root, package.get('structured', [])),
            'Structured target changed since prepare/last approval; preserve concurrent edits and prepare a fresh change')
    writes, paths = [], set()
    for item in package.get('structured', []):
        spec_changes.authorize(item['spec_changes'], item['accepted_spec_changes'], required=True)
        candidate = artifacts.safe_output(root, item['candidate'])
        raw = candidate.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == package['expected'][item['source']], 'Approved candidate changed before establishment')
        outputs = artifacts.render(spec_ir.read_spec(candidate))
        require(not project_context.blockers(spec_ir.read_spec(candidate), root),
                'Unresolved meaning/decision or stale evidence affects executable rules')
        require(artifacts.safe_output(root, item['preview']).read_bytes() == outputs['markdown'].encode('utf-8'), 'Approved preview changed')
        for name, content in [(item['source'], raw), (item['markdown'], outputs['markdown'].encode('utf-8'))]:
            target = artifacts.safe_output(root, name)
            require(target not in paths, 'Duplicate establishment path')
            paths.add(target)
            writes.append((target, content))
    temporary = []
    try:
        for target, data in writes:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
                handle.write(data)
                temporary.append((Path(handle.name), target))
        for source, target in temporary:
            name = target.relative_to(root.resolve()).as_posix()
            current = digest(target) if target.is_file() else None
            require(current == originals[name], 'Concurrent edit before establishment: ' + name)
            os.replace(source, target)
    finally:
        for source, _ in temporary:
            source.unlink(missing_ok=True)


def check_generated(root, cfg):
    return [path for doc in documents(cfg)
            for path in artifacts.check(root, spec_ir.read_spec(artifacts.safe_output(root, doc['path'])),
                                        doc['structured']['markdown'])]


def problems(root, cfg, ids):
    result = []
    for doc in documents(cfg):
        if doc['id'] not in ids:
            continue
        settings = doc['structured']
        mismatches = artifacts.check(root, spec_ir.read_spec(artifacts.safe_output(root, doc['path'])),
                                     settings['markdown'])
        result.extend('Stale or modified generated artifact: ' + path for path in mismatches)
        result.extend('Project knowledge blocks ' + doc['id'] + ': ' + item['target'] + ' (' + item['reason'] + ')'
                      for item in project_context.blockers(spec_ir.read_spec(artifacts.safe_output(root, doc['path'])), root))
    return result


def run_checks(root, cfg, names):
    results = []
    for doc in documents(cfg):
        name = 'sdd-ir:' + doc['id']
        if name not in names:
            continue
        settings = doc['structured']
        spec = spec_ir.read_spec(artifacts.safe_output(root, doc['path']))
        require(not problems(root, cfg, [doc['id']]), 'Generated artifacts changed before structured check')
        cases = spec_ir.read_data(artifacts.safe_output(root, settings['cases']))
        adapter = artifacts.safe_output(root, settings['adapter']) if 'adapter' in settings else None
        result = spec_tool.run_cases(root, spec, cases, adapter, settings.get('adapter_argv'),
                                     settings.get('timeout', 30))
        results.append({'name': name, 'exit_code': 0 if result['mechanically_complete'] else 1,
                        'structured': result})
    return results


def establish_verification(root, items, originals, installed=None, save_progress=None):
    """Validate and install approved protected verification candidates with crash recovery."""
    if not items:
        return
    resolved_root = Path(root).resolve()
    done = installed if installed is not None else []
    writes, seen = [], set()
    for item in items:
        name = item['path']
        target = artifacts.safe_output(resolved_root, name)
        require(target not in seen, 'Duplicate verification establishment path: ' + name)
        seen.add(target)
        data = verification_bytes(name, item['content'])
        expected = hashlib.sha256(data).hexdigest()
        require(expected == item['after_sha256'], 'Verification candidate hash mismatch: ' + name)
        before = originals.get(name)
        require(before == item['before_sha256'], 'Verification baseline hash mismatch: ' + name)
        current = digest(target) if target.is_file() else None
        if name in done:
            require(current == expected, 'Installed verification file changed: ' + name)
            continue
        require(current in (before, expected), 'Concurrent verification edit before establishment: ' + name)
        if name.endswith('.py'):
            try:
                compile(data, name, 'exec', dont_inherit=True)
            except (SyntaxError, ValueError, UnicodeError) as exc:
                raise ValueError('Verification Python syntax invalid: ' + name + ': ' + str(exc)) from exc
        writes.append((name, target, data, before, expected))
    temporary = []
    try:
        for name, target, data, before, expected in writes:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
                handle.write(data)
                temporary.append((name, Path(handle.name), target, before, expected))
        for name, source, target, before, expected in temporary:
            current = digest(target) if target.is_file() else None
            require(current in (before, expected), 'Concurrent verification edit before replacement: ' + name)
            os.replace(source, target)
            require(digest(target) == expected, 'Verification target hash mismatch after replacement: ' + name)
            done.append(name)
            if save_progress:
                save_progress()
    finally:
        for _, source, _, _, _ in temporary:
            source.unlink(missing_ok=True)


def closure_inputs(root, cfg, extra_protected=()):
    names = protected_paths(cfg, extra_protected) | {doc['path'] for doc in documents(cfg)}
    result = {name: digest(artifacts.safe_output(root, name)) for name in sorted(names)
              if artifacts.safe_output(root, name).is_file()}
    for doc in documents(cfg):
        result.update(project_context.evidence_inputs(spec_ir.read_spec(artifacts.safe_output(root, doc['path'])), root))
    return result


def context_packets(root, cfg):
    return {doc['id']: project_context.query(spec_ir.read_spec(artifacts.safe_output(root, doc['path'])), 'all', root)
            for doc in documents(cfg)}
