"""On-demand SDD publication; nonblocking readers, serialized publishers, no watcher."""
import argparse
import fnmatch
import hashlib
import json
from pathlib import Path
import re
import sys
import os
from contextlib import contextmanager
from datetime import datetime, timezone

from sdd import safe, read_json, write_json, require, object_hash

CONFIG = '.sdd/freshness.json'
STATE = '.sdd/runtime/freshness'


def now():
    return datetime.now(timezone.utc).isoformat()


def settings(root):
    cfg = read_json(safe(root, CONFIG))
    require(cfg.get('version') == 1, 'Unsupported freshness config')
    require(isinstance(cfg.get('roots'), list) and cfg['roots'], 'Configure existing specification roots')
    for name in cfg['roots']:
        path = safe(root, name)
        require(not path.is_symlink(), 'Symlink roots unsupported')
        require(not (name == '.sdd' or name == '.sdd/runtime' or name.startswith('.sdd/runtime/')), 'State cannot be a specification root')
    require(isinstance(cfg.get('exclude', []), list), 'exclude must be a list')
    require(all(isinstance(x, str) for x in cfg.get('exclude', [])), 'exclude must contain patterns')
    return cfg


def scan(root):
    cfg = settings(root)
    files = {}
    missing = []
    for name in cfg['roots']:
        base = root / name
        require(not base.is_symlink(), 'Symlink roots unsupported')
        if not base.exists():
            missing.append(name)
            continue
        for path in sorted(base.rglob('*') if base.is_dir() else [base]):
            rel = path.relative_to(root).as_posix()
            if any(fnmatch.fnmatchcase(rel, pattern) for pattern in cfg.get('exclude', [])):
                continue
            require(not path.is_symlink(), 'Symlink specification unsupported: ' + rel)
            if path.is_file():
                files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    require(not missing or publication(root), 'Initial specification roots must exist: ' + ', '.join(missing))
    return {'hash': object_hash({'config': cfg, 'files': files, 'missing_roots': sorted(missing)}), 'files': files, 'missing_roots': sorted(missing)}


def optional(path):
    return read_json(path) if path.exists() else None


def publication(root):
    return optional(safe(root, STATE + '/published.json'))


def editors(root):
    folder = safe(root, STATE + '/editing')
    return [read_json(p) for p in sorted(folder.glob('*.json'))] if folder.exists() else []


@contextmanager
def publication_guard(root):
    """Serialize publishers only. OS releases the guard on process exit."""
    root = root.resolve()
    path = safe(root, STATE + '/publisher.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        if path.stat().st_size == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        acquired = False
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except OSError:
            pass
        try:
            yield acquired
        finally:
            if acquired:
                handle.seek(0)
                if os.name == 'nt':
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def publish(root):
    with publication_guard(root) as acquired:
        if not acquired:
            return {'published': False, 'publisher_busy': True, 'retry_required': True}
        return publish_observation(root)


def publish_observation(root):
    first = scan(root)
    second = scan(root)
    if first != second:
        return {'published': False, 'unstable_observation': True, 'retry_required': True}
    record = {**second, 'published_at': now()}
    write_json(safe(root, STATE + '/published.json'), record)
    return {'published': True, 'hash': record['hash'], 'missing_roots': record['missing_roots']}


def run(args):
    root = args.root.resolve()
    settings(root)
    session = getattr(args, 'session', None)
    if session:
        require(re.fullmatch(r'[A-Za-z0-9_-]{1,100}', session), 'Invalid session ID')
    if args.command == 'begin':
        write_json(safe(root, STATE + '/editing/' + session + '.json'), {'session': session, 'started_at': now()})
        return {'editing': True, 'blocking': False}
    if args.command in ('publish', 'end', 'audit'):
        result = publish(root)
        if args.command == 'end' and result['published']:
            safe(root, STATE + '/editing/' + session + '.json').unlink(missing_ok=True)
        return {**result, 'editing': editors(root), 'blocking': False}
    if args.command == 'ack':
        record = publication(root)
        require(record and record['hash'] == args.hash, 'Published hash changed; reread before acknowledgement')
        write_json(safe(root, STATE + '/sessions/' + session + '.json'), {'hash': args.hash, 'acknowledged_at': now()})
        return {'acknowledged': True, 'limit': 'Caller assertion of reading, not proof'}
    if args.command == 'check':
        record = publication(root)
        receipt = optional(safe(root, STATE + '/sessions/' + session + '.json'))
        return {'hash': record['hash'] if record else None,
                'missing_roots': record.get('missing_roots', []) if record else [],
                'reread_required': not record or not receipt or record['hash'] != receipt['hash'],
                'editing': editors(root), 'blocking': False,
                'limit': 'Published revision only; audit detects unpublished disk edits'}
    if args.command == 'graph-record':
        record = publication(root)
        require(record and record['hash'] == args.hash, 'Specification publication changed during indexing')
        require(scan(root)['hash'] == args.hash, 'Unpublished specification changes; audit and rebuild index')
        graph = safe(root, args.graph)
        require(graph.is_file(), 'Missing graph output')
        write_json(safe(root, STATE + '/graph.json'), {'spec_hash': args.hash, 'path': args.graph,
                   'graph_hash': hashlib.sha256(graph.read_bytes()).hexdigest(), 'recorded_at': now()})
        return {'recorded': True}
    if args.command == 'graph-status':
        record, graph = publication(root), optional(safe(root, STATE + '/graph.json'))
        current = False
        if record and graph:
            path = safe(root, graph['path'])
            current = record['hash'] == graph['spec_hash'] and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == graph['graph_hash']
        return {'current_for_published_spec': current, 'editing': editors(root),
                'limit': 'Does not prove graph coverage or detect unpublished edits; audit before indexing'}
    raise ValueError('Unknown command')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    sub = parser.add_subparsers(dest='command', required=True)
    for cmd in ('publish', 'audit', 'graph-status'):
        sub.add_parser(cmd)
    for cmd in ('begin', 'end', 'check', 'ack'):
        child = sub.add_parser(cmd)
        child.add_argument('--session', required=True)
        if cmd == 'ack':
            child.add_argument('--hash', required=True)
    child = sub.add_parser('graph-record')
    child.add_argument('--hash', required=True)
    child.add_argument('--graph', required=True)
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=True, indent=2))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(json.dumps({'error': str(exc)}))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
