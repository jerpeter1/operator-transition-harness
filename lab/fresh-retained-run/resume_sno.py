#!/usr/bin/env python3
"""Safely resume the existing retained SNO after a pre-baseline host restart.

--snapshot records an all-guests-off, pre-baseline checkpoint. --boot verifies
that checkpoint, remounts only its already-formatted owned EBS volume, starts
only the existing proxy/network if needed, and boots only the existing SNO.
This helper never formats storage, creates or copies a guest disk, or defines a
domain.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import uuid

from boot_sno import BASE, POOL, call, write_new
from boot_added import verify_new_xml
from safe_storage import GuardError, validate_owned_formatted_ebs_device

RUN = 'gitops-full-20261112'
GIB = 1024 ** 3
OLD_DOMAINS = ('ostest_master_0', 'ostest_master_1', 'ostest_master_2')
PROXY_CONFIG = Path('/etc/haproxy/gobase/haproxy.cfg')
PROXY_CA = Path('/etc/haproxy/gobase/api-ca.pem')
NETWORK = 'gobasebm'
SNAPSHOT_NAME = 'prebaseline-parked.json'
INTENT_NAME = 'prebaseline-resume-intent.json'
RESULT_NAME = 'prebaseline-resumed.json'
HEX64 = re.compile(r'^[0-9a-f]{64}$')


def require(value, message):
    if not value:
        raise GuardError(message)


def utc(value, label):
    if not isinstance(value, str):
        raise GuardError(label + ' must be a timestamp string')
    try:
        result = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise GuardError(label + ' is invalid') from exc
    require(result.tzinfo is not None and result.utcoffset() is not None,
            label + ' must include a timezone')
    return result.astimezone(dt.timezone.utc)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def sha256_host_path(path):
    return call(['sudo', 'sha256sum', str(path)]).split()[0]


def host_boot_id():
    return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def validate_plan(plan, plan_sha256):
    require(isinstance(plan_sha256, str) and HEX64.fullmatch(plan_sha256),
            'Plan byte digest is invalid')
    require(plan.get('run') == RUN and plan.get('cluster') == 'gobase'
            and plan.get('fixture_model') == 'Fresh OS installations on exact retained virtual hardware'
            and plan.get('pool_root') == str(POOL)
            and plan.get('old_domains_retained_offline') == list(OLD_DOMAINS),
            'Retained plan identity changed')
    nodes = plan.get('nodes')
    bindings = plan.get('retained_bindings')
    require(isinstance(nodes, list) and len(nodes) == 3
            and isinstance(bindings, list) and len(bindings) == 3,
            'Plan must contain exactly three retained guests and bindings')
    for index, (node, binding) in enumerate(zip(nodes, bindings)):
        name = 'gobase_master_' + str(index)
        storage_name = 'master-' + str(index)
        require(node.get('name') == name and node.get('hostname') == 'master-' + str(index)
                and node.get('ip') == '192.168.112.' + str(80 + index)
                and isinstance(node.get('uuid'), str) and node['uuid']
                and isinstance(binding.get('xml_sha256'), str) and HEX64.fullmatch(binding['xml_sha256'])
                and binding.get('old_root_disk') and binding.get('old_nvram')
                and isinstance(binding.get('old_nvram_sha256'), str)
                and HEX64.fullmatch(binding['old_nvram_sha256'])
                and binding.get('new_pool_root') == str(POOL),
                'Plan retained guest or old-data binding is incomplete')
        require(node.get('disk_path') == str(POOL / (storage_name + '.qcow2'))
                and node.get('nvram_path') == str(POOL / (storage_name + '-VARS.fd'))
                and node.get('media_path') == str(POOL / (storage_name + '.iso'))
                and node.get('serial_log') == str(POOL / (storage_name + '-serial0.log')),
                'Plan guest path escaped the owned pool')
    require((nodes[0].get('vcpus'), nodes[0].get('memory_mib'), nodes[0].get('disk_gib'))
            == (8, 24576, 120), 'Retained SNO hardware profile changed')
    return plan


def validate_window(window, snapshot_observed_utc, *, now):
    """Ensure the restarted run uses a fresh bounded window without extension."""
    started = utc(window.get('started_utc'), 'new host-window start')
    parking = utc(window.get('parking_start_utc'), 'automatic parking time')
    deadline = utc(window.get('deadline_utc'), 'graceful deadline')
    snapshot_at = utc(snapshot_observed_utc, 'pre-baseline snapshot time')
    require(started > snapshot_at and started <= now,
            'New host window must start after the parked snapshot and not in the future')
    require(started < parking < deadline, 'Host window parking/deadline order is invalid')
    require(parking <= started + dt.timedelta(minutes=210)
            and deadline <= started + dt.timedelta(minutes=225),
            'New host window exceeds the retained 210/225-minute limits')
    require(now < parking and now < deadline
            and (parking - now).total_seconds() > 8100,
            'New host window is expired or lacks the 8,100-second pre-baseline budget')
    return started, parking, deadline


def validate_snapshot(snapshot, plan, plan_sha256):
    require(snapshot.get('schema_version') == 1 and snapshot.get('run') == RUN
            and snapshot.get('plan_sha256') == plan_sha256,
            'Pre-baseline snapshot is not bound to the exact retained plan')
    snapshot_at = utc(snapshot.get('observed_utc'), 'pre-baseline snapshot time')
    try:
        uuid.UUID(snapshot.get('host_boot_id'))
    except (ValueError, TypeError, AttributeError) as exc:
        raise GuardError('Snapshot host boot identity is invalid') from exc
    domains = snapshot.get('inactive_xml_sha256')
    expected_domains = set(OLD_DOMAINS) | {node['name'] for node in plan['nodes']}
    require(isinstance(domains, dict) and set(domains) == expected_domains
            and all(isinstance(value, str) and HEX64.fullmatch(value) for value in domains.values())
            and snapshot.get('all_xml_sha256') == domains,
            'Snapshot must bind inactive XML for exactly all six guests')
    require(snapshot.get('current_sno_xml_sha256') == domains[plan['nodes'][0]['name']],
            'Snapshot current-SNO XML binding is inconsistent')
    for index, node in enumerate(plan['nodes'][1:], 1):
        require(domains[node['name']] == plan['retained_bindings'][index]['xml_sha256'],
                'Snapshot SNO/addition definition does not match the retained plan')
    disk = snapshot.get('sno_disk')
    require(isinstance(disk, dict) and disk.get('path') == plan['nodes'][0]['disk_path']
            and disk.get('format') == 'qcow2' and disk.get('virtual_size') == 120 * GIB
            and type(disk.get('actual_size')) is int and disk['actual_size'] > 0
            and disk.get('backing_filename') in (None, '')
            and snapshot.get('current_sno_disk_info') == {
                'format': disk.get('format'), 'virtual-size': disk.get('virtual_size'),
                'actual-size': disk.get('actual_size'), 'backing-filename': disk.get('backing_filename')},
            'Snapshot does not bind the existing blank-base SNO disk geometry')
    nvram = snapshot.get('sno_nvram')
    require(isinstance(nvram, dict) and nvram.get('path') == plan['nodes'][0]['nvram_path']
            and isinstance(nvram.get('sha256'), str) and HEX64.fullmatch(nvram['sha256'])
            and snapshot.get('current_sno_nvram_sha256') == nvram['sha256'],
            'Snapshot SNO NVRAM binding is invalid')
    old_data = snapshot.get('old_data')
    require(isinstance(old_data, list) and len(old_data) == 3,
            'Snapshot must bind all three preserved old disk/NVRAM pairs')
    for index, (item, binding) in enumerate(zip(old_data, plan['retained_bindings'])):
        require(item.get('index') == index and item.get('root_disk') == binding['old_root_disk']
                and item.get('root_disk_present') is True and item.get('root_disk_format') == 'qcow2'
                and item.get('root_disk_virtual_size') == 120 * GIB
                and type(item.get('root_disk_actual_size')) is int and item['root_disk_actual_size'] > 0
                and item.get('nvram') == binding['old_nvram'] and item.get('nvram_present') is True
                and item.get('nvram_sha256') == binding['old_nvram_sha256'],
                'Snapshot old OS disk/NVRAM binding differs from the retained plan')
    pool = snapshot.get('pool')
    require(isinstance(pool, dict) and pool.get('path') == str(POOL)
            and pool.get('volume_id') and pool.get('volume_id') != pool.get('root_volume_id')
            and isinstance(pool.get('filesystem_uuid'), str) and pool['filesystem_uuid']
            and pool.get('filesystem') == 'xfs', 'Snapshot owned XFS volume binding is invalid')
    proxy = snapshot.get('proxy')
    require(isinstance(proxy, dict) and proxy.get('config_path') == str(PROXY_CONFIG)
            and proxy.get('ca_path') == str(PROXY_CA)
            and isinstance(proxy.get('config_sha256'), str) and HEX64.fullmatch(proxy['config_sha256'])
            and isinstance(proxy.get('ca_sha256'), str) and HEX64.fullmatch(proxy['ca_sha256'])
            and proxy.get('network') == NETWORK
            and isinstance(proxy.get('network_xml_sha256'), str)
            and HEX64.fullmatch(proxy['network_xml_sha256']),
            'Snapshot proxy/network config binding is invalid')
    require(snapshot.get('timer_active') is True,
            'Snapshot did not record the active auto-stop timer')
    window = snapshot.get('window')
    require(isinstance(window, dict), 'Snapshot old host-window binding is invalid')
    old_started = utc(window.get('started_utc'), 'snapshot old-window start')
    old_parking = utc(window.get('parking_start_utc'), 'snapshot old-window parking time')
    old_deadline = utc(window.get('deadline_utc'), 'snapshot old-window deadline')
    require(old_started <= snapshot_at < old_parking < old_deadline
            and old_parking <= old_started + dt.timedelta(minutes=210)
            and old_deadline <= old_started + dt.timedelta(minutes=225),
            'Snapshot old host-window binding is invalid')
    require(snapshot.get('no_addition_mutation') is True and snapshot.get('no_http_probe') is True
            and snapshot.get('all_guests_off') is True
            and snapshot.get('pool_filesystem_uuid') == pool['filesystem_uuid']
            and snapshot.get('proxy_config_sha256') == proxy['config_sha256']
            and snapshot.get('proxy_ca_sha256') == proxy['ca_sha256'],
            'Snapshot is missing required pre-baseline phase bindings')
    return snapshot


def validate_inventory_unchanged(snapshot, current):
    """Pure comparison of pre-restart identities and retained old data."""
    require(current.get('inactive_xml_sha256') == snapshot.get('inactive_xml_sha256'),
            'One or more inactive guest XML definitions changed while parked')
    for key in ('sno_disk', 'sno_nvram', 'old_data'):
        require(current.get(key) == snapshot.get(key), 'Retained ' + key + ' changed while parked')
    for key in ('volume_id', 'root_volume_id', 'filesystem_uuid', 'filesystem'):
        require(current.get('pool', {}).get(key) == snapshot.get('pool', {}).get(key),
                'Owned pool ' + key + ' changed while parked')
    for key in ('config_sha256', 'ca_sha256', 'network_xml_sha256'):
        require(current.get('proxy', {}).get(key) == snapshot.get('proxy', {}).get(key),
                'Proxy/network ' + key + ' changed while parked')


def validate_retained_xml_hashes(plan, xml_hashes):
    """The SNO now uses its fresh disk; only not-yet-booted additions retain old XML."""
    for index in (1, 2):
        node = plan['nodes'][index]
        require(xml_hashes.get(node['name']) == plan['retained_bindings'][index]['xml_sha256'],
                'Remaining added guest XML differs from its original offline binding')
    return xml_hashes


def proxy_state_is_active(returncode, stdout):
    state = stdout.strip() if isinstance(stdout, str) else ''
    require(returncode in (0, 3) and state in ('active', 'inactive', 'failed'),
            'Existing proxy service state could not be read safely')
    return state == 'active'


def load_plan():
    raw = (BASE / 'plan.json').read_bytes()
    plan = json.loads(raw)
    digest = sha256_bytes(raw)
    return validate_plan(plan, digest), digest


def read_object(path):
    value = json.loads(Path(path).read_text())
    require(isinstance(value, dict), str(path) + ' must contain a JSON object')
    return value


def guest_names(plan):
    return list(OLD_DOMAINS) + [node['name'] for node in plan['nodes']]


def ensure_prebaseline_pristine(plan):
    marker = BASE / 'first-mutation.json'
    require(not marker.exists() and not marker.is_symlink(),
            'First-mutation marker exists; never reset or resume this run as pre-baseline')
    join = BASE / 'join'
    require(not join.exists() and not join.is_symlink(), 'Join-media directory exists; inspect prior additions')
    for name in ('http-process.json', 'http-start-receipt.json'):
        path = BASE / name
        require(not path.exists() and not path.is_symlink(), 'Continuous HTTP launch artifact exists: ' + name)
    probe = subprocess.run(['pgrep', '-af', '[p]robe-http.py'], capture_output=True, text=True)
    require(probe.returncode == 1, 'A continuous HTTP probe is active or process inspection failed')
    for node in plan['nodes'][1:]:
        for key in ('disk_path', 'nvram_path', 'media_path', 'serial_log'):
            for flag in ('-e', '-L'):
                result = subprocess.run(['sudo', 'test', flag, node[key]], capture_output=True)
                require(result.returncode == 1, 'Added-node resource exists or could not be inspected: ' + key)
    for name in ('boot-added-master-1-intent.json', 'boot-added-master-1.json',
                 'boot-added-master-2-intent.json', 'boot-added-master-2.json'):
        path = BASE / name
        require(not path.exists() and not path.is_symlink(), 'Added-node boot evidence exists: ' + name)


def require_off_autostart_disabled(name):
    require(call(['sudo', 'virsh', 'domstate', name]) == 'shut off',
            'All six retained guests must be shut off')
    info = call(['sudo', 'virsh', 'dominfo', name])
    auto = info.split('Autostart:')[1].splitlines()[0].strip()
    require(auto == 'disable', 'All six retained guests must have autostart disabled')


def inspect_domain_xml(plan):
    xml_hashes = {}
    xml_texts = {}
    for name in guest_names(plan):
        xml = call(['sudo', 'virsh', 'dumpxml', name, '--inactive'])
        xml_hashes[name] = sha256_bytes(xml.encode())
        xml_texts[name] = xml
    validate_retained_xml_hashes(plan, xml_hashes)
    return xml_hashes, xml_texts


def inspect_old_data(plan):
    result = []
    for index, binding in enumerate(plan['retained_bindings']):
        disk = binding['old_root_disk']
        nvram = binding['old_nvram']
        require(subprocess.run(['sudo', 'test', '-f', disk]).returncode == 0,
                'Preserved old OS disk is missing')
        require(subprocess.run(['sudo', 'test', '-f', nvram]).returncode == 0,
                'Preserved old NVRAM is missing')
        disk_info = json.loads(call(['sudo', 'qemu-img', 'info', '--output=json', disk]))
        require(disk_info.get('format') == 'qcow2' and disk_info.get('virtual-size') == 120 * GIB,
                'Preserved old OS disk geometry changed')
        if binding.get('old_disk_actual_size') is not None:
            require(disk_info.get('actual-size') == binding['old_disk_actual_size'],
                    'Preserved old OS disk allocation changed from its original binding')
        nvram_sha = sha256_host_path(nvram)
        require(nvram_sha == binding['old_nvram_sha256'], 'Preserved old NVRAM differs from plan')
        result.append({'index': index, 'root_disk': disk, 'root_disk_present': True,
                       'root_disk_format': disk_info['format'],
                       'root_disk_virtual_size': disk_info['virtual-size'],
                       'root_disk_actual_size': disk_info['actual-size'],
                       'nvram': nvram, 'nvram_present': True, 'nvram_sha256': nvram_sha})
    return result


def inspect_sno_data(plan):
    node = plan['nodes'][0]
    require(subprocess.run(['sudo', 'test', '-f', node['disk_path']]).returncode == 0,
            'Existing SNO disk is missing')
    require(subprocess.run(['sudo', 'test', '-f', node['nvram_path']]).returncode == 0,
            'Existing SNO NVRAM is missing')
    info = json.loads(call(['sudo', 'qemu-img', 'info', '--output=json', node['disk_path']]))
    require(info.get('format') == 'qcow2' and info.get('virtual-size') == 120 * GIB
            and info.get('backing-filename') in (None, ''),
            'Existing SNO disk must remain qcow2, 120 GiB, and without a backing file')
    return ({'path': node['disk_path'], 'format': info['format'],
             'virtual_size': info['virtual-size'], 'actual_size': info['actual-size'],
             'backing_filename': info.get('backing-filename')},
            {'path': node['nvram_path'], 'sha256': sha256_host_path(node['nvram_path'])})


def inspect_pool_binding():
    binding = read_object(BASE / 'volume-binding.json')
    mounted = read_object(BASE / 'storage-mounted.json')
    require(binding.get('cloud_attachment_verified') is True and binding.get('encrypted') is True
            and binding.get('size_gib') == 200 and binding.get('type') == 'gp3'
            and binding.get('volume_id') != binding.get('root_volume_id'),
            'Recorded owned EBS volume is not an encrypted non-root 200-GiB disk')
    require(mounted.get('mounted_and_verified') is True and mounted.get('pool') == str(POOL),
            'Recorded owned EBS mount receipt is missing')
    rows = json.loads(call(['sudo', 'lsblk', '--json', '--bytes', '--output',
                            'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME']))
    device = validate_owned_formatted_ebs_device(binding['volume_id'], rows, binding['root_volume_id'],
                recorded_fs_uuid=mounted['filesystem_uuid'], expected_pool_mountpoint=str(POOL))
    return binding, mounted, device


def inspect_proxy_network():
    config_sha = sha256_host_path(PROXY_CONFIG)
    ca_sha = sha256_host_path(PROXY_CA)
    xml = call(['sudo', 'virsh', 'net-dumpxml', '--inactive', NETWORK])
    net_info = call(['sudo', 'virsh', 'net-info', NETWORK])
    active = net_info.split('Active:')[1].splitlines()[0].strip() == 'yes'
    proxy_state = subprocess.run(['systemctl', 'is-active', 'gobase-proxy.service'],
                                 capture_output=True, text=True)
    proxy_active = proxy_state_is_active(proxy_state.returncode, proxy_state.stdout)
    return ({'config_path': str(PROXY_CONFIG), 'config_sha256': config_sha,
             'ca_path': str(PROXY_CA), 'ca_sha256': ca_sha, 'network': NETWORK,
             'network_xml_sha256': sha256_bytes(xml.encode()),
             'network_active': active, 'proxy_active': proxy_active}, xml)


def snapshot_mode():
    os.umask(0o077)
    snapshot_path = BASE / SNAPSHOT_NAME
    require(not snapshot_path.exists(), 'Pre-baseline snapshot already exists; inspect it instead of replacing it')
    plan, plan_sha = load_plan()
    ensure_prebaseline_pristine(plan)
    require(call(['systemctl', 'is-active', 'lab-autostop.timer']) == 'active',
            'Auto-stop timer must be active before taking the parked snapshot')
    for name in guest_names(plan):
        require_off_autostart_disabled(name)
    xml_hashes, xml_texts = inspect_domain_xml(plan)
    sno_disk, sno_nvram = inspect_sno_data(plan)
    verify_new_xml(xml_texts[plan['nodes'][0]['name']], plan['nodes'][0],
                   plan['retained_bindings'][0], str(POOL))
    old_data = inspect_old_data(plan)
    binding, mounted, device = inspect_pool_binding()
    require(mounted['filesystem_uuid'] and Path(POOL).is_dir(), 'Owned pool mountpoint is missing')
    pool_rows = json.loads(call(['findmnt', '--json', '--mountpoint', str(POOL), '--output', 'SOURCE,UUID']))['filesystems']
    require(len(pool_rows) == 1 and pool_rows[0]['uuid'] == mounted['filesystem_uuid']
            and os.path.realpath(pool_rows[0]['source']) == os.path.realpath(device['path']),
            'Snapshot pool source is not the recorded owned volume')
    proxy, _ = inspect_proxy_network()
    observed = dt.datetime.now(dt.timezone.utc).isoformat()
    window = read_object(BASE / 'window.json')
    old_started = utc(window.get('started_utc'), 'parked-window start')
    old_parking = utc(window.get('parking_start_utc'), 'parked-window parking time')
    old_deadline = utc(window.get('deadline_utc'), 'parked-window deadline')
    require(old_started <= dt.datetime.fromisoformat(observed)
            and old_started < old_parking < old_deadline,
            'Current host window receipt is invalid for the parked snapshot')
    snapshot = {
        'schema_version': 1, 'run': RUN, 'observed_utc': observed,
        'host_boot_id': host_boot_id(),
        'plan_sha256': plan_sha, 'inactive_xml_sha256': xml_hashes,
        'all_xml_sha256': xml_hashes,
        'current_sno_xml_sha256': xml_hashes[plan['nodes'][0]['name']],
        'sno_disk': sno_disk, 'sno_nvram': sno_nvram, 'old_data': old_data,
        'current_sno_disk_info': {'format': sno_disk['format'],
                                  'virtual-size': sno_disk['virtual_size'],
                                  'actual-size': sno_disk['actual_size'],
                                  'backing-filename': sno_disk['backing_filename']},
        'current_sno_nvram_sha256': sno_nvram['sha256'],
        'pool': {'path': str(POOL), 'volume_id': binding['volume_id'],
                 'root_volume_id': binding['root_volume_id'],
                 'filesystem_uuid': mounted['filesystem_uuid'], 'filesystem': 'xfs',
                 'device_path_at_snapshot': device['path']},
        'pool_filesystem_uuid': mounted['filesystem_uuid'],
        'proxy': {key: proxy[key] for key in ('config_path', 'config_sha256', 'ca_path',
                                               'ca_sha256', 'network', 'network_xml_sha256')},
        'proxy_config_sha256': proxy['config_sha256'], 'proxy_ca_sha256': proxy['ca_sha256'],
        'window': window,
        'no_addition_mutation': True, 'no_http_probe': True, 'all_guests_off': True,
        'timer_active': True,
        'scope': 'Pre-baseline parked inventory only; no addition or qualification claim.',
    }
    validate_snapshot(snapshot, plan, plan_sha)
    write_new(snapshot_path, snapshot)
    print(json.dumps({'snapshot': SNAPSHOT_NAME, 'observed_utc': observed,
                      'plan_sha256': plan_sha, 'all_six_guests_off': True}))


def mounted_owned_pool(snapshot, plan):
    binding, mounted, device = inspect_pool_binding()
    pool = snapshot['pool']
    require(binding['volume_id'] == pool['volume_id']
            and binding['root_volume_id'] == pool['root_volume_id']
            and mounted['filesystem_uuid'] == pool['filesystem_uuid'],
            'Only the snapshot-recorded owned volume/UUID may be mounted')
    points = device['mountpoints']
    require(all(point in (None, '', str(POOL)) for point in points)
            and points.count(str(POOL)) <= 1,
            'Owned XFS volume is mounted elsewhere or ambiguously')
    if str(POOL) not in points:
        call(['sudo', 'mount', '-t', 'xfs', 'UUID=' + pool['filesystem_uuid'], str(POOL)])
    rows = json.loads(call(['sudo', 'lsblk', '--json', '--bytes', '--output',
                            'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME']))
    device = validate_owned_formatted_ebs_device(binding['volume_id'], rows, binding['root_volume_id'],
                recorded_fs_uuid=pool['filesystem_uuid'], expected_pool_mountpoint=str(POOL))
    require(device['mountpoints'].count(str(POOL)) == 1, 'Recorded volume did not mount exactly at the pool')
    mounts = json.loads(call(['findmnt', '--json', '--mountpoint', str(POOL), '--output', 'SOURCE,UUID']))['filesystems']
    require(len(mounts) == 1 and mounts[0]['uuid'] == pool['filesystem_uuid']
            and os.path.realpath(mounts[0]['source']) == os.path.realpath(device['path']),
            'Mounted pool source differs from the owned volume')


def verify_memory_root_floors(node):
    memory = {line.split(':')[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()
              if len(line.split()) > 1 and line.split()[1].isdigit()}
    require(memory.get('MemAvailable', 0) / 1024 > node['memory_mib'] + 4096,
            'Host memory must exceed SNO allocation plus 4 GiB')
    root_free = os.statvfs('/').f_bavail * os.statvfs('/').f_frsize
    require(root_free > 40 * GIB, 'Root free space must exceed 40 GiB')


def verify_host_floors(node):
    verify_memory_root_floors(node)
    pool_free = int(call(['sudo', 'python3', '-c',
            'import os,sys;s=os.statvfs(sys.argv[1]);print(s.f_bavail*s.f_frsize)', str(POOL)]))
    require(pool_free > 40 * GIB, 'Owned-pool free space must exceed 40 GiB')


def boot_mode():
    os.umask(0o077)
    intent_path = BASE / INTENT_NAME
    result_path = BASE / RESULT_NAME
    require(not intent_path.exists() and not result_path.exists(),
            'Resume was already attempted; inspect actual state and preserve the existing intent')
    snapshot_path = BASE / SNAPSHOT_NAME
    require(snapshot_path.is_file() and not snapshot_path.is_symlink(),
            'Pre-baseline parked snapshot is missing or invalid')
    snapshot_stat = snapshot_path.stat()
    require((snapshot_stat.st_mode & 0o777) == 0o600, 'Snapshot must be a private regular file')
    snapshot = read_object(snapshot_path)
    plan, plan_sha = load_plan()
    validate_snapshot(snapshot, plan, plan_sha)
    current_host_boot_id = host_boot_id()
    require(current_host_boot_id != snapshot['host_boot_id'],
            'Host boot identity is unchanged; expected the recorded host restart')
    ensure_prebaseline_pristine(plan)
    now = dt.datetime.now(dt.timezone.utc)
    window = read_object(BASE / 'window.json')
    started, parking, deadline = validate_window(window, snapshot['observed_utc'], now=now)
    require(call(['systemctl', 'is-active', 'lab-autostop.timer']) == 'active',
            'Auto-stop timer must remain active across the host restart')
    for name in guest_names(plan):
        require_off_autostart_disabled(name)
    xml_hashes, _ = inspect_domain_xml(plan)
    old_data = inspect_old_data(plan)
    proxy, _ = inspect_proxy_network()
    binding, mounted, device = inspect_pool_binding()
    pre_mount_pool = {'volume_id': binding['volume_id'], 'root_volume_id': binding['root_volume_id'],
                      'filesystem_uuid': mounted['filesystem_uuid'], 'filesystem': 'xfs'}
    for key in ('volume_id', 'root_volume_id', 'filesystem_uuid', 'filesystem'):
        require(pre_mount_pool[key] == snapshot['pool'][key],
                'Owned pool ' + key + ' changed while parked')
    require(xml_hashes == snapshot['inactive_xml_sha256'],
            'One or more inactive guest XML definitions changed while parked')
    require(old_data == snapshot['old_data'], 'Old root disk/NVRAM state changed while parked')
    require(proxy['config_sha256'] == snapshot['proxy']['config_sha256']
            and proxy['ca_sha256'] == snapshot['proxy']['ca_sha256']
            and proxy['network_xml_sha256'] == snapshot['proxy']['network_xml_sha256'],
            'Proxy certificate/config or network XML changed since snapshot')
    verify_memory_root_floors(plan['nodes'][0])
    node = plan['nodes'][0]
    sno_xml = call(['sudo', 'virsh', 'dumpxml', node['name'], '--inactive'])
    verify_new_xml(sno_xml, node, plan['retained_bindings'][0], str(POOL))
    write_new(intent_path, {
        'run': RUN, 'started_utc': now.isoformat(), 'plan_sha256': plan_sha,
        'host_boot_id': current_host_boot_id,
        'snapshot_sha256': sha256_file(snapshot_path), 'snapshot_observed_utc': snapshot['observed_utc'],
        'window_started_utc': window['started_utc'], 'parking_start_utc': parking.isoformat(),
        'deadline_utc': deadline.isoformat(), 'pool_volume_id': binding['volume_id'],
        'pool_filesystem_uuid': snapshot['pool']['filesystem_uuid'],
        'sno_uuid': node['uuid'], 'sno_xml_sha256': xml_hashes[node['name']],
        'scope': 'Mount the recorded owned volume and boot the existing SNO only; no reinstall or added-node action.',
    })

    # Intent is durable before the first mount, network, proxy, or guest action.
    mounted_owned_pool(snapshot, plan)
    ensure_prebaseline_pristine(plan)
    sno_disk, sno_nvram = inspect_sno_data(plan)
    post_mount_xml_hashes, _ = inspect_domain_xml(plan)
    post_mount_old_data = inspect_old_data(plan)
    post_mount_proxy, _ = inspect_proxy_network()
    current = {
        'inactive_xml_sha256': post_mount_xml_hashes, 'sno_disk': sno_disk, 'sno_nvram': sno_nvram,
        'old_data': post_mount_old_data,
        'pool': {'volume_id': binding['volume_id'], 'root_volume_id': binding['root_volume_id'],
                 'filesystem_uuid': mounted['filesystem_uuid'], 'filesystem': 'xfs'},
        'proxy': {key: post_mount_proxy[key] for key in
                  ('config_sha256', 'ca_sha256', 'network_xml_sha256')},
    }
    validate_inventory_unchanged(snapshot, current)
    verify_host_floors(node)
    current_proxy, _ = inspect_proxy_network()
    require(current_proxy['config_sha256'] == snapshot['proxy']['config_sha256']
            and current_proxy['ca_sha256'] == snapshot['proxy']['ca_sha256']
            and current_proxy['network_xml_sha256'] == snapshot['proxy']['network_xml_sha256'],
            'Proxy/network bytes changed before passive service start')
    if not current_proxy['network_active']:
        call(['sudo', 'virsh', 'net-start', NETWORK])
    require(call(['sudo', 'virsh', 'net-info', NETWORK]).split('Active:')[1].splitlines()[0].strip() == 'yes',
            'Existing retained network did not become active')
    require(sha256_bytes(call(['sudo', 'virsh', 'net-dumpxml', '--inactive', NETWORK]).encode())
            == snapshot['proxy']['network_xml_sha256'], 'Retained network XML changed while starting')
    if not current_proxy['proxy_active']:
        call(['sudo', 'systemctl', 'start', 'gobase-proxy.service'])
    require(call(['systemctl', 'is-active', 'gobase-proxy.service']) == 'active',
            'Existing proxy service did not become active')
    require(sha256_host_path(PROXY_CONFIG) == snapshot['proxy']['config_sha256']
            and sha256_host_path(PROXY_CA) == snapshot['proxy']['ca_sha256'],
            'Proxy config or public CA bytes changed during passive service start')
    validate_window(window, snapshot['observed_utc'], now=dt.datetime.now(dt.timezone.utc))
    call(['sudo', 'virsh', 'start', node['name']])
    require(call(['sudo', 'virsh', 'domstate', node['name']]) == 'running'
            and call(['sudo', 'virsh', 'domuuid', node['name']]) == node['uuid'],
            'Existing SNO guest identity/running state could not be verified')
    for name in guest_names(plan):
        if name != node['name']:
            require(call(['sudo', 'virsh', 'domstate', name]) == 'shut off',
                    'A retained guest other than the SNO was started')
    post_xml_hashes, _ = inspect_domain_xml(plan)
    require(post_xml_hashes == snapshot['inactive_xml_sha256'],
            'One or more retained domain definitions changed during SNO resume')
    require(subprocess.run(['sudo', 'test', '-f', node['nvram_path']]).returncode == 0,
            'Existing SNO NVRAM is missing after resume')
    if call(['systemctl', 'is-active', 'lab-autostop.timer']) != 'active':
        raise GuardError('Auto-stop timer changed during resume')
    final_old_data = inspect_old_data(plan)
    require(final_old_data == snapshot['old_data'], 'Old disk/NVRAM state changed during SNO resume')
    receipt = {
        'run': RUN, 'plan_sha256': plan_sha,
        'snapshot_sha256': sha256_file(snapshot_path), 'resumed_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'host_boot_id': current_host_boot_id,
        'window_started_utc': window['started_utc'], 'deadline_utc': deadline.isoformat(),
        'sno_domain': node['name'], 'sno_uuid': node['uuid'], 'existing_sno_running': True,
        'sno_nvram_sha256_before_boot': snapshot['sno_nvram']['sha256'],
        'sno_nvram_sha256_after_boot': sha256_host_path(node['nvram_path']),
        'same_installed_os_resumed': True, 'os_reinstalled': False,
        'all_other_guests_off': True, 'old_disks_and_nvram_unchanged': True,
        'added_node_resources_created': False, 'first_mutation_marker_absent': True,
        'scope': 'Existing SNO identity resumed after parking; no fresh-install or full-case qualification claim.',
    }
    write_new(result_path, receipt)
    print(json.dumps(receipt))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--snapshot', action='store_true', help='record the verified all-six-guests-off pre-baseline state')
    mode.add_argument('--boot', action='store_true', help='resume the existing SNO after the host restart')
    args = parser.parse_args()
    if args.snapshot:
        snapshot_mode()
    else:
        boot_mode()


if __name__ == '__main__':
    main()
