"""Codex PreToolUse adapter for direct apply_patch calls in an SDD project."""
import argparse
import json
from pathlib import Path
import shlex
import sys

import sdd
import trust_baseline
import write_guard


HOOK_PATH = '.codex/hooks.json'
STATUS = 'Checking SDD-managed edit paths'
PATH_HEADERS = ('*** Add File: ', '*** Update File: ', '*** Delete File: ', '*** Move to: ')


def registration_target(root, trust_kwargs=None):
    path = sdd.safe(root, HOOK_PATH)
    document = sdd.read_json(path) if path.exists() else {}
    sdd.require(isinstance(document, dict), 'Codex hooks configuration must be an object')
    hooks = document.setdefault('hooks', {})
    sdd.require(isinstance(hooks, dict), 'Codex hooks must be an object')
    groups = hooks.setdefault('PreToolUse', [])
    sdd.require(isinstance(groups, list), 'Codex PreToolUse must be an array')
    command = [sys.executable, '-B', str(Path(__file__).resolve()), '--root', str(root)]
    tkw = trust_kwargs or {}
    if tkw.get('trust_mode'):
        command.extend(['--trust-mode', str(tkw['trust_mode'])])
    if tkw.get('trust_manifest'):
        command.extend(['--trust-manifest', str(tkw['trust_manifest'])])
    if tkw.get('baselines_dir'):
        command.extend(['--baselines-dir', str(tkw['baselines_dir'])])
    if tkw.get('project_id'):
        command.extend(['--project-id', str(tkw['project_id'])])
    handler = {'type': 'command', 'command': shlex.join(command),
               'commandWindows': '& ' + ' '.join("'" + arg.replace("'", "''") + "'" for arg in command),
               'statusMessage': STATUS}
    group = {'matcher': '^apply_patch$', 'hooks': [handler]}
    matches = [entry for entry in groups if isinstance(entry, dict)
               and isinstance(entry.get('hooks'), list)
               and any(isinstance(h, dict) and h.get('statusMessage') == STATUS for h in entry['hooks'])]
    sdd.require(not matches or matches == [group], 'Existing SDD hook differs; inspect it before replacing')
    if not matches:
        groups.append(group)
    return json.dumps(document, ensure_ascii=False, indent=2) + '\n'


def patch_paths(command):
    sdd.require(isinstance(command, str), 'Missing Codex patch text')
    lines = command.splitlines()
    sdd.require(lines and lines[0] == '*** Begin Patch' and lines[-1] == '*** End Patch',
                'Unsupported Codex patch format')
    paths = []
    updating = False
    for line in lines[1:-1]:
        header = next((head for head in PATH_HEADERS if line.startswith(head)), None)
        if header:
            path = line[len(header):]
            sdd.require(bool(path) and path == path.strip(), 'Invalid patch path')
            if header == '*** Move to: ':
                sdd.require(updating, 'Move destination has no source update')
            paths.append(path)
            updating = header == '*** Update File: '
        elif line != '*** End of File':
            sdd.require(line.startswith((' ', '+', '-', '@@')), 'Unsupported patch line')
    sdd.require(bool(paths), 'Patch has no file paths')
    return paths


def blocked(reason):
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                  'permissionDecision': 'deny',
                                  'permissionDecisionReason': reason}}


def handle(root, event, trust_kwargs=None):
    if event.get('hook_event_name') != 'PreToolUse' or event.get('tool_name') != 'apply_patch':
        return {}
    cwd = Path(event['cwd']).resolve()
    if not cwd.is_relative_to(root):
        return {}
    cfg = sdd.config(root)
    sdd.require(bool(cfg['documents']), 'No SDD specifications are registered')
    # Fail closed if a required trust baseline manifest is missing, corrupt, or foreign.
    index = write_guard.build_index(root, cfg, trust_kwargs=trust_kwargs)
    managed = []
    for file in patch_paths(event['tool_input']['command']):
        category, rel_path = write_guard.classify(root, cfg, file, trust_kwargs=trust_kwargs, cwd=cwd, precomputed=index)
        if write_guard.direct_edit_blocked(category):
            managed.append(rel_path)
    if managed:
        return blocked('SDD-managed paths: ' + ', '.join(managed) +
                       '. Route this development request through the SDD workflow before editing.')
    return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--trust-mode', choices=trust_baseline.MODES)
    parser.add_argument('--trust-manifest', type=Path)
    parser.add_argument('--baselines-dir', type=Path)
    parser.add_argument('--project-id')
    args = parser.parse_args()
    trust_kwargs = {
        'trust_mode': args.trust_mode, 'trust_manifest': args.trust_manifest,
        'baselines_dir': args.baselines_dir, 'project_id': args.project_id,
    }
    try:
        event = json.load(sys.stdin.buffer)
        sdd.require(isinstance(event, dict), 'Invalid Codex hook event')
        result = handle(args.root.resolve(), event, trust_kwargs=trust_kwargs)
    except (KeyError, OSError, TypeError, ValueError, RuntimeError) as exc:
        result = blocked('SDD could not validate this patch: ' + str(exc))
    print(json.dumps(result))


if __name__ == '__main__':
    main()
