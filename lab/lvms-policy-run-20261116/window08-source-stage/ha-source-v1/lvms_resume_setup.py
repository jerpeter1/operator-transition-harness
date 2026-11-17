#!/usr/bin/env python3
"""Resume the parked LVMS SNO after a verified host stop/start.

Default mode is a read-only preview. ``--apply`` writes a one-shot intent
before mounting disks, restoring narrow runtime connectivity, or booting the
retained SNO. It never starts/stops the cloud host, formats storage, or changes
the native auto-stop timer.
"""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lvms_park_setup as park


RUN_RE = re.compile(r'lvms-full-[0-9]{8}(?:-[a-z0-9]+)?\Z')
DOMAINS = tuple('gobase_master_' + str(i) for i in range(3)) + tuple(
    'ostest_master_' + str(i) for i in range(3))
SNAPSHOT_SCHEMA = 'lvms-setup-parked-snapshot-v1'
ON_BOOT_US = 4 * 60 * 60 * 1_000_000
FULL_OBSERVATION_SECONDS = 10800
QUALIFICATION_SECONDS = 600
PARKING_SECONDS = 900
CASE_WINDOW_SECONDS = FULL_OBSERVATION_SECONDS + QUALIFICATION_SECONDS + PARKING_SECONDS
MIN_WINDOW_SECONDS = CASE_WINDOW_SECONDS + 900
MIN_BEFORE_PARK_SECONDS = FULL_OBSERVATION_SECONDS + QUALIFICATION_SECONDS + 300
CURRENT_CA = Path('/etc/haproxy/gobase/api-ca.pem')
PROXY_CONFIG = Path('/etc/haproxy/gobase/haproxy.cfg')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def validate_snapshot_digest(snapshot_raw, expected_sha):
    require(isinstance(expected_sha, str) and re.fullmatch(r'[0-9a-f]{64}', expected_sha) and
            digest(snapshot_raw) == expected_sha,
            'Exact parked-snapshot SHA-256 does not match --snapshot-sha256')
    return expected_sha


def validate_one_shot_marker(base):
    marker = Path(base) / 'lvms-resume-setup-intent.json'
    require(not marker.exists() and not marker.is_symlink(),
            'A resume intent already exists; inspect it rather than replaying resume')
    return marker


def validate_preresume_markers(base, allow_prior_resume_intent=False):
    if not allow_prior_resume_intent:
        validate_one_shot_marker(base)
    for name in ('first-mutation.json', 'http-start-receipt.json', 'http-process.json',
                 'http-continuous.jsonl', 'primary-http-start-receipt.json',
                 'primary-http-process.json', 'primary-http-continuous.jsonl',
                 'main-observation.json', 'main-observation-start.json',
                 'primary-observation.json', 'primary-observation.jsonl',
                 'primary-observer-launch-intent.json', 'primary-observation-launch-intent.json',
                 'primary-observation-contract.json',
                 'main-observation.jsonl', 'case-start.json',
                 'baseline-observer-binding.json', 'lvms-observation.jsonl'):
        path = Path(base) / name
        require(not path.exists() and not path.is_symlink(),
                'A case or first-mutation artifact already exists; do not resume setup')
    return True


def validate_pool_target_probe(probe):
    require(isinstance(probe, dict) and probe.get('is_directory') is True and
            probe.get('is_symlink') is False and probe.get('empty') is True,
            'Unmounted pool target must be an empty nonsymlink directory')
    return True


def inspect_pool_target(path):
    script = ('import json,os,stat,sys; p=sys.argv[1]; s=os.lstat(p); '
              'd=stat.S_ISDIR(s.st_mode); l=stat.S_ISLNK(s.st_mode); '
              'e=d and not l and next(os.scandir(p),None) is None; '
              'print(json.dumps({"is_directory":d,"is_symlink":l,"empty":e}))')
    result = subprocess.run(['sudo', 'python3', '-c', script, str(path)],
                            capture_output=True, text=True, timeout=20)
    require(result.returncode == 0, 'Privileged pool target inspection failed')
    probe = json.loads(result.stdout)
    validate_pool_target_probe(probe)
    return probe


def validate_recovery_marker_absent(base):
    marker = Path(base) / 'lvms-resume-mount-recovery-intent.json'
    require(not os.path.lexists(marker),
            'Recovery intent already exists; never replay this recovery')
    return marker


def validate_recovery_evidence(global_intent, global_raw, prior_intent,
                               prior_raw, diagnostic, command_result_raw,
                               stderr_raw, snapshot_sha, pool_specs):
    """Authorize only recovery from the one recorded pre-mount EACCES refusal."""
    require(global_intent.get('window_id') == 'case-window-01' and
            global_intent.get('snapshot_sha256') == snapshot_sha and
            global_intent.get('intent_sha256') == digest(prior_raw),
            'Prior global intent does not bind the exact case-window-01 attempt')
    prior_sha = digest(prior_raw)
    command_sha = digest(command_result_raw)
    result = json.loads(command_result_raw)
    require(diagnostic.get('resume_intent_sha256') == digest(global_raw) and
            diagnostic.get('apply_result_sha256') == command_sha and
            diagnostic.get('apply_stderr_sha256') == digest(stderr_raw) and
            global_intent.get('snapshot_sha256') == snapshot_sha and
            prior_intent.get('snapshot_sha256') == snapshot_sha,
            'Early-refusal diagnostic does not bind the original resume inputs/results')
    require(isinstance(result, dict) and result.get('exit') == 2 and
            isinstance(result.get('command'), list),
            'Prior resume result is not the recorded exit-2 refusal')
    error = json.loads(stderr_raw)
    expected_error = f"[Errno 13] Permission denied: '{pool_specs[0]['mountpoint']}'"
    require(error == {'assessment': 'Blocked', 'reason': expected_error},
            'Prior resume refusal was not the exact owned-pool permission error')
    require(diagnostic.get('reason') ==
            'Unprivileged pre-mount directory iteration refused; no pool mounted and no guest booted. Preserve permissions and original intent; use read-only privileged metadata recovery.' and
            diagnostic.get('all_guests_off') is True and
            diagnostic.get('guest_states') == {name: 'shut off' for name in DOMAINS} and
            diagnostic.get('all_three_pools_unmounted') is True and
            diagnostic.get('pool_mounts') == {spec['mountpoint']: [] for spec in pool_specs},
            'Early-refusal diagnostic does not prove the safe pre-mount state')
    command = result['command']
    require('case-window-01/window.json' in ' '.join(command) and '--apply' in command and
            'lvms_resume_setup.py' in ' '.join(command),
            'Recorded command is not the original case-window-01 apply')
    require(all(isinstance(row, dict) and row.get('directory') is True and
                row.get('symlink') is False for row in diagnostic.get('directory_metadata', [])) and
            {row.get('path') for row in diagnostic.get('directory_metadata', [])} ==
                {spec['mountpoint'] for spec in pool_specs} and
            len(diagnostic.get('directory_metadata', [])) == 3,
            'Diagnostic does not bind all three protected pool directory metadata records')
    return {'prior_window_id': 'case-window-01',
            'global_intent_sha256': digest(global_raw),
            'window_intent_sha256': prior_sha,
            'command_result_sha256': command_sha,
            'stderr_sha256': digest(stderr_raw),
            'snapshot_sha256': snapshot_sha,
            'all_six_guests_off': True, 'all_three_pools_unmounted': True}


