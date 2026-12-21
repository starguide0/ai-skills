"""Shared helpers for thin host write-hook adapters backed by write_guard."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

import sdd
import trust_baseline
import write_guard


def parse_args(description):
    parser = argparse.ArgumentParser(description=description)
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
    return args.root.resolve(), trust_kwargs


def build_command(script_path, root, trust_kwargs=None):
    command = [sys.executable, '-B', str(Path(script_path).resolve()), '--root', str(root)]
    tkw = trust_kwargs or {}
    if tkw.get('trust_mode'):
        command.extend(['--trust-mode', str(tkw['trust_mode'])])
    if tkw.get('trust_manifest'):
        command.extend(['--trust-manifest', str(tkw['trust_manifest'])])
    if tkw.get('baselines_dir'):
        command.extend(['--baselines-dir', str(tkw['baselines_dir'])])
    if tkw.get('project_id'):
        command.extend(['--project-id', str(tkw['project_id'])])
    return command


def shell_command(argv):
    return subprocess.list2cmdline(argv) if os.name == 'nt' else shlex.join(argv)


def resolve_cwd(root, raw_cwd=None, workspace_paths=None):
    if isinstance(raw_cwd, str) and raw_cwd.strip():
        return Path(raw_cwd).resolve()
    if isinstance(workspace_paths, list):
        for item in workspace_paths:
            if isinstance(item, str) and item.strip():
                return Path(item).resolve()
    return root


def extract_path(mapping, keys):
    sdd.require(isinstance(mapping, dict), 'Missing tool input object')
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value
    raise ValueError('Missing target file path in hook input')


def touches_root(root, cwd, raw_path):
    sdd.require(isinstance(raw_path, str) and bool(raw_path.strip()), 'Path must be a nonempty string')
    candidate = Path(raw_path)
    if candidate.is_absolute():
        lexical = Path(os.path.abspath(raw_path))
        resolved = lexical.resolve()
        return lexical.is_relative_to(root) or resolved.is_relative_to(root)
    if cwd.is_relative_to(root):
        return True
    lexical = Path(os.path.abspath(cwd / raw_path))
    resolved = lexical.resolve()
    return lexical.is_relative_to(root) or resolved.is_relative_to(root)


def check_paths(root, cwd, raw_paths, trust_kwargs=None):
    """Return a denial reason string if any target path is blocked, or None if allowed."""
    sdd.require(bool(raw_paths), 'Hook event contains no file paths')
    relevant = [path for path in raw_paths if touches_root(root, cwd, path)]
    if not relevant:
        return None
    cfg = sdd.config(root)
    sdd.require(bool(cfg['documents']), 'No SDD specifications are registered')
    # Fail closed if a required trust baseline manifest is missing, corrupt, or foreign.
    index = write_guard.build_index(root, cfg, trust_kwargs=trust_kwargs)
    managed = []
    for raw_path in relevant:
        category, rel_path = write_guard.classify(
            root, cfg, raw_path, trust_kwargs=trust_kwargs, cwd=cwd, precomputed=index)
        if write_guard.direct_edit_blocked(category):
            managed.append(rel_path)
    if managed:
        return ('SDD-managed paths: ' + ', '.join(managed) +
                '. Route this development request through the SDD workflow before editing.')
    return None


def run_cli(description, handler, blocked_fn):
    root, trust_kwargs = parse_args(description)
    try:
        event = json.load(sys.stdin.buffer)
        sdd.require(isinstance(event, dict), 'Invalid host hook event')
        result = handler(root, event, trust_kwargs=trust_kwargs)
    except (KeyError, OSError, TypeError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        result = blocked_fn('SDD could not validate this edit: ' + str(exc))
    print(json.dumps(result))
