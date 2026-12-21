"""Antigravity (CLI and IntelliJ Air) PreToolUse adapter for direct file-edit calls."""
import json
from pathlib import Path

import host_write_hook
import sdd


HOOK_PATH = '.agents/hooks.json'
HOOK_NAME = 'sdd-write-guard'
WRITE_TOOLS = (
    'write_file',
    'edit_file',
    'write_to_file',
    'replace_file_content',
    'multi_replace_file_content',
)
MATCHER = '|'.join(WRITE_TOOLS)
PATH_KEYS = ('Path', 'TargetFile', 'file_path', 'path', 'targetFile', 'filePath')


def registration_target(root, trust_kwargs=None):
    path = sdd.safe(root, HOOK_PATH)
    document = sdd.read_json(path) if path.exists() else {}
    sdd.require(isinstance(document, dict), 'Antigravity hooks configuration must be an object')
    command = host_write_hook.shell_command(
        host_write_hook.build_command(Path(__file__), root, trust_kwargs=trust_kwargs))
    entry = {
        'PreToolUse': [
            {
                'matcher': MATCHER,
                'hooks': [{'type': 'command', 'command': command}],
            }
        ]
    }
    existing = document.get(HOOK_NAME)
    sdd.require(existing is None or existing == entry, 'Existing SDD hook differs; inspect it before replacing')
    document[HOOK_NAME] = entry
    return json.dumps(document, ensure_ascii=False, indent=2) + '\n'


def allowed():
    return {'decision': 'allow'}


def blocked(reason):
    return {'decision': 'deny', 'reason': reason}


def handle(root, event, trust_kwargs=None):
    if event.get('hookEventName') != 'PreToolUse':
        return allowed()
    tool_call = event.get('toolCall')
    sdd.require(isinstance(tool_call, dict), 'Missing Antigravity toolCall payload')
    if tool_call.get('name') not in WRITE_TOOLS:
        return allowed()
    target = host_write_hook.extract_path(tool_call.get('args'), PATH_KEYS)
    cwd = host_write_hook.resolve_cwd(root, event.get('cwd'), event.get('workspacePaths'))
    reason = host_write_hook.check_paths(root, cwd, [target], trust_kwargs=trust_kwargs)
    return blocked(reason) if reason else allowed()


def main():
    host_write_hook.run_cli(__doc__, handle, blocked)


if __name__ == '__main__':
    main()
