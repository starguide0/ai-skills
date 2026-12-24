"""Unified path classification for direct-edit hooks, planning, implementation and repair."""
import fnmatch
import os
from pathlib import Path

import sdd
import trust_baseline
from spec_runtime import require

CANONICAL_OR_CONTROL = 'canonical_or_control'
VERIFICATION_PROTECTED = 'verification_protected'
SHARED_READONLY = 'shared_readonly'
MANAGED_CODE = 'managed_code'
UNMANAGED = 'unmanaged'

HOST_HOOK_PATHS = ('.codex/hooks.json', '.agents/hooks.json', '.claude/settings.json', '.gemini/settings.json')
CONTROL_PATHS = (sdd.CONFIG, '.sdd/freshness.json', *HOST_HOOK_PATHS)


def normal_key(name):
    return name.casefold() if os.name == 'nt' else name


def _shared_paths(cfg):
    return {entry['path'] for entry in cfg.get('shared_dependencies', []) if isinstance(entry, dict) and isinstance(entry.get('path'), str)}


def _path_sets(root, cfg, *, state=None, trust_kwargs=None, extra_artifacts=()):
    resolved_root = Path(root).resolve()
    tkw = trust_kwargs or {}
    extra_protected = set(trust_baseline.protected_paths(resolved_root, **tkw))
    if state:
        extra_protected.update((state.get('verification_originals') or {}).keys())
        approval_pkg = (state.get('approval') or {}).get('package') or {}
        extra_protected.update((approval_pkg.get('verification_targets') or {}).keys())

    canonical_control = (
        set(CONTROL_PATHS)
        | {doc['path'] for doc in cfg.get('documents', [])}
        | sdd.knowledge_paths(cfg)
        | sdd.spec_integration.derived_paths(cfg)
        | set(extra_artifacts)
    )
    verification = sdd.spec_integration.verification_protected_paths(cfg, extra_protected)
    shared = _shared_paths(cfg)

    def expand(names):
        norm_names = {normal_key(n) for n in names}
        resolved = set()
        for n in names:
            try:
                resolved.add(normal_key(str(sdd.safe(resolved_root, n))))
            except ValueError:
                pass
        return norm_names, resolved

    return {
        CANONICAL_OR_CONTROL: expand(canonical_control),
        VERIFICATION_PROTECTED: expand(verification),
        SHARED_READONLY: expand(shared),
        'patterns': [normal_key(pattern) for doc in cfg.get('documents', []) for pattern in doc['code'] + doc['tests']],
    }


def classify(root, cfg, raw_path, *, state=None, trust_kwargs=None, cwd=None, extra_artifacts=(), precomputed=None):
    """Classify one path into canonical/control, verification, shared_readonly, managed_code or unmanaged."""
    resolved_root = Path(root).resolve()
    require(isinstance(raw_path, str) and bool(raw_path.strip()), 'Path must be a nonempty string')
    base = Path(cwd).resolve() if cwd is not None else resolved_root
    if cwd is None:
        sdd.relative(raw_path)
    lexical = Path(os.path.abspath(base / raw_path))
    resolved = lexical.resolve()
    require(lexical.is_relative_to(resolved_root) and resolved.is_relative_to(resolved_root),
            'Target path escapes the managed project: ' + raw_path)
    rel_lexical = lexical.relative_to(resolved_root).as_posix()
    cur = resolved_root
    for part in Path(rel_lexical).parts:
        cur = cur / part
        require(not cur.is_symlink(), 'Symlink path is protected and requires separate handling: ' + raw_path)
    rel_resolved = resolved.relative_to(resolved_root).as_posix()
    names = {normal_key(rel_lexical), normal_key(rel_resolved)}
    res_keys = {normal_key(str(lexical)), normal_key(str(resolved))}

    sets = precomputed if precomputed is not None else _path_sets(
        resolved_root, cfg, state=state, trust_kwargs=trust_kwargs, extra_artifacts=extra_artifacts)

    # Control files, dotfiles, and AGENTS.md always classify as canonical_or_control.
    for rel in (rel_lexical, rel_resolved):
        parts = Path(rel).parts
        if any(part.startswith('.') for part in parts) or Path(rel).name == 'AGENTS.md':
            return CANONICAL_OR_CONTROL, rel_lexical

    for category in (CANONICAL_OR_CONTROL, VERIFICATION_PROTECTED, SHARED_READONLY):
        norm_names, resolved_set = sets[category]
        if names.intersection(norm_names) or res_keys.intersection(resolved_set):
            return category, rel_lexical

    if any(fnmatch.fnmatchcase(name, pattern) for name in names for pattern in sets['patterns']):
        return MANAGED_CODE, rel_lexical
    return UNMANAGED, rel_lexical


def build_index(root, cfg, *, state=None, trust_kwargs=None, extra_artifacts=()):
    return _path_sets(root, cfg, state=state, trust_kwargs=trust_kwargs, extra_artifacts=extra_artifacts)


def direct_edit_blocked(category):
    return category != UNMANAGED


def implementation_writable(category):
    return category == MANAGED_CODE


def verification_candidate_allowed(category):
    return category == VERIFICATION_PROTECTED
