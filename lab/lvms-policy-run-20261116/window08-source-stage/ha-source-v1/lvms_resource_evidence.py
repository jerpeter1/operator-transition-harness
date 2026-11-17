#!/usr/bin/env python3
"""Freeze and re-evaluate bounded, read-only host resource samples."""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys

SCHEMA = 'lvms01-resource-evidence-v1'
SAMPLE_SECONDS = 30
GAP_TOLERANCE_SECONDS = 45
FLOORS = {'host_available_mib': 4096.0, 'host_free_gib': 40.0, 'pool_free_gib': 40.0}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def stamp(value):
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(parsed.tzinfo is not None, 'Resource timestamps must include a timezone')
    return parsed.astimezone(dt.timezone.utc)


def observation_window(raw):
    events = [json.loads(line) for line in raw.splitlines() if line.strip()]
    starts = [e for e in events if e.get('kind') == 'start']
    finishes = [e for e in events if e.get('kind') == 'finish']
    require(len(starts) == len(finishes) == 1 and events[0] == starts[0] and events[-1] == finishes[0],
            'Original observation must contain one first start and one final finish frame')
    header, footer = starts[0], finishes[0]
    require(header.get('duration_seconds') == 10800 and
            header.get('expected_slots') == footer.get('expected_slots') == 10800 and
            header.get('run_id') and header.get('run_id') == footer.get('run_id') and
            footer.get('natural_completion') is True,
            'Resource evidence requires the same naturally completed original 10,800-slot run')
    start = stamp(header['started_at']); finish = stamp(footer['finished_at'])
    require((finish - start).total_seconds() >= 10800 and footer.get('elapsed_seconds', 0) >= 10800,
            'Original observation did not finish its natural 10,800-second window')
    return start, finish


