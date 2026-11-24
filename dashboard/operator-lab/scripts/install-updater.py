#!/usr/bin/env python3
"""Install this user's two-minute deterministic dashboard collector on macOS."""
import argparse
import os
from pathlib import Path
import plistlib
import subprocess
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--project-root', type=Path, required=True)
parser.add_argument('--config', type=Path, required=True)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
label = 'com.operator-lab.dashboard-updater'
destination = Path.home() / 'Library/LaunchAgents' / (label + '.plist')
logs = args.project_root / 'lab/private/dashboard-updater'
logs.mkdir(parents=True, exist_ok=True)
job = {'Label': label, 'ProgramArguments': [sys.executable, str(root / 'auto_update.py'),
       '--project-root', str(args.project_root.resolve()), '--config', str(args.config.resolve())],
       'StartInterval': 120, 'RunAtLoad': True, 'ProcessType': 'Background',
       'WorkingDirectory': str(root), 'StandardOutPath': str(logs / 'updater.log'),
       'StandardErrorPath': str(logs / 'updater-error.log'),
       'EnvironmentVariables': {'PATH': '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin', 'PYTHONUNBUFFERED': '1'}}
destination.parent.mkdir(parents=True, exist_ok=True)
if destination.exists():
    existing = plistlib.loads(destination.read_bytes())
    if existing != job:
        raise SystemExit('An existing updater has different settings; inspect before replacing.')
else:
    destination.write_bytes(plistlib.dumps(job))
    destination.chmod(0o600)
domain = 'gui/' + str(os.getuid())
existing = subprocess.run(['launchctl', 'print', domain + '/' + label], capture_output=True)
if existing.returncode:
    subprocess.run(['launchctl', 'bootstrap', domain, str(destination)], check=True)
print('Two-minute dashboard updater installed for this user.')
