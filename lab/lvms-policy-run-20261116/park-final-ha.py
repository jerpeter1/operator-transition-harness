#!/usr/bin/env python3
"""Preview or gracefully power off only the retained three-node LVMS HA guests.

This controller never stops the host, destroys a guest, hashes disk contents,
or changes storage mounts. Apply requires the exact saved preview and preserves
an exclusive intent if shutdown or final capture is interrupted.
"""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

import lvms_park_setup as park
import lvms_primary_final_audit as final_audit


OLD_DOMAINS = tuple('ostest_master_' + str(i) for i in range(3))
DOMAINS = tuple('gobase_master_' + str(i) for i in range(3)) + OLD_DOMAINS
CASE_NAMES = ('LVMS01', 'LVMS02', 'LVMS03')
RESULT_RE = re.compile(r'([A-Z0-9]+)=([^:=]+):([0-9a-f]{64})\Z')
HARD_DEADLINE = dt.datetime(2026, 11, 17, 1, 47, 56, tzinfo=dt.timezone.utc)
SHUTDOWN_BUDGET_SECONDS = 120
DEADLINE_RESERVE_SECONDS = 15
ACTIVE_PROCESS_MARKERS = ('lvms_added_probes.py', 'lvms_negative_case.py',
                          'lvms_primary_final_audit.py', 'lvms_primary_observation.py')
INTENT_NAME = 'lvms-final-ha-stop-intent.json'
RESULT_NAME = 'lvms-final-ha-stop-result.json'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical_sha(value):
    return sha(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())


def parse_case_result(value):
    match = RESULT_RE.fullmatch(value)
    require(match is not None, '--case-result must be CASE=direct-filename:sha256')
    case, filename, expected_sha = match.groups()
    require(case in CASE_NAMES, 'Case result label must be LVMS01, LVMS02, or LVMS03')
    return {'case': case, 'filename': park.safe_direct_filename(filename, 'Case result filename'),
            'sha256': expected_sha}


def validate_case_results(base, values, run):
    parsed = [parse_case_result(value) for value in values]
    require({item['case'] for item in parsed} == set(CASE_NAMES) and len(parsed) == len(CASE_NAMES),
            'Pin one explicit completed or blocked result filename for each LVMS case')
    out = {}
    for item in parsed:
        raw = park.read_plain_bytes(base / item['filename'], item['case'] + ' result')
        require(sha(raw) == item['sha256'], item['case'] + ' result digest differs from supplied pin')
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(item['case'] + ' result must be JSON') from exc
        require(isinstance(value, dict), item['case'] + ' result must be a JSON object')
        if value.get('run') is not None:
            require(value['run'] == run, item['case'] + ' result belongs to another run')
        status = value.get('assessment', value.get('status'))
        out[item['case']] = {'filename': item['filename'], 'sha256': item['sha256'],
                             'reported_status': status}
    return out