def load_prior_window_recovery(base, snapshot_sha, specs):
    global_path = base / 'lvms-resume-setup-intent.json'
    global_raw = park.read_plain_bytes(global_path, 'Original global resume intent')
    global_intent = json.loads(global_raw)
    old = base / 'case-window-01'
    diagnostic_path = old / 'resume-early-refusal-diagnostic.json'
    result_path = old / 'resume-apply-command-result.json'
    stderr_path = old / 'resume-apply.stderr'
    diagnostic_raw = park.read_plain_bytes(diagnostic_path, 'Early refusal diagnostic')
    result_raw = park.read_plain_bytes(result_path, 'Original apply command result')
    stderr_raw = park.read_plain_bytes(stderr_path, 'Original apply stderr')
    matches = []
    for candidate in old.glob('resume-setup-*/resume-setup-intent.json'):
        raw = park.read_plain_bytes(candidate, 'Prior window resume intent')
        if digest(raw) == global_intent.get('intent_sha256'):
            matches.append((candidate, raw, json.loads(raw)))
    require(len(matches) == 1, 'Original global intent does not resolve to one prior-window intent')
    prior_path, prior_raw, prior = matches[0]
    proof = validate_recovery_evidence(global_intent, global_raw, prior, prior_raw,
        json.loads(diagnostic_raw), result_raw, stderr_raw, snapshot_sha, specs)
    result = json.loads(result_raw)
    argv = result['command']
    require(all(flag in argv and argv[argv.index(flag) + 1] == value for flag, value in (
                ('--state-dir', str(base)),
                ('--window', str(old / 'window.json')),
                ('--snapshot-sha256', snapshot_sha))),
            'Recorded apply command arguments do not bind the retained state/window/snapshot')
    attempt_dirs = list(old.glob('resume-setup-*'))
    require(result.get('exit') == 2 and
            not (old / 'resume-setup-receipt.json').exists() and
            not any(old.glob('resume-setup-*/resume-setup-receipt.json')) and
            not any((attempt / marker).exists() for attempt in attempt_dirs
                    for marker in ('mounts-qualified.json', 'network-qualified.json')),
            'Prior resume attempt has a completion receipt or unexpected result')
    prior_source = Path(argv[1])
    require(prior_source == base / 'case-resume-v2/lvms_resume_setup.py',
            'Recovery must bind the exact refused source version')
    manifest_path = prior_source.parent / 'source-manifest.json'
    manifest_raw = park.read_plain_bytes(manifest_path, 'Refused source manifest')
    manifest = json.loads(manifest_raw)
    expected_sources = {
        'lvms_resume_setup.py': '206e953cfad6631563fa214ed7f68b3faeeeab72ac7b998189b9dcc67f30d77d',
        'lvms_park_setup.py': '8d27b8648855479ef6476fab825fd21d5871daf3759034513211286ac6d9e605'}
    require(manifest == expected_sources and all(
        digest(park.read_plain_bytes(prior_source.parent / name, 'Refused source ' + name)) == value
        for name, value in expected_sources.items()),
        'Refused source bytes or manifest differ from the inspected attempt')
    proof.update(diagnostic_sha256=digest(diagnostic_raw),
                 prior_source_manifest_sha256=digest(manifest_raw),
                 prior_source_sha256=expected_sources,
                 prior_window_intent_filename=str(prior_path.relative_to(base)))
    return proof


