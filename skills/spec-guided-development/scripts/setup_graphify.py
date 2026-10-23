"""Install the optional graph-analysis dependency into an explicit isolated environment."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import venv

VERSION = '0.9.94'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env', type=Path, required=True)
    parser.add_argument('--approval-evidence', required=True, help='Reference to explicit user consent for this package/version and destination; caller assertion, not authentication')
    args = parser.parse_args()
    if not args.approval_evidence.strip():
        parser.error('--approval-evidence must reference actual user consent')
    env = args.env.resolve()
    if not env.exists():
        venv.EnvBuilder(with_pip=True).create(env)
    if not (env / 'pyvenv.cfg').is_file():
        raise ValueError('Destination must be an isolated Python virtual environment')
    python = env / ('Scripts/python.exe' if (env / 'Scripts').exists() else 'bin/python')
    probe = subprocess.run([str(python), '-c', 'from importlib.metadata import version; print(version("graphifyy"))'], capture_output=True, text=True)
    if probe.returncode or probe.stdout.strip() != VERSION:
        subprocess.run([str(python), '-m', 'pip', 'install', 'graphifyy==' + VERSION], check=True)
    source = subprocess.check_output([str(python), '-c', 'import graphify; from pathlib import Path; print(Path(graphify.__file__).parent)'], text=True).strip()
    package = Path(source)
    destination = env / 'agent-skills/graphify'
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(package / 'skill-agents.md', destination / 'SKILL.md')
    shutil.copytree(package / 'skills/agents/references', destination / 'references', dirs_exist_ok=True)
    print(json.dumps({'python': str(python), 'skill': str(destination / 'SKILL.md'), 'version': VERSION,
                      'approval_evidence': args.approval_evidence,
                      'integration': 'Explicit skill loading; no global hooks, watcher or service installed'}))


if __name__ == '__main__':
    main()