def validate_primary_terminal(base, plan, archive_name):
    archive_name = park.safe_direct_filename(archive_name, 'Full primary archive')
    contract = park.read_json(base / 'primary-observation-contract.json', 'Original observation contract')
    observation = park.read_plain_bytes(base / 'primary-observation.jsonl', 'Original observation')
    archive = park.read_plain_bytes(base / archive_name, 'Full original read-only archive')
    duration = contract.get('duration_seconds')
    interval = contract.get('interval_seconds')
    require(contract.get('run_id') == plan['run'] and duration == 10800 and interval == 1 and
            contract.get('sequence_offset') == 0,
            'Original observation contract is not the retained natural 10,800-second run')
    try:
        events = [json.loads(line) for line in observation.decode('utf-8').splitlines() if line]
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError('Original observation framing is malformed') from exc
    starts = [row for row in events if isinstance(row, dict) and row.get('kind') == 'start']
    finishes = [row for row in events if isinstance(row, dict) and row.get('kind') == 'finish']
    require(len(starts) == 1 and len(finishes) == 1 and events[0] == starts[0] and events[-1] == finishes[0],
            'Original observation must have one ordered start and terminal finish frame')
    start, finish = starts[0], finishes[0]
    expected_slots = math.ceil(duration / interval)
    require(start.get('schema') == 'lvms-io-observation-v1' and
            start.get('run_id') == plan['run'] and start.get('duration_seconds') == duration and
            start.get('interval_seconds') == interval and start.get('sequence_offset') == 0 and
            start.get('expected_slots') == expected_slots and
            isinstance(start.get('source_sha256'), str) and
            re.fullmatch(r'[0-9a-f]{64}', start['source_sha256']) is not None and
            start.get('source_sha256') == contract.get('observer_source_sha256') and
            finish.get('run_id') == plan['run'] and finish.get('natural_completion') is True and
            finish.get('expected_slots') == expected_slots and
            isinstance(finish.get('elapsed_seconds'), (int, float)) and
            finish['elapsed_seconds'] >= duration,
            'Original observation does not prove a full natural terminal window')
    try:
        started = dt.datetime.fromisoformat(start['started_at'].replace('Z', '+00:00'))
        finished = dt.datetime.fromisoformat(finish['finished_at'].replace('Z', '+00:00'))
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise ValueError('Original observation start/finish timestamps are malformed') from exc
    require(started.tzinfo is not None and finished.tzinfo is not None and
            started.utcoffset() is not None and finished.utcoffset() is not None and
            finished.astimezone(dt.timezone.utc) - started.astimezone(dt.timezone.utc) >=
                dt.timedelta(seconds=duration),
            'Original natural observation did not span its full 10,800 seconds')
    binding_path = base / Path(archive_name).with_suffix('.binding.json')
    binding = park.read_json(binding_path, 'Full archive reader binding')
    require(binding.get('archive_sha256') == sha(archive) and
            binding.get('readonly_mount', {}).get('readonly') is True and
            binding.get('readonly_mount', {}).get('uid', 0) > 0 and binding.get('pod_uid'),
            'Full primary archive is not bound to the actual independent read-only reader')
    return {'archive_filename': archive_name, 'archive_sha256': sha(archive),
            'archive_binding_sha256': sha(park.read_plain_bytes(binding_path, 'Archive binding')),
            'observation_sha256': sha(observation), 'natural_finish_verified': True,
            'duration_seconds': duration, 'timing_verdict': 'Not graded'}


def final_audit_status(base, plan, archive_name):
    path = base / 'lvms01-assessment.json'
    if not os.path.lexists(path):
        return {'valid': False, 'limitation': 'LVMS-01 final audit receipt is absent'}
    try:
        rechecked = final_audit.validate_saved_assessment(base, plan, archive_name)
        return {'valid': True, 'assessment_sha256': rechecked['assessment_sha256']}
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as exc:
        limitation = {'valid': False, 'limitation': 'LVMS-01 final audit did not revalidate: ' + str(exc)}
        try:
            limitation['assessment_sha256'] = sha(park.read_plain_bytes(path, 'LVMS-01 final audit receipt'))
        except (OSError, ValueError):
            pass
        return limitation


def require_no_active_case_processes(output, own_pid=None):
    active = []
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        fields = stripped.split(None, 1)
        if len(fields) != 2:
            continue
        try:
            pid = int(fields[0])
        except ValueError:
            continue
        if own_pid is not None and pid == own_pid:
            continue
        if any(marker in fields[1] for marker in ACTIVE_PROCESS_MARKERS):
            active.append({'pid': pid, 'command': fields[1]})
    require(not active, 'Active named LVMS case process remains; refusing guest shutdown')
    return active


def require_shutdown_window(now, hard_deadline=HARD_DEADLINE):
    now = now.astimezone(dt.timezone.utc)
    require(now + dt.timedelta(seconds=SHUTDOWN_BUDGET_SECONDS + DEADLINE_RESERVE_SECONDS) < hard_deadline,
            'Full bounded clean-shutdown budget does not fit before the fixed host stop deadline')
    return (hard_deadline - now).total_seconds()


def command(args, timeout=10):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    require(result.returncode == 0, 'Host inspection/shutdown command failed: ' + args[0])
    return result.stdout


