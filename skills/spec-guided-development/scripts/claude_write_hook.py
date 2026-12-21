"""Claude Code PreToolUse adapter for direct file-edit calls in an SDD project."""
import json
from pathlib import Path

import host_write_hook
import sdd


HOOK_PATH = '.claude/settings.json'
WRITE_TOOLS = ('Edit', 'Write', 'MultiEdit', 'NotebookEdit')
MATCHER = '|'.join(WRITE_TOOLS)
SCRIPT_MARKER = 'claude_write_hook.py'


def registration_target(root, trust_kwargs=None):
    path = sdd.safe(root, HOOK_PATH)
    document = sdd.read_json(path) if path.exists() else {}
    sdd.require(isinstance(document, dict), 'Claude settings configuration must be an object')
    hooks = document.setdefault('hooks', {})
    sdd.require(isinstance(hooks, dict), 'Claude hooks must be an object')
    groups = hooks.setdefault('PreToolUse', [])
    sdd.require(isinstance(groups, list), 'Claude PreToolUse must be an array')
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


def blocked(reason):
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                   'permissionDecision': 'deny',
                                   'permissionDecisionReason': reason}}


def handle(root, event, trust_kwargs=None):
    if event.get('hook_event_name') != 'PreToolUse':
        return {}
    tool_name = event.get('tool_name')
    if tool_name not in WRITE_TOOLS:
        return {}
    keys = ('notebook_path', 'file_path', 'path') if tool_name == 'NotebookEdit' else ('file_path', 'path')
    target = host_write_hook.extract_path(event.get('tool_input'), keys)
    cwd = host_write_hook.resolve_cwd(root, event.get('cwd'))
    reason = host_write_hook.check_paths(root, cwd, [target], trust_kwargs=trust_kwargs)
    return blocked(reason) if reason else {}


def main():
    host_write_hook.run_cli(__doc__, handle, blocked)


if __name__ == '__main__':
    main()
