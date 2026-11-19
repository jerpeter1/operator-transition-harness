#!/usr/bin/env python3
"""Re-evaluate the immutable LVMS first-600 baseline after natural completion.

Read-only terminal provenance check. It does not inspect /proc, synthesize a
finish frame, rewrite case evidence, or make a final-run performance claim.
"""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical_sha(value):
    return sha(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())


def read_private(path, label):
    path = Path(path)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except OSError as exc:
        raise ValueError(label + ' is missing or unsafe') from exc
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600,
                label + ' must be a private regular file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            return stream.read()
    finally:
        os.close(fd)


def read_private_with_identity(path, label):
    path = Path(path)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except OSError as exc:
        raise ValueError(label + ' is missing or unsafe') from exc
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600,
                label + ' must be a private regular file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read()
        return raw, {'device': info.st_dev, 'inode': info.st_ino}
    finally:
        os.close(fd)


def read_source(path, label):
    path = Path(path)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except OSError as exc:
        raise ValueError(label + ' is missing or unsafe') from exc
    try:
        require(stat.S_ISREG(os.fstat(fd).st_mode), label + ' must be a regular non-symlink file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            return stream.read()
    finally:
        os.close(fd)


def read_json(raw, label):
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(label + ' is not valid JSON') from exc
    require(isinstance(value, dict), label + ' must be a JSON object')
    return value


def direct_name(value, label):
    require(isinstance(value, str) and value not in ('', '.', '..') and
            not Path(value).is_absolute() and len(Path(value).parts) == 1 and
            Path(value).name == value and '/' not in value and '\\' not in value,
            label + ' must be a safe direct filename')
    return value


def timestamp(value, label):
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError(label + ' is malformed') from exc
    require(parsed.tzinfo is not None and parsed.utcoffset() is not None,
            label + ' must include a timezone')
    return parsed.astimezone(dt.timezone.utc)


def load_evaluator(source_dir):
    evaluator_path = Path(source_dir) / 'check_lvms_io_observation.py'
    helper_path = Path(source_dir) / 'lvms_data_probe.py'
    local_dir = Path(__file__).resolve().parent
    if not evaluator_path.is_file() and (local_dir.parent / evaluator_path.name).is_file():
        evaluator_path = local_dir.parent / evaluator_path.name
        helper_path = local_dir.parent / helper_path.name
    evaluator_raw = read_source(evaluator_path, 'Bound observation evaluator')
    helper_raw = read_source(helper_path, 'Bound observation helper')
    prior = list(sys.path)
    sys.path.insert(0, str(evaluator_path.parent))
    try:
        spec = importlib.util.spec_from_file_location('lvms_terminal_bound_evaluator', evaluator_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = prior
    return module.evaluate, evaluator_raw, helper_raw, evaluator_path, helper_path


def validate_terminal(raw, contract, run):
    require(raw.endswith(b'\n'), 'Original terminal observer file is torn')
    try:
        events = [json.loads(line) for line in raw.splitlines()]
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError('Original terminal observer framing is malformed') from exc
    require(events and all(isinstance(row, dict) for row in events),
            'Original terminal observer must contain JSON object frames')
    starts = [row for row in events if row.get('kind') == 'start']
    finishes = [row for row in events if row.get('kind') == 'finish']
    require(len(starts) == 1 and len(finishes) == 1 and events[0] == starts[0] and
            events[-1] == finishes[0], 'Original observer needs one natural terminal finish frame')
    header, footer = starts[0], finishes[0]
    require(contract.get('run_id') == run and contract.get('duration_seconds') == 10800 and
            contract.get('interval_seconds') == 1 and contract.get('sequence_offset') == 0 and
            header.get('schema') == 'lvms-io-observation-v1' and header.get('run_id') == run and
            header.get('duration_seconds') == 10800 and header.get('interval_seconds') == 1 and
            header.get('sequence_offset') == 0 and header.get('expected_slots') == 10800 and
            footer.get('run_id') == run and footer.get('natural_completion') is True and
            footer.get('expected_slots') == 10800 and
            isinstance(footer.get('elapsed_seconds'), (int, float)) and footer['elapsed_seconds'] >= 10800,
            'Original observer did not record the full natural 10,800-second terminal window')
    started = timestamp(header.get('started_at'), 'Original observer start time')
    finished = timestamp(footer.get('finished_at'), 'Original observer finish time')
    require(finished - started >= dt.timedelta(seconds=10800),
            'Original natural observation timestamps do not span 10,800 seconds')
    return {'started_at': started.isoformat(), 'finished_at': finished.isoformat(),
            'elapsed_seconds': footer['elapsed_seconds'], 'natural_completion': True}


def verify_baseline(base, source_dir):
    base, source_dir = Path(base), Path(source_dir)
    require(not base.is_symlink() and not source_dir.is_symlink(),
            'State/source directory must not be a symbolic link')
    plan_raw = read_private(base / 'plan.json', 'Plan')
    plan = read_json(plan_raw, 'Plan')
    run = plan.get('run')
    require(isinstance(run, str) and run, 'Plan run identifier is missing')
    plan_sha = sha(plan_raw)

    marker_raw = read_private(base / 'first-mutation.json', 'First-mutation marker')
    marker = read_json(marker_raw, 'First-mutation marker')
    require(marker.get('schema') == 'lvms-first-mutation-v1' and marker.get('run') == run and
            marker.get('plan_sha256') == plan_sha,
            'First-mutation marker does not bind the exact plan/run')
    marker_sha = sha(marker_raw)
    mutation_at = timestamp(marker.get('first_mutation_utc'), 'First-mutation timestamp')

    receipt_name = direct_name(marker.get('baseline_receipt_filename'), 'Baseline receipt filename')
    archive_name = direct_name(marker.get('baseline_archive_filename'), 'Baseline archive filename')
    receipt_raw = read_private(base / receipt_name, 'Baseline observer binding')
    archive_raw = read_private(base / archive_name, 'Saved 600-record read-only archive')
    receipt = read_json(receipt_raw, 'Baseline observer binding')
    contract_raw = read_private(base / 'primary-observation-contract.json', 'Original observation contract')
    contract = read_json(contract_raw, 'Original observation contract')
    observation_raw, observation_identity = read_private_with_identity(
        base / 'primary-observation.jsonl', 'Original full observation')
    launch_raw = read_private(base / 'primary-observation-launch.json', 'Original observer launch receipt')
    launch = read_json(launch_raw, 'Original observer launch receipt')

    require(sha(receipt_raw) == marker.get('baseline_receipt_sha256') and
            sha(archive_raw) == marker.get('baseline_archive_sha256') and
            sha(contract_raw) == marker.get('main_observation_contract_sha256'),
            'First-mutation marker does not bind the saved baseline/contract bytes')
    require(receipt.get('schema') == 'lvms-baseline-observer-binding-v1' and
            receipt.get('run_id') == run and receipt.get('contract_sha256') ==
                canonical_sha(contract) and marker.get('baseline_observed_utc') == receipt.get('observed_at'),
            'Baseline receipt schema/run/contract/time differs from the first-mutation marker')
    require(contract.get('run_id') == run and contract.get('duration_seconds') == 10800 and
            contract.get('interval_seconds') == 1 and contract.get('timeout_seconds') == 5 and
            contract.get('max_in_flight') == 6 and contract.get('sequence_offset') == 0,
            'Saved baseline contract differs from the original schedule')
    baseline_at = timestamp(receipt.get('observed_at'), 'Baseline receipt timestamp')
    start_at = timestamp(json.loads(observation_raw.splitlines()[0]).get('started_at'),
                         'Original observer start timestamp')
    require(start_at <= baseline_at <= mutation_at,
            'Baseline receipt and first-mutation timestamps are out of order')

    process = receipt.get('process')
    launch_process = launch.get('process')
    require(isinstance(process, dict) and process == launch_process,
            'Baseline receipt process differs from original launch.process')
    require(process.get('evidence_identity') == observation_identity,
            'Original observation file device/inode differs from the baseline process binding')
    try:
        header = json.loads(observation_raw.splitlines()[0])
    except (IndexError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError('Original observation header is malformed') from exc
    header_process = header.get('process', {})
    for key in ('pid', 'proc_start_ticks', 'boot_id', 'cmdline_sha256'):
        require(header_process.get(key) == process.get(key),
                'Observer header and launch/receipt process identity differ: ' + key)
    source_hashes = contract.get('source_files_sha256', {})
    require(set(source_hashes) == {'lvms_io_observer.py', 'lvms_data_probe.py'} and
            process.get('source_files_sha256') == source_hashes and
            header.get('source_files_sha256') == source_hashes and
            header.get('source_sha256') == contract.get('observer_source_sha256') ==
                source_hashes.get('lvms_io_observer.py'),
            'Observer/dependency hashes differ across contract, launch and header')
    for name, expected in source_hashes.items():
        require(sha(read_source(source_dir / name, 'Original observer source ' + name)) == expected,
                'Original observer source changed: ' + name)
    gate_hashes = receipt.get('gate_sources_sha256', {})
    gate_names = {'lvms_observer_binding.py', 'check_lvms_io_observation.py', 'lvms_data_probe.py'}
    require(set(gate_hashes) == gate_names, 'Baseline receipt evaluator source-hash set is incomplete')
    for name in gate_names:
        require(sha(read_source(source_dir / name, 'Baseline evaluator source ' + name)) == gate_hashes[name],
                'Baseline evaluator source changed: ' + name)
    evaluate, evaluator_raw, helper_raw, evaluator_path, helper_path = load_evaluator(source_dir)
    require(sha(evaluator_raw) == gate_hashes['check_lvms_io_observation.py'] and
            sha(helper_raw) == gate_hashes['lvms_data_probe.py'],
            'Loaded baseline evaluator/helpers differ from the original source binding')

    command = launch.get('command')
    require(isinstance(command, list) and len(command) >= 3 and
            command[1:3] == ['-u', str(source_dir / 'lvms_io_observer.py')],
            'Original observer launch command is not the bound direct script')
    tokens = command[3:]
    require(len(tokens) % 2 == 0, 'Original observer launch options are malformed')
    options = dict(zip(tokens[::2], tokens[1::2]))
    expected_flags = {'--url', '--run-id', '--output', '--duration', '--interval', '--timeout',
                      '--max-in-flight', '--sequence-offset'}
    require(set(options) == expected_flags and len(options) == len(tokens) // 2 and
            options['--run-id'] == run and options['--output'] == str(base / 'primary-observation.jsonl') and
            options['--duration'] == '10800' and options['--interval'] == '1' and
            options['--timeout'] == '5' and options['--max-in-flight'] == '6' and
            options['--sequence-offset'] == '0' and options['--url'] == header.get('url'),
            'Original launch command differs from the saved contract/header')
    cmdline = b'\0'.join(part.encode() for part in command) + b'\0'
    require(sha(cmdline) == process.get('cmdline_sha256'),
            'Original launch command bytes differ from saved process binding')

    prefix_bytes = receipt.get('observation_prefix_bytes')
    require(type(prefix_bytes) is int and 0 < prefix_bytes <= len(observation_raw),
            'Baseline receipt prefix length is invalid')
    baseline_prefix = observation_raw[:prefix_bytes]
    require(baseline_prefix.endswith(b'\n') and
            sha(baseline_prefix) == receipt.get('observation_prefix_sha256') and
            observation_raw.startswith(baseline_prefix),
            'Exact receipt-bound baseline prefix is not preserved in the original full JSONL')
    require(sha(archive_raw) == receipt.get('archive_sha256'),
            'Saved baseline archive differs from observer receipt hash')

    marker_bytes = marker.get('main_observation_prefix_bytes')
    require(type(marker_bytes) is int and prefix_bytes <= marker_bytes <= len(observation_raw),
            'First-mutation observation prefix length is invalid')
    marker_prefix = observation_raw[:marker_bytes]
    require(marker_prefix.endswith(b'\n') and
            sha(marker_prefix) == marker.get('main_observation_prefix_sha256'),
            'Exact first-mutation observation prefix hash differs')
    baseline_eval = evaluate(contract, baseline_prefix, archive_raw, baseline_slots=600)
    require(baseline_eval == receipt.get('baseline') and baseline_eval.get('assessment') == 'Observed',
            'Exact saved first-600 observation prefix/archive does not reproduce its bound baseline receipt')
    marker_eval = evaluate(contract, marker_prefix, archive_raw, baseline_slots=600)
    require(marker_eval.get('assessment') == 'Observed',
            'First-mutation prefix no longer reproduces an observed first-600 baseline')

    terminal = validate_terminal(observation_raw, contract, run)
    finish_at = timestamp(terminal['finished_at'], 'Natural finish timestamp')
    require(mutation_at <= finish_at,
            'First-mutation marker occurs after the original observation finish')
    launch_at = timestamp(launch.get('at'), 'Observer launch receipt timestamp')
    require(start_at <= launch_at <= baseline_at,
            'Original observer launch/baseline timestamps are out of order')

    boot_records = {}
    for index in (1, 2):
        intent_name = f'added-master-{index}-boot-intent.json'
        booted_name = f'added-master-{index}-booted.json'
        intent_raw = read_private(base / intent_name, f'Master-{index} boot intent')
        booted_raw = read_private(base / booted_name, f'Master-{index} boot receipt')
        intent = read_json(intent_raw, f'Master-{index} boot intent')
        booted = read_json(booted_raw, f'Master-{index} boot receipt')
        require(intent.get('run') == run and intent.get('index') == index and
                intent.get('plan_sha256') == plan_sha and
                intent.get('first_mutation_sha256') == marker_sha and intent.get('applied') is False and
                intent.get('observer_process') == process and
                booted.get('applied') is True and booted.get('booted_utc') and
                all(booted.get(key) == value for key, value in intent.items() if key != 'applied'),
                f'Master-{index} boot evidence does not bind the original marker/observer')
        intent_at = timestamp(intent.get('at'), f'Master-{index} boot intent timestamp')
        booted_at = timestamp(booted.get('booted_utc'), f'Master-{index} boot receipt timestamp')
        require(mutation_at <= intent_at <= booted_at <= finish_at,
                f'Master-{index} boot timestamps fall outside the original observation')
        boot_records[str(index)] = {'intent_filename': intent_name, 'intent_sha256': sha(intent_raw),
            'booted_filename': booted_name, 'booted_sha256': sha(booted_raw),
            'intent_at': intent_at.isoformat(), 'booted_at': booted_at.isoformat(),
            'marker_sha256': intent['first_mutation_sha256']}

    return {'schema': 'lvms-terminal-baseline-provenance-v1', 'run': run,
            'natural_finish': terminal, 'assessment_scope': 'Baseline provenance only; not a terminal case verdict',
            'baseline_receipt_filename': receipt_name, 'baseline_receipt_sha256': sha(receipt_raw),
            'baseline_archive_filename': archive_name, 'baseline_archive_sha256': sha(archive_raw),
            'baseline_prefix_bytes': prefix_bytes, 'baseline_prefix_sha256': sha(baseline_prefix),
            'first_mutation_sha256': marker_sha, 'first_mutation_prefix_bytes': marker_bytes,
            'first_mutation_prefix_sha256': sha(marker_prefix),
            'baseline_assessment': baseline_eval['assessment'],
            'baseline_source_sha256': gate_hashes,
            'observer_identity': {key: process[key] for key in
                ('pid', 'proc_start_ticks', 'boot_id', 'cmdline_sha256', 'evidence_identity')},
            'added_boots': boot_records}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--observer-source-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = verify_baseline(args.state_dir.resolve(), args.observer_source_dir.resolve())
    except (OSError, ValueError, KeyError, TypeError, IndexError, ImportError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'reason': str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
