'''Read-only team checks over a local SDD checkout.'''
import argparse
import fnmatch
import json
import os
from pathlib import Path
import subprocess
import sys

import process_runner
import sdd
import spec_content
import spec_integration
import trust_baseline
import workflow_rules
import write_guard


def completion(root, change, trust):
    env = os.environ.copy()
    for key, name in [('trust_mode', trust_baseline.ENV_MODE), ('trust_manifest', trust_baseline.ENV_MANIFEST),
                      ('baselines_dir', trust_baseline.ENV_BASELINES_DIR), ('project_id', trust_baseline.ENV_PROJECT_ID)]:
        if trust[key] is not None:
            env[name] = str(trust[key])
    proc = process_runner.run([sys.executable, '-B', sdd.__file__, '--root', str(root), 'status', '--change', change],
                              env=env, capture_output=True, text=True, encoding='utf-8', timeout=60)
    result = json.loads(proc.stdout)
    return proc.returncode == 0 and result.get('completion_current') is True


def changed_files(root, cfg, base, trust):
    ref = sdd.git(root, 'rev-parse', '--verify', '--end-of-options', base + '^{commit}').decode().strip()
    paths = sdd.split_paths(sdd.git(root, 'diff', '--name-only', '--no-renames', '-z', ref + '...HEAD', '--'))
    index = write_guard.build_index(root, cfg, trust_kwargs=trust)
    return {p: write_guard.classify(root, cfg, p, precomputed=index)[0] for p in paths}


def generated_freshness(root, cfg, base):
    """Only allow first-time creation of the exact workflow-generated file."""
    name = '.sdd/freshness.json'
    ref = sdd.git(root, 'rev-parse', '--verify', '--end-of-options', base + '^{commit}').decode().strip()
    ancestor = sdd.git(root, 'merge-base', ref, 'HEAD').decode().strip()
    if sdd.git(root, 'ls-tree', ancestor, '--', name):
        return False
    if not sdd.git(root, 'ls-tree', 'HEAD', '--', name).startswith(b'100644 blob '):
        return False
    expected = {'version': 1, 'roots': [d['path'] for d in cfg['documents']]}
    raw = sdd.git(root, 'show', 'HEAD:' + name).replace(b'\r\n', b'\n')
    return raw == json.dumps(expected, ensure_ascii=False, indent=2).encode('utf-8')


def check(args):
    root = args.root.resolve()
    trust = {key: getattr(args, key) for key in ('trust_mode', 'trust_manifest', 'baselines_dir', 'project_id')}
    checks, violations = {}, []
    stage = 'configuration'
    try:
        cfg = sdd.config(root)  # read_spec validates every structured document
        workflow_rules.load(cfg)
        checks[stage] = True
        stage = 'content'
        audit = spec_content.audit(root, cfg)
        checks[stage] = audit['mechanically_valid']
        violations.extend(audit['errors'])
        stage = 'generated'
        stale = spec_integration.check_generated(root, cfg)
        checks[stage] = not stale
        violations.extend({'path': p, 'reason': 'stale generated Markdown'} for p in stale)
        stage = 'trust'
        report = trust_baseline.verify(root, cfg, **trust)
        checks[stage] = not report['active'] or report['current']
        violations.extend(report.get('mismatches', []))
        current = False
        if args.change:
            stage = 'completion_current'
            current = checks[stage] = completion(root, args.change, trust)
            if not current:
                violations.append({'change': args.change, 'reason': 'missing or stale completion'})
        if args.base_ref:
            stage = 'base_ref'
            paths = changed_files(root, cfg, args.base_ref, trust)
            checks['changed_files'] = paths
            scope = []
            if current and not sdd.git(root, 'diff', '--name-only', '-z', 'HEAD', '--'):
                state = sdd.read_json(sdd.state_path(root, args.change))
                scope = state['approval']['package']['scope']
            if scope and '.sdd/freshness.json' in paths and generated_freshness(root, cfg, args.base_ref):
                scope = [*scope, '.sdd/freshness.json']
            missing = [p for p, kind in paths.items() if kind != write_guard.UNMANAGED
                       and not any(fnmatch.fnmatchcase(p, pattern) for pattern in scope)]
            checks[stage] = not missing
            violations.extend({'path': p, 'category': paths[p], 'reason': 'no current completion covering HEAD'}
                              for p in missing)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.TimeoutExpired) as exc:
        checks[stage] = False
        violations.append({'check': stage, 'reason': str(exc)})
    return {'passed': not violations and False not in checks.values(), 'checks': checks, 'violations': violations}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    command = parser.add_subparsers(dest='command', required=True).add_parser('check')
    for name in ('change', 'base-ref', 'trust-mode', 'trust-manifest', 'baselines-dir', 'project-id'):
        command.add_argument('--' + name)
    return check(parser.parse_args())


if __name__ == '__main__':
    result = main()
    print(json.dumps(result, indent=2))
    sys.exit(int(not result['passed']))
