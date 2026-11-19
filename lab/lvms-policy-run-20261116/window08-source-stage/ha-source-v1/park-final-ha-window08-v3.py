#!/usr/bin/env python3
"""Preview or gracefully power off Window08 (200→300 GiB retained pool).

Window08 successor: requires verified 300-GiB growth receipt and the closed
unqualified Window08 epoch. Only the 300-GiB validator admits the grown pool.
Preview or gracefully power off only the retained three-node LVMS HA guests.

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
import lvms_retained_pool_geometry_window08 as geom08


OLD_DOMAINS = tuple('ostest_master_' + str(i) for i in range(3))
DOMAINS = tuple('gobase_master_' + str(i) for i in range(3)) + OLD_DOMAINS
CASE_NAMES = ('LVMS01', 'LVMS02', 'LVMS03')
RESULT_RE = re.compile(r'([A-Z0-9]+)=([^:=]+):([0-9a-f]{64})\Z')
WINDOW_SCHEMA = 'lvms-ha-followon-window-v1'
WINDOW_ID = 'case-window-08'
WINDOW_DIRNAME = 'case-window-08'
PRESTART_NAME = 'ha-resume-boot-prestart-capture.json'
BOOT_RESULT_NAME = 'ha-resume-boot-result.json'
SHUTDOWN_BUDGET_SECONDS = 360
DEADLINE_RESERVE_SECONDS = 15
ACTIVE_PROCESS_MARKERS = ('lvms_added_probes.py', 'lvms_negative_case.py',
                          'lvms_primary_final_audit.py', 'lvms_primary_observation.py')
ACTIVE_PROCESS_MARKERS += ('lvms_negative_case_window03.py', 'continue-followon-window03.py',
                           'check-resumed', 'await-resumed')
ACTIVE_PROCESS_MARKERS += ('lvms_negative_case_window03_v2.py', 'negative-only-worker.py')
ACTIVE_PROCESS_MARKERS += ('continue-followon-window03', 'fresh-readchecks')
ACTIVE_PROCESS_MARKERS += ('lvms03_cleanup_successor.py', 'cleanup04', 'cleanup-successor',
                           'lvms04-', 'runtime-readcheck', 'volume-readcheck', 'ha-readcheck',
                           'window06-runtime', 'window06-readcheck', 'data-readcheck', 'policy-readcheck')
ACTIVE_PROCESS_MARKERS += ('cleanup05', 'cleanup-coordinator5.py', 'cleanup-coordinator05.py',
                           'check-cleanup-live5.py', 'check-cleanup-original-data5.py',
                           'check-cleanup-added-readonly5.py', 'create-cleanup-readers5.py',
                           'mint-cleanup-continuity5.py', 'cleanup-recovery5.py',
                           'runtime5', 'window06-runtime', 'window06-readcheck')
ACTIVE_PROCESS_MARKERS += ('cleanup06', 'cleanup-coordinator6.py', 'cleanup-coordinator06.py',
                           'check-cleanup-live6.py', 'check-cleanup-original-data6.py',
                           'check-cleanup-added-readonly6.py', 'create-cleanup-readers6.py',
                           'mint-cleanup-continuity6.py', 'cleanup-recovery6.py',
                           'runtime6', 'window06-runtime', 'window06-readcheck',
                           'identity-stability6')
ACTIVE_PROCESS_MARKERS += ('resume-ha-window08.py', 'cleanup07', 'cleanup-coordinator7.py',
                           'check-cleanup-live7.py', 'window08-runtime', 'window08-readcheck',
                           'data-readcheck7', 'policy-readcheck7')
ACTIVE_PROCESS_MARKERS += ('check-cleanup-live4.py','check-cleanup-original-data4.py',
                           'check-cleanup-added-readonly4.py','create-cleanup-readers4.py',
                           'mint-cleanup-continuity4.py','cleanup-coordinator4.py',
                           'cleanup-recovery4.py')
INTENT_NAME = 'lvms-final-ha-stop-window08-v3-intent.json'
RESULT_NAME = 'lvms-final-ha-stop-window08-v3-result.json'
PREVIEW_SCHEMA = 'lvms-final-ha-stop-window08-v3-preview-v1'
RESULT_SCHEMA = 'lvms-final-ha-stop-window08-v3-result-v1'
PRIOR_STOP = 'closed-window07-combined/case-window-07/lvms-final-ha-stop-window07-v3-result.json'
PRIOR_HOST_RAW = 'closed-window07-combined/case-window-07/final-ha-offline-host-raw-v3.json'
PRIOR_STOP_SHA256 = '066e9226dd8b7fc721d5f37aed8c77338e8c91c79e37093783f2296c9ada2065'
PRIOR_HOST_RAW_SHA256 = '49e44c39e7bbc4fc387f38dd9a593b00214be108338ba066916e19c4617a43f7'
PRIOR_WINDOW07_STOP_SHA256 = '066e9226dd8b7fc721d5f37aed8c77338e8c91c79e37093783f2296c9ada2065'
CLOSED_WINDOW07_INPUTS = 'closed-window08-inputs-v1.json'
CLOSED_WINDOW07_INPUTS_SHA256 = 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b'
GUEST_EPOCH_BOOT_ID = '27e2a924-96e9-4f65-8533-868248e731ad'
PREVIOUS_HOST_BOOT_ID = '1ee01b00-bae0-447d-92fb-f916ba41cfb1'
WINDOW08_HOST_BOOT_ID = '77fed472-6960-4d3e-bd76-5a92c579cd22'



GROWTH_RECEIPT_NAME = 'lvms-retained-pool-growth-window08-receipt.json'
CLOSED_WINDOW07_INPUTS_NAME = 'closed-window08-inputs-v1.json'

def validate_window08_growth_receipt(base):
    validate_window08_closed_history(base)
    receipt_path = base / GROWTH_RECEIPT_NAME
    require(receipt_path.is_file() and not receipt_path.is_symlink(), 'Window08 growth receipt is missing')
    receipt_raw = receipt_path.read_bytes()
    auth_path = base / 'lvms-window08-authorization.sha256'
    require(auth_path.is_file(), 'Window08 authorization SHA is missing')
    auth_sha = auth_path.read_text().strip()
    require(len(auth_sha) == 64 and all(c in '0123456789abcdef' for c in auth_sha), 'Authorization SHA invalid')
    binding_path = base / 'volume-binding.json'
    require(binding_path.is_file(), 'Original volume binding missing')
    binding_raw = binding_path.read_bytes()
    inputs_path = base / 'lvms-policy-run-20261116' / CLOSED_WINDOW07_INPUTS
    require(inputs_path.is_file(), 'Closed Window08 inputs missing')
    require(hashlib.sha256(inputs_path.read_bytes()).hexdigest() == CLOSED_WINDOW07_INPUTS_SHA256, 'Closed Window08 inputs hash changed')
    receipt = json.loads(receipt_raw)
    require(receipt.get('host_boot_id') == PREVIOUS_HOST_BOOT_ID, 'Growth receipt host_boot_id must bind to the previous growth host boot')
    require(receipt.get('new_size_gib') == 300 and receipt.get('old_size_gib') == 200, 'Receipt is not 200→300')
    # Ensure receipt binds exact binding
    require(receipt.get('original_volume_binding_sha256') == hashlib.sha256(binding_raw).hexdigest(), 'Receipt does not bind original 200-GiB binding')
    return {'growth_receipt_sha256': hashlib.sha256(receipt_raw).hexdigest(), 'authorization_sha256': auth_sha}


def validate_window08_closed_history(base):
    import lvms_closed_unqualified_epoch07 as epoch07
    inventory_path = base / 'lvms-policy-run-20261116' / 'closed-window07-inputs-v1.json'
    require(inventory_path.is_file(), 'Closed Window07 inputs missing')
    require(hashlib.sha256(inventory_path.read_bytes()).hexdigest() == 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b', 'Closed Window07 inputs hash changed')
    growth_path = base / 'lvms-retained-pool-growth-window08-receipt.json'
    require(growth_path.is_file(), 'Growth receipt missing')
    growth = json.loads(growth_path.read_bytes())
    require(growth.get('new_size_gib') == 300, 'Not 300')
    require(hasattr(epoch07, 'validate_closed_unqualified_epoch07'), 'Epoch07 adapter missing')
    return True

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


def parse_utc(value, label):
    try:
        result = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError(label + ' is not a valid timestamp') from exc
    require(result.tzinfo is not None and result.utcoffset() is not None,
            label + ' must include a timezone')
    return result.astimezone(dt.timezone.utc)


def same_host_capture_identity(left, right):
    """Compare identity and device bindings while allowing harmless stat-time movement."""
    if set(left.get('domains', {})) != set(right.get('domains', {})):
        return False
    for name in DOMAINS:
        a, b = left['domains'][name], right['domains'][name]
        if any(a.get(key) != b.get(key) for key in ('state', 'uuid', 'xml_sha256', 'disk_sources')):
            return False
    left_rows = left.get('backing_file_metadata', {})
    right_rows = right.get('backing_file_metadata', {})
    if set(left_rows) != set(right_rows):
        return False
    fields = ('path', 'realpath', 'inode', 'device', 'mode', 'regular_file', 'symlink')
    if any(any(left_rows[path].get(key) != right_rows[path].get(key) for key in fields)
           for path in left_rows):
        return False
    for key in ('root_mount', 'pool_mount'):
        if any(left.get(key, {}).get(field) != right.get(key, {}).get(field)
               for field in ('target', 'uuid', 'fstype')):
            return False
    return True


def media_hash_bindings(base, plan):
    """Load immutable ISO SHA256 pins from the original boot/join receipts."""
    plan_sha = sha(park.read_plain_bytes(base / 'plan.json', 'Run plan'))
    boot_intent = park.read_json(base / 'boot-sno-intent.json', 'Original master-0 boot intent')
    boot_result = park.read_json(base / 'boot-sno.json', 'Original master-0 boot result')
    first = plan['nodes'][0]
    first_sha = boot_intent.get('iso_sha256')
    require(boot_intent.get('retained_uuid', '').lower() == first['uuid'].lower() and
            boot_result.get('new_sno_running') is True and boot_result.get('domain_uuid_bound') is True and
            boot_result.get('iso_sha256') == first_sha and
            re.fullmatch(r'[0-9a-f]{64}', str(first_sha)) is not None,
            'Original master-0 boot receipts do not pin its planned ISO bytes')

    receipt = park.read_json(base / 'join-media-receipt.json', 'Original join media receipt')
    require(receipt.get('schema') == 'lvms-join-media-v1' and receipt.get('run') == plan['run'],
            'Join media receipt belongs to another run or schema')
    pins = {first['media_path']: first_sha}
    for index in (1, 2):
        node = plan['nodes'][index]
        name = 'added-master-' + str(index) + '-boot-intent.json'
        intent = park.read_json(base / name, 'Original master-' + str(index) + ' boot intent')
        booted = park.read_json(base / ('added-master-' + str(index) + '-booted.json'),
                                'Original master-' + str(index) + ' boot result')
        rows = [row for row in receipt.get('outputs', []) if row.get('hostname') == node['hostname']]
        digest = intent.get('media_sha256')
        require(len(rows) == 1 and intent.get('run') == plan['run'] and
                intent.get('plan_sha256') == plan_sha and intent.get('index') == index and
                node['media_path'] in intent.get('new_paths', []) and
                booted.get('applied') is True and
                booted.get('media_sha256') == digest and rows[0].get('iso_sha256') == digest and
                rows[0].get('iso_filename') == Path(node['media_path']).name and
                re.fullmatch(r'[0-9a-f]{64}', str(digest)) is not None,
                'Original join/boot receipts do not pin the planned master-' + str(index) + ' ISO bytes')
        pins[node['media_path']] = digest
    require(len(pins) == 3 and len(set(pins.values())) == 3,
            'Three original planned ISO paths and SHA256 pins must be unique')
    return pins


def validate_media_hashes(plan, host, expected_hashes):
    require(set(expected_hashes) == {node['media_path'] for node in plan['nodes']},
            'ISO SHA256 pins do not cover exactly the three planned guest media paths')
    for node in plan['nodes']:
        domain = host['domains'][node['name']]
        for view in ('live', 'inactive'):
            try:
                root = ET.fromstring(domain['xml'][view]['xml'])
            except (KeyError, ET.ParseError) as exc:
                raise ValueError('Current domain XML is malformed for ISO binding: ' + node['name']) from exc
            cdroms = root.findall("./devices/disk[@device='cdrom']")
            require(len(cdroms) == 1 and cdroms[0].find('source') is not None and
                    cdroms[0].find('source').get('file') == node['media_path'] and
                    cdroms[0].find('readonly') is not None,
                    'Planned ISO is not the exact read-only live/inactive CD-ROM: ' + node['name'])
        result = command(['sudo', 'sha256sum', '--', node['media_path']], timeout=60).split()
        require(len(result) >= 2 and result[0] == expected_hashes[node['media_path']] and
                result[-1] == node['media_path'],
                'Current planned ISO bytes differ from their original immutable SHA256: ' + node['name'])
    return dict(expected_hashes)


def validate_pinned_prior_stop_raw(base, plan, stop_raw, host_raw_bytes):
    """Validate immutable Window06 stop evidence and its original raw timer source."""
    require(sha(stop_raw) == PRIOR_STOP_SHA256 and sha(host_raw_bytes) == PRIOR_HOST_RAW_SHA256,
            'Pinned Window06 stop/raw bytes differ from the closed evidence')
    stop, host = json.loads(stop_raw), json.loads(host_raw_bytes)
    snapshot = park.read_json(base / park.SNAPSHOT_NAME, 'Original six-domain setup snapshot')
    expected = expected_uuids(base, plan)
    timer = host.get('auto_stop_timer', {})
    original_timer = snapshot.get('auto_stop_timer', {})
    require(stop.get('schema') == 'lvms-final-ha-stop-window07-v3-result-v1' and
            stop.get('run') == plan['run'] and stop.get('all_six_domains_off') is True and
            stop.get('host_stop_performed') is False and stop.get('destroy_or_force_performed') is False and
            stop.get('auto_stop_timer_unchanged') is True and
            host.get('host_boot_id') == GUEST_EPOCH_BOOT_ID and timer.get('active') is True and
            timer.get('unit_file_state') == 'enabled' and
            timer.get('unit_sha256') == original_timer.get('unit_sha256') and
            timer.get('on_boot_interval_us') == 4 * 60 * 60 * 1_000_000 and
            timer.get('target_service') == 'lab-autostop.service',
            'Pinned Window06 stop/raw does not prove graceful stop and original active four-hour timer')
    require(stop.get('domain_uuid') == expected and set(host.get('domains', {})) == set(DOMAINS) and
            all(host['domains'][name].get('state') == 'shut off' and
                host['domains'][name].get('uuid', '').lower() == expected[name]
                for name in DOMAINS) and
            stop.get('final_domain_xml_sha256') ==
                {name: host['domains'][name].get('xml_sha256') for name in DOMAINS} and
            stop.get('final_backing_file_metadata') == host.get('backing_file_metadata') and
            stop.get('root_mount') == host.get('root_mount') and
            stop.get('pool_mount') == host.get('pool_mount') and
            host.get('plan_sha256') == sha(park.read_plain_bytes(base / 'plan.json', 'Plan')) and
            len(host.get('backing_file_metadata', {})) == 19,
            'Pinned Window06 stop/raw do not bind the exact six UUIDs, XML hashes and 19 metadata rows')
    media = stop.get('media_sha256', {})
    require(isinstance(media, dict) and {Path(path).name for path in media} ==
            {f'master-{i}.iso' for i in range(3)} and
            all(re.fullmatch(r'[0-9a-f]{64}', str(value)) for value in media.values()),
            'Window06 stop result does not preserve all three original ISO SHA256 pins')
    return stop, host


def validate_window_binding(base, window_dir, plan):
    """Bind Window08 to its exact boot, cloud, prior stop and prestart chain."""
    window_path = window_dir / 'window.json'
    window_raw = park.read_plain_bytes(window_path, 'Window08 identity record')
    window = json.loads(window_raw)
    require(window.get('schema') == WINDOW_SCHEMA and window.get('window_id') == WINDOW_ID and
            window.get('run') == plan['run'] and window.get('instance_id') == 'i-05679c215e5176bbb' and
            window.get('previous_host_boot_id') == PREVIOUS_HOST_BOOT_ID and
            window.get('host_boot_id') == WINDOW08_HOST_BOOT_ID and
            window.get('ha_source_dirname') == 'ha-source-v1' and
            isinstance(window.get('ha_source_manifest_sha256'), str) and
            re.fullmatch(r'[0-9a-f]{64}', window['ha_source_manifest_sha256']) is not None,
            'Window08 identity record is for a different run, instance, or previous host boot')
    expected_boot = window.get('host_boot_id')
    require(expected_boot and expected_boot != PREVIOUS_HOST_BOOT_ID,
            'Window08 must pin a new host boot distinct from its previous host boot')
    try:
        observed_boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    except OSError as exc:
        raise ValueError('Current host boot ID is unavailable') from exc
    require(observed_boot == expected_boot, 'Current host boot ID differs from Window08 binding')

    start = parse_utc(window.get('started_utc'), 'Window08 start')
    cutoff = parse_utc(window.get('preparation_cutoff_utc'), 'Window08 preparation cutoff')
    deadline = parse_utc(window.get('deadline_utc'), 'Window08 deadline')
    now = dt.datetime.now(dt.timezone.utc)
    require(cutoff == start + dt.timedelta(minutes=30) and
            deadline == start + dt.timedelta(minutes=45) and start <= now < deadline,
            'Window08 timestamps differ from the fixed 30-minute preparation/45-minute deadline')

    cloud_name = park.safe_direct_filename(window.get('cloud_binding_filename'), 'Cloud binding filename')
    cloud_raw = park.read_plain_bytes(window_dir / cloud_name, 'Window08 cloud binding')
    require(sha(cloud_raw) == window.get('cloud_binding_sha256'),
            'Window08 cloud binding digest differs from its identity record')
    cloud = json.loads(cloud_raw)
    require(isinstance(cloud, dict) and cloud.get('instance_id') == window['instance_id'] and
            cloud.get('instance_type') == 'r7i.2xlarge' and cloud.get('state') == 'running' and
            cloud.get('host_boot_id') == expected_boot,
            'Cloud binding does not prove the exact running instance and current host boot')
    host_binding = park.read_json(base / 'host-binding.json', 'Retained host binding')
    volume_binding = park.read_json(base / 'volume-binding.json', 'Retained EBS volume binding')
    expected_ids = {host_binding.get('root_volume_id'), volume_binding.get('root_volume_id'),
                    volume_binding.get('volume_id')}
    for filename in ('prior-storage.json', 'failed-setup-storage.json'):
        storage = park.read_json(base / filename, filename)
        expected_ids.add(storage.get('binding', {}).get('volume_id'))
        expected_ids.add(storage.get('binding', {}).get('root_volume_id'))
    expected_ids.discard(None)
    cloud_ids = cloud.get('volume_ids')
    require(host_binding.get('instance_id') == window['instance_id'] and
            host_binding.get('instance_type') == 'r7i.2xlarge' and
            cloud.get('attachment_set_unchanged') is True and
            isinstance(cloud.get('previous_volume_ids'), list) and
            isinstance(cloud.get('current_volume_ids'), list) and isinstance(cloud_ids, list) and
            set(cloud.get('previous_volume_ids')) == set(cloud.get('current_volume_ids')) == set(cloud_ids) and
            len(cloud_ids) == len(set(cloud_ids)) == 5 and len(expected_ids) == 4 and
            (expected_ids | {'vol-01d1c97c421826640'}) == set(cloud_ids),
            'Window08 cloud binding must retain the four owned volume IDs and exact untouched fifth attachment')

    require(window.get('prior_stop_result_filename') == PRIOR_STOP and
            window.get('prior_host_raw_filename') == PRIOR_HOST_RAW,
            'Window08 does not name the pinned Window06 v3 stop/raw pair')
    stop_raw = park.read_plain_bytes(base / PRIOR_STOP, 'Pinned Window06 v3 stop result')
    host_raw_bytes = park.read_plain_bytes(base / PRIOR_HOST_RAW, 'Pinned Window06 offline host raw')
    require(sha(stop_raw) == PRIOR_STOP_SHA256 == window.get('prior_stop_result_sha256') and
            sha(host_raw_bytes) == PRIOR_HOST_RAW_SHA256 == window.get('prior_host_raw_sha256'),
            'Pinned Window06 stop/raw bytes differ from the closed evidence')
    stop, prior_host = validate_pinned_prior_stop_raw(base, plan, stop_raw, host_raw_bytes)

    intent_raw = park.read_plain_bytes(window_dir / 'ha-resume-boot-intent.json', 'Window08 boot intent')
    result_raw = park.read_plain_bytes(window_dir / BOOT_RESULT_NAME, 'Window08 boot result')
    prestart_raw = park.read_plain_bytes(window_dir / PRESTART_NAME, 'Window08 prestart capture')
    intent, boot_result, prestart = json.loads(intent_raw), json.loads(result_raw), json.loads(prestart_raw)
    prestart_host = prestart.get('host_capture', {})
    prestart_metadata = prestart.get('metadata_validation', {})
    prestart_rows = prestart_host.get('backing_file_metadata', {})
    mount_rows = prestart.get('pool_mounts', [])
    expected_guest_uuids = {node['name']: node['uuid'].lower() for node in plan['nodes']}
    require(prestart.get('schema') == 'lvms-ha-resume-prestart-capture-v1' and
            prestart.get('window_sha256') == sha(window_raw) and
            prestart.get('host_capture_sha256') == canonical_sha(prestart_host) and
            prestart_metadata.get('stable_metadata_match') is True and
            prestart_metadata.get('root_volume_verified') is True and
            prestart_metadata.get('verified_current_pool_count') == 3 and
            boot_result.get('schema') == 'lvms-ha-resume-boot-result-v1' and
            boot_result.get('intent_sha256') == sha(intent_raw) and
            intent.get('schema') == 'lvms-ha-resume-boot-intent-v1' and intent.get('one_shot') is True and
            intent.get('guest_uuids') == expected_guest_uuids and
            intent.get('source_sha256') == boot_result.get('source_sha256') == prestart.get('source_sha256') and
            intent.get('revalidation_host_capture_sha256') ==
                canonical_sha(intent.get('revalidation_host_capture', {})) and
            same_host_capture_identity(intent.get('revalidation_host_capture', {}), prestart_host) and
            boot_result.get('old_guests_remain_off') is True and
            boot_result.get('running_guest_uuids') == expected_guest_uuids and
            set(prestart_host.get('domains', {})) == set(DOMAINS) and
            all(prestart_host['domains'][name].get('state') == 'shut off' and
                prestart_host['domains'][name].get('uuid', '').lower() == stop['domain_uuid'][name].lower() and
                prestart_host['domains'][name].get('xml_sha256') == prior_host['domains'][name].get('xml_sha256') and
                prestart_host['domains'][name].get('disk_sources') == prior_host['domains'][name].get('disk_sources')
                for name in DOMAINS) and len(prestart_rows) == 19 and
            set(prestart_rows) == set(prior_host['backing_file_metadata']) and len(mount_rows) == 3,
            'Window08 prestart/boot receipts do not bind the exact six guests and 19 retained files')
    starts = []
    for node in plan['nodes']:
        name = node['name']
        receipt_raw = park.read_plain_bytes(window_dir / ('ha-resume-booted-' + name + '.json'),
                                            'Window08 exact guest start receipt')
        receipt = json.loads(receipt_raw)
        started = parse_utc(receipt.get('started_utc'), name + ' start time')
        require(receipt.get('schema') == 'lvms-ha-resume-guest-start-v1' and
                receipt.get('guest') == name and receipt.get('guest_uuid') == node['uuid'].lower() and
                receipt.get('domstate') == 'running' and receipt.get('boot_intent_sha256') == sha(intent_raw) and
                start <= started < cutoff,
                'Window08 does not bind the exact planned UUID start before the preparation cutoff: ' + name)
        starts.append({'guest': name, 'guest_uuid': node['uuid'].lower(),
                       'started_utc': started.isoformat(), 'receipt_sha256': sha(receipt_raw)})
    require({row.get('volume_id') for row in mount_rows} == set(cloud_ids) -
            ({host_binding.get('root_volume_id')} | {volume_binding.get('root_volume_id')} | {'vol-01d1c97c421826640'}),
            'Prestart mounts do not bind the exact three retained pool EBS volumes')
    expected_pools = {plan['pool_root']: (volume_binding.get('volume_id'),
                                           park.read_json(base / 'format-intent.json',
                                                          'Owned pool format intent').get('filesystem_uuid'))}
    for filename in ('prior-storage.json', 'failed-setup-storage.json'):
        storage = park.read_json(base / filename, filename)
        fmt = storage.get('format_intent', {})
        expected_pools[fmt.get('pool')] = (storage.get('binding', {}).get('volume_id'),
                                           fmt.get('filesystem_uuid'))
    require({row.get('mountpoint'): (row.get('volume_id'), row.get('filesystem_uuid'))
             for row in mount_rows} == expected_pools,
            'Prestart pool mounts differ from the exact retained EBS/XFS bindings')
    media_hashes = media_hash_bindings(base, plan)
    require(media_hashes == stop.get('media_sha256'),
            'Original boot/join media SHA256 pins differ from the prior clean-stop receipt')
    prestart_at = parse_utc(prestart.get('captured_utc'), 'Window08 prestart capture time')
    boot_completed_at = parse_utc(boot_result.get('completed_utc'), 'Window08 boot completion time')
    require(start <= prestart_at < cutoff and start <= boot_completed_at < cutoff,
            'Window08 prestart/boot completion falls outside the fixed preparation window')
    return {'window': window, 'window_sha256': sha(window_raw), 'cloud_binding_sha256': sha(cloud_raw),
            'deadline_utc': deadline, 'preparation_cutoff_utc': cutoff,
            'prior_stop_sha256': sha(stop_raw), 'prior_host_raw_sha256': sha(host_raw_bytes),
            'prior_stop_result': stop, 'prior_host_raw': prior_host, 'prestart': prestart,
            'boot_result': boot_result, 'boot_intent': intent, 'guest_starts': starts,
            'cloud_binding_volume_ids': set(cloud_ids), 'media_sha256': media_hashes,
            'prestart_raw_sha256': sha(prestart_raw), 'boot_result_sha256': sha(result_raw),
            'boot_intent_sha256': sha(intent_raw)}


def validate_prior_metadata(current, binding, expected_uuids, plan):
    prior = binding['prior_host_raw']
    old_rows = prior.get('backing_file_metadata', {})
    prestart = binding['prestart']
    prestart_host = prestart['host_capture']
    start_rows = prestart_host['backing_file_metadata']
    prior_ids = binding['prior_stop_result'].get('domain_uuid', {})
    require(prior_ids == expected_uuids and
            {name: prior['domains'][name].get('uuid', '').lower() for name in DOMAINS} == expected_uuids,
            'Pinned prior receipts do not bind the retained six exact domain UUIDs')
    require(set(current.get('backing_file_metadata', {})) == set(old_rows),
            'Current retained backing-file inventory differs from the pinned prior host capture')
    stable = ('path', 'realpath', 'inode', 'mode', 'regular_file', 'symlink')
    mutable_paths = set()
    for index, node in enumerate(plan['nodes']):
        mutable_paths.update((node['disk_path'], node['nvram_path'],
                              str(Path(plan['pool_root']) / f'master-{index}-lvms-data.qcow2')))
    require(mutable_paths.issubset(set(start_rows)),
            'Expected active guest disk/data/NVRAM files are absent from the prestart inventory')
    media_paths = set(binding['media_sha256'])
    require(media_paths.issubset(set(start_rows)) and not (mutable_paths & media_paths),
            'Exact active media paths are absent or overlap mutable OS/data/NVRAM paths')
    for path, row in current['backing_file_metadata'].items():
        old = old_rows[path]
        start = start_rows[path]
        require(all(row.get(key) == start.get(key) == old.get(key) for key in stable) and
                row.get('device') == start.get('device'),
                'Post-boot file identity or prestart device binding changed: ' + path)
        mutable = path in mutable_paths
        fields = ('size', 'mtime_ns')
        if not mutable:
            require(all(row.get(key) == old.get(key) == start.get(key) for key in fields),
                    'Inactive guest or media metadata changed after prestart: ' + path)
        if mutable:
            require(all(start.get(key) == old.get(key) for key in fields),
                    'Active guest file had unexpected changes before Window08 boot: ' + path)
        if path in media_paths:
            require(old.get('ctime_ns') == start.get('ctime_ns') and
                    binding['media_sha256'].get(path),
                    'Pinned original ISO ctime/hash provenance is incomplete: ' + path)
        elif not mutable:
            require(row.get('ctime_ns') == old.get('ctime_ns') == start.get('ctime_ns'),
                    'Inactive guest or non-ISO media ctime changed: ' + path)
        else:
            require(start.get('ctime_ns') == old.get('ctime_ns'),
                    'Active guest file ctime changed before v2 boot: ' + path)
    changed_devices = sorted(path for path in old_rows if old_rows[path].get('device') != start_rows[path].get('device'))
    require(changed_devices == sorted(prestart.get('metadata_validation', {}).get('device_number_changes', [])),
            'Prestart device-number changes do not match the pinned Window08 metadata validation')
    pool_mounts = binding['prestart'].get('pool_mounts', [])
    for path in changed_devices:
        matches = [mount for mount in pool_mounts
                   if path.startswith(str(mount.get('mountpoint', '')).rstrip('/') + '/')]
        require(matches and max(matches, key=lambda mount: len(mount['mountpoint'])).get('volume_id')
                in binding['cloud_binding_volume_ids'],
                'A root-backed or retained-media device number changed across the resumed boot')
    expected_pool_ids = {row.get('volume_id') for row in pool_mounts}
    expected_pool_uuids = {row.get('filesystem_uuid') for row in pool_mounts}
    require(len(expected_pool_ids) == len(expected_pool_uuids) == 3 and
            all(row.get('volume_id') in binding['cloud_binding_volume_ids'] and
                row.get('filesystem_uuid') for row in pool_mounts),
            'Verified prestart pools are not tied to this window’s exact cloud volume set')
    for index, node in enumerate(plan['nodes']):
        data_path = str(Path(plan['pool_root']) / f'master-{index}-lvms-data.qcow2')
        require(sum(source.get('path') == node['disk_path'] for source in
                    prestart_host['domains'][node['name']]['disk_sources']) == 1 and
                sum(source.get('path') == data_path and source.get('serial') ==
                    f'lvms-master-{index}-data' for source in
                    prestart_host['domains'][node['name']]['disk_sources']) == 1 and
                prestart_host['domains'][node['name']]['xml']['inactive'].get('nvram_path') == node['nvram_path'],
                'Prestart XML does not bind the exact active disk/data/NVRAM paths: ' + node['name'])
    for mount_key in ('root_mount', 'pool_mount'):
        old = prior.get(mount_key, {})
        new = current.get(mount_key, {})
        require(old.get('uuid') == new.get('uuid') and old.get('fstype') == new.get('fstype'),
                'Current ' + mount_key.replace('_', ' ') + ' filesystem differs from pinned prior capture')
    return True


def validate_native_timer(timer, binding):
    prior = binding['prior_host_raw'].get('auto_stop_timer', {})
    prestart = binding['prestart'].get('timer_definition', {})
    expected = {'active': True, 'unit_sha256': prior.get('unit_sha256'),
                'on_boot_interval_us': 4 * 60 * 60 * 1_000_000,
                'target_service': 'lab-autostop.service'}
    require(all(prior.get(key) == value for key, value in expected.items()) and
            all(prestart.get(key) == value for key, value in expected.items() if key != 'active') and
            all(timer.get(key) == value for key, value in expected.items()),
            'Native four-hour auto-stop timer differs from the preserved original unit')
    return True


def require_shutdown_window(now, hard_deadline):
    now = now.astimezone(dt.timezone.utc)
    require(now + dt.timedelta(seconds=SHUTDOWN_BUDGET_SECONDS + DEADLINE_RESERVE_SECONDS) < hard_deadline,
            'Full bounded clean-shutdown budget does not fit before the Window08 deadline')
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


def make_preview(base, window_dir, plan, archive_name, result_values, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    binding = validate_window_binding(base, window_dir, plan)
    require_shutdown_window(now, binding['deadline_utc'])
    primary = validate_primary_terminal(base, plan, archive_name)
    cases = require_outcomes(base, result_values, plan)
    active = inspect_active_processes()
    expected = expected_uuids(base, plan)
    before = inspect_host(base, plan, expected)
    media_sha256 = validate_media_hashes(plan, before, binding['media_sha256'])
    validate_prior_metadata(before, binding, expected, plan)
    timer = park.capture_timer(now, required_remaining=0)
    validate_native_timer(timer, binding)
    audit = final_audit_status(base, plan, archive_name)
    limitations = [] if audit['valid'] else [audit['limitation']]
    return {'schema': PREVIEW_SCHEMA, 'run': plan['run'],
            'created_utc': now.isoformat(), 'plan_sha256': before['plan_sha256'],
            'window_sha256': binding['window_sha256'],
            'cloud_binding_sha256': binding['cloud_binding_sha256'],
            'prior_stop_result_sha256': binding['prior_stop_sha256'],
            'prior_host_raw_sha256': binding['prior_host_raw_sha256'],
            'prestart_capture_sha256': binding['prestart_raw_sha256'],
            'boot_result_sha256': binding['boot_result_sha256'],
            'boot_intent_sha256': binding['boot_intent_sha256'],
            'media_sha256': media_sha256,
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
            'fixed_host_stop_deadline_utc': binding['deadline_utc'].isoformat(),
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


def apply_stop(base, window_dir, plan, preview_name, archive_name, result_values, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    binding = validate_window_binding(base, window_dir, plan)
    require_shutdown_window(now, binding['deadline_utc'])
    require(not os.path.lexists(window_dir / INTENT_NAME) and not os.path.lexists(window_dir / RESULT_NAME),
            'Final HA stop intent/result already exists; preserve and inspect instead of retrying')
    preview_name = park.safe_direct_filename(preview_name, 'Saved clean-stop preview filename')
    preview = park.read_json(window_dir / preview_name, 'Saved clean-stop preview')
    require(preview.get('schema') == PREVIEW_SCHEMA and
            preview.get('run') == plan['run'] and
            preview.get('window_sha256') == binding['window_sha256'] and
            preview.get('cloud_binding_sha256') == binding['cloud_binding_sha256'] and
            preview.get('prior_stop_result_sha256') == binding['prior_stop_sha256'] and
            preview.get('prior_host_raw_sha256') == binding['prior_host_raw_sha256'] and
            preview.get('prestart_capture_sha256') == binding['prestart_raw_sha256'] and
            preview.get('boot_result_sha256') == binding['boot_result_sha256'] and
            preview.get('boot_intent_sha256') == binding['boot_intent_sha256'] and
            preview.get('primary_terminal') == validate_primary_terminal(base, plan, archive_name) and
            preview.get('case_results') == require_outcomes(base, result_values, plan),
            'Saved clean-stop preview does not bind current terminal evidence')
    inspect_active_processes()
    expected = expected_uuids(base, plan)
    before = inspect_host(base, plan, expected)
    media_sha256 = validate_media_hashes(plan, before, binding['media_sha256'])
    validate_prior_metadata(before, binding, expected, plan)
    require(media_sha256 == preview.get('media_sha256'),
            'Current ISO bytes differ from the exact saved clean-stop preview')
    require(fresh_matches_preview(before, preview),
            'Host/domain identity or backing metadata changed after clean-stop preview')
    timer_before = park.capture_timer(now, required_remaining=0)
    validate_native_timer(timer_before, binding)
    park.validate_timer_unchanged(preview.get('auto_stop_timer', {}), timer_before)
    # Repeat the deadline guard immediately before the first shutdown command.
    require_shutdown_window(dt.datetime.now(dt.timezone.utc), binding['deadline_utc'])
    intent = {'schema': 'lvms-final-ha-stop-window08-v3-intent-v1', 'created_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'run': plan['run'], 'preview_filename': preview_name,
              'preview_sha256': sha(park.read_plain_bytes(window_dir / preview_name, 'Saved clean-stop preview')),
              'window_sha256': binding['window_sha256'],
              'prestart_capture_sha256': binding['prestart_raw_sha256'],
              'boot_result_sha256': binding['boot_result_sha256'],
              'boot_intent_sha256': binding['boot_intent_sha256'],
              'media_sha256': media_sha256,
              'primary_terminal': preview['primary_terminal'], 'case_results': preview['case_results'],
              'domain_uuid': preview['domain_uuid'], 'host_stop_performed': False,
              'destroy_or_force_performed': False,
              'scope': 'One-shot graceful shutdown of exactly the three retained LVMS HA guests'}
    park.save_exclusive(window_dir / INTENT_NAME, intent)
    require_shutdown_window(dt.datetime.now(dt.timezone.utc), binding['deadline_utc'])
    stop_started = time.monotonic()
    for name in DOMAINS[:3]:
        require(time.monotonic() - stop_started < SHUTDOWN_BUDGET_SECONDS,
                '360-second bounded shutdown budget expired before all shutdown requests')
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
        raise ValueError('Graceful HA shutdown exceeded 360 seconds; no destroy/force was used')
    after = inspect_host(base, plan, expected, {name: 'shut off' for name in DOMAINS})
    media_sha256 = validate_media_hashes(plan, after, binding['media_sha256'])
    validate_prior_metadata(after, binding, expected, plan)
    timer_after = park.capture_timer(dt.datetime.now(dt.timezone.utc), required_remaining=0)
    park.validate_timer_unchanged(timer_before, timer_after)
    result = {'schema': RESULT_SCHEMA,
              'completed_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'run': plan['run'],
              'window_sha256': binding['window_sha256'],
              'cloud_binding_sha256': binding['cloud_binding_sha256'],
              'prestart_capture_sha256': binding['prestart_raw_sha256'],
              'boot_result_sha256': binding['boot_result_sha256'],
              'boot_intent_sha256': binding['boot_intent_sha256'],
              'media_sha256': media_sha256,
              'intent_sha256': sha(park.read_plain_bytes(window_dir / INTENT_NAME, 'Clean-stop intent')),
              'all_six_domains_off': True, 'domain_state': {n: 'shut off' for n in DOMAINS},
              'domain_uuid': expected,
              'final_domain_xml_sha256': {n: after['domains'][n]['xml_sha256'] for n in DOMAINS},
              'final_backing_file_metadata': after['backing_file_metadata'],
              'root_mount': after['root_mount'], 'pool_mount': after['pool_mount'],
              'auto_stop_timer_unchanged': True, 'auto_stop_timer_before': timer_before,
              'auto_stop_timer_after': timer_after, 'host_stop_performed': False,
              'destroy_or_force_performed': False}
    park.save_exclusive(window_dir / RESULT_NAME, result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--window-dir', type=Path, required=True)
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
        require(not args.window_dir.is_symlink(), 'Window08 directory must not be a symbolic link')
        window_dir = args.window_dir.resolve()
        require(window_dir.name == WINDOW_DIRNAME and window_dir.parent == base,
                'Window directory must be the exact case-window-08 folder under the run state directory')
        plan = park.validate_plan(base, park.read_json(base / 'plan.json', 'LVMS plan'))
        require(not args.apply or args.preview, '--apply requires --preview with the saved exact preview filename')
        if args.apply:
            result = apply_stop(base, window_dir, plan, args.preview, args.primary_archive, args.case_result)
            print(json.dumps({'assessment': 'Stopped gracefully', 'receipt': RESULT_NAME,
                              'all_six_domains_off': result['all_six_domains_off'],
                              'host_stop_performed': False}))
            return 0
        preview = make_preview(base, window_dir, plan, args.primary_archive, args.case_result)
        stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        filename = f'lvms-final-ha-stop-window08-v3-preview-{stamp}.json'
        park.save_exclusive(window_dir / filename, preview)
        print(json.dumps({'assessment': 'Eligible preview', 'preview': filename,
                          'audit_valid': preview['final_audit']['valid'],
                          'limitations': preview['limitations'], 'mutation': False}))
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'reason': str(exc)}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
