#!/usr/bin/env python3
"""Bind a live tool session to the initial guard, then record verified retirement.

Only local owner-only receipts are written. The caller supplies the session and
terminal exit actually returned by its execution tool; OS process identity and
the original source, protocol, window and parked evidence are checked here.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess

from observation_protocol import load_protocol, protocol_sha256

BINDING = 'initial-window-guard-session.json'


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), 'Missing or unsafe guard evidence')
    meta = path.stat()
    require(meta.st_uid == os.getuid() and meta.st_mode & 0o077 == 0,
            'Guard evidence must remain owner-only')
    value = json.loads(path.read_text())
    require(isinstance(value, dict), 'Guard evidence must be an object')
    return value


def aware(value):
    stamp = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(stamp.tzinfo is not None, 'Guard timestamps need a timezone')
    return stamp.astimezone(dt.timezone.utc)


def process_identity(pid):
    require(type(pid) is int and pid > 0, 'Invalid guard PID')
    stat = Path('/proc') / str(pid) / 'stat'
    if Path('/proc').is_dir():
        try:
            raw = stat.read_text()
        except FileNotFoundError:
            return None
        fields = raw[raw.rfind(')') + 2:].split()
        require(len(fields) > 19 and fields[19].isdigit(), 'Invalid process start evidence')
        return 'proc-start-ticks:' + fields[19]
    result = subprocess.run(['ps', '-o', 'lstart=', '-p', str(pid)],
                            capture_output=True, text=True, timeout=5)
    if result.returncode == 1 and not result.stdout.strip() and not result.stderr.strip():
        return None
    require(result.returncode == 0 and result.stdout.strip(), 'Process observation unavailable')
    return 'ps-lstart:' + result.stdout.strip()


def context(state_dir, window):
    p = Path(state_dir).resolve(strict=True)
    require(not Path(state_dir).is_symlink() and p.stat().st_uid == os.getuid()
            and p.stat().st_mode & 0o077 == 0, 'Unsafe private run directory')
    root = p.parents[2]
    require(p.parent == root / 'lab/private', 'Unexpected private run location')
    protocol = load_protocol(p / 'run-protocol.json')
    require(protocol['run'] == p.name and protocol['duration_seconds'] == 10800,
            'Guard retirement requires the declared serial run')
    launch_path = p / 'initial-window-guard-launch.json'
    launch = read(launch_path)
    require(read(p / 'window.json') == window, 'Original window differs')
    source = root / 'repos/transition-readiness/lab/launch_declared_deadline.py'
    require(source.is_file() and not source.is_symlink(), 'Initial launcher source missing')
    require(launch['run'] == protocol['run']
            and launch['protocol_sha256'] == protocol_sha256(protocol)
            and launch['window_raw_sha256'] == sha(p / 'window.json')
            and launch['window_started_utc'] == window['started_utc']
            and launch['deadline_utc'] == window['deadline_utc']
            and launch['source_sha256'] == sha(source), 'Initial guard binding differs')
    for name in ('first-mutation.json', 'http-process.json', 'http-start-receipt.json'):
        require(not (p / name).exists() and not (p / name).is_symlink(),
                'A measured case forbids setup guard retirement')
    return p, launch, {
        'run': protocol['run'], 'old_window_sha256': sha(p / 'window.json'),
        'guard_launch_sha256': sha(launch_path), 'guard_pid': launch['pid'],
        'guard_proc_start_string': launch['proc_start_string'],
        'guard_source_sha256': launch['source_sha256'],
        'protocol_sha256': protocol_sha256(protocol),
    }


def write_new(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())


def bind_session(state_dir, session_id, *, now=None, probe=process_identity):
    now = now or dt.datetime.now(dt.timezone.utc)
    window = read(Path(state_dir) / 'window.json')
    p, launch, expected = context(state_dir, window)
    require(type(session_id) is int and session_id > 0, 'Invalid actual tool session')
    require(aware(launch['started_utc']) <= now < aware(window['deadline_utc']),
            'Live binding is outside the original guard window')
    require(probe(launch['pid']) == launch['proc_start_string'],
            'The original guard process is not live with its recorded identity')
    value = {**expected, 'guard_session_id': session_id, 'observed_utc': now.isoformat(),
             'live_identity_verified': True}
    write_new(p / BINDING, value)
    return value


def validate_retired_guard(state_dir, window, retired, now, *, probe=process_identity):
    p, launch, expected = context(state_dir, window)
    bound = read(p / BINDING)
    require(type(bound.get('guard_session_id')) is int and bound['guard_session_id'] > 0
            and bound.get('live_identity_verified') is True, 'Live tool-session binding missing')
    for key, value in expected.items():
        require(bound.get(key) == value and retired.get(key) == value,
                'Retired guard provenance differs: ' + key)
    require(retired.get('guard_session_id') == bound['guard_session_id']
            and type(retired.get('guard_exit_code')) is int and retired['guard_exit_code'] == 0
            and retired.get('guard_session_binding_sha256') == sha(p / BINDING),
            'Actual bound guard terminal result is missing')
    require(aware(launch['started_utc']) <= aware(bound['observed_utc'])
            <= aware(retired['observed_utc']) <= now, 'Guard timestamps are not ordered')
    require(probe(launch['pid']) != launch['proc_start_string'],
            'Original guard is still live; no rollover allowed')
    parked = read(p / 'prebaseline-parked.json')
    final = read(p / 'compute-final.json')
    require(parked.get('window') == window and parked.get('all_guests_off') is True
            and parked.get('no_http_probe') is True and parked.get('no_addition_mutation') is True
            and final.get('host_state') == 'stopped' and final.get('forced_shutdown') is False,
            'Clean pre-case parking evidence missing')
    require(retired.get('parked_snapshot_sha256') == sha(p / 'prebaseline-parked.json')
            and retired.get('compute_final_sha256') == sha(p / 'compute-final.json')
            and aware(parked['observed_utc']) <= aware(final['observed_utc'])
            <= aware(retired['observed_utc']), 'Parked evidence changed or is unordered')
    return bound['guard_session_id']


def retire_session(state_dir, session_id, exit_code, *, now=None, probe=process_identity):
    now = now or dt.datetime.now(dt.timezone.utc)
    window = read(Path(state_dir) / 'window.json')
    p, launch, expected = context(state_dir, window)
    value = {**expected, 'guard_session_id': session_id, 'guard_exit_code': exit_code,
             'guard_session_binding_sha256': sha(p / BINDING),
             'parked_snapshot_sha256': sha(p / 'prebaseline-parked.json'),
             'compute_final_sha256': sha(p / 'compute-final.json'), 'observed_utc': now.isoformat()}
    validate_retired_guard(p, window, value, now, probe=probe)
    write_new(p / 'setup-window-retired.json', value)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--bind-session', type=int)
    modes.add_argument('--retire-session', type=int)
    parser.add_argument('--exit-code', type=int)
    args = parser.parse_args()
    if args.bind_session is not None:
        require(args.exit_code is None, 'Binding does not accept a terminal result')
        bind_session(args.state_dir, args.bind_session)
        print('Actual live guard session bound; no cloud or guest action.')
    else:
        require(args.exit_code is not None, 'Supply the actual tool terminal exit code')
        retire_session(args.state_dir, args.retire_session, args.exit_code)
        print('Original guard retirement verified; no cloud or guest action.')


if __name__ == '__main__':
    main()
