"""Opt-in Stop adapter: only explicitly armed implementation batches run."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import sdd
import model_settings


def paths(root, session):
    if not isinstance(session, str) or not session.strip():
        raise ValueError('Host session ID is required')
    key = hashlib.sha256(session.encode()).hexdigest()
    base = sdd.safe(root, '.sdd/runtime/signals/' + key)
    return base.with_suffix('.pending.json'), base.with_suffix('.running.json'), base.with_suffix('.result.json')


def arm(root, session, change):
    root = root.resolve()
    pending, running, result = paths(root, session)
    if pending.exists() or running.exists():
        raise ValueError('This session already has a pending/running batch; inspect it before rearming')
    state = sdd.read_json(sdd.state_path(root, change))
    if state['state'] != 'approved':
        raise ValueError('Only an approved active change can be armed')
    assessment = sdd.assess(root, sdd.config(root), state)
    if not assessment['approval_current']:
        raise ValueError('Current approved target required')
    sdd.write_json(pending, {'version': 1, 'session': session, 'change': change,
                           'snapshot': assessment['snapshot'], 'binding': state['approval']['binding']})
    return {'armed': True, 'change': change, 'session': session}


def handle(root, event, options, execute=None):
    root = root.resolve()
    if event.get('hook_event_name') != 'Stop':
        return {}
    if Path(event.get('cwd', '')).resolve() != root:
        raise ValueError('Hook working directory does not match configured project')
    pending, running, result_path = paths(root, event.get('session_id'))
    if not pending.exists():
        return {}
    if running.exists():
        return {'systemMessage': 'SDD batch already running; no duplicate dispatch.'}
    signal = sdd.read_json(pending)
    # Claim the one-shot signal. A crash leaves running evidence for inspection.
    try:
        pending.rename(running)
    except FileNotFoundError:
        return {}
    try:
        state = sdd.read_json(sdd.state_path(root, signal['change']))
        assessment = sdd.assess(root, sdd.config(root), state)
        if (not assessment.get('approval_current') or state['state'] != 'approved'
                or assessment.get('snapshot') != signal['snapshot']
                or state['approval']['binding'] != signal['binding']):
            raise ValueError('Files or approved target changed after batch signal; inspect and rearm')
        if execute is None:
            from pipeline import run_pipeline
            execute = run_pipeline
        args = argparse.Namespace(root=root, session=signal['session'], change=signal['change'],
                                  codex=options.codex, timeout=options.timeout,
                                  max_repairs=options.max_repairs, complete=True)
        for role in ('review', 'repair'):
            for field in ('model', 'effort'):
                name = role + '_' + field
                if hasattr(options, name):
                    setattr(args, name, getattr(options, name))
        result = execute(args)
        # The coordinator may expose CLI-style (payload, exit_code).
        if isinstance(result, tuple):
            result = result[0]
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result = {'ready': False, 'completed': False, 'next_action': 'inspect_and_rearm', 'error': str(exc)}
    sdd.write_json(result_path, result)
    running.unlink()
    outcome = 'completed' if result.get('completed') else 'incomplete'
    # Continue once for an accurate user-facing report, never an automatic retry.
    return {'decision': 'block', 'reason':
            f'SDD batch {signal["change"]} is {outcome}. Read {result_path} and report its actual '
            'result to the user. Do not automatically rearm, rerun or edit. If incomplete, explain '
            'the remaining issue or required decision. This signal has been consumed.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('arm')
    p.add_argument('--session', required=True)
    p.add_argument('--change', required=True)
    p = sub.add_parser('handle')
    p.add_argument('--codex', default='codex')
    p.add_argument('--timeout', type=int, default=240)
    p.add_argument('--max-repairs', type=int, default=1)
    model_settings.add_arguments(p)
    args = parser.parse_args()
    try:
        if args.command == 'arm':
            result = arm(args.root, args.session, args.change)
        else:
            result = handle(args.root, json.load(sys.stdin), args)
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        if args.command == 'handle':
            print(json.dumps({'systemMessage': 'SDD hook failed; no completion established: ' + str(exc)}))
        else:
            print(json.dumps({'error': str(exc)}))
        return 1


if __name__ == '__main__':
    sys.exit(main())