def json_command(args, timeout=10):
    try:
        return json.loads(command(args, timeout))
    except json.JSONDecodeError as exc:
        raise ValueError('Host command returned malformed JSON: ' + args[0]) from exc


def read_host_mount(path):
    rows = json_command(['sudo', 'findmnt', '--json', '--mountpoint', path,
                         '--output', 'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])['filesystems']
    require(len(rows) == 1 and rows[0].get('target') == path,
            'Expected unique host mount is absent: ' + path)
    return rows[0]


def stat_file_metadata(paths):
    require(all(isinstance(path, str) and Path(path).is_absolute() for path in paths),
            'Domain XML contains a non-absolute backing path')
    source = ("import json,os,stat,sys; paths=json.loads(sys.argv[1]); "+
              "print(json.dumps([dict(path=p,realpath=os.path.realpath(p),inode=(s:=os.lstat(p)).st_ino,"+
              "device=s.st_dev,size=s.st_size,mode=stat.S_IMODE(s.st_mode),mtime_ns=s.st_mtime_ns,"+
              "ctime_ns=s.st_ctime_ns,regular_file=stat.S_ISREG(s.st_mode),symlink=stat.S_ISLNK(s.st_mode)) " +
              "for p in paths]))")
    rows = json_command(['sudo', 'python3', '-c', source, json.dumps(sorted(set(paths)))], timeout=15)
    require(isinstance(rows, list) and len(rows) == len(set(paths)) and
            all(row.get('regular_file') is True and row.get('symlink') is False and
                row.get('inode', 0) > 0 for row in rows),
            'A retained domain backing is not a regular non-symlink file')
    return {row['path']: row for row in rows}


def validate_domain_inventory(actual_names):
    require(len(actual_names) == len(set(actual_names)) and set(actual_names) == set(DOMAINS),
            'Libvirt owner inventory must contain exactly the six retained domains')
    return True


def expected_uuids(base, plan):
    snapshot = park.read_json(base / park.SNAPSHOT_NAME, 'Initial six-domain park checkpoint')
    plan_sha = sha(park.read_plain_bytes(base / 'plan.json', 'Plan'))
    require(snapshot.get('schema') == 'lvms-setup-parked-snapshot-v1' and
            snapshot.get('run') == plan['run'] and snapshot.get('plan_sha256') == plan_sha and
            snapshot.get('all_guests_off') is True,
            'Initial checkpoint does not bind this exact six-domain run/plan')
    prior = snapshot.get('inactive_domains', {})
    require(set(prior) == set(DOMAINS), 'Initial checkpoint does not cover exactly the six retained domains')
    expected = {node['name']: node['uuid'].lower() for node in plan['nodes']}
    expected.update({name: str(prior[name].get('uuid', '')).lower() for name in OLD_DOMAINS})
    require(all(re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', value)
                for value in expected.values()), 'Retained domain UUID inventory is malformed')
    return expected


def inspect_host(base, plan, expected, expected_states=None):
    listed = command(['sudo', 'virsh', 'list', '--all', '--name']).splitlines()
    actual_names = [name.strip() for name in listed if name.strip()]
    validate_domain_inventory(actual_names)
    domains = {}
    file_paths = set()
    checkpoint = park.read_json(base / park.SNAPSHOT_NAME, 'Initial six-domain park checkpoint')
    expected_nvram = {node['name']: node['nvram_path'] for node in plan['nodes']}
    expected_nvram.update({name: checkpoint['inactive_domains'][name]['nvram_path'] for name in OLD_DOMAINS})
    for name in DOMAINS:
        state = command(['sudo', 'virsh', 'domstate', name]).strip()
        info = command(['sudo', 'virsh', 'dominfo', name])
        autostart = re.search(r'^Autostart:\s*(\S+)\s*$', info, re.MULTILINE)
        require(autostart is not None and autostart.group(1) == 'disable',
                'Domain autostart must remain disabled: ' + name)
        domain_uuid = command(['sudo', 'virsh', 'domuuid', name]).strip().lower()
        require(domain_uuid == expected[name], 'Current domain UUID differs from retained binding: ' + name)
        require(name in OLD_DOMAINS and state == 'shut off' or
                name in DOMAINS[:3] and state in ('running', 'shut off'),
                'Unexpected domain power state: ' + name)
        if expected_states is not None:
            require(state == expected_states[name], 'Domain power state changed after saved preview: ' + name)
        xml_views = {}
        disk_views = {}
        for view, suffix in (('live', []), ('inactive', ['--inactive'])):
            raw_xml = command(['sudo', 'virsh', 'dumpxml', name] + suffix)
            try:
                root = ET.fromstring(raw_xml)
            except ET.ParseError as exc:
                raise ValueError(view + ' domain XML is malformed: ' + name) from exc
            nvram = root.findtext('os/nvram')
            require(root.findtext('name') == name and root.findtext('uuid', '').lower() == expected[name] and
                    nvram == expected_nvram[name] and Path(nvram or '').is_absolute(),
                    view + ' domain XML identity/NVRAM differs from retained binding: ' + name)
            disks = []
            for disk in root.findall('./devices/disk'):
                source = disk.find('source')
                if source is None:
                    continue
                disk_type = disk.get('type')
                if disk_type == 'volume':
                    pool, volume = source.get('pool'), source.get('volume')
                    require(pool and volume, 'Libvirt volume disk must name its exact pool and volume: ' + name)
                    path = command(['sudo', 'virsh', 'vol-path', '--pool', pool, volume]).strip()
                    require(path and Path(path).is_absolute(),
                            'Libvirt volume resolution did not return an absolute path: ' + name)
                    disk_source = {'type': 'volume', 'pool': pool, 'volume': volume,
                                   'path': path, 'serial': disk.findtext('serial')}
                    file_paths.add(path)
                elif disk_type == 'file':
                    path = source.get('file')
                    require(path and Path(path).is_absolute(),
                            'File-backed domain disk must use an absolute source path: ' + name)
                    disk_source = {'type': 'file', 'path': path, 'serial': disk.findtext('serial')}
                    file_paths.add(path)
                elif disk_type == 'block':
                    path = source.get('dev')
                    require(path and Path(path).is_absolute(),
                            'Block-backed domain disk must use an absolute device path: ' + name)
                    disk_source = {'type': 'block', 'path': path, 'serial': disk.findtext('serial')}
                else:
                    raise ValueError('Unsupported retained domain disk type: ' + str(disk_type))
                disks.append(disk_source)
            file_paths.add(nvram)
            xml_views[view] = {'xml': raw_xml, 'sha256': sha(raw_xml.encode()), 'nvram_path': nvram}
            disk_views[view] = sorted(disks, key=lambda item: (item['path'], item['serial'] or ''))
        require(disk_views['live'] == disk_views['inactive'],
                'Live/inactive disk attachments differ for retained domain: ' + name)
        domains[name] = {'state': state, 'uuid': domain_uuid, 'xml': xml_views,
                         'xml_sha256': canonical_sha({k: v['sha256'] for k, v in xml_views.items()}),
                         'disk_sources': disk_views['inactive']}
    target_state = 'running' if expected_states is None else 'shut off'
    require(all(domains[name]['state'] == target_state for name in DOMAINS[:3]),
            'Planned LVMS HA domains are not in the required clean-stop state')
    metadata = stat_file_metadata(sorted(file_paths))
    root_mount = read_host_mount('/')
    pool_mount = read_host_mount(plan['pool_root'])
    format_intent = park.read_json(base / 'format-intent.json', 'Owned pool format intent')
    require(pool_mount.get('fstype') == 'xfs' and pool_mount.get('uuid') == format_intent.get('filesystem_uuid') and
            'rw' in pool_mount.get('options', '').split(','),
            'Run-owned XFS pool source/UUID/mode differs from the retained format intent')
    return {'domains': domains, 'backing_file_metadata': metadata,
            'root_mount': root_mount, 'pool_mount': pool_mount,
            'plan_sha256': sha(park.read_plain_bytes(base / 'plan.json', 'Plan'))}


def inspect_active_processes():
    output = command(['sudo', 'ps', '-eo', 'pid=,args='])
    return require_no_active_case_processes(output, os.getpid())


def require_outcomes(base, values, plan):
    return validate_case_results(base, values, plan['run'])


def make_preview(base, plan, archive_name, result_values, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    require_shutdown_window(now)
    primary = validate_primary_terminal(base, plan, archive_name)
    cases = require_outcomes(base, result_values, plan)
    active = inspect_active_processes()
    expected = expected_uuids(base, plan)
    before = inspect_host(base, plan, expected)
    timer = park.capture_timer(now, required_remaining=0)
    audit = final_audit_status(base, plan, archive_name)
    limitations = [] if audit['valid'] else [audit['limitation']]
    return {'schema': 'lvms-final-ha-stop-preview-v1', 'run': plan['run'],
            'created_utc': now.isoformat(), 'plan_sha256': before['plan_sha256'],
            'primary_terminal': primary, 'case_results': cases,
            'final_audit': audit, 'limitations': limitations,
            'active_case_processes': active, 'domain_state': {n: before['domains'][n]['state'] for n in DOMAINS},
            'domain_uuid': {n: before['domains'][n]['uuid'] for n in DOMAINS},
            'domain_xml_sha256': {n: before['domains'][n]['xml_sha256'] for n in DOMAINS},
            'backing_file_metadata': before['backing_file_metadata'],
            'root_mount': before['root_mount'], 'pool_mount': before['pool_mount'],
            'auto_stop_timer': timer,
            'proposed_action': 'graceful virsh shutdown by exact planned UUID for gobase_master_0..2 only',
            'shutdown_budget_seconds': SHUTDOWN_BUDGET_SECONDS,
            'fixed_host_stop_deadline_utc': HARD_DEADLINE.isoformat(),
            'host_stop_performed': False, 'destroy_or_force_performed': False}


def fresh_matches_preview(before, preview):
    def stable_metadata(rows):
        return {path: {key: row.get(key) for key in
                       ('path', 'realpath', 'inode', 'device', 'mode', 'regular_file', 'symlink')}
                for path, row in rows.items()}
    return (before['plan_sha256'] == preview.get('plan_sha256') and
            {n: before['domains'][n]['uuid'] for n in DOMAINS} == preview.get('domain_uuid') and
            {n: before['domains'][n]['xml_sha256'] for n in DOMAINS} == preview.get('domain_xml_sha256') and
            stable_metadata(before['backing_file_metadata']) ==
                stable_metadata(preview.get('backing_file_metadata', {})) and
            before['root_mount'] == preview.get('root_mount') and
            before['pool_mount'] == preview.get('pool_mount'))


def apply_stop(base, plan, preview_name, archive_name, result_values, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    require_shutdown_window(now)
    require(not os.path.lexists(base / INTENT_NAME) and not os.path.lexists(base / RESULT_NAME),
            'Final HA stop intent/result already exists; preserve and inspect instead of retrying')
    preview_name = park.safe_direct_filename(preview_name, 'Saved clean-stop preview filename')
    preview = park.read_json(base / preview_name, 'Saved clean-stop preview')
    require(preview.get('schema') == 'lvms-final-ha-stop-preview-v1' and
            preview.get('run') == plan['run'] and
            preview.get('primary_terminal') == validate_primary_terminal(base, plan, archive_name) and
            preview.get('case_results') == require_outcomes(base, result_values, plan),
            'Saved clean-stop preview does not bind current terminal evidence')
    inspect_active_processes()
    expected = expected_uuids(base, plan)
    before = inspect_host(base, plan, expected)
    require(fresh_matches_preview(before, preview),
            'Host/domain identity or backing metadata changed after clean-stop preview')
    timer_before = park.capture_timer(now, required_remaining=0)
    park.validate_timer_unchanged(preview.get('auto_stop_timer', {}), timer_before)
    # Repeat the deadline guard immediately before the first shutdown command.
    require_shutdown_window(dt.datetime.now(dt.timezone.utc))
    intent = {'schema': 'lvms-final-ha-stop-intent-v1', 'created_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'run': plan['run'], 'preview_filename': preview_name,
              'preview_sha256': sha(park.read_plain_bytes(base / preview_name, 'Saved clean-stop preview')),
              'primary_terminal': preview['primary_terminal'], 'case_results': preview['case_results'],
              'domain_uuid': preview['domain_uuid'], 'host_stop_performed': False,
              'scope': 'One-shot graceful shutdown of exactly the three retained LVMS HA guests'}
    park.save_exclusive(base / INTENT_NAME, intent)
    stop_started = time.monotonic()
    for name in DOMAINS[:3]:
        require(time.monotonic() - stop_started < SHUTDOWN_BUDGET_SECONDS,
                '120-second bounded shutdown budget expired before all shutdown requests')
        current_uuid = command(['sudo', 'virsh', 'domuuid', name]).strip().lower()
        require(current_uuid == expected[name] and command(['sudo', 'virsh', 'domstate', name]).strip() == 'running',
                'Planned HA guest identity/state changed before its shutdown request: ' + name)
        command(['sudo', 'virsh', 'shutdown', current_uuid], timeout=10)
    deadline = stop_started + SHUTDOWN_BUDGET_SECONDS
    while time.monotonic() < deadline:
        if all(command(['sudo', 'virsh', 'domstate', name]).strip() == 'shut off'
               for name in DOMAINS[:3]):
            break
        time.sleep(min(2, max(0, deadline - time.monotonic())))
    else:
        raise ValueError('Graceful HA shutdown exceeded 120 seconds; no destroy/force was used')
    after = inspect_host(base, plan, expected, {name: 'shut off' for name in DOMAINS})
    timer_after = park.capture_timer(dt.datetime.now(dt.timezone.utc), required_remaining=0)
    park.validate_timer_unchanged(timer_before, timer_after)
    result = {'schema': 'lvms-final-ha-stop-result-v1',
              'completed_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'run': plan['run'],
              'intent_sha256': sha(park.read_plain_bytes(base / INTENT_NAME, 'Clean-stop intent')),
              'all_six_domains_off': True, 'domain_uuid': expected,
              'final_domain_xml_sha256': {n: after['domains'][n]['xml_sha256'] for n in DOMAINS},
              'final_backing_file_metadata': after['backing_file_metadata'],
              'root_mount': after['root_mount'], 'pool_mount': after['pool_mount'],
              'auto_stop_timer_unchanged': True, 'host_stop_performed': False,
              'destroy_or_force_performed': False}
    park.save_exclusive(base / RESULT_NAME, result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--primary-archive', required=True)
    parser.add_argument('--case-result', action='append', required=True,
                        help='Pinned outcome: CASE=direct-filename:sha256 (repeat for LVMS01/02/03)')
    parser.add_argument('--preview', help='Saved preview filename to apply')
    parser.add_argument('--apply', action='store_true', help='Gracefully shut down the three planned HA guests')
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        require(not args.state_dir.is_symlink(), 'LVMS state directory must not be a symbolic link')
        base = args.state_dir.resolve()
        plan = park.validate_plan(base, park.read_json(base / 'plan.json', 'LVMS plan'))
        require(not args.apply or args.preview, '--apply requires --preview with the saved exact preview filename')
        if args.apply:
            result = apply_stop(base, plan, args.preview, args.primary_archive, args.case_result)
            print(json.dumps({'assessment': 'Stopped gracefully', 'receipt': RESULT_NAME,
                              'all_six_domains_off': result['all_six_domains_off'],
                              'host_stop_performed': False}))
            return 0
        preview = make_preview(base, plan, args.primary_archive, args.case_result)
        stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        filename = f'lvms-final-ha-stop-preview-{stamp}.json'
        park.save_exclusive(base / filename, preview)
        print(json.dumps({'assessment': 'Eligible preview', 'preview': filename,
                          'audit_valid': preview['final_audit']['valid'],
                          'limitations': preview['limitations'], 'mutation': False}))
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'reason': str(exc)}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
