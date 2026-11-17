#!/usr/bin/env python3
"""Bind an LVMS baseline to the original live Linux observer; no cloud mutation.

Re-evaluates raw baseline bytes, observes /proc twice, verifies a writable file
handle to the exact observation inode, and fsyncs an exclusive binding receipt.
This is one transition prerequisite, NOT permission to stage/boot added nodes.
Platform, etcd, ownership, timer, capacity and earliest-mutation guards are separate.
"""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import stat

from check_lvms_io_observation import evaluate, stamp

SOURCES = {'lvms_io_observer.py', 'lvms_data_probe.py'}
FLAGS = {'--url', '--run-id', '--output', '--duration', '--interval', '--timeout',
         '--max-in-flight', '--sequence-offset'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def regular(path):
    info = Path(path).lstat()
    require(stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode),
            'Bound source/evidence must be a regular non-symlink file')
    return info


def command_options(argv, script):
    # Exactly the declared direct-script form; no -c/-m/wrapper or unknown flags.
    require(isinstance(argv, list) and len(argv) >= 3 and argv[1:3] == ['-u', str(script)],
            'Observer must run the exact bound script directly with unbuffered output')
    tokens = argv[3:]
    require(len(tokens) == 2 * len(FLAGS), 'Observer command has missing/extra options')
    options = {}
    for pos in range(0, len(tokens), 2):
        name, value = tokens[pos:pos + 2]
        require(name in FLAGS and name not in options, 'Observer command has unknown/duplicate flags')
        options[name] = value
    return options


def validate_capture(contract, header, capture, source_dir, observation, now):
    """Pure evaluation of a live /proc capture; raw capture origin is separate."""
    source_dir, observation = Path(source_dir), Path(observation)
    process = header['process']
    require(header['kind'] == 'start' and header['schema'] == 'lvms-io-observation-v1', 'Wrong observer header')
    require(type(process['pid']) is int and process['pid'] > 1 and capture['pid'] == process['pid'],
            'Observer PID binding differs')
    require(capture['state'] not in ('Z', 'X', 'x') and capture['state'] in ('R', 'S', 'D', 'T', 't', 'I'),
            'Observer is terminal or has an unknown process state')
    # A stopped/traced observer cannot be used to qualify the first mutation.
    require(capture['state'] not in ('T', 't'), 'Observer process is stopped or traced')
    require(isinstance(process['proc_start_ticks'], str) and process['proc_start_ticks'].isdecimal()
            and capture['proc_start_ticks'] == process['proc_start_ticks'], 'Observer PID/start identity changed')
    require(bool(process['boot_id']) and capture['boot_id'] == process['boot_id'], 'Observer host boot changed')
    require(capture['cmdline_sha256'] == process['cmdline_sha256'], 'Observer command identity changed')
    require(capture['source_files_sha256'] == header['source_files_sha256'] == contract['source_files_sha256']
            and set(contract['source_files_sha256']) == SOURCES
            and contract['observer_source_sha256'] == contract['source_files_sha256']['lvms_io_observer.py']
            and header['source_sha256'] == contract['observer_source_sha256'], 'Observer or dependency bytes changed')
    options = command_options(capture['argv'], source_dir / 'lvms_io_observer.py')
    require(options['--url'] == header['url'] and options['--run-id'] == contract['run_id'] == header['run_id']
            and options['--output'] == str(observation), 'Observer origin/run/output differs')
    expected = {'--duration': 'duration_seconds', '--interval': 'interval_seconds',
                '--timeout': 'timeout_seconds', '--max-in-flight': 'max_in_flight', '--sequence-offset': 'sequence_offset'}
    for flag, field in expected.items():
        value = float(options[flag])
        require(math.isfinite(value) and value == header[field], 'Observer command differs from header: ' + flag)
        if field in contract:
            require(value == contract[field], 'Observer command differs from contract: ' + flag)
    require((header['duration_seconds'], header['interval_seconds'], header['timeout_seconds'],
             header['max_in_flight'], header['sequence_offset']) == (10800, 1, 5, 6, 0),
            'Primary LVMS observation must keep the declared 10800/1/5/6/0 schedule')
    start = stamp(header['started_at'])
    require(start <= now < start + dt.timedelta(seconds=10800), 'Original observation is not active in its declared window')
    require(capture['writable_observation_fds'] and all(type(fd) is int and fd >= 0
            for fd in capture['writable_observation_fds']), 'Observer no longer owns an open writable handle to original evidence')
    return {'pid': process['pid'], 'proc_start_ticks': process['proc_start_ticks'],
            'boot_id': process['boot_id'], 'cmdline_sha256': process['cmdline_sha256'],
            'source_files_sha256': capture['source_files_sha256'],
            'evidence_identity': capture['evidence_identity'],
            'writable_observation_fds': capture['writable_observation_fds']}


