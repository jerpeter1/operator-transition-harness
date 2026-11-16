#!/usr/bin/env python3
"""Follow one existing LVMS fresh-SNO installation; never launch or restart it."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import time


def save(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', required=True, type=Path)
    args = parser.parse_args()
    base = args.state_dir.resolve()
    os.umask(0o077)
    plan = json.loads((base / 'plan.json').read_text())
    assert plan['run'] == base.name and base == Path('/home/ec2-user') / plan['run']
    assert json.loads((base / 'boot-sno.json').read_text())['new_sno_running'] is True
    assert not (base / 'first-mutation.json').exists(), 'This is a setup-only wait'
    assert subprocess.check_output(['systemctl', 'is-active', 'lab-autostop.timer'], text=True).strip() == 'active'
    for node in plan['nodes'][1:]:
        assert subprocess.check_output(['sudo', 'virsh', 'domstate', node['name']], text=True).strip() == 'shut off'
    now = dt.datetime.now(dt.timezone.utc)
    window = json.loads((base / 'window.json').read_text())
    remaining = (dt.datetime.fromisoformat(window['parking_start_utc']) - now).total_seconds() - 600
    assert remaining > 600, 'Insufficient bounded setup time'
    limit = min(5400, int(remaining))
    save(base / 'install-wait-intent.json', {'started_utc': now.isoformat(), 'pid': os.getpid(),
         'operational_wait_limit_seconds': limit, 'scope': 'Wait for existing installation only; no restart'})
    command = ['/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install',
               'agent', 'wait-for', 'install-complete', '--dir', str(base / 'install'), '--log-level', 'debug']
    started = time.monotonic()
    with (base / 'install-wait.log').open('xb') as log:
        try:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=limit)
            code = result.returncode
        except subprocess.TimeoutExpired:
            code = 124
        log.flush()
        os.fsync(log.fileno())
    save(base / 'install-wait-result.json', {'exit': code, 'started_utc': now.isoformat(),
         'finished_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
         'elapsed_seconds': time.monotonic() - started,
         'scope': 'Waiter result only; a timeout does not prove installation stopped'})
    return code


if __name__ == '__main__':
    raise SystemExit(main())