def read_json(path, label):
    value = park.read_json(Path(path), label)
    return value


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    require(spec is not None and spec.loader is not None,
            'Could not load staged dependency: ' + str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def canonical_volume_id(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r'vol-?([0-9a-fA-F]{8}|[0-9a-fA-F]{17})', value.strip())
    return 'vol-' + match.group(1).lower() if match else None


def flatten_tree(rows):
    found = []
    def visit(row):
        found.append(row)
        for child in row.get('children') or []:
            visit(child)
    for row in rows:
        visit(row)
    return found


def validate_plan_and_snapshot(base, plan, snapshot, snapshot_raw, expected_sha):
    run = plan.get('run')
    require(isinstance(run, str) and RUN_RE.fullmatch(run) and
            base == Path('/home/ec2-user') / run,
            'State directory is not the retained LVMS run')
    park.validate_plan(base, plan)
    require(plan.get('host_artifacts') == str(base),
            'LVMS plan host-artifact path differs from the retained run directory')
    require(snapshot.get('schema') == SNAPSHOT_SCHEMA and snapshot.get('run') == run and
            snapshot.get('plan_sha256') == digest((base / 'plan.json').read_bytes()),
            'Parked snapshot does not bind the current run plan')
    validate_snapshot_digest(snapshot_raw, expected_sha)
    require(snapshot.get('all_guests_off') is True and
            snapshot.get('guest_states') == {name: 'shut off' for name in DOMAINS},
            'Parked snapshot does not prove all six guests off')
    require(snapshot.get('main_clock_started') is False and
            snapshot.get('first_mutation_marker_absent') is True and
            not (base / 'first-mutation.json').exists(),
            'Resume setup cannot start after a case clock or first mutation')
    require(len(plan.get('nodes', [])) == 3 and
            [node.get('name') for node in plan['nodes']] == list(DOMAINS[:3]),
            'LVMS retained plan does not contain the exact three-node order')
    initial = snapshot['current_sno_and_files']['current_sno']
    require(initial.get('name') == plan['nodes'][0]['name'] and
            initial.get('uuid', '').lower() == plan['nodes'][0]['uuid'].lower() and
            initial.get('root_disk', {}).get('path') == plan['nodes'][0]['disk_path'] and
            initial.get('data_disk', {}).get('path') == str(Path(plan['pool_root']) / 'master-0-lvms-data.qcow2') and
            initial.get('data_disk', {}).get('serial') == 'lvms-master-0-data',
            'Parked OS/data volume identity differs from the retained SNO plan')
    nvram = snapshot['current_sno_and_files'].get('nvram', [])
    require(len(nvram) == 6 and len({item.get('path') for item in nvram}) == 6 and
            all(re.fullmatch(r'[0-9a-f]{64}', item.get('sha256', '')) for item in nvram),
            'Parked snapshot does not bind all six retained NVRAM contents')
    post_hash = snapshot['current_sno_and_files'].get('post_hash_checks', {})
    require(post_hash.get('all_six_off') is True and post_hash.get('xml_unchanged') is True and
            post_hash.get('file_metadata_unchanged') is True and
            post_hash.get('mountinfo_unchanged') is True,
            'Parked snapshot post-hash checks are incomplete')
    intent_raw = park.read_plain_bytes(base / park.INTENT_NAME, 'Original park intent')
    require(digest(intent_raw) == snapshot.get('park_intent_sha256'),
            'Parked snapshot does not bind the preserved one-shot park intent')
    require(snapshot.get('inactive_domains') and
            set(snapshot['inactive_domains']) == set(DOMAINS),
            'Snapshot does not bind all six retained domain XML files')
    return {'run': run, 'plan_sha256': snapshot['plan_sha256'],
            'snapshot_sha256': expected_sha}


def validate_timer(snapshot_timer, current_timer, host_boot_id, now,
                   parked_host_boot_id, minimum=MIN_WINDOW_SECONDS):
    require(isinstance(host_boot_id, str) and host_boot_id and
            isinstance(parked_host_boot_id, str) and parked_host_boot_id and
            host_boot_id != parked_host_boot_id,
            'Resume requires a new host boot after the parked snapshot')
    require(current_timer.get('active') is True and
            current_timer.get('unit_sha256') == snapshot_timer.get('unit_sha256') and
            current_timer.get('on_boot_interval_us') == ON_BOOT_US and
            current_timer.get('target_service') == 'lab-autostop.service',
            'Native four-hour auto-stop timer differs from the parked binding')
    remaining = current_timer.get('remaining_seconds')
    require(type(remaining) in (int, float) and remaining >= minimum,
            'Fresh auto-stop deadline cannot cover the full observation and park window')
    deadline = dt.datetime.fromisoformat(current_timer['projected_wall_deadline_utc'])
    require(deadline.tzinfo is not None and deadline > now and
            (deadline - now).total_seconds() >= minimum,
            'Fresh auto-stop deadline is expired or too close')
    require(current_timer.get('next_elapse_monotonic_us', 0) >
            current_timer.get('observed_monotonic_us', -1),
            'Fresh timer deadline is not later than its observation')
    return {'host_boot_id': host_boot_id, 'unit_sha256': current_timer['unit_sha256'],
            'on_boot_interval_us': ON_BOOT_US,
            'fresh_deadline_utc': deadline.isoformat(),
            'remaining_seconds': remaining, 'required_seconds': minimum}


def parse_aware(value, label):
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError(label + ' is malformed') from exc
    require(parsed.tzinfo is not None and parsed.utcoffset() is not None,
            label + ' must include a timezone')
    return parsed.astimezone(dt.timezone.utc)


def validate_resume_window(window, now, timer_deadline, expected_instance_id,
                           minimum_before_parking=MIN_BEFORE_PARK_SECONDS,
                           max_start_age_minutes=15):
    started = parse_aware(window.get('started_utc'), 'Resume window start')
    parking = parse_aware(window.get('parking_start_utc'), 'Resume parking start')
    deadline = parse_aware(window.get('deadline_utc'), 'Resume window deadline')
    timer_deadline = parse_aware(timer_deadline, 'Native timer deadline')
    now = now.astimezone(dt.timezone.utc)
    require(window.get('instance_id') == expected_instance_id,
            'Fresh resume window is not bound to the retained host instance')
    require(dt.timedelta(0) <= now - started <= dt.timedelta(minutes=max_start_age_minutes),
            'Resume window start is stale or in the future')
    require(parking <= started + dt.timedelta(minutes=210) and
            deadline <= started + dt.timedelta(minutes=225),
            'Fresh case window exceeds the declared parking/deadline bounds')
    require(parking > now and deadline > parking and
            (parking - now).total_seconds() >= minimum_before_parking and
            (deadline - now).total_seconds() >= FULL_OBSERVATION_SECONDS + QUALIFICATION_SECONDS,
            'Fresh window cannot contain baseline, full observation, and parking')
    require((deadline - parking).total_seconds() >= PARKING_SECONDS,
            'Case window leaves too little time after the planned parking start')
    require(deadline < timer_deadline - dt.timedelta(seconds=60),
            'Case window must close before the unchanged native timer deadline')
    return {'started_utc': started.isoformat(), 'parking_start_utc': parking.isoformat(),
            'deadline_utc': deadline.isoformat(),
            'seconds_until_parking': int((parking - now).total_seconds()),
            'seconds_until_deadline': int((deadline - now).total_seconds()),
            'instance_id': expected_instance_id}


def validate_host_root(snapshot, live_root):
    prior_rows = []
    for rows in snapshot['current_sno_and_files']['backing_mounts'].values():
        prior_rows.extend(rows)
    expected = [row for row in prior_rows if row.get('target') == '/']
    require(expected and len({(row.get('uuid'), row.get('fstype')) for row in expected}) == 1 and
            len(live_root) == 1 and live_root[0].get('target') == '/' and
            live_root[0].get('uuid') == expected[0].get('uuid') and
            live_root[0].get('fstype') == expected[0].get('fstype') and
            'rw' in live_root[0].get('options', '').split(','),
            'Host root is not the same writable filesystem from the parked snapshot')
    return True


def validate_mount_inventory(snapshot, inventory, pool_specs):
    require(isinstance(inventory.get('guest_states'), dict) and
            inventory['guest_states'] == {name: 'shut off' for name in DOMAINS},
            'Downloaded mount inventory does not prove all six guests off')
    devices = flatten_tree(inventory.get('lsblk', {}).get('blockdevices', []))
    mounts = flatten_tree(inventory.get('mounts', {}).get('filesystems', []))
    for spec in pool_specs:
        matches = [row for row in devices
                   if canonical_volume_id(row.get('serial')) == canonical_volume_id(spec['volume_id'])]
        require(len(matches) == 1 and matches[0].get('fstype') == 'xfs' and
                matches[0].get('uuid') == spec['filesystem_uuid'],
                'Mount inventory does not bind pool EBS serial and XFS UUID')
        mount_rows = [row for row in mounts if row.get('target') == spec['mountpoint']]
        require(len(mount_rows) == 1 and mount_rows[0].get('uuid') == spec['filesystem_uuid'] and
                mount_rows[0].get('fstype') == 'xfs',
                'Mount inventory pool target/UUID is missing or ambiguous')
        require(os.path.realpath(mount_rows[0].get('source', '')) ==
                os.path.realpath(matches[0].get('path', '')),
                'Mount inventory target is not backed by the matching EBS serial')
        options = set(mount_rows[0].get('options', '').split(','))
        if spec['mode'] == 'rw':
            require('rw' in options and 'ro' not in options,
                    'Owned LVMS pool was not read-write in the checkpoint inventory')
        else:
            require('ro' in options and 'norecovery' in options,
                    'Prior pool was not read-only with norecovery in the checkpoint inventory')
    root = next((row for row in mounts if row.get('target') == '/'), None)
    require(root is not None and 'rw' in root.get('options', '').split(','),
            'Host root must remain mounted read-write')
    snapshot_mount_rows = [row for rows in snapshot['current_sno_and_files']['backing_mounts'].values()
                          for row in rows if row.get('target') == '/']
    require(snapshot_mount_rows and
            len({(row.get('uuid'), row.get('fstype')) for row in snapshot_mount_rows}) == 1 and
            root.get('uuid') == snapshot_mount_rows[0].get('uuid') and
            root.get('fstype') == snapshot_mount_rows[0].get('fstype'),
            'Downloaded mount inventory does not bind the parked writable host root')
    owned = snapshot.get('owned_pool', {})
    require(pool_specs and pool_specs[0]['mode'] == 'rw' and
            pool_specs[0]['volume_id'] == owned.get('volume_id') and
            pool_specs[0]['filesystem_uuid'] == owned.get('filesystem_uuid') and
            pool_specs[0]['mountpoint'] == owned.get('path'),
            'Current pool specification differs from the parked volume binding')
    return {'verified_pool_count': len(pool_specs), 'root_mount_target': '/',
            'all_guests_off': True}


def validate_xml(snapshot, xml_by_name):
    expected = snapshot['inactive_domains']
    require(set(xml_by_name) == set(DOMAINS), 'Live XML capture does not cover all six domains')
    for name in DOMAINS:
        raw = xml_by_name[name]
        record = expected[name]
        require(digest(raw.encode()) == record.get('xml_sha256'),
                'Inactive XML changed after park: ' + name)
        root = ET.fromstring(raw)
        require(root.findtext('name') == name and
                root.findtext('uuid', '').lower() == record.get('uuid', '').lower() and
                root.findtext('os/nvram') == record.get('nvram_path'),
                'Inactive XML identity/NVRAM differs from snapshot: ' + name)
    primary = ET.fromstring(xml_by_name[DOMAINS[0]])
    disks = primary.findall("devices/disk[@device='disk']")
    current = snapshot['current_sno_and_files']['current_sno']
    expected = {current['root_disk']['path']: (current['root_disk']['target'], None),
                current['data_disk']['path']: (current['data_disk']['target'],
                                                current['data_disk']['serial'])}
    actual = {}
    for disk in disks:
        source, target = disk.find('source'), disk.find('target')
        require(disk.get('type') == 'file' and source is not None and target is not None and
                source.get('file') not in actual,
                'Initial SNO must retain unique file-backed disks')
        actual[source.get('file')] = (target.get('dev'), disk.findtext('serial') or None)
        require(disk.find('backingStore') is None or
                not list(disk.find('backingStore')),
                'Initial SNO XML exposes an unexpected backing chain')
    require(actual == expected and len(disks) == 2,
            'Initial SNO XML does not bind the retained OS/data files and serial')
    return True


def compare_file_metadata(expected, actual):
    expected_by_path = {row['path']: row for row in expected}
    actual_by_path = {row['path']: row for row in actual}
    require(expected_by_path and set(expected_by_path) == set(actual_by_path),
            'Protected disk/NVRAM metadata path set changed')
    fields = ('regular_file', 'symlink', 'realpath', 'size', 'inode',
              'mtime_ns', 'ctime_ns', 'mode')
    for path, before in expected_by_path.items():
        after = actual_by_path[path]
        require(all(before.get(field) == after.get(field) for field in fields),
                'Protected file metadata changed: ' + path)
    return True


def validate_qemu_geometry(snapshot, root_info, data_info):
    before = snapshot['current_sno_and_files']['current_sno']
    for label, prior, live, size in (
            ('root', before['root_disk_info'], root_info, 120 * 1024**3),
            ('data', before['data_disk_info'], data_info, 10 * 1024**3)):
        require(prior.get('format') == 'qcow2' and prior.get('virtual-size') == size and
                prior.get('backing-filename') in (None, ''),
                'Parked SNO ' + label + ' geometry/backing chain is not independent')
        require(live.get('format') == 'qcow2' and live.get('virtual-size') == size and
                live.get('backing-filename') in (None, ''),
                'Live SNO ' + label + ' geometry/backing chain changed')
    return True


def validate_firewall_scope(source, destination, ports, permanent_before, permanent_after):
    require(source == '192.168.112.80/32' and destination == '192.168.112.1/32' and
            sorted(ports) == ['22623', '6443'],
            'Resume API/MCS connectivity must be the initial-node and gateway /32 only')
    require(permanent_before == permanent_after,
            'Permanent firewall rules changed during bounded connectivity setup')
    return True


def validate_existing_runtime_rules(text):
    for line in text.splitlines():
        if 'port port="6443"' in line or 'port port="22623"' in line:
            require('source address="192.168.112.80/32"' in line and
                    'destination address="192.168.112.1/32"' in line,
                    'Existing runtime API/MCS rule is broader than the authorized /32 pair')
    return True


def validate_fresh_window(now, deadline, minimum=MIN_WINDOW_SECONDS):
    require(deadline.tzinfo is not None and now.tzinfo is not None and deadline > now and
            (deadline - now).total_seconds() >= minimum,
            'Resume window is expired or too short for LVMS-01 and safe parking')
    return True


def command(args, timeout=30, allowed=(0,)):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    require(result.returncode in allowed, 'Host command failed: ' + args[0])
    return result.stdout.strip()


def json_command(args, timeout=30):
    try:
        return json.loads(command(args, timeout=timeout))
    except json.JSONDecodeError as exc:
        raise ValueError('Host command returned malformed JSON: ' + args[0]) from exc


def exclusive_json(path, value):
    park.save_exclusive(Path(path), value)


def stat_metadata(paths):
    source = """import json,os,stat,sys
paths=json.loads(sys.argv[1]); out=[]
for path in paths:
 info=os.lstat(path); target=os.stat(path)
 out.append({'path':path,'realpath':os.path.realpath(path),
  'regular_file':stat.S_ISREG(target.st_mode),'symlink':stat.S_ISLNK(info.st_mode),
  'size':target.st_size,'inode':target.st_ino,'device':target.st_dev,
  'mode':stat.S_IMODE(target.st_mode),'mtime_ns':target.st_mtime_ns,
  'ctime_ns':target.st_ctime_ns})
print(json.dumps(out))
"""
    return json_command(['sudo', 'python3', '-c', source, json.dumps(paths)])


def hash_files(paths):
    out = {}
    for path in paths:
        parts = command(['sudo', 'sha256sum', '--', path], timeout=600).split()
        require(parts and re.fullmatch(r'[0-9a-f]{64}', parts[0]),
                'Protected-file hash returned malformed output')
        out[path] = parts[0]
    return out


def read_live_xml(names):
    output = {}
    for name in names:
        require(command(['sudo', 'virsh', 'domstate', name]) == 'shut off',
                'Every retained guest must remain off before resume: ' + name)
        info = command(['sudo', 'virsh', 'dominfo', name])
        match = re.search(r'^Autostart:\s*(\S+)\s*$', info, re.MULTILINE)
        require(match and match.group(1) == 'disable',
                'Retained guest autostart must remain disabled: ' + name)
        captured = subprocess.run(['sudo', 'virsh', 'dumpxml', name, '--inactive'],
                                  capture_output=True, text=True, timeout=30)
        require(captured.returncode == 0, 'Inactive domain XML capture failed: ' + name)
        # The parked receipt hashes raw stdout, including its trailing newlines.
        output[name] = captured.stdout
    return output


def pool_specs(base, plan, snapshot):
    binding = read_json(base / 'volume-binding.json', 'Owned EBS volume binding')
    owned = snapshot['owned_pool']
    require(binding.get('cloud_attachment_verified') is True and
            binding.get('encrypted') is True and binding.get('size_gib') == 200 and
            binding.get('type') == 'gp3' and
            binding.get('volume_id') == owned.get('volume_id') and
            binding.get('root_volume_id') == owned.get('root_volume_id') and
            owned.get('path') == plan['pool_root'] and
            owned.get('device', {}).get('serial') == owned.get('volume_id') and
            owned.get('device', {}).get('uuid') == owned.get('filesystem_uuid') and
            owned.get('device', {}).get('fstype') == 'xfs',
            'Owned storage receipts differ from the stopped LVMS snapshot')
    specs = [{'volume_id': snapshot['owned_pool']['volume_id'],
              'root_volume_id': snapshot['owned_pool']['root_volume_id'],
              'filesystem_uuid': snapshot['owned_pool']['filesystem_uuid'],
              'mountpoint': plan['pool_root'], 'mode': 'rw'}]
    for filename in ('prior-storage.json', 'failed-setup-storage.json'):
        record = read_json(base / filename, filename)
        binding, intent = record['binding'], record['format_intent']
        require(binding['volume_id'] == intent['volume_id'] and
                binding['root_volume_id'] == specs[0]['root_volume_id'],
                'Prior-pool storage binding is inconsistent')
        specs.append({'volume_id': binding['volume_id'],
                      'root_volume_id': binding['root_volume_id'],
                      'filesystem_uuid': intent['filesystem_uuid'],
                      'mountpoint': intent['pool'], 'mode': 'ro'})
    require(len({spec['volume_id'] for spec in specs}) == 3 and
            len({spec['mountpoint'] for spec in specs}) == 3,
            'Current and prior storage pools are not distinct')
    return specs


def validate_live_inventory(inventory, specs, safe_storage):
    devices = json_command(['sudo', 'lsblk', '--json', '--bytes', '--output',
                            'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME'])
    inventory_devices = flatten_tree(inventory.get('lsblk', {}).get('blockdevices', []))
    live_devices_flat = flatten_tree(devices.get('blockdevices', []))
    result = []
    for spec in specs:
        device = safe_storage.validate_owned_formatted_ebs_device(
            spec['volume_id'], devices, spec['root_volume_id'],
            recorded_fs_uuid=spec['filesystem_uuid'],
            expected_pool_mountpoint=spec['mountpoint'])
        recorded = [row for row in inventory_devices
                    if canonical_volume_id(row.get('serial')) == canonical_volume_id(spec['volume_id'])]
        live = [row for row in live_devices_flat
                if canonical_volume_id(row.get('serial')) == canonical_volume_id(spec['volume_id'])]
        require(len(recorded) == len(live) == 1 and
                recorded[0].get('uuid') == live[0].get('uuid') == spec['filesystem_uuid'] and
                recorded[0].get('fstype') == live[0].get('fstype') == 'xfs' and
                recorded[0].get('type') == live[0].get('type') == 'disk' and
                int(recorded[0].get('size', 0)) == int(live[0].get('size', 0)) == 200 * 1024**3,
                'Live EBS serial/UUID/geometry differs from downloaded mount inventory')
        result.append(dict(spec, device=device))
    return devices, result


def validate_root_device(devices, root_mount, root_volume_id):
    rows = flatten_tree(devices.get('blockdevices', []))
    by_name = {row.get('name'): row for row in rows if row.get('name')}
    source = next((row for row in rows if row.get('path') == root_mount[0].get('source')), None)
    require(source is not None and root_mount[0].get('target') == '/',
            'Live root mount source is absent from the disk inventory')
    current, seen = source, set()
    matched = False
    while current and current.get('name') not in seen:
        seen.add(current.get('name'))
        if canonical_volume_id(current.get('serial')) == canonical_volume_id(root_volume_id):
            matched = True
            break
        parent = str(current.get('pkname') or '').removeprefix('/dev/')
        current = by_name.get(parent)
    require(matched, 'Live writable root does not descend from the retained root EBS volume')
    return True


def mounted_at(path):
    result = subprocess.run(['sudo', 'findmnt', '--json', '--mountpoint', path,
                             '--output', 'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'],
                            capture_output=True, text=True, timeout=20)
    if result.returncode == 1:
        return None
    require(result.returncode == 0, 'Cannot inspect exact mountpoint: ' + path)
    rows = json.loads(result.stdout).get('filesystems', [])
    require(len(rows) == 1, 'Mountpoint is ambiguous: ' + path)
    return rows[0]


def mount_pool(pool, devices):
    path = Path(pool['mountpoint'])
    require(path.is_absolute(), 'Pool mountpoint must be absolute')
    current = mounted_at(str(path))
    if current is None:
        inspect_pool_target(path)
        flags = ['ro', 'norecovery'] if pool['mode'] == 'ro' else ['rw']
        command(['sudo', 'mount', '-t', 'xfs', '-o', ','.join(flags),
                 pool['device']['path'], str(path)], timeout=60)
        current = mounted_at(str(path))
    require(current is not None and current.get('target') == str(path) and
            current.get('fstype') == 'xfs' and current.get('uuid') == pool['filesystem_uuid'] and
            os.path.realpath(current.get('source', '')) == os.path.realpath(pool['device']['path']),
            'Pool mount does not match the exact serial/UUID backing')
    options = set(current.get('options', '').split(','))
    if pool['mode'] == 'rw':
        require('rw' in options and 'ro' not in options,
                'Owned LVMS pool must be read-write')
    else:
        require('ro' in options and 'norecovery' in options,
                'Prior pools must stay read-only with norecovery')
    return {'volume_id': pool['volume_id'], 'filesystem_uuid': pool['filesystem_uuid'],
            'mountpoint': str(path), 'mode': pool['mode'], 'source': current['source'],
            'options': current['options']}


def validate_future_paths(plan):
    for index, node in enumerate(plan['nodes'][1:], start=1):
        paths = [node.get(key) for key in ('disk_path', 'nvram_path', 'media_path', 'serial_log')]
        paths.append(str(Path(plan['pool_root']) / f'master-{index}-lvms-data.qcow2'))
        for path in paths:
            require(isinstance(path, str) and Path(path).is_absolute(),
                    'Future-node path is malformed')
            result = subprocess.run(['sudo', 'test', '-e', path], capture_output=True)
            symlink = subprocess.run(['sudo', 'test', '-L', path], capture_output=True)
            require(result.returncode == 1 and symlink.returncode == 1,
                    'Future-node artifact already exists: ' + path)


def verify_files_and_disks(snapshot):
    state = snapshot['current_sno_and_files']
    expected_metadata = state['file_metadata']
    paths = [row['path'] for row in expected_metadata]
    actual_metadata = stat_metadata(paths)
    compare_file_metadata(expected_metadata, actual_metadata)
    current = state['current_sno']
    hash_paths = [current['root_disk']['path'], current['data_disk']['path']]
    expected_hashes = {current['root_disk']['path']: current['root_sha256'],
                       current['data_disk']['path']: current['data_sha256']}
    for item in state['nvram']:
        hash_paths.append(item['path'])
        expected_hashes[item['path']] = item['sha256']
    live_hashes = hash_files(hash_paths)
    require(live_hashes == expected_hashes,
            'SNO OS/data or retained NVRAM content differs from the stopped checkpoint')
    root_info = json_command(['sudo', 'qemu-img', 'info', '--output=json', current['root_disk']['path']])
    data_info = json_command(['sudo', 'qemu-img', 'info', '--output=json', current['data_disk']['path']])
    validate_qemu_geometry(snapshot, root_info, data_info)
    return {'metadata_paths': len(paths), 'hashed_files': len(hash_paths),
            'root_sha256': live_hashes[current['root_disk']['path']],
            'data_sha256': live_hashes[current['data_disk']['path']]}


def validate_proxy_inputs(base):
    receipt = read_json(base / 'proxy-ca-binding.json', 'Isolated proxy CA binding')
    require(receipt.get('proxy_reloaded') is True and
            receipt.get('configuration_bytes_preserved') is True and
            receipt.get('permissions_preserved') is True and
            receipt.get('signature_rules_changed') is False and
            re.fullmatch(r'[0-9a-f]{64}', receipt.get('config_sha256', '')) and
            re.fullmatch(r'[0-9a-f]{64}', receipt.get('new_ca_sha256', '')),
            'Existing isolated proxy receipt is incomplete')
    config_parts = command(['sudo', 'sha256sum', str(PROXY_CONFIG)]).split()
    ca_parts = command(['sudo', 'sha256sum', str(CURRENT_CA)]).split()
    require(config_parts and ca_parts and
            re.fullmatch(r'[0-9a-f]{64}', config_parts[0]) and
            re.fullmatch(r'[0-9a-f]{64}', ca_parts[0]),
            'Existing proxy configuration/CA hash command returned malformed output')
    live_config, live_ca = config_parts[0], ca_parts[0]
    require(live_config == receipt['config_sha256'] and live_ca == receipt['new_ca_sha256'],
            'Isolated proxy configuration or API CA differs from its preserved receipt')
    return {'config_sha256': live_config, 'api_ca_sha256': live_ca}


def restore_network(plan, timeout_seconds, permanent_before):
    require(plan['network'] == 'gobasebm' and plan['gateway'] == '192.168.112.1' and
            plan['nodes'][0]['ip'] == '192.168.112.80',
            'Retained LVMS bridge/API binding differs')
    net = command(['sudo', 'virsh', 'net-info', 'gobasebm'])
    require(re.search(r'^Autostart:\s+no\s*$', net, re.MULTILINE),
            'Existing private network autostart state differs')
    if not re.search(r'^Active:\s+yes\s*$', net, re.MULTILINE):
        command(['sudo', 'virsh', 'net-start', 'gobasebm'])
    require(command(['sudo', 'firewall-cmd', '--get-zone-of-interface=gobasebm']) == 'libvirt',
            'LVMS private bridge is not in the expected libvirt firewall zone')
    net = command(['sudo', 'virsh', 'net-info', 'gobasebm'])
    require(re.search(r'^Active:\s+yes\s*$', net, re.MULTILINE),
            'Existing private network is not active')
    proxy = validate_proxy_inputs(Path(plan['host_artifacts']))
    if command(['systemctl', 'is-active', 'gobase-proxy.service'], allowed=(0, 3, 4)) != 'active':
        command(['sudo', 'systemctl', 'start', 'gobase-proxy.service'], timeout=45)
    require(command(['systemctl', 'is-active', 'gobase-proxy.service']) == 'active',
            'Existing isolated API proxy did not start')
    validate_existing_runtime_rules(command(['sudo', 'firewall-cmd', '--zone=libvirt',
                                              '--list-rich-rules']))
    rules = [
        'rule priority="-5" family="ipv4" source address="192.168.112.80/32" destination address="192.168.112.1/32" port port="' + port + '" protocol="tcp" accept'
        for port in ('6443', '22623')]
    for rule in rules:
        exists = subprocess.run(['sudo', 'firewall-cmd', '--zone=libvirt',
                                 '--query-rich-rule=' + rule], capture_output=True)
        require(exists.returncode == 1,
                'Exact temporary API/MCS rule already exists; inspect without extending it')
        command(['sudo', 'firewall-cmd', '--zone=libvirt',
                 '--add-rich-rule=' + rule, '--timeout=' + str(timeout_seconds)])
    permanent_after = command(['sudo', 'firewall-cmd', '--permanent',
                               '--zone=libvirt', '--list-rich-rules'])
    validate_firewall_scope('192.168.112.80/32', '192.168.112.1/32',
                            ['6443', '22623'], permanent_before, permanent_after)
    return {'network': 'gobasebm', 'proxy': proxy, 'rules': rules,
            'runtime_timeout_seconds': timeout_seconds,
            'permanent_firewall_unchanged': True}


def run(args):
    base = args.state_dir.resolve()
    require(not args.state_dir.is_symlink(), 'Run state directory cannot be a symlink')
    recovery = args.recover_prior_window is not None
    require(not recovery or (args.apply and args.recover_prior_window == 'case-window-01'),
            '--recover-prior-window only accepts case-window-01 with --apply')
    validate_preresume_markers(base, allow_prior_resume_intent=recovery)
    plan = read_json(base / 'plan.json', 'LVMS plan')
    snapshot_path = args.snapshot or base / 'lvms-setup-parked-snapshot.json'
    inventory_path = args.mount_inventory or base / 'resume-mount-inventory.json'
    window_path = args.window
    require(window_path.name == 'window.json' and window_path.parent.name.startswith('case-window-') and
            window_path.parent.parent.resolve() == base and
            not window_path.parent.is_symlink(),
            'Fresh case-window input must be a direct child of the retained run directory')
    require(not recovery or window_path.parent.name == 'case-window-02',
            'Prior-window recovery must use the fresh case-window-02')
    if recovery:
        validate_recovery_marker_absent(base)
        require(not any(window_path.parent.glob('resume-setup-*')),
                'Fresh recovery window already contains a resume attempt; never replay')
    window_raw = park.read_plain_bytes(window_path, 'Fresh case window')
    window = json.loads(window_raw)
    snapshot_raw = park.read_plain_bytes(snapshot_path, 'Parked snapshot')
    snapshot = json.loads(snapshot_raw)
    refs = validate_plan_and_snapshot(base, plan, snapshot, snapshot_raw, args.snapshot_sha256)
    inventory = read_json(inventory_path, 'Resume mount inventory')
    specs = pool_specs(base, plan, snapshot)
    recovery_proof = load_prior_window_recovery(base, refs['snapshot_sha256'], specs) if recovery else None
    inventory_summary = validate_mount_inventory(snapshot, inventory, specs)
    now = dt.datetime.now(dt.timezone.utc)
    boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    timer = park.capture_timer(now, MIN_WINDOW_SECONDS)
    timer_summary = validate_timer(snapshot['auto_stop_timer'], timer, boot_id, now,
                                   snapshot.get('host_boot_id'), MIN_WINDOW_SECONDS)
    host_binding = read_json(base / 'host-binding.json', 'Retained host binding')
    volume_binding = read_json(base / 'volume-binding.json', 'Owned EBS host binding')
    require(host_binding.get('instance_id') == volume_binding.get('instance_id') and
            volume_binding.get('root_volume_id') == snapshot['owned_pool']['root_volume_id'],
            'Run storage binding does not belong to the retained host')
    window_summary = validate_resume_window(
        window, now, timer_summary['fresh_deadline_utc'], host_binding['instance_id'])
    xml = read_live_xml(DOMAINS)
    validate_xml(snapshot, xml)
    validate_future_paths(plan)
    live_devices, live_pools = validate_live_inventory(inventory, specs, load_module(
        base / 'safe_storage.py', 'lvms_resume_safe_storage'))
    if recovery:
        require(not os.path.lexists(base / 'lvms-resume-mount-recovery-intent.json'),
                'Recovery intent already exists; never replay this recovery')
        require(all(mounted_at(spec['mountpoint']) is None for spec in specs),
                'Recovery requires all three pool mountpoints to remain unmounted')
        require(not (base / 'case-window-01' / 'resume-setup-receipt.json').exists() and
                not any((base / 'case-window-01').glob('resume-setup-*/resume-setup-receipt.json')),
                'Prior window has a boot/resume receipt; recovery is not authorized')
    root_before = json_command(['sudo', 'findmnt', '--json', '--mountpoint', '/',
                                '--output', 'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])['filesystems']
    validate_host_root(snapshot, root_before)
    validate_root_device(live_devices, root_before, snapshot['owned_pool']['root_volume_id'])
    require(len(root_before) == 1 and root_before[0].get('target') == '/' and
            'rw' in root_before[0].get('options', '').split(','),
            'Host root must remain the original writable root filesystem')
    permanent = command(['sudo', 'firewall-cmd', '--permanent',
                         '--zone=libvirt', '--list-rich-rules'])
    runtime = command(['sudo', 'firewall-cmd', '--zone=libvirt', '--list-rich-rules'])
    validate_existing_runtime_rules(runtime)
    validate_firewall_scope('192.168.112.80/32', '192.168.112.1/32',
                            ['6443', '22623'], permanent, permanent)
    preview = {'schema': 'lvms-resume-setup-preview-v1', 'run': refs['run'],
               'snapshot_sha256': refs['snapshot_sha256'],
               'mount_inventory_sha256': digest(inventory_path.read_bytes()),
               'case_window': window_summary,
               'case_window_sha256': digest(window_raw),
               'same_root_volume': True, 'host_rebooted_after_snapshot': True,
               'all_six_off_xml_exact': True,
               'future_node_paths_absent': True,
               'pools': [{'volume_id': p['volume_id'], 'filesystem_uuid': p['filesystem_uuid'],
                          'mountpoint': p['mountpoint'], 'mode': p['mode']}
                         for p in live_pools],
               'inventory': inventory_summary, 'fresh_timer': timer_summary,
               'permanent_firewall_unchanged': True,
               'prior_window_recovery': recovery_proof,
               'apply': bool(args.apply)}
    if not args.apply:
        print(json.dumps(preview, sort_keys=True))
        return 0

    window_id = window_path.parent.name
    attempt_id = now.strftime('%Y%m%dT%H%M%S%fZ')
    window_deadline = parse_aware(window['deadline_utc'], 'Resume window deadline')
    native_deadline = parse_aware(timer_summary['fresh_deadline_utc'], 'Native timer deadline')
    ttl = int((min(window_deadline, native_deadline) - now).total_seconds()) - 60
    require(ttl > 0, 'No safe bounded runtime API/MCS window remains')
    require(digest(park.read_plain_bytes(window_path, 'Fresh case window')) == digest(window_raw) and
            digest(park.read_plain_bytes(base / 'plan.json', 'LVMS plan')) == refs['plan_sha256'],
            'Resume inputs changed after preview; inspect before retrying')
    window_dir = window_path.parent / ('resume-setup-' + attempt_id)
    window_dir.mkdir(mode=0o700, exist_ok=False)
    intent = dict(preview, created_utc=now.isoformat(), window_id=window_id,
                  attempt_id=attempt_id,
                  planned_deadline_utc=timer_summary['fresh_deadline_utc'],
                  case_window_deadline_utc=window_deadline.isoformat(),
                  connectivity_timeout_seconds=ttl,
                  intent='One-shot resume of the exact parked LVMS SNO/PVC; failures require inspection, never replay')
    exclusive_json(window_dir / 'resume-setup-intent.json', intent)
    if recovery:
        exclusive_json(base / 'lvms-resume-mount-recovery-intent.json',
            {'window_id': window_id, 'recovered_prior_window': args.recover_prior_window,
             'intent_sha256': digest((window_dir / 'resume-setup-intent.json').read_bytes()),
             'prior_evidence': recovery_proof, 'created_utc': now.isoformat()})
    else:
        exclusive_json(base / 'lvms-resume-setup-intent.json',
            {'window_id': window_id, 'intent_sha256': digest((window_dir / 'resume-setup-intent.json').read_bytes()),
             'snapshot_sha256': refs['snapshot_sha256'], 'created_utc': now.isoformat()})

    mounted = [mount_pool(pool, live_devices) for pool in live_pools]
    root_after_mount = json_command(['sudo', 'findmnt', '--json', '--mountpoint', '/',
                                     '--output', 'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])['filesystems']
    require(root_after_mount == root_before, 'Root filesystem mapping changed during pool mounts')
    exclusive_json(window_dir / 'mounts-qualified.json', {'mounts': mounted,
                   'root_unchanged': True, 'all_guests_off': True})
    data_proof = verify_files_and_disks(snapshot)
    xml_after_mount = read_live_xml(DOMAINS)
    validate_xml(snapshot, xml_after_mount)
    validate_future_paths(plan)
    timeout_seconds = min(ttl, int((min(window_deadline, native_deadline) -
                                    dt.datetime.now(dt.timezone.utc)).total_seconds()) - 60)
    require(timeout_seconds > 0, 'Fresh timer deadline expired before connectivity setup')
    network = restore_network(plan, timeout_seconds, permanent)
    exclusive_json(window_dir / 'network-qualified.json', network)
    require(command(['sudo', 'virsh', 'domstate', plan['nodes'][0]['name']]) == 'shut off' and
            all(command(['sudo', 'virsh', 'domstate', name]) == 'shut off' for name in DOMAINS[1:]),
            'Guest power state changed before retained SNO boot')
    validate_xml(snapshot, read_live_xml(DOMAINS))
    validate_future_paths(plan)
    require(digest(park.read_plain_bytes(window_path, 'Fresh case window')) == digest(window_raw),
            'Fresh case window changed during resume setup')
    require(digest(park.read_plain_bytes(base / 'plan.json', 'LVMS plan')) == refs['plan_sha256'],
            'Retained LVMS plan changed during resume setup')
    require(command(['sudo', 'virsh', 'domuuid', plan['nodes'][0]['name']]) ==
            plan['nodes'][0]['uuid'], 'Initial SNO UUID changed at the boot gate')
    preboot_now = dt.datetime.now(dt.timezone.utc)
    preboot_timer = park.capture_timer(preboot_now, MIN_WINDOW_SECONDS)
    preboot_boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    preboot_summary = validate_timer(snapshot['auto_stop_timer'], preboot_timer,
                                     preboot_boot, preboot_now, snapshot.get('host_boot_id'),
                                     MIN_WINDOW_SECONDS)
    preboot_window = validate_resume_window(
        window, preboot_now, preboot_summary['fresh_deadline_utc'],
        host_binding['instance_id'], MIN_BEFORE_PARK_SECONDS, max_start_age_minutes=60)
    require(preboot_window['deadline_utc'] == window_summary['deadline_utc'],
            'Case window deadline changed during resume setup')
    command(['sudo', 'virsh', 'start', plan['nodes'][0]['name']])
    require(command(['sudo', 'virsh', 'domstate', plan['nodes'][0]['name']]) == 'running',
            'Retained initial SNO did not enter running state')
    require(all(command(['sudo', 'virsh', 'domstate', name]) == 'shut off' for name in DOMAINS[1:]),
            'A retained secondary guest started during SNO resume')
    final_timer = park.capture_timer(dt.datetime.now(dt.timezone.utc), CASE_WINDOW_SECONDS)
    final_boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    final_summary = validate_timer(snapshot['auto_stop_timer'], final_timer,
                                   final_boot, dt.datetime.now(dt.timezone.utc), snapshot.get('host_boot_id'),
                                   CASE_WINDOW_SECONDS)
    receipt = dict(preview, schema='lvms-resume-setup-receipt-v1',
                   resumed_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
                   window_id=window_id, new_host_boot_id=final_boot,
                   attempt_id=attempt_id, fresh_timer=final_summary,
                   case_window_deadline_utc=window_deadline.isoformat(),
                   mounts=mounted, data=data_proof,
                   network=network, same_sno_domain_uuid=plan['nodes'][0]['uuid'],
                   sno_running=True, other_five_off=True,
                   disk_recreated=False, first_mutation_marker_created=False)
    exclusive_json(window_dir / 'resume-setup-receipt.json', receipt)
    print(json.dumps({'resume_window': str(window_dir), 'receipt': receipt}, sort_keys=True))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--snapshot', type=Path)
    parser.add_argument('--mount-inventory', type=Path)
    parser.add_argument('--window', type=Path, required=True)
    parser.add_argument('--snapshot-sha256', required=True)
    parser.add_argument('--recover-prior-window')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        return run(args)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired,
            json.JSONDecodeError, ET.ParseError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'reason': str(exc)}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
