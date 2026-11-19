#!/usr/bin/env python3
"""Gracefully park the qualified LVMS setup and capture a resume checkpoint.

Default mode is read-only preview. --apply writes one exclusive intent before
gracefully shutting down the initial SNO, then records an all-guests-off snapshot.
It never stops the cloud host, hashes old guest disks, or changes storage mounts.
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
import subprocess
import sys
import time
import uuid


RUN_RE = re.compile(r'lvms-full-[0-9]{8}(?:-[a-z0-9]+)?')
OLD_DOMAINS = tuple('ostest_master_' + str(i) for i in range(3))
EXPECTED_DOMAINS = tuple('gobase_master_' + str(i) for i in range(3)) + OLD_DOMAINS
IDENTITY_SCHEMA = 'lvms-primary-setup-qualified-v1'
SETUP_RECEIPT_MAX_AGE = 300
AWS_STOP_RESERVE_SECONDS = 15 * 60
PARK_AND_HASH_BUDGET_SECONDS = 30 * 60
ON_BOOT_INTERVAL_US = 4 * 60 * 60 * 1000000
GIB = 1024 ** 3
SNAPSHOT_NAME = 'lvms-setup-parked-snapshot.json'
INTENT_NAME = 'lvms-setup-park-intent.json'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def read_plain_bytes(path, label):
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except OSError as exc:
        raise ValueError(label + ' is missing or a symbolic link') from exc
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode), label + ' must be a plain file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            return stream.read()
    finally:
        os.close(fd)


def read_json(path, label):
    try:
        value = json.loads(read_plain_bytes(path, label))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(label + ' must contain valid JSON') from exc
    require(isinstance(value, dict), label + ' must contain a JSON object')
    return value


def save_exclusive(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def command(args, timeout=30, allowed=(0,)):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    require(result.returncode in allowed, 'Host command failed: ' + args[0])
    return result.stdout


def json_command(args, timeout=30):
    try:
        return json.loads(command(args, timeout=timeout))
    except json.JSONDecodeError as exc:
        raise ValueError('Host command returned malformed JSON: ' + args[0]) from exc


def load_local_module(path, name):
    require(not path.is_symlink() and path.is_file(), 'Required staged module is missing or unsafe: ' + path.name)
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def safe_direct_filename(value, label):
    require(isinstance(value, str) and value not in ('', '.', '..') and
            not Path(value).is_absolute() and len(Path(value).parts) == 1 and
            Path(value).name == value, label + ' must be a direct filename')
    return value


def validate_plan(base, plan):
    run = plan.get('run')
    require(isinstance(run, str) and RUN_RE.fullmatch(run) and
            base == Path('/home/ec2-user') / run,
            'LVMS state directory/run binding differs')
    nodes = plan.get('nodes')
    require(isinstance(nodes, list) and len(nodes) == 3,
            'LVMS plan must contain exactly three masters')
    require([node.get('name') for node in nodes] == list(EXPECTED_DOMAINS[:3]) and
            [node.get('hostname') for node in nodes] == ['master-0', 'master-1', 'master-2'],
            'LVMS plan does not bind the retained master order')
    pool = Path(plan.get('pool_root', ''))
    require(pool == Path('/var/lib/libvirt/images') / run,
            'LVMS pool path differs from the run-owned pool')
    for index, node in enumerate(nodes):
        expected = pool / ('master-' + str(index) + '.qcow2')
        expected_nvram = pool / ('master-' + str(index) + '-VARS.fd')
        require(node.get('disk_path') == str(expected) and
                node.get('nvram_path') == str(expected_nvram) and
                isinstance(node.get('uuid'), str) and len(node['uuid']) == 36,
                'LVMS plan guest paths or UUID are not retained-run bound')
        try:
            uuid.UUID(node['uuid'])
        except ValueError as exc:
            raise ValueError('LVMS plan guest UUID is malformed') from exc
    return plan


def validate_setup_receipt(base, filename, run, now):
    filename = safe_direct_filename(filename, '--setup-receipt')
    path = base / filename
    raw = read_plain_bytes(path, 'Setup qualification receipt')
    try:
        receipt = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError('Setup qualification receipt is malformed') from exc
    require(isinstance(receipt, dict) and receipt.get('schema') == IDENTITY_SCHEMA and
            receipt.get('run') == run and receipt.get('qualification_pass') is True,
            'Fresh qualified initial-volume setup receipt is required')
    observed = receipt.get('observed_utc')
    try:
        observed_at = dt.datetime.fromisoformat(observed.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError('Setup receipt timestamp is malformed') from exc
    require(observed_at.tzinfo is not None and observed_at.utcoffset() is not None and
            0 <= (now - observed_at.astimezone(dt.timezone.utc)).total_seconds() <= SETUP_RECEIPT_MAX_AGE,
            'Setup receipt must be fresh and timezone-aware')
    hashes = receipt.get('evidence_sha256')
    require(isinstance(hashes, dict) and hashes, 'Setup receipt evidence hashes are missing')
    for evidence_name, digest in hashes.items():
        safe_direct_filename(evidence_name, 'Setup evidence filename')
        require(isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest),
                'Setup receipt contains a malformed evidence digest')
        evidence = read_plain_bytes(base / evidence_name, 'Setup evidence ' + evidence_name)
        require(sha256_bytes(evidence) == digest, 'Setup evidence hash changed: ' + evidence_name)
    capture_name = safe_direct_filename(receipt.get('identity_capture_filename'),
                                        'Identity capture filename')
    require(capture_name in hashes, 'Identity capture is not covered by setup receipt hashes')
    require(isinstance(receipt.get('identity_contract'), dict), 'Identity contract is missing')
    return receipt, sha256_bytes(raw), capture_name


def validate_setup_identity(base, receipt, capture_name, evaluator):
    capture = read_json(base / capture_name, 'Initial identity capture')
    result = evaluator.evaluate(receipt['identity_contract'], capture, capture)
    require(result.get('verdict') == 'Observed',
            'Initial PVC/PV/StorageClass/CSI/affinity identity did not qualify')
    state = result.get('after', {})
    for key in ('pvc_uid', 'pv_uid', 'storage_class_uid', 'volume_handle', 'node_affinity'):
        require(state.get(key) not in (None, ''), 'Initial identity is missing ' + key)
    return {'contract': receipt['identity_contract'], 'capture_filename': capture_name,
            'evaluation': result, 'pvc_uid': state['pvc_uid'], 'pv_uid': state['pv_uid'],
            'storage_class_uid': state['storage_class_uid'],
            'csi_volume_handle': state['volume_handle'], 'pv_node_affinity': state['node_affinity']}


def revalidate_live_identity(base, plan, summary, evaluator):
    prefix = ['oc', '--kubeconfig=' + str(base / 'install/auth/kubeconfig'), '--request-timeout=15s']
    contract = summary['contract']
    def get(kind, name=None, namespace=None):
        args = prefix + ['get', kind] + ([name] if name else []) + (['-n', namespace] if namespace else []) + ['-o', 'json']
        return json_command(args, timeout=22)
    claim = get('pvc', contract['pvc_name'], contract['pvc_namespace'])
    pv = get('pv', contract['pv_name'])
    storage_class = get('storageclass', contract['storage_class_name'])
    pods = get('pods', namespace=contract['pvc_namespace'])['items']
    selected = [pod for pod in pods if pod['metadata'].get('labels', {}).get('app') == 'lvms-io' and
                pod['metadata']['labels'].get('operator-lab/run') == plan['run'] and
                not pod['metadata'].get('deletionTimestamp')]
    require(len(selected) == 1, 'Current primary consumer is ambiguous')
    capture = {'schema': 'lvms-volume-identity-capture-v1',
               'captured_at': dt.datetime.now(dt.timezone.utc).isoformat(),
               'pvc': claim, 'pv': pv, 'storage_class': storage_class, 'pod': selected[0]}
    initial = read_json(base / summary['capture_filename'], 'Qualified initial identity')
    result = evaluator.evaluate(contract, initial, capture)
    require(result.get('verdict') == 'Observed', 'Current PVC/PV/CSI/placement differs before park')
    node = get('node', plan['nodes'][0]['hostname'])
    require(node['status']['nodeInfo']['systemUUID'].lower() == plan['nodes'][0]['uuid'].lower() and
            any(c['type'] == 'Ready' and c['status'] == 'True' for c in node['status']['conditions']),
            'Current SNO identity/readiness differs before park')
    version = get('clusterversion', 'version')
    conditions = {c['type']: c['status'] for c in version['status']['conditions']}
    require(all(conditions.get(k) == v for k, v in {'Available': 'True', 'Progressing': 'False', 'Failing': 'False'}.items()),
            'Platform installation is not complete before setup park')
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    path = base / ('park-live-identity-' + stamp + '.json')
    save_exclusive(path, {'capture': capture, 'evaluation': result, 'node': node, 'clusterversion': version})
    return {'filename': path.name, 'sha256': sha256_bytes(path.read_bytes()), 'verdict': result['verdict']}


def domain_names(plan):
    return list(EXPECTED_DOMAINS)


def domain_state(name):
    return command(['sudo', 'virsh', 'domstate', name]).strip()


def autostart_disabled(name):
    info = command(['sudo', 'virsh', 'dominfo', name])
    match = re.search(r'^Autostart:\s*(\S+)\s*$', info, re.MULTILINE)
    require(match is not None and match.group(1) == 'disable',
            'Domain autostart must remain disabled: ' + name)


def capture_timer(now, required_remaining=PARK_AND_HASH_BUDGET_SECONDS + AWS_STOP_RESERVE_SECONDS):
    require(command(['systemctl', 'is-active', 'lab-autostop.timer']).strip() == 'active',
            'Native auto-stop timer is not active')
    unit = command(['systemctl', 'cat', 'lab-autostop.timer'])
    on_boot = re.findall(r'^\s*OnBootSec\s*=\s*4h\s*$', unit, re.MULTILINE)
    trigger_lines = re.findall(r'^\s*(On[A-Za-z]+)\s*=.*$', unit, re.MULTILINE)
    require(len(on_boot) == 1 and trigger_lines == ['OnBootSec'],
            'Native four-hour timer unit differs from its expected trigger')
    props = {}
    for prop in ('FragmentPath', 'UnitFileState', 'Unit'):
        props[prop] = command(['systemctl', 'show', 'lab-autostop.timer',
                               '--property=' + prop, '--value']).strip()
    require(Path(props['FragmentPath']).name == 'lab-autostop.timer' and
            props['UnitFileState'] in ('enabled', 'static', 'generated') and
            props['Unit'] == 'lab-autostop.service',
            'Timer unit state or target service differs')
    object_name = ''.join(char if char.isascii() and char.isalnum() else
                          '_' + format(ord(char), '02x') for char in 'lab-autostop.timer')
    object_path = '/org/freedesktop/systemd1/unit/' + object_name
    numeric = {}
    for prop in ('NextElapseUSecMonotonic', 'NextElapseUSecRealtime'):
        result = command(['busctl', '--system', 'get-property', 'org.freedesktop.systemd1',
                          object_path, 'org.freedesktop.systemd1.Timer', prop]).split()
        require(len(result) == 2 and result[0] == 't' and result[1].isdigit(),
                'Timer returned no numeric deadline proof: ' + prop)
        numeric[prop] = int(result[1])
    deadline_us = numeric['NextElapseUSecMonotonic']
    observed_mono_us = int(time.clock_gettime(time.CLOCK_MONOTONIC) * 1000000)
    remaining = (deadline_us - observed_mono_us) / 1000000.0
    require(numeric['NextElapseUSecRealtime'] >= 0,
            'Timer realtime deadline is malformed')
    projected_wall_deadline = now + dt.timedelta(seconds=remaining)
    realtime_deadline = None
    if numeric['NextElapseUSecRealtime'] > 0:
        realtime_deadline = dt.datetime.fromtimestamp(
            numeric['NextElapseUSecRealtime'] / 1000000, dt.timezone.utc)
        realtime_remaining = realtime_deadline.timestamp() - now.timestamp()
        require(abs(realtime_remaining - remaining) <= 10,
                'Timer monotonic and realtime deadlines do not agree')
    require(remaining >= required_remaining,
            'Auto-stop deadline lacks park/hash time plus AWS stop reserve')
    return {'active': True, 'unit_sha256': sha256_bytes(unit.encode()),
            'unit_capture': unit, 'fragment_path': props['FragmentPath'],
            'unit_file_state': props['UnitFileState'],
            'next_elapse_monotonic_us': deadline_us,
            'next_elapse_realtime_us': numeric['NextElapseUSecRealtime'],
            'next_elapse_realtime_utc': realtime_deadline.isoformat() if realtime_deadline else None,
            'projected_wall_deadline_utc': projected_wall_deadline.isoformat(),
            'wall_deadline_source': 'systemd-realtime' if realtime_deadline else 'monotonic-projection',
            'target_service': props['Unit'],
            'observed_monotonic_us': observed_mono_us,
            'remaining_seconds': remaining, 'observed_utc': now.isoformat(),
            'required_remaining_seconds': required_remaining,
            'on_boot_interval_us': ON_BOOT_INTERVAL_US,
            'park_hash_budget_seconds': PARK_AND_HASH_BUDGET_SECONDS,
            'aws_stop_reserve_seconds': AWS_STOP_RESERVE_SECONDS}


def validate_timer_unchanged(before, after):
    for key in ('unit_sha256', 'fragment_path', 'unit_file_state', 'target_service',
                'next_elapse_monotonic_us', 'on_boot_interval_us'):
        require(before.get(key) == after.get(key), 'Auto-stop timer changed during park: ' + key)


def call_domain_volume(pool, volume):
    path = command(['sudo', 'virsh', 'vol-path', '--pool', pool, volume]).strip()
    xml = command(['sudo', 'virsh', 'vol-dumpxml', '--pool', pool, volume])
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(xml)
    except Exception as exc:
        raise ValueError('Libvirt volume XML is malformed') from exc
    require(root.tag == 'volume' and root.findtext('target/path') == path and
            path.startswith('/') and '..' not in Path(path).parts,
            'Libvirt volume path does not match its file-backed metadata')
    return path


def capture_all_xml(plan, inventory, require_all_off=True):
    captures = {}
    for name in domain_names(plan):
        if require_all_off:
            require(domain_state(name) == 'shut off', 'All six guests must be off during XML capture')
        autostart_disabled(name)
        xml = command(['sudo', 'virsh', 'dumpxml', name, '--inactive'])
        disks = inventory.domain_disks(xml, 'inactive', call_domain_volume)
        import xml.etree.ElementTree as ET
        root = ET.fromstring(xml)
        found_name, found_uuid = root.findtext('name'), root.findtext('uuid')
        nvram = root.findtext('os/nvram')
        require(found_name == name and found_uuid, 'Inactive domain XML identity differs: ' + name)
        require(nvram and Path(nvram).is_absolute(), 'Inactive domain NVRAM path is missing: ' + name)
        expected_node = next((n for n in plan['nodes'] if n['name'] == name), None)
        if expected_node:
            require(found_uuid.lower() == expected_node['uuid'].lower(),
                    'LVMS guest UUID differs from retained plan: ' + name)
            if name == plan['nodes'][0]['name']:
                require(nvram == expected_node['nvram_path'],
                        'Initial LVMS guest NVRAM differs from retained plan')
        captures[name] = {'xml': xml, 'xml_sha256': sha256_bytes(xml.encode()),
                          'uuid': found_uuid, 'nvram_path': nvram, 'disks': disks}
    return captures


def qemu_info(path):
    return json_command(['sudo', 'qemu-img', 'info', '--output=json', path])


def stat_paths(paths):
    # Pass only validated absolute path values as argv. JSON output prevents
    # delimiter ambiguity; no file contents are read by this metadata probe.
    source = ('import json,os,stat,sys; paths=json.loads(sys.argv[1]); out=[]; '
              'forbidden=None; '
              'exec("for p in paths:\\n s=os.lstat(p); r=os.stat(p); out.append({\'path\':p,\'realpath\':os.path.realpath(p),\'regular_file\':stat.S_ISREG(r.st_mode),\'symlink\':stat.S_ISLNK(s.st_mode),\'size\':r.st_size,\'inode\':r.st_ino,\'device\':r.st_dev,\'mode\':stat.S_IMODE(r.st_mode),\'mtime_ns\':r.st_mtime_ns,\'ctime_ns\':r.st_ctime_ns})"); print(json.dumps(out))')
    return json_command(['sudo', 'python3', '-c', source, json.dumps(paths)])


def hash_paths(paths):
    result = {}
    for path in paths:
        output = command(['sudo', 'sha256sum', '--', path], timeout=600)
        parts = output.strip().split()
        require(len(parts) >= 2 and re.fullmatch(r'[0-9a-f]{64}', parts[0]),
                'Read-only file hash command returned malformed output')
        result[path] = parts[0]
    return result


def capture_volume_binding(base, plan, safe_storage):
    binding = read_json(base / 'volume-binding.json', 'Owned pool volume binding')
    format_intent = read_json(base / 'format-intent.json', 'Owned pool format intent')
    mounted_receipt = read_json(base / 'storage-mounted.json', 'Owned pool mount receipt')
    require(binding.get('cloud_attachment_verified') is True and binding.get('encrypted') is True and
            binding.get('size_gib') == 200 and binding.get('type') == 'gp3' and
            binding.get('volume_id') != binding.get('root_volume_id'),
            'Run-owned encrypted 200-GiB EBS binding is invalid')
    require(mounted_receipt.get('mounted_and_verified') is True and
            mounted_receipt.get('pool') == plan['pool_root'] and
            format_intent.get('pool') == plan['pool_root'] and
            format_intent.get('volume_id') == binding['volume_id'],
            'Owned pool mount/format receipts differ')
    rows = json_command(['sudo', 'lsblk', '--json', '--bytes', '--output',
                         'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME'])
    device = safe_storage.validate_owned_formatted_ebs_device(
        binding['volume_id'], rows, binding['root_volume_id'],
        recorded_fs_uuid=format_intent['filesystem_uuid'],
        expected_pool_mountpoint=plan['pool_root'])
    mounts = json_command(['sudo', 'findmnt', '--json', '--mountpoint', plan['pool_root'],
                           '--output', 'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])['filesystems']
    require(len(mounts) == 1 and mounts[0].get('target') == plan['pool_root'] and
            mounts[0].get('fstype') == 'xfs' and mounts[0].get('uuid') == format_intent['filesystem_uuid'] and
            'rw' in mounts[0].get('options', '').split(',') and
            os.path.realpath(mounts[0].get('source', '')) == os.path.realpath(device['path']),
            'Owned pool is not mounted read-write from the exact bound XFS volume')
    return {'path': plan['pool_root'], 'volume_id': binding['volume_id'],
            'root_volume_id': binding['root_volume_id'], 'filesystem_uuid': format_intent['filesystem_uuid'],
            'mount': mounts[0], 'device': device, 'mount_options': mounts[0]['options']}


def capture_mounts(paths):
    rows = {}
    for path in sorted(set(paths)):
        rows[path] = json_command(['sudo', 'findmnt', '--json', '--target', path,
                                   '--output', 'SOURCE,TARGET,FSTYPE,OPTIONS,UUID'])['filesystems']
        require(len(rows[path]) == 1, 'No unique mount mapping for backing path')
    mountinfo = read_plain_bytes(Path('/proc/self/mountinfo'), 'Host mountinfo')
    return rows, sha256_bytes(mountinfo), mountinfo.decode('utf-8', errors='strict')


def inspect_files(plan, xml, pool, inventory):
    all_disks = {}
    paths = set()
    for name, capture in xml.items():
        disks = capture['disks']
        require(disks, 'Domain has no file-backed disks: ' + name)
        all_disks[name] = disks
        for disk in disks:
            paths.add(disk['path'])

    initial = plan['nodes'][0]
    data_path = str(Path(plan['pool_root']) / 'master-0-lvms-data.qcow2')
    sno = all_disks[initial['name']]
    require(len(sno) == 2 and {d['path'] for d in sno} == {initial['disk_path'], data_path} and
            all(d['source_type'] == 'file' for d in sno),
            'Stopped initial SNO must contain exactly its bound OS and new data files')
    root_disk = next(d for d in sno if d['path'] == initial['disk_path'])
    data_disk = next(d for d in sno if d['path'] == data_path)
    require(data_disk.get('serial') == 'lvms-master-0-data',
            'Initial SNO data disk serial differs from its owned attachment')
    root_info = qemu_info(root_disk['path'])
    data_info = qemu_info(data_disk['path'])
    require(root_info.get('format') == 'qcow2' and root_info.get('virtual-size') == 120 * GIB and
            root_info.get('backing-filename') in (None, ''),
            'Initial SNO root disk is not its independent 120-GiB qcow2')
    require(data_info.get('format') == 'qcow2' and data_info.get('virtual-size') == 10 * GIB and
            data_info.get('backing-filename') in (None, ''),
            'Initial SNO data disk is not its independent 10-GiB qcow2')

    nvram_paths = [capture['nvram_path'] for capture in xml.values()]
    require(len(set(nvram_paths)) == 6, 'Retained guests must have six distinct NVRAM paths')
    all_file_paths = sorted(paths | set(nvram_paths))
    metadata_before = stat_paths(all_file_paths)
    metadata_by_path = {entry['path']: entry for entry in metadata_before}
    for path in all_file_paths:
        entry = metadata_by_path[path]
        require(entry['regular_file'] and not entry['symlink'] and entry['realpath'] == path,
                'Retained disk/NVRAM must be a regular non-symlink file: ' + path)
    for path in nvram_paths:
        require(metadata_by_path[path]['size'] > 0, 'Retained NVRAM file is empty')
    for path in (root_disk['path'], data_disk['path']):
        require(metadata_by_path[path]['size'] > 0, 'Initial SNO disk file is empty')

    mounts, mountinfo_sha, mountinfo_text = capture_mounts(paths)
    protected = []
    current_sno_identities = {
        (metadata_by_path[root_disk['path']]['device'], metadata_by_path[root_disk['path']]['inode']),
        (metadata_by_path[data_disk['path']]['device'], metadata_by_path[data_disk['path']]['inode'])}
    for name in OLD_DOMAINS:
        rows = []
        for disk in all_disks[name]:
            mount = mounts[disk['path']][0]
            options = set(mount.get('options', '').split(','))
            file_meta = metadata_by_path[disk['path']]
            require(disk['path'] not in (root_disk['path'], data_disk['path']) and
                    (file_meta['device'], file_meta['inode']) not in current_sno_identities,
                    'Protected legacy guest backing aliases the current SNO')
            require(mount.get('target') != plan['pool_root'],
                    'Protected legacy guest backing must not use the current LVMS pool')
            if mount.get('target') == '/':
                require('rw' in options,
                        'Host-root-backed legacy file must remain on the existing writable root filesystem')
                backing_class = 'host-root-backed-file'
            else:
                require('ro' in options and 'norecovery' in options,
                        'Prior legacy pool must remain mounted read-only with norecovery')
                backing_class = 'prior-pool-readonly-norecovery'
            rows.append({'disk': disk, 'mount': mount, 'file_metadata': file_meta,
                         'backing_class': backing_class, 'content_hashed': False})
        protected.append({'domain': name, 'backings': rows})
    old_pools = {}
    root_backed = []
    for item in protected:
        for backing in item['backings']:
            mount = backing['mount']
            if backing['backing_class'] == 'host-root-backed-file':
                root_backed.append({'domain': item['domain'], 'disk': backing['disk'],
                                    'mount': mount, 'file_metadata': backing['file_metadata'],
                                    'read_only': False, 'content_hashed': False})
            else:
                old_pools[mount['target']] = {'target': mount['target'], 'source': mount['source'],
                                              'filesystem': mount['fstype'], 'uuid': mount.get('uuid'),
                                              'options': mount['options'], 'read_only': True,
                                              'norecovery': True}
    current_mount = mounts[data_path][0]
    root_mount = mounts[root_disk['path']][0]
    require(current_mount['target'] == plan['pool_root'] and
            root_mount['target'] == plan['pool_root'] and
            'rw' in current_mount.get('options', '').split(',') and
            'rw' in root_mount.get('options', '').split(','),
            'New LVMS pool backing is not on the expected writable run pool')
    hash_map = hash_paths([root_disk['path'], data_disk['path']] + nvram_paths)

    # Recheck all identities and metadata after content hashing. No old guest
    # disk contents are hashed, opened through qemu-img, or changed.
    xml_after = capture_all_xml(plan, inventory)
    require({name: capture['xml_sha256'] for name, capture in xml_after.items()} ==
            {name: capture['xml_sha256'] for name, capture in xml.items()},
            'Inactive guest XML changed during content hashing')
    states_after = {name: domain_state(name) for name in domain_names(plan)}
    require(all(state == 'shut off' for state in states_after.values()),
            'A guest restarted during content hashing')
    metadata_after = stat_paths(all_file_paths)
    require(metadata_after == metadata_before, 'Relevant disk/NVRAM file metadata changed during hashing')
    mounts_after, mountinfo_after_sha, mountinfo_after_text = capture_mounts(paths)
    require(mounts_after == mounts and mountinfo_after_sha == mountinfo_sha,
            'Host mountinfo or backing mount mapping changed during hashing')
    return {'all_domain_disks': all_disks,
            'current_sno': {'name': initial['name'], 'uuid': initial['uuid'],
                            'root_disk': root_disk, 'root_disk_info': root_info,
                            'data_disk': data_disk, 'data_disk_info': data_info,
                            'root_sha256': hash_map[root_disk['path']],
                            'data_sha256': hash_map[data_disk['path']]},
            'nvram': [{'path': path, 'sha256': hash_map[path],
                       'file_metadata': metadata_by_path[path]} for path in nvram_paths],
            'file_metadata': metadata_before, 'protected_legacy_domains': protected,
            'protected_pools': list(old_pools.values()), 'root_backed_legacy_files': root_backed,
            'backing_mounts': mounts,
            'mountinfo_text': mountinfo_text, 'mountinfo_sha256': mountinfo_sha,
            'mountinfo_sha256_after': mountinfo_after_sha,
            'mountinfo_unchanged': mountinfo_after_text == mountinfo_text,
            'content_hash_scope': 'Initial SNO OS/data qcow2 and all six NVRAM files only; old guest disk contents not hashed',
            'post_hash_checks': {'all_six_off': True, 'xml_unchanged': True,
                                 'file_metadata_unchanged': True, 'mountinfo_unchanged': True}}


def capture_initial_state(plan, inventory, safe_storage, base, setup_receipt_sha, identity_summary,
                          timer_before, prior_xml):
    names = domain_names(plan)
    states = {name: domain_state(name) for name in names}
    require(all(state == 'shut off' for state in states.values()), 'All six guests must be off for snapshot')
    for name in names:
        autostart_disabled(name)
    xml = capture_all_xml(plan, inventory)
    require({name: capture['xml_sha256'] for name, capture in xml.items()} ==
            {name: capture['xml_sha256'] for name, capture in prior_xml.items()},
            'Inactive guest XML changed during graceful shutdown')
    require({name: domain_state(name) for name in names} == states,
            'Guest power state changed during XML capture')
    pool = capture_volume_binding(base, plan, safe_storage)
    disk_capture = inspect_files(plan, xml, pool, inventory)
    timer_after = capture_timer(dt.datetime.now(dt.timezone.utc), AWS_STOP_RESERVE_SECONDS)
    validate_timer_unchanged(timer_before, timer_after)
    boot_id = read_plain_bytes(Path('/proc/sys/kernel/random/boot_id'), 'Host boot ID').decode().strip()
    require(re.fullmatch(r'[0-9a-fA-F-]{36}', boot_id), 'Host boot ID is malformed')
    return {'schema': 'lvms-setup-parked-snapshot-v1',
            'run': plan['run'], 'plan_sha256': sha256_bytes(read_plain_bytes(base / 'plan.json', 'LVMS plan')),
            'setup_receipt_sha256': setup_receipt_sha,
            'setup_receipt_identity': identity_summary,
            'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
            'host_boot_id': boot_id, 'guest_states': states, 'all_guests_off': True,
            'inactive_domains': {name: {'uuid': capture['uuid'], 'nvram_path': capture['nvram_path'],
                                        'xml_sha256': capture['xml_sha256']}
                                 for name, capture in xml.items()},
            'current_sno_and_files': disk_capture, 'owned_pool': pool,
            'auto_stop_timer': timer_after,
            'main_clock_started': False, 'first_mutation_marker_absent': True,
            'scope': 'LVMS setup parked before first mutation; no AWS stop/start or case observation'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--setup-receipt', required=True)
    parser.add_argument('--apply', action='store_true', help='Gracefully shut down initial SNO and save parked snapshot')
    args = parser.parse_args()
    os.umask(0o077)
    require(not args.state_dir.is_symlink(), 'LVMS state directory must not be a symbolic link')
    base = args.state_dir.resolve()
    plan_path = base / 'plan.json'
    plan = validate_plan(base, read_json(plan_path, 'LVMS plan'))
    for filename in (INTENT_NAME, SNAPSHOT_NAME):
        require(not (base / filename).exists() and not (base / filename).is_symlink(),
                'Park intent/snapshot already exists; preserve and inspect rather than retry')
    for filename in ('first-mutation.json', 'http-start-receipt.json', 'http-process.json',
                     'http-continuous.jsonl', 'primary-http-start-receipt.json',
                     'primary-http-process.json', 'primary-http-continuous.jsonl',
                     'main-observation.json', 'main-observation-start.json',
                     'primary-observation.json', 'case-start.json'):
        require(not (base / filename).exists() and not (base / filename).is_symlink(),
                'A first mutation or main observation artifact exists; do not park as setup')
    for node in plan['nodes'][1:]:
        for key in ('disk_path', 'nvram_path', 'media_path', 'serial_log'):
            path = node.get(key)
            require(isinstance(path, str) and Path(path).is_absolute(),
                    'Planned added-node path is malformed')
            exists = subprocess.run(['sudo', 'test', '-e', path], capture_output=True)
            symlink = subprocess.run(['sudo', 'test', '-L', path], capture_output=True)
            require(exists.returncode == 1 and symlink.returncode == 1,
                    'A planned added-node artifact exists before the first-mutation marker: ' + key)

    now = dt.datetime.now(dt.timezone.utc)
    receipt, receipt_sha, identity_filename = validate_setup_receipt(
        base, args.setup_receipt, plan['run'], now)
    evaluator = load_local_module(Path(__file__).with_name('check_lvms_volume_identity.py'), 'lvms_volume_identity_evaluator')
    inventory = load_local_module(Path(__file__).with_name('lvms_device_inventory.py'), 'lvms_device_inventory')
    safe_storage = load_local_module(Path(__file__).with_name('safe_storage.py'), 'lvms_safe_storage')
    identity_summary = validate_setup_identity(base, receipt, identity_filename, evaluator)
    identity_summary['live_before_park'] = revalidate_live_identity(base, plan, identity_summary, evaluator)
    timer = capture_timer(now)
    names = domain_names(plan)
    states = {name: domain_state(name) for name in names}
    require(states[plan['nodes'][0]['name']] == 'running', 'Initial LVMS SNO must be running before park')
    for name in names[1:]:
        require(states[name] == 'shut off', 'Every other retained domain must be shut off')
    for name in names:
        autostart_disabled(name)
    xml_before = capture_all_xml(plan, inventory, require_all_off=False)
    pool = capture_volume_binding(base, plan, safe_storage)
    require({name: domain_state(name) for name in names} == states,
            'Guest power state changed during pre-park inspection')
    timer_apply = capture_timer(dt.datetime.now(dt.timezone.utc))
    validate_timer_unchanged(timer, timer_apply)
    initial = plan['nodes'][0]
    data_path = str(Path(plan['pool_root']) / 'master-0-lvms-data.qcow2')
    initial_disks = xml_before[initial['name']]['disks']
    require(len(initial_disks) == 2 and
            {disk['path'] for disk in initial_disks} == {initial['disk_path'], data_path},
            'Running initial SNO XML must bind only its OS and owned 10-GiB data disk')
    data_disk = next(disk for disk in initial_disks if disk['path'] == data_path)
    require(data_disk.get('serial') == 'lvms-master-0-data', 'Running data disk serial differs')
    preview = {'schema': 'lvms-setup-park-preview-v1', 'run': plan['run'],
               'plan_sha256': sha256_bytes(read_plain_bytes(plan_path, 'LVMS plan')),
               'setup_receipt_sha256': receipt_sha, 'initial_node': initial['hostname'],
               'initial_domain': initial['name'], 'initial_domain_uuid': initial['uuid'],
               'root_disk_path': initial['disk_path'], 'data_disk_path': data_path,
               'data_disk_serial': data_disk['serial'], 'owned_pool_volume_id': pool['volume_id'],
               'other_five_domains_off': True, 'all_autostart_disabled': True,
               'auto_stop_deadline_monotonic_us': timer['next_elapse_monotonic_us'],
               'auto_stop_remaining_seconds': timer['remaining_seconds'],
               'auto_stop_unit_sha256': timer['unit_sha256'],
               'proposed_park': 'graceful ACPI shutdown of initial SNO; no force/pause/reboot',
               'apply': bool(args.apply)}
    if not args.apply:
        print(json.dumps(dict(preview, mutation=False, snapshot_written=False)))
        return 0

    intent = dict(preview, at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  intent='one-shot graceful setup park; failure preserves this intent')
    save_exclusive(base / INTENT_NAME, intent)
    command(['sudo', 'virsh', 'shutdown', initial['name']], timeout=30)
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        if domain_state(initial['name']) == 'shut off':
            break
        time.sleep(min(3, max(0, deadline - time.monotonic())))
    else:
        raise ValueError('Graceful SNO shutdown exceeded 240 seconds; no force/pause/reboot used')
    states_after = {name: domain_state(name) for name in names}
    require(all(state == 'shut off' for state in states_after.values()),
            'All six retained domains must be off before hashing')
    snapshot = capture_initial_state(plan, inventory, safe_storage, base, receipt_sha,
                                     identity_summary, timer_apply, prior_xml=xml_before)
    snapshot['guest_states'] = states_after
    snapshot['park_intent_sha256'] = sha256_bytes(read_plain_bytes(base / INTENT_NAME, 'Park intent'))
    save_exclusive(base / SNAPSHOT_NAME, snapshot)
    snapshot_raw = read_plain_bytes(base / SNAPSHOT_NAME, 'Parked snapshot')
    print(json.dumps({'snapshot_path': str(base / SNAPSHOT_NAME),
                      'snapshot_sha256': sha256_bytes(snapshot_raw),
                      'initial_sno_uuid': initial['uuid'],
                      'root_disk_path': initial['disk_path'],
                      'data_disk_path': data_path,
                      'data_disk_serial': 'lvms-master-0-data',
                      'all_guests_off': True, 'aws_stop_performed': False}))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'reason': str(exc)}), file=sys.stderr)
        raise SystemExit(2)
