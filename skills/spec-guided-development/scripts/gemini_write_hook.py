"""Gemini CLI BeforeTool adapter for direct file-edit calls in an SDD project."""
import json
from pathlib import Path

import host_write_hook
import sdd


HOOK_PATH = '.gemini/settings.json'
WRITE_TOOLS = ('write_file', 'replace')
MATCHER = '|'.join(WRITE_TOOLS)
SCRIPT_MARKER = 'gemini_write_hook.py'


def registration_target(root, trust_kwargs=None):
    path = sdd.safe(root, HOOK_PATH)
    document = sdd.read_json(path) if path.exists() else {}
    sdd.require(isinstance(document, dict), 'Gemini settings configuration must be an object')
    hooks = document.setdefault('hooks', {})
    sdd.require(isinstance(hooks, dict), 'Gemini hooks must be an object')
    groups = hooks.setdefault('BeforeTool', [])
    sdd.require(isinstance(groups, list), 'Gemini BeforeTool must be an array')
    command = host_write_hook.shell_command(
        host_write_hook.build_command(Path(__file__), root, trust_kwargs=trust_kwargs))
    group = {'matcher': MATCHER, 'hooks': [{'type': 'command', 'command': command}]}
    matches = [entry for entry in groups if isinstance(entry, dict)
               and isinstance(entry.get('hooks'), list)
               and any(isinstance(h, dict) and SCRIPT_MARKER in str(h.get('command', '')) for h in entry['hooks'])]
    sdd.require(not matches or matches == [group], 'Existing SDD hook differs; inspect it before replacing')
    if not matches:
        groups.append(group)
    return json.dumps(document, ensure_ascii=False, indent=2) + '\n'


def allowed():
    return {'decision': 'allow'}


def blocked(reason):
    return {'decision': 'deny', 'reason': reason}


def handle(root, event, trust_kwargs=None):
    if event.get('hook_event_name') != 'BeforeTool':
        return allowed()
    if event.get('tool_name') not in WRITE_TOOLS:
        return allowed()
    target = host_write_hook.extract_path(event.get('tool_input'), ('file_path', 'path'))
    cwd = host_write_hook.resolve_cwd(root, event.get('cwd'))
    reason = host_write_hook.check_paths(root, cwd, [target], trust_kwargs=trust_kwargs)
    return blocked(reason) if reason else allowed()


def main():
    host_write_hook.run_cli(__doc__, handle, blocked)


if __name__ == '__main__':
    main()