def launch_proof(launch_raw, observation_raw):
    launch = json.loads(launch_raw)
    start, finish = observation_window(observation_raw)
    source_hash = source_hash_from_launch(launch)
    sampler_start = stamp(launch['started_utc'])
    require(stamp(launch['original_io_started_utc']) == start and sampler_start <= finish,
            'Sampler launch is not bound to the original observation start/window')
    pid = launch.get('pid'); ticks = launch.get('proc_start_ticks')
    if isinstance(ticks, int) and not isinstance(ticks, bool) and ticks > 0:
        ticks = str(ticks)
    require(isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and
            isinstance(ticks, str) and re.fullmatch(r'[1-9][0-9]*', ticks),
            'Sampler launch does not bind a positive PID and process start ticks')
    reported_gap = launch.get('continuous_resource_sampling_gap_seconds')
    actual_gap = max(0.0, (sampler_start - start).total_seconds())
    require(_number(reported_gap) and abs(reported_gap - actual_gap) <= 0.01,
            'Sampler launch reported gap differs from its start time and original observation')
    return {'sampler_source_sha256': source_hash, 'sampler_started_utc': sampler_start.isoformat(),
            'sampler_pid': pid, 'sampler_proc_start_ticks': ticks,
            'sampler_reported_gap_seconds': round(float(reported_gap), 6)}


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def summarize(snapshot_raw, observation_raw, host_boot_id, pool_uuid, mountpoint,
              expected_guests=()):
    require(host_boot_id and pool_uuid and mountpoint, 'Expected host boot, pool UUID and mountpoint are required')
    start, finish = observation_window(observation_raw)
    rows = []
    unknown_lines = 0
    for line in snapshot_raw.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            unknown_lines += 1
            continue
        if not isinstance(row, dict) or row.get('kind') != 'sample':
            unknown_lines += 1
            continue
        try:
            observed = stamp(row['observed_utc'])
        except (KeyError, TypeError, ValueError):
            unknown_lines += 1
            continue
        rows.append((observed, row))
    pre_observation = sum(when < start for when, _ in rows)
    post_observation = sum(when > finish for when, _ in rows)
    rows.sort(key=lambda item: item[0])
    inside = [(when, row) for when, row in rows if start <= when <= finish]
    unique = []
    for item in inside:
        if unique and item[0] == unique[-1][0]:
            unknown_lines += 1
            continue
        unique.append(item)
    rows = unique
    out_of_window = pre_observation + post_observation
    require(rows, 'No resource samples fall inside the original natural observation window')

    timestamps = [when for when, _ in rows]
    intervals = [(b - a).total_seconds() for a, b in zip(timestamps, timestamps[1:])]
    leading = (timestamps[0] - start).total_seconds()
    trailing = (finish - timestamps[-1]).total_seconds()
    internal_gaps = [gap for gap in intervals if gap > GAP_TOLERANCE_SECONDS]
    ranges = {}
    floor_breaches = {name: 0 for name in FLOORS}
    unknown_samples = unknown_lines
    identity_unknown = 0
    flag_mismatches = 0
    oom_breaches = 0
    floor_flag_breaches = 0
    oom_current = []; oom_delta = []; collection = []
    guest_values = {name: {'available_mib': [], 'total_mib': [], 'oom_kill_current_boot': [],
                           'psi_available_true_samples': 0, 'unknown_samples': 0, 'boot_ids': set()}
                    for name in expected_guests}
    for _, row in rows:
        known = True
        for field in FLOORS:
            value = row.get(field)
            if not _number(value):
                known = False
                continue
            ranges.setdefault(field, []).append(float(value))
            if value < FLOORS[field]:
                floor_breaches[field] += 1
        current = row.get('host_oom_kill_current_boot')
        delta = row.get('host_oom_kill_delta_since_sampling_start')
        if isinstance(current, int) and not isinstance(current, bool) and current >= 0:
            oom_current.append(current)
        else:
            known = False
        if isinstance(delta, int) and not isinstance(delta, bool) and delta >= 0:
            oom_delta.append(delta)
        else:
            known = False
        duration = row.get('collection_seconds')
        if _number(duration):
            collection.append(float(duration))
        else:
            known = False
        mounts = row.get('mount')
        mounted = isinstance(mounts, list) and any(
            isinstance(m, dict) and m.get('uuid') == pool_uuid and m.get('fstype') == 'xfs' and
            m.get('target') == mountpoint for m in mounts)
        if row.get('host_boot_id') != host_boot_id or row.get('pool_identity_verified') is not True or not mounted:
            identity_unknown += 1
            known = False
        guests = row.get('guests')
        if not isinstance(guests, dict):
            for values in guest_values.values():
                values['unknown_samples'] += 1
        else:
            for name, values in guest_values.items():
                guest = guests.get(name)
                valid_guest = (isinstance(guest, dict) and guest.get('exit') == 0 and
                    guest.get('hostname') == name and isinstance(guest.get('boot_id'), str) and
                    bool(guest.get('boot_id')) and _number(guest.get('available_mib')) and
                    _number(guest.get('total_mib')) and guest['available_mib'] <= guest['total_mib'] and
                    isinstance(guest.get('oom_kill_current_boot'), int) and
                    not isinstance(guest.get('oom_kill_current_boot'), bool) and
                    guest.get('oom_kill_current_boot') >= 0 and isinstance(guest.get('psi_available'), bool))
                if not valid_guest:
                    values['unknown_samples'] += 1
                    continue
                values['available_mib'].append(float(guest['available_mib']))
                values['total_mib'].append(float(guest['total_mib']))
                values['oom_kill_current_boot'].append(guest['oom_kill_current_boot'])
                values['boot_ids'].add(guest['boot_id'])
                values['psi_available_true_samples'] += int(guest['psi_available'])
        metric_floor_breach = any(_number(row.get(field)) and row[field] < threshold
                                  for field, threshold in FLOORS.items())
        oom_breach = isinstance(delta, int) and not isinstance(delta, bool) and delta > 0
        oom_breaches += int(oom_breach)
        computed_breach = metric_floor_breach or oom_breach
        floor_flag_breaches += int(computed_breach)
        if not isinstance(row.get('host_floor_breached'), bool):
            known = False
        elif all(_number(row.get(field)) for field in FLOORS) and isinstance(delta, int) and \
                not isinstance(delta, bool) and row['host_floor_breached'] != computed_breach:
            flag_mismatches += 1
            known = False
        if not known:
            unknown_samples += 1
    for field, values in ranges.items():
        ranges[field] = {'min': min(values), 'max': max(values), 'samples': len(values)}
    guest_summary = {}
    for name, values in guest_values.items():
        guest_summary[name] = {'coverage': 'Full' if values['unknown_samples'] == 0 and
                len(values['available_mib']) == len(rows) else 'Partial',
            'valid_samples': len(values['available_mib']),
            'unknown_samples': values['unknown_samples'],
            'available_mib_range': ([min(values['available_mib']), max(values['available_mib'])]
                                     if values['available_mib'] else None),
            'total_mib_range': ([min(values['total_mib']), max(values['total_mib'])]
                                 if values['total_mib'] else None),
            'oom_kill_current_boot_range': ([min(values['oom_kill_current_boot']),
                max(values['oom_kill_current_boot'])] if values['oom_kill_current_boot'] else None),
            'oom_kill_observed': (len(values['oom_kill_current_boot']) > 1 and
                max(values['oom_kill_current_boot']) > min(values['oom_kill_current_boot'])),
            'psi_available_true_samples': values['psi_available_true_samples'],
            'boot_ids': sorted(values['boot_ids'])}
    has_oom = bool(any(v > 0 for v in oom_delta) or
                    (len(oom_current) > 1 and max(oom_current) > min(oom_current)))
    coverage_partial = (leading > GAP_TOLERANCE_SECONDS or trailing > GAP_TOLERANCE_SECONDS or
                        bool(internal_gaps) or unknown_samples > 0)
    floor_unknown = any(ranges.get(k, {}).get('samples', 0) < len(rows) for k in FLOORS)
    floor_status = 'Breached' if any(floor_breaches.values()) or oom_breaches else \
        ('Unknown' if floor_unknown or len(oom_delta) < len(rows) else 'Clear')
    oom_complete = len(oom_current) == len(rows) and len(oom_delta) == len(rows)
    return {'schema': SCHEMA, 'coverage': 'Partial' if coverage_partial else 'Full',
        'window_start_utc': start.isoformat(), 'window_finish_utc': finish.isoformat(),
        'expected_sample_seconds': SAMPLE_SECONDS, 'gap_tolerance_seconds': GAP_TOLERANCE_SECONDS,
        'sample_count': len(rows), 'unknown_sample_count': unknown_samples,
        'host_unknown_sample_count': unknown_samples,
        'out_of_window_sample_count': out_of_window,
        'pre_observation_sample_count': pre_observation,
        'post_observation_sample_count': post_observation,
        'first_sample_utc': timestamps[0].isoformat(), 'last_sample_utc': timestamps[-1].isoformat(),
        'leading_gap_seconds': round(leading, 3), 'trailing_gap_seconds': round(trailing, 3),
        'maximum_internal_gap_seconds': round(max(intervals, default=0), 3),
        'internal_gap_count': len(internal_gaps), 'metric_ranges': ranges,
        'host_floor_thresholds': FLOORS, 'host_floor_breaches': floor_breaches,
        'host_floor_breached_samples': floor_flag_breaches,
        'host_oom_breach_samples': oom_breaches,
        'host_floor_status': floor_status, 'host_oom_status': 'Observed' if has_oom else
            ('None observed' if oom_complete else 'Unknown'),
        'host_oom_current_boot_range': ([min(oom_current), max(oom_current)] if oom_current else None),
        'host_oom_delta_max': max(oom_delta) if oom_delta else None,
        'pool_identity_unknown_samples': identity_unknown,
        'sampler_floor_flag_mismatches': flag_mismatches,
        'guest_unknown_sample_count': sum(v['unknown_samples'] for v in guest_values.values()),
        'guest_resources': guest_summary,
        'collection_seconds_range': ([min(collection), max(collection)] if collection else None),
        'limitations': ['Resource coverage describes sampled evidence only; no availability or convergence SLA is asserted.']}


