"""Host-neutral SDD event runner. JSON output must be delivered by the host adapter."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import freshness as f
import process_runner

EVENTS = ('start', 'resume', 'request', 'before-code', 'spec-begin',
          'files-changed', 'spec-end', 'implementation-ready', 'completion')


def run(args):
    root = args.root.resolve()
    def call(command):
        return f.run(argparse.Namespace(root=root, session=args.session, command=command))

    # Validate session/config before any publication. Never auto-acknowledge reads.
    call('check')
    if args.event == 'spec-begin':
        call('begin')
    publication = call('end' if args.event == 'spec-end' else 'audit')
    current = call('check')
    refresh = (args.event in ('start', 'resume') or current['reread_required']
               or bool(current['editing']) or not publication['published'])
    result = {'version': 1, 'status': 'ok', 'event': args.event,
              'project': str(root), 'session': args.session, 'blocking': False,
              'publication': publication, 'freshness': current, 'refresh_required': refresh}
    if args.event == 'implementation-ready':
        if not args.change or not getattr(args, 'run_checks', False):
            raise ValueError('implementation-ready requires --change and --run-checks')
        if refresh or current['missing_roots']:
            result['pipeline'] = {'next_action': 'refresh_specifications', 'ready': False}
            return result
        command = [sys.executable, str(Path(__file__).with_name('sdd.py')),
                   '--root', str(root)]
        verification = process_runner.run(command + ['verify', '--change', args.change, '--run'],
                                      capture_output=True, text=True)
        details = json.loads(verification.stdout)
        if verification.returncode:
            result['pipeline'] = {'next_action': 'revise_or_clarify', 'ready': False, 'verification': details}
            return result
        review = process_runner.run(command + ['request-review', '--change', args.change],
                                capture_output=True, text=True, timeout=30)
        if review.returncode:
            raise ValueError('Review preparation failed: ' + review.stdout.strip())
        result['pipeline'] = {**json.loads(review.stdout), 'ready': False,
                              'dispatch_performed': False}
    if args.event == 'completion':
        completion = {'status': 'not_assessed', 'ready': False}
        if args.change:
            process = process_runner.run([sys.executable, str(Path(__file__).with_name('sdd.py')),
                                      '--root', str(root), 'status', '--change', args.change],
                                     capture_output=True, text=True, timeout=30)
            if process.returncode:
                raise ValueError('Change status failed: ' + process.stdout.strip())
            state = json.loads(process.stdout)
            ready = (state.get('review_current', False)
                     or (state.get('state') == 'completed' and state.get('completion_current', False)))
            ready = bool(ready and not refresh and not current['missing_roots'])
            completion = {'status': 'assessed', 'ready': ready, 'change': args.change, 'details': state}
        result['completion'] = completion
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--session', required=True)
    parser.add_argument('--event', choices=EVENTS, required=True)
    parser.add_argument('--change')
    parser.add_argument('--run-checks', action='store_true', help='Execute approved checks at an implementation batch boundary')
    args = parser.parse_args()
    try:
        result = run(args)
    except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({'version': 1, 'status': 'error', 'event': args.event,
                          'blocking': False, 'refresh_required': True, 'error': str(exc),
                          'teardown_failed': bool(getattr(exc, 'teardown_failed', False))}, ensure_ascii=True))
        return 1
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
