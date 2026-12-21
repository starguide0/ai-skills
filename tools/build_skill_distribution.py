"""Build an install-only Git commit from a source revision."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


MANIFESTS = {
    b".claude-plugin/marketplace.json",
    b".claude-plugin/plugin.json",
    b".cursor-plugin/plugin.json",
}
NON_RUNTIME_DIRS = {b"tests", b"__pycache__", b".pytest_cache", b".local"}


def git(*args, **kwargs):
    return subprocess.run(
        ["git", *args], check=True, stdout=subprocess.PIPE, **kwargs
    ).stdout


def build(revision, parent):
    entries = []
    paths = set()
    skill_names = set()
    for entry in git("ls-tree", "-rz", revision).split(b"\0"):
        if not entry:
            continue
        metadata, path = entry.split(b"\t", 1)
        parts = path.split(b"/")
        if parts[0] == b"skills" and len(parts) > 2 and parts[2:] == [b"SKILL.md"]:
            skill_names.add(parts[1])
        entries.append((metadata, path, parts))

    install_entries = []
    for metadata, path, parts in entries:
        if path not in MANIFESTS:
            if parts[0] != b"skills" or len(parts) < 3 or parts[1] not in skill_names:
                continue
            if NON_RUNTIME_DIRS.intersection(parts[2:-1]) or path.endswith((b".pyc", b".pyo")):
                continue
            if path == b"skills/incident/settings/providers.json" or path.startswith(
                b"skills/incident/scripts/incidents/"
            ):
                continue
        mode, object_type, object_id = metadata.split()
        if object_type != b"blob" or mode not in {b"100644", b"100755"}:
            raise SystemExit(f"Unsupported distribution file: {os.fsdecode(path)}")
        install_entries.append(mode + b" " + object_id + b"\t" + path + b"\0")
        paths.add(path)

    if not skill_names or not MANIFESTS.issubset(paths):
        raise SystemExit("Distribution requires skill folders and all three plugin manifests.")

    with tempfile.TemporaryDirectory() as directory:
        environment = {**os.environ, "GIT_INDEX_FILE": str(Path(directory) / "index")}
        git("update-index", "-z", "--index-info", input=b"".join(install_entries), env=environment)
        tree = git("write-tree", env=environment).strip().decode("ascii")

    if parent and git("rev-parse", f"{parent}^{{tree}}").strip().decode("ascii") == tree:
        return parent
    arguments = ["commit-tree", tree]
    if parent:
        arguments.extend(("-p", parent))
    source_commit = git("rev-parse", revision).strip().decode("ascii")
    return git(*arguments, "-m", f"Build skill distribution from {source_commit}").strip().decode("ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", help="Source Git commit")
    parser.add_argument("--parent", help="Previous distribution commit")
    arguments = parser.parse_args()
    print(build(arguments.revision, arguments.parent))