def source_hash_from_launch(launch):
    value = launch.get('source_sha256', launch.get('sampler_source_sha256'))
    require(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value),
            'Sampler launch receipt must bind a lowercase source SHA-256')
    return value


def require_samples_after_launch(recomputed, launch_fields):
    require(stamp(recomputed['first_sample_utc']) >= stamp(launch_fields['sampler_started_utc']),
            'Resource samples predate the bound sampler launch; do not backfill the coverage gap')
    return recomputed


def validate_snapshot_launch_times(snapshot_raw, launch_fields):
    sampler_start = stamp(launch_fields['sampler_started_utc'])
    for line in snapshot_raw.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(row, dict) and row.get('kind') == 'sample':
            try:
                observed = stamp(row['observed_utc'])
            except (KeyError, TypeError, ValueError):
                continue
            require(observed >= sampler_start, 'Resource samples predate the actual sampler launch')
    return True


def make_bundle(snapshot_raw, launch_raw, observation_raw, source_hash, host_boot_id, pool_uuid,
                mountpoint, snapshot_filename, launch_filename, expected_guests=()):
    launch_fields = launch_proof(launch_raw, observation_raw)
    validate_snapshot_launch_times(snapshot_raw, launch_fields)
    require(launch_fields['sampler_source_sha256'] == source_hash,
            'Sampler source hash differs from its launch receipt')
    recomputed = require_samples_after_launch(summarize(snapshot_raw, observation_raw, host_boot_id,
        pool_uuid, mountpoint, expected_guests), launch_fields)
    return {'schema': SCHEMA, 'snapshot_filename': snapshot_filename,
        'snapshot_sha256': sha(snapshot_raw), 'sampler_launch_filename': launch_filename,
        'sampler_launch_sha256': sha(launch_raw), 'sampler_source_sha256': source_hash,
        'primary_observation_sha256': sha(observation_raw), 'expected_host_boot_id': host_boot_id,
        'expected_pool_uuid': pool_uuid, 'expected_mountpoint': mountpoint,
        'expected_guests': sorted(expected_guests),
        **launch_fields,
        'recomputed': recomputed}