def capture_process(header, source_dir, observation, proc_root=Path('/proc')):
    """Read Linux process evidence, retaining inode/descriptor proof, not file contents."""
    source_dir, observation = Path(source_dir), Path(observation)
    pid = header['process']['pid']
    require(type(pid) is int and pid > 1, 'Invalid observer PID')
    process = Path(proc_root) / str(pid)
    def identity():
        raw = (process / 'stat').read_text()
        require(raw.split(' ', 1)[0] == str(pid) and ')' in raw, 'Malformed process stat')
        fields = raw.rsplit(')', 1)[1].split()
        require(len(fields) > 19, 'Incomplete process stat')
        return fields[0], fields[19]
    state, ticks = identity()
    cmdline = (process / 'cmdline').read_bytes()
    argv = [part.decode('utf-8') for part in cmdline.split(b'\0') if part]
    hashes = {}
    for name in sorted(SOURCES):
        path = source_dir / name
        regular(path)
        hashes[name] = sha(path.read_bytes())
    info = regular(observation)
    require(stat.S_IMODE(info.st_mode) == 0o600, 'Independent observation must be private mode0600')
    descriptors = []
    for item in (process / 'fd').iterdir():
        try:
            target = item.stat()
            if (target.st_dev, target.st_ino) != (info.st_dev, info.st_ino):
                continue
            details = (process / 'fdinfo' / item.name).read_text()
            flags = next(line.split()[1] for line in details.splitlines() if line.startswith('flags:'))
            if int(flags, 8) & os.O_ACCMODE in (os.O_WRONLY, os.O_RDWR):
                descriptors.append(int(item.name))
        except FileNotFoundError:
            # A changing unrelated descriptor is normal. The matching stable FD is required.
            continue
    final_state, final_ticks = identity()
    require(final_ticks == ticks and (process / 'cmdline').read_bytes() == cmdline,
            'Observer identity changed during process capture')
    return {'pid': pid, 'state': final_state, 'proc_start_ticks': ticks,
            'boot_id': (Path(proc_root) / 'sys/kernel/random/boot_id').read_text().strip(),
            'cmdline_sha256': sha(cmdline), 'argv': argv, 'source_files_sha256': hashes,
            'evidence_identity': {'device': info.st_dev, 'inode': info.st_ino},
            'writable_observation_fds': sorted(descriptors)}


