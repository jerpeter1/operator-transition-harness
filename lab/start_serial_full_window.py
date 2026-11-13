#!/usr/bin/env python3
"""Start the reviewed resume sequence under one fresh full-window guard."""
import argparse
import datetime as dt
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

RUN = 'gitops-full-20261112-serial3h'
PHASES = [('start-host.py', 420), ('prepare-resumed-window.py', 1200),
          ('qualify-kvm.py', 100), ('await-resumed-ready.py', 2200),
          ('begin-full-baseline.py', 1200)]
INTENT = 'serial-full-window-controller-intent.json'


def read_private(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('Required private receipt is missing or unsafe: ' + path.name)
    st = path.stat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError('Private receipt permissions/owner differ: ' + path.name)
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError('Private receipt must be an object: ' + path.name)
    return value


def context(project_root, state_dir, verify=None):
    root = Path(project_root).resolve(strict=True)
    p = Path(state_dir).resolve(strict=True)
    if Path(project_root).is_symlink() or Path(state_dir).is_symlink():
        raise ValueError('Project and private run paths cannot be symlinks')
    if p.parent != root / 'lab/private' or p.name != RUN:
        raise ValueError('State directory is not the declared private serial run')
    st = p.stat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError('Private run directory must be owner-only')
    protocol = read_private(p / 'run-protocol.json')
    if protocol.get('run') != RUN or protocol.get('duration_seconds') != 10800:
        raise ValueError('A declared 10,800-second serial run is required')
    for name in ('setup-window-retired.json', 'setup-window-archive-intent.json',
                 'prebaseline-parked.json'):
        read_private(p / name)
    prohibited = ('window.json', 'start-intent.json', 'full-window-guard-launch.json',
                  'http-start-receipt.json', 'http-process.json', 'http-continuous.jsonl',
                  'first-mutation.json', 'compute-final.json')
    if any((p / name).exists() or (p / name).is_symlink() for name in prohibited):
        raise ValueError('A fresh full-window start or measured case already exists')
    if verify is None:
        code = ('import sys; sys.path.insert(0,sys.argv[1]); '
                'import protocol_binding; protocol_binding.verify(sys.argv[1])')
        r = subprocess.run([sys.executable, '-c', code, str(p)], capture_output=True,
                           text=True, timeout=30)
        if r.returncode:
            raise ValueError('Generated protocol/source graph verification failed')
    else:
        verify(p)
    return root, p, protocol


def _exclusive(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n'); stream.flush(); os.fsync(stream.fileno())


def _write_log(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        if isinstance(value, str): value = value.encode()
        stream.write(value or b'')
        stream.flush(); os.fsync(stream.fileno())


def _refresh_host(p, expected_instance):
    host = read_private(p / 'host-binding.json')
    running = read_private(p / 'aws-running.json')
    old = read_private(p / 'ssh-binding.json')
    if running.get('InstanceId') != expected_instance or host.get('instance_id') != expected_instance:
        raise ValueError('Started instance differs from the immutable host binding')
    if running.get('InstanceType') != host.get('instance_type') or running.get('InstanceType') != 'r7i.2xlarge':
        raise ValueError('Started host type differs from the retained host declaration')
    if running.get('State', {}).get('Name') != 'running':
        raise ValueError('Same host is not actually running')
    ip = str(ipaddress.IPv4Address(running.get('PublicIpAddress', '')))
    if not old.get('host'):
        raise ValueError('SSH host binding has no prior host value')
    if not old.get('host_key_alias') or not old.get('identity_file') or not old.get('known_hosts_file'):
        raise ValueError('Pinned SSH identity fields are incomplete')
    original = dict(old)
    updated = dict(old, host=ip)
    _exclusive(p / 'ssh-binding-before-resume.json', {
        'instance_id': expected_instance, 'old_binding': original,
        'old_sha256': hashlib.sha256((p / 'ssh-binding.json').read_bytes()).hexdigest(),
        'new_host': ip, 'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat()})
    fd, temporary = tempfile.mkstemp(prefix='.ssh-binding-refresh-', dir=p)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w') as stream:
            json.dump(updated, stream, indent=2); stream.write('\n')
            stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, p / 'ssh-binding.json')
        dfd = os.open(p, os.O_RDONLY); os.fsync(dfd); os.close(dfd)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)
    check = read_private(p / 'ssh-binding.json')
    if check != updated or {k: v for k, v in check.items() if k != 'host'} != {k: v for k, v in original.items() if k != 'host'}:
        raise ValueError('SSH refresh changed pinned identity/authentication fields')
    return ip


def run_launch(project_root, state_dir, *, verify=None, popen=subprocess.Popen,
               run_child=subprocess.run, process_identity=None, sleep=time.sleep):
    root, p, protocol = context(project_root, state_dir, verify)
    _exclusive(p / INTENT, {'run': RUN, 'protocol_sha256': hashlib.sha256(
        json.dumps(protocol, sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
        'pid': os.getpid(), 'started_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'phases': [name for name, _ in PHASES], 'scope': 'Resume through first-600 baseline only'})
    if process_identity is None:
        from declared_guard_retirement import process_identity as identity_fn
    else:
        identity_fn = process_identity
    env = os.environ.copy()
    env.update({'GITOPS_PROJECT_ROOT': str(root), 'GITOPS_RUN_DIR': str(p)})
    guard_out = (p / 'full-window-guard.stdout').open('xb')
    guard_err = (p / 'full-window-guard.stderr').open('xb')
    os.chmod(guard_out.name, 0o600); os.chmod(guard_err.name, 0o600)
    guard = None
    try:
        guard = popen([sys.executable, str(p / 'launch-full-window-guard.py')], cwd=p,
                      env=env, stdin=subprocess.DEVNULL, stdout=guard_out, stderr=guard_err,
                      start_new_session=True, close_fds=True)
    except Exception:
        guard_out.close(); guard_err.close(); raise
    guard_out.close(); guard_err.close()
    child_pid = getattr(guard, 'pid', None)
    if type(child_pid) is not int or child_pid <= 0:
        raise ValueError('Detached deadline guard did not provide a process identity')
    _exclusive(p / 'full-window-guard-controller.json', {
        'pid': child_pid, 'controller_pid': os.getpid(),
        'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'stdout': 'full-window-guard.stdout', 'stderr': 'full-window-guard.stderr'})
    for index, (name, timeout) in enumerate(PHASES):
        log = p / ('serial-full-window-%02d-%s' % (index + 1, name[:-3]))
        try:
            result = run_child([sys.executable, str(p / name)], cwd=p, env=env,
                               capture_output=True, timeout=timeout, text=True)
            out, err, code = result.stdout or '', result.stderr or '', result.returncode
        except subprocess.TimeoutExpired as exc:
            out, err, code = exc.stdout or '', exc.stderr or '', 124
        _write_log(log.with_suffix('.stdout'), out)
        _write_log(log.with_suffix('.stderr'), err)
        print('%s exit %s' % (name, code), flush=True)
        if code:
            raise RuntimeError('Resume phase failed; guard and evidence retained: ' + name)
        if name == 'start-host.py':
            window_raw = (p / 'window.json').read_bytes()
            window = json.loads(window_raw)
            intent = read_private(p / 'start-intent.json')
            binding = read_private(p / 'host-binding.json')
            if intent.get('instance_id') != binding.get('instance_id') or window.get('instance_id') != binding.get('instance_id'):
                raise ValueError('Started window is not bound to the declared same instance')
            _refresh_host(p, binding['instance_id'])
            launch_path = p / 'full-window-guard-launch.json'
            end = time.monotonic() + 15
            while time.monotonic() < end and not launch_path.exists():
                if guard.poll() is not None:
                    raise ValueError('Deadline guard exited before binding the new window')
                sleep(.2)
            launch = read_private(launch_path)
            expected_hash = hashlib.sha256(window_raw).hexdigest()
            if launch.get('pid') != child_pid or launch.get('window_sha256') != expected_hash:
                raise ValueError('Deadline guard launch does not bind this child and window')
            current = identity_fn(child_pid)
            expected = 'ps-lstart:' + launch.get('process_start', '')
            if current != expected and current and current.startswith('proc-start-ticks:'):
                ps = subprocess.run(['ps', '-o', 'lstart=', '-p', str(child_pid)],
                                    capture_output=True, text=True, timeout=5)
                if ps.returncode == 0 and ps.stdout.strip() == launch.get('process_start'):
                    current = expected
            if current != expected:
                raise ValueError('Deadline guard process identity differs from its launch receipt')
            if guard.poll() is not None:
                raise ValueError('Deadline guard is not live after binding the new window')
            _exclusive(p / 'full-window-guard-verified.json', {
                'pid': child_pid, 'process_identity': current,
                'window_sha256': expected_hash, 'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat()})
    return {'guard': guard, 'state_dir': p}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', type=Path, required=True)
    parser.add_argument('--state-dir', type=Path, required=True)
    args = parser.parse_args()
    try:
        run_launch(args.project_root, args.state_dir)
    except Exception as exc:
        print(type(exc).__name__ + ': ' + str(exc), file=sys.stderr, flush=True)
        return 2
    print('First-600 baseline accepted; first added-node phase remains separate.', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