def verify_bundle(summary_raw, snapshot_raw, launch_raw, observation_raw, host_boot_id,
                  pool_uuid, mountpoint, expected_guests=()):
    saved = json.loads(summary_raw)
    require(saved.get('schema') == SCHEMA and saved.get('expected_host_boot_id') == host_boot_id and
            saved.get('expected_pool_uuid') == pool_uuid and saved.get('expected_mountpoint') == mountpoint and
            saved.get('expected_guests') == sorted(expected_guests) and
            saved.get('snapshot_sha256') == sha(snapshot_raw) and
            saved.get('sampler_launch_sha256') == sha(launch_raw) and
            saved.get('primary_observation_sha256') == sha(observation_raw),
            'Resource summary does not bind the immutable sample, launch, observation, and pool context')
    launch_fields = launch_proof(launch_raw, observation_raw)
    validate_snapshot_launch_times(snapshot_raw, launch_fields)
    source_hash = launch_fields['sampler_source_sha256']
    require(all(saved.get(k) == v for k, v in launch_fields.items()),
            'Resource summary sampler source binding differs from launch receipt')
    recomputed = require_samples_after_launch(summarize(snapshot_raw, observation_raw, host_boot_id,
        pool_uuid, mountpoint, expected_guests), launch_fields)
    require(saved.get('recomputed') == recomputed,
            'Resource summary differs from recomputation from raw samples')
    return {'summary_sha256': sha(summary_raw), 'snapshot_filename': saved['snapshot_filename'],
        'snapshot_sha256': saved['snapshot_sha256'], 'sampler_launch_filename': saved['sampler_launch_filename'],
        'sampler_launch_sha256': saved['sampler_launch_sha256'],
        'sampler_source_sha256': source_hash, 'primary_observation_sha256': saved['primary_observation_sha256'],
        'sampler_started_utc': saved['sampler_started_utc'], 'sampler_pid': saved['sampler_pid'],
        'sampler_proc_start_ticks': saved['sampler_proc_start_ticks'],
        'sampler_reported_gap_seconds': saved['sampler_reported_gap_seconds'],
        'expected_host_boot_id': saved['expected_host_boot_id'],
        'expected_pool_uuid': saved['expected_pool_uuid'], 'expected_mountpoint': saved['expected_mountpoint'],
        'expected_guests': saved['expected_guests'],
        'coverage': recomputed['coverage'], 'host_floor_status': recomputed['host_floor_status'],
        'host_oom_status': recomputed['host_oom_status'], 'recomputed': recomputed}


def _direct(base, name):
    p = Path(name)
    require(not p.is_absolute() and len(p.parts) == 1 and p.name not in ('', '.', '..'),
            'Evidence filenames must be direct regular paths')
    target = base / p
    require(target.parent.resolve() == base.resolve() and not target.is_symlink(),
            'Evidence path escapes state directory or is a symlink')
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--sampler-jsonl', required=True)
    parser.add_argument('--sampler-launch', required=True)
    parser.add_argument('--primary-observation', default='primary-observation.jsonl')
    parser.add_argument('--host-boot-id', required=True)
    parser.add_argument('--pool-uuid', required=True)
    parser.add_argument('--mountpoint', required=True)
    parser.add_argument('--guest-name', action='append', required=True)
    parser.add_argument('--snapshot-name', default='lvms01-resource-samples.jsonl')
    parser.add_argument('--summary-name', default='lvms01-resource-summary.json')
    args = parser.parse_args(argv)
    base = args.state_dir.resolve(); os.umask(0o077)
    source = _direct(base, args.sampler_jsonl); launch_path = _direct(base, args.sampler_launch)
    observation_path = _direct(base, args.primary_observation)
    snapshot_path = _direct(base, args.snapshot_name); summary_path = _direct(base, args.summary_name)
    for target in (snapshot_path, summary_path):
        require(not os.path.lexists(target), 'Resource evidence target already exists; preserve it and do not overwrite')
    snapshot_raw = source.read_bytes(); launch_raw = launch_path.read_bytes(); observation_raw = observation_path.read_bytes()
    launch = json.loads(launch_raw); source_hash = source_hash_from_launch(launch)
    bundle = make_bundle(snapshot_raw, launch_raw, observation_raw, source_hash, args.host_boot_id,
                         args.pool_uuid, args.mountpoint, snapshot_path.name, launch_path.name,
                         args.guest_name)
    for target, raw in ((snapshot_path, snapshot_raw),
                        (summary_path, json.dumps(bundle, sort_keys=True, separators=(',', ':')).encode() + b'\n')):
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    print(json.dumps({'coverage': bundle['recomputed']['coverage'], 'summary': summary_path.name,
                      'snapshot': snapshot_path.name, 'snapshot_sha256': bundle['snapshot_sha256']}))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'reason': str(exc)}), file=sys.stderr)
        raise SystemExit(2)