def save_new(path, value):
    path = Path(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def bind_baseline(contract, observation, archive_path, source_dir, receipt_path,
                  *, proc_root=Path('/proc'), now=None):
    """Capture/recheck the same actual observer around baseline evaluation.

    No caller-supplied green booleans or process-proof files are accepted. A torn
    current read refuses this attempt; inspect/re-read the SAME process, never reset it.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    receipt_path, observation, source_dir = Path(receipt_path), Path(observation), Path(source_dir)
    require(not receipt_path.exists() and not receipt_path.is_symlink(), 'Binding already exists; never overwrite it')
    regular(archive_path)
    raw = observation.read_bytes()
    require(raw.endswith(b'\n'), 'Observer snapshot is torn; inspect the same process')
    header = json.loads(raw.splitlines()[0])
    before = capture_process(header, source_dir, observation, proc_root)
    proof = validate_capture(contract, header, before, source_dir, observation, now)
    archived = Path(archive_path).read_bytes()
    archive_frames = [json.loads(line) for line in archived.splitlines()]
    require(bool(archive_frames), 'Independent archive is empty')
    archive_start = stamp(archive_frames[0]['captured_at'])
    archive_finish = stamp(archive_frames[-1]['finished_at'])
    require(stamp(header['started_at']) <= archive_start <= archive_finish <= now and
            (now - archive_finish).total_seconds() <= 300, 'Independent PVC readback is stale, future or predates observer')
    evaluation = evaluate(contract, raw, archived, baseline_slots=600)
    require(evaluation['assessment'] == 'Observed', 'Raw first600 baseline/archive did not independently qualify: ' +
            json.dumps({'failures': evaluation.get('failures'), 'problems': evaluation.get('problems')}))
    current = observation.read_bytes()
    require(current.startswith(raw) and current.endswith(b'\n'), 'Original observer history changed or current snapshot is torn')
    # Re-evaluate the updated prefix to expose any subsequent known integrity failure.
    latest = evaluate(contract, current, archived, baseline_slots=600)
    require(latest['assessment'] == 'Observed', 'Updated baseline evidence did not qualify')
    after = capture_process(header, source_dir, observation, proc_root)
    when = now if proc_root != Path('/proc') else dt.datetime.now(dt.timezone.utc)
    require(validate_capture(contract, header, after, source_dir, observation, when) == proof,
            'Observer identity/evidence changed around baseline evaluation')
    require((when - stamp(header['started_at'])).total_seconds() >= 600,
            'Full first600 baseline scheduling interval has not elapsed')
    receipt = {'schema': 'lvms-baseline-observer-binding-v1', 'run_id': contract['run_id'],
               'observed_at': when.isoformat(), 'contract_sha256': sha(json.dumps(contract, sort_keys=True, separators=(',', ':')).encode()),
               'observation_prefix_sha256': sha(current), 'observation_prefix_bytes': len(current),
               'archive_sha256': sha(archived), 'process': proof, 'baseline': latest,
               'gate_sources_sha256': {name: sha(Path(__file__).with_name(name).read_bytes()) for name in
                   ('lvms_observer_binding.py', 'check_lvms_io_observation.py', 'lvms_data_probe.py')},
               'scope': 'Original live observer and first600 record baseline only; does not authorize or perform added-node mutation'}
    save_new(receipt_path, receipt)
    return receipt



def revalidate_baseline(contract, observation, archive_path, source_dir, receipt_path,
                        *, proc_root=Path('/proc'), now=None):
    """Call at the earliest mutation, alongside separate platform/storage/admission gates.

    Does not rewrite the baseline receipt, grant permissions or mutate a VM. Raw
    evidence and the live original process are checked again; recorded green
    assessment fields alone never satisfy this gate.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    receipt_path, observation = Path(receipt_path), Path(observation)
    info = regular(receipt_path)
    require(stat.S_IMODE(info.st_mode) == 0o600, 'Baseline binding must be private mode0600')
    receipt_bytes = receipt_path.read_bytes()
    receipt = json.loads(receipt_bytes)
    require(receipt['gate_sources_sha256'] == {name: sha(Path(__file__).with_name(name).read_bytes()) for name in
            ('lvms_observer_binding.py', 'check_lvms_io_observation.py', 'lvms_data_probe.py')},
            'Baseline evaluator/source changed since binding')
    require(receipt['schema'] == 'lvms-baseline-observer-binding-v1' and
            receipt['run_id'] == contract['run_id'] and
            receipt['contract_sha256'] == sha(json.dumps(contract, sort_keys=True, separators=(',', ':')).encode()),
            'Baseline contract/run binding differs')
    require(0 <= (now - stamp(receipt['observed_at'])).total_seconds() <= 300,
            'Baseline binding is stale or from the future')
    regular(archive_path)
    raw, archived = observation.read_bytes(), Path(archive_path).read_bytes()
    size = receipt['observation_prefix_bytes']
    require(type(size) is int and size > 0 and len(raw) >= size and raw.endswith(b'\n') and
            sha(raw[:size]) == receipt['observation_prefix_sha256'] and sha(archived) == receipt['archive_sha256'],
            'Immutable baseline history/archive changed or observation is torn')
    header = json.loads(raw.splitlines()[0])
    proof = validate_capture(contract, header, capture_process(header, source_dir, observation, proc_root),
                             source_dir, observation, now)
    require(proof == receipt['process'], 'Original observer process/evidence binding changed')
    result = evaluate(contract, raw, archived, baseline_slots=600)
    require(result['assessment'] == 'Observed', 'Raw baseline no longer qualifies')
    require(observation.read_bytes().startswith(raw), 'Observer history changed during revalidation')
    require(validate_capture(contract, header, capture_process(header, source_dir, observation, proc_root),
            source_dir, observation, now) == proof, 'Observer identity changed during revalidation')
    require(receipt_path.read_bytes() == receipt_bytes, 'Baseline receipt changed during revalidation')
    return {'schema': 'lvms-baseline-revalidation-v1', 'run_id': contract['run_id'],
            'observed_at': now.isoformat(), 'baseline_receipt_sha256': sha(receipt_bytes),
            'process': proof, 'baseline': result,
            'scope': 'Baseline prerequisite rechecked only; platform/storage/admission and actual mutation ordering remain separate'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--observation', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--receipt', type=Path, required=True)
    parser.add_argument('--revalidate', action='store_true', help='Check existing immutable binding immediately before mutation; do not rewrite it')
    args = parser.parse_args()
    try:
        action = revalidate_baseline if args.revalidate else bind_baseline
        result = action(json.loads(args.contract.read_bytes()), args.observation,
                               args.archive, args.source_dir, args.receipt)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'problems': [str(exc)]}))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
