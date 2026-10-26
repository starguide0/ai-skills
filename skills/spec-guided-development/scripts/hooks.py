"""Host-neutral SDD event runner. JSON output must be delivered by the host adapter."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import freshness as f

EVENTS = ('start', 'resume', 'request', 'before-code', 'spec-begin',
          'files-changed', 'spec-end', 'completion')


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
    if args.event == 'completion':
        completion = {'status': 'not_assessed', 'ready': False}
        if args.change:
            process = subprocess.run([sys.executable, str(Path(__file__).with_name('sdd.py')),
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
    args = parser.parse_args()
    try:
        result = run(args)
    except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({'version': 1, 'status': 'error', 'event': args.event,
                          'blocking': False, 'refresh_required': True, 'error': str(exc)}, ensure_ascii=True))
        return 1
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
