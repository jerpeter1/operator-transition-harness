#!/usr/bin/env python3
"""Boot one retained added-node guest after durable first-mutation evidence.

Only --index 1 or 2 is accepted. The helper creates one node's fresh disk,
copies its marker-bound join ISO, rebinds that guest's retained definition, and
boots it. It does not wait for installation, enroll the node, or change topology.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import xml.etree.ElementTree as ET

from boot_sno import BASE, POOL, call, write_new
from safe_storage import GuardError, transform_retained_domain_xml, validate_owned_formatted_ebs_device

RUN = 'gitops-full-20261112'
OLD_DOMAINS = ('ostest_master_0', 'ostest_master_1', 'ostest_master_2')
GIB = 1024 ** 3
MAX_AGE_SECONDS = 600
MIN_REMAINING_SECONDS = 1800
MIN_HTTP_REMAINING_SECONDS = 3600


def require(value, message):
    if not value:
        raise GuardError(message)


def utc(value, label):
    if not isinstance(value, str):
        raise ValueError(label + ' must be a timestamp')
    result = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError(label + ' must include a timezone')
    return result.astimezone(dt.timezone.utc)


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def sha256_host_path(path):
    return call(['sudo', 'sha256sum', str(path)]).split()[0]


def validate_pre_add_receipts(marker, baseline, platform, etcd, *, plan, plan_sha256, index, now):
    """Pure, fail-closed validation for the immutable first-mutation gates."""
    require(index in (1, 2), 'Added-node index must be 1 or 2')
    require(plan.get('run') == RUN and marker.get('run') == RUN, 'Run binding mismatch')
    require(marker.get('plan_sha256') == plan_sha256, 'First-mutation marker plan hash mismatch')
    first_mutation = utc(marker.get('first_mutation_utc'), 'first mutation')
    require(first_mutation <= now, 'First-mutation time is in the future')
    require(marker.get('prior_observation_interrupted') is False, 'Original observation was interrupted')
    gates = marker.get('gates')
    require(isinstance(gates, dict) and gates.get('baseline') == baseline,
            'Accepted first baseline differs from the immutable first-mutation marker')
    require(baseline.get('accepted') is True and baseline.get('complete') is True and
            [baseline.get(key) for key in ('window_seconds', 'expected_slots', 'recorded_samples',
                                           'failed_samples', 'missing_slots', 'duplicate_slots')]
            == [600, 600, 600, 0, 0, 0], 'First 600-sample baseline was not accepted')

    expected_hosts = ['master-' + str(i) for i in range(index)]
    for evidence, label in ((platform, 'Pre-add platform'), (etcd, 'Pre-add etcd')):
        require(evidence.get('run') == RUN and evidence.get('plan_sha256') == plan_sha256,
                label + ' receipt is not bound to this exact plan')
        observed = utc(evidence.get('observed_utc'), label + ' observation')
        age = (now - observed).total_seconds()
        require(0 <= age <= MAX_AGE_SECONDS, label + ' receipt is stale or from the future')
    require(platform.get('snapshot_prerequisites_pass') is True and platform.get('failures') == []
            and platform.get('expected_nodes') == index and isinstance(platform.get('snapshot'), str)
            and platform['snapshot'], 'Pre-add platform receipt does not prove the expected node count')
    require(etcd.get('status') == 'Passed' and
            (etcd.get('members'), etcd.get('voters'), etcd.get('learners'), etcd.get('healthy_endpoints'))
            == (index, index, 0, index)
            and isinstance(etcd.get('member_names'), list)
            and len(etcd['member_names']) == index
            and len(set(etcd['member_names'])) == index
            and sorted(etcd['member_names']) == expected_hosts,
            'Pre-add etcd receipt does not match the exact expected voters')
    return first_mutation


def validate_observation_budget(header, http_proof, window, first_mutation, *, now):
    """Require adequate remaining time on the original fixed-cadence probe."""
    require(header.get('type') == 'start' and header.get('model') == 'fixed-cadence-bounded'
            and (header.get('duration_seconds'), header.get('interval_seconds'),
                 header.get('timeout_seconds'), header.get('max_in_flight')) == (7200, 1, 5, 6),
            'Continuous HTTP header does not match the original bounded observation')
    started = utc(header.get('started_utc'), 'continuous HTTP start')
    end = started + dt.timedelta(seconds=header['duration_seconds'])
    require(started <= first_mutation and started <= now,
            'Continuous HTTP start is newer than the immutable first-mutation marker')
    require(http_proof.get('started_utc') == header.get('started_utc')
            and http_proof.get('duration_seconds') == header.get('duration_seconds')
            and http_proof.get('url') == header.get('url')
            and http_proof.get('expected_sha256') == header.get('expected_body_sha256'),
            'Continuous HTTP header differs from the marker-bound process proof')
    parking = utc(window.get('parking_start_utc'), 'automatic parking time')
    require(end < parking, 'Original HTTP window does not finish before automatic parking')
    require((end - now).total_seconds() >= MIN_HTTP_REMAINING_SECONDS,
            'Less than 60 minutes remain in the original HTTP window for install, qualification, and transition')
    return end


def validate_resource_observation(resource, *, now):
    observed = utc(resource.get('observed_utc'), 'resource observation')
    require(0 <= (now - observed).total_seconds() < 90, 'Resource observation is stale or future')
    require(resource.get('host_floor_breached') is False
            and resource.get('host_available_mib', 0) >= 4096
            and resource.get('host_free_gib', 0) >= 40
            and resource.get('pool_identity_verified') is True
            and resource.get('pool_free_gib', 0) >= 40
            and resource.get('host_oom_kill_delta') == 0,
            'Current resource observation does not prove healthy host and pool floors')


def read_http_header():
    lines = (BASE / 'http-continuous.jsonl').read_text().splitlines()
    require(bool(lines), 'Continuous HTTP output has no start header')
    value = json.loads(lines[0])
    require(isinstance(value, dict), 'Continuous HTTP header is not a JSON object')
    return value


def _proc_stat(pid):
    text = (Path('/proc') / str(pid) / 'stat').read_text()
    close = text.rfind(')')
    require(close >= 0, 'Observer process stat is malformed')
    fields = text[close + 2:].split()  # fields 3 onward
    require(len(fields) > 19, 'Observer process stat is incomplete')
    return fields[0], fields[19]  # state, field 22 starttime


def verify_observer_proofs(marker, http_header):
    for kind, script_name in (('http', 'probe-http.py'), ('resource', 'resource-monitor.py')):
        proof = marker.get(kind)
        require(isinstance(proof, dict) and type(proof.get('pid')) is int and proof['pid'] > 1,
                kind + ' observer proof is missing')
        start_ticks = proof.get('proc_start_ticks')
        require(isinstance(start_ticks, str) and start_ticks.isdecimal(), kind + ' start-tick proof is invalid')
        state, observed_ticks = _proc_stat(proof['pid'])
        require(state != 'Z' and observed_ticks == start_ticks, kind + ' observer PID/start proof changed')
        command_line = (Path('/proc') / str(proof['pid']) / 'cmdline').read_bytes()
        require(sha256_bytes(command_line) == proof.get('proc_cmdline_sha256'),
                kind + ' observer command proof changed')
        source = BASE / script_name
        require(source.is_file() and not source.is_symlink()
                and sha256_file(source) == proof.get('source_sha256'),
                kind + ' observer source proof changed')
        argv = [part.decode(errors='replace') for part in command_line.split(bytes([0])) if part]
        require(str(source) in argv, kind + ' observer is not running the bound source')
        if kind == 'http':
            args = {argv[i]: argv[i + 1] for i in range(len(argv) - 1) if argv[i].startswith('--')}
            require((args.get('--duration'), args.get('--interval'), args.get('--timeout'),
                     args.get('--max-in-flight')) == ('7200', '1', '5', '6')
                    and args.get('--url') == http_header.get('url')
                    and args.get('--expected-sha256') == http_header.get('expected_body_sha256'),
                    'Live HTTP process does not match its bound observation header')


def validate_join_media_receipt(base, node, plan_sha256, marker_sha256, first_mutation):
    """Match a per-node proof to the staged aggregate ISO receipt and real bytes.

    Required per-node receipt: join/join-media-master-N.json containing run,
    plan_sha256, first_mutation_sha256, hostname, source_path, sha256,
    and observed_utc. The shared join-media-receipt.json must list the same
    hostname/path/hash in outputs.
    """
    hostname = node['hostname']
    per_node = json.loads((base / 'join' / ('join-media-' + hostname + '.json')).read_text())
    aggregate = json.loads((base / 'join' / 'join-media-receipt.json').read_text())
    require(per_node.get('run') == RUN and per_node.get('plan_sha256') == plan_sha256
            and per_node.get('first_mutation_sha256') == marker_sha256
            and per_node.get('hostname') == hostname, 'Join-media receipt binding mismatch')
    observed = utc(per_node.get('observed_utc'), 'join-media observation')
    require(observed >= first_mutation, 'Join media was staged before the first-mutation marker')
    source_candidate = Path(per_node.get('source_path', ''))
    require(not source_candidate.is_symlink(), 'Staged join ISO may not be a symlink')
    source_path = source_candidate.resolve()
    require(source_path.is_relative_to(base.resolve()) and source_path.is_file(),
            'Staged join ISO escapes the private run directory')
    digest = per_node.get('sha256')
    require(isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest)
            and sha256_file(source_path) == digest, 'Staged join ISO digest mismatch')
    matches = [row for row in aggregate.get('outputs', [])
               if row.get('hostname') == hostname and isinstance(row.get('path'), str)
               and Path(row['path']).resolve() == source_path and row.get('sha256') == digest
               and row.get('disk_serial') == 'gobase-' + hostname + '-root'
               and row.get('ip') == node.get('ip')
               and row.get('mac_sha256') == sha256_bytes(node['mac'].lower().encode())
               and row.get('disk_bytes') == node['disk_gib'] * GIB]
    require(len(matches) == 1, 'Staged join ISO does not match the aggregate media receipt')
    created = utc(aggregate.get('created_utc'), 'aggregate media creation')
    require(created >= first_mutation, 'Aggregate join media predates the first-mutation marker')
    return source_path, digest


def expected_profile(index):
    return (8, 24576, 120) if index == 0 else (4, 16384, 120)


def expected_guest_state(node_index, target_index, *, before_boot):
    if node_index < target_index or (not before_boot and node_index == target_index):
        return 'running'
    return 'shut off'


def needs_original_xml_hash(node_index, target_index, *, before_boot):
    return node_index >= target_index if before_boot else node_index > target_index


def validate_plan(plan):
    require(plan.get('run') == RUN and plan.get('fixture_model') ==
            'Fresh OS installations on exact retained virtual hardware', 'Fresh retained plan binding mismatch')
    require(plan.get('cluster') == 'gobase' and len(plan.get('nodes', [])) == 3
            and len(plan.get('retained_bindings', [])) == 3
            and plan.get('pool_root') == str(POOL)
            and plan.get('old_domains_retained_offline') == list(OLD_DOMAINS)
            and plan.get('bridge') == 'gobasebm', 'Plan does not contain exactly three retained guests')
    for i, node in enumerate(plan['nodes']):
        vcpus, memory_mib, disk_gib = expected_profile(i)
        name = 'gobase_master_' + str(i)
        expected_paths = {
            'disk_path': str(POOL / (name + '.qcow2')),
            'nvram_path': str(POOL / (name + '-VARS.fd')),
            'serial_log': str(POOL / (name + '-serial0.log')),
            'media_path': str(POOL / (name + '.iso')),
        }
        require(node.get('name') == 'gobase_master_' + str(i)
                and node.get('hostname') == 'master-' + str(i)
                and node.get('ip') == '192.168.112.' + str(80 + i)
                and node.get('vcpus') == vcpus and node.get('memory_mib') == memory_mib
                and node.get('disk_gib') == disk_gib
                and all(node.get(key) == value for key, value in expected_paths.items())
                and plan['retained_bindings'][i].get('new_pool_root') == str(POOL),
                'Retained node hardware/address/storage plan changed')
    return plan


def read_plan():
    path = BASE / 'plan.json'
    raw = path.read_bytes()
    plan = json.loads(raw)
    validate_plan(plan)
    return plan, raw, sha256_bytes(raw)


def verify_storage():
    binding = json.loads((BASE / 'volume-binding.json').read_text())
    mounted = json.loads((BASE / 'storage-mounted.json').read_text())
    require(binding.get('cloud_attachment_verified') is True and binding.get('encrypted') is True
            and binding.get('size_gib') == 200 and binding.get('type') == 'gp3'
            and binding.get('volume_id') != binding.get('root_volume_id'), 'New EBS binding mismatch')
    require(mounted.get('mounted_and_verified') is True and mounted.get('pool') == str(POOL),
            'Owned pool mount receipt missing')
    rows = json.loads(call(['sudo', 'lsblk', '--json', '--bytes', '--output',
                            'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME']))
    device = validate_owned_formatted_ebs_device(binding['volume_id'], rows, binding['root_volume_id'],
                recorded_fs_uuid=mounted['filesystem_uuid'], expected_pool_mountpoint=str(POOL))
    require(device['mountpoints'].count(str(POOL)) == 1, 'Owned EBS volume is not mounted at the pool')
    mounts = json.loads(call(['findmnt', '--json', '--mountpoint', str(POOL), '--output', 'SOURCE,UUID']))['filesystems']
    require(len(mounts) == 1 and mounts[0]['uuid'] == mounted['filesystem_uuid']
            and os.path.realpath(mounts[0]['source']) == os.path.realpath(device['path']),
            'Pool source is not the owned EBS device')
    pool_free = int(call(['sudo', 'python3', '-c',
                    'import os,sys;s=os.statvfs(sys.argv[1]);print(s.f_bavail*s.f_frsize)', str(POOL)]))
    root_free = os.statvfs('/').f_bavail * os.statvfs('/').f_frsize
    require(pool_free > 40 * GIB and root_free > 40 * GIB, 'Root or owned pool free space is below 40 GiB')


def verify_host_budget(node, deadline):
    require(call(['systemctl', 'is-active', 'lab-autostop.timer']) == 'active', 'Auto-stop timer is not active')
    memory = {line.split(':')[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()
              if len(line.split()) > 1 and line.split()[1].isdigit()}
    require(memory.get('MemAvailable', 0) / 1024 > node['memory_mib'] + 4096,
            'Insufficient host memory above the planned guest allocation plus 4 GiB')
    remaining = (deadline - dt.datetime.now(dt.timezone.utc)).total_seconds()
    require(remaining >= MIN_REMAINING_SECONDS,
            'Less than 30 minutes remain before the retained lab parking deadline')


def path_absent(path):
    for flag in ('-e', '-L'):
        result = subprocess.run(['sudo', 'test', flag, str(path)], capture_output=True)
        require(result.returncode == 1, 'Fresh path collision or path inspection failure: ' + str(path))


def verify_old_disks_and_nvram(plan):
    for binding in plan['retained_bindings']:
        require(subprocess.run(['sudo', 'test', '-f', binding['old_root_disk']]).returncode == 0,
                'Retained OS disk is missing')
        info = json.loads(call(['sudo', 'qemu-img', 'info', '--output=json', binding['old_root_disk']]))
        require(info.get('format') == 'qcow2' and info.get('virtual-size') == 120 * GIB,
                'Retained OS disk geometry changed')
        if binding.get('old_disk_actual_size') is not None:
            require(info.get('actual-size') == binding['old_disk_actual_size'],
                    'Retained OS disk allocation changed')
        digest = call(['sudo', 'sha256sum', binding['old_nvram']]).split()[0]
        require(digest == binding['old_nvram_sha256'], 'Retained NVRAM changed')


def verify_guest_state(plan, index, *, before_boot):
    for name in OLD_DOMAINS:
        require(call(['sudo', 'virsh', 'domstate', name]) == 'shut off', 'Prior fixture guest must remain off')
    for i, node in enumerate(plan['nodes']):
        state = call(['sudo', 'virsh', 'domstate', node['name']])
        expected = expected_guest_state(i, index, before_boot=before_boot)
        require(state == expected, 'Prior added guests must run and remaining retained guests stay off')
        xml = call(['sudo', 'virsh', 'dumpxml', node['name'], '--inactive'])
        if needs_original_xml_hash(i, index, before_boot=before_boot):
            require(hashlib.sha256(xml.encode()).hexdigest() == plan['retained_bindings'][i]['xml_sha256'],
                    'Target or later retained XML changed before its addition')
        else:
            require(call(['sudo', 'virsh', 'domuuid', node['name']]) == node['uuid'],
                    'Previously booted guest UUID changed')
    if before_boot:
        require(call(['sudo', 'virsh', 'domstate', plan['nodes'][index]['name']]) == 'shut off',
                'Target retained guest must remain off before its fresh definition')


def verify_new_xml(xml_text, node, binding, pool_root):
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError('Generated retained domain XML is invalid') from exc
    require(root.tag == 'domain' and root.findtext('name') == node['name']
            and root.findtext('uuid') == node['uuid'], 'Generated guest identity changed')
    require(int(root.findtext('memory')) == node['memory_mib'] * 1024
            and int(root.findtext('vcpu')) == node['vcpus'], 'Generated guest resource profile changed')
    interfaces = root.findall('./devices/interface')
    require(len(interfaces) == 1 and interfaces[0].find('mac').get('address').lower() == node['mac'].lower()
            and interfaces[0].find('source').get('bridge') == 'gobasebm',
            'Generated guest network/MAC binding changed')
    disk = [x for x in root.findall('./devices/disk') if x.get('device') == 'disk' and x.find('readonly') is None]
    require(len(disk) == 1 and disk[0].get('type') == 'file'
            and disk[0].find('source').get('file') == node['disk_path']
            and disk[0].findtext('serial') == binding['guest_disk_serial'],
            'Generated fresh disk or guest-visible serial binding changed')
    require(root.findtext('os/nvram') == node['nvram_path'], 'Generated NVRAM path changed')
    media = root.findall("./devices/disk[@device='cdrom']")
    require(len(media) == 1 and media[0].find('source').get('file') == node['media_path']
            and media[0].find('readonly') is not None,
            'Generated installer media path changed')
    logs = root.findall('./devices/serial/log') + root.findall('./devices/console/log')
    require(bool(logs) and all(log.get('file') == node['serial_log'] for log in logs),
            'Generated serial/console log path changed')
    require(len({node['disk_path'], node['nvram_path'], node['media_path'], node['serial_log']}) == 4
            and all(Path(path).is_relative_to(Path(pool_root)) for path in
                    (node['disk_path'], node['nvram_path'], node['media_path'], node['serial_log'])),
            'New guest resources are not distinct paths inside the owned pool')


def _copy_exclusive(source, destination):
    code = (
        'import grp,os,pwd,shutil,sys; '
        'src,dst=sys.argv[1:3]; '
        'fd=os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o640); '
        'out=os.fdopen(fd,"wb"); inp=open(src,"rb"); '
        'shutil.copyfileobj(inp,out,4*1024*1024); out.flush(); os.fsync(out.fileno()); '
        'inp.close(); out.close(); '
        'os.chown(dst,pwd.getpwnam("qemu").pw_uid,grp.getgrnam("qemu").gr_gid); '
        'os.chmod(dst,0o640)'
    )
    call(['sudo', 'python3', '-c', code, str(source), str(destination)], 300)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--index', type=int, required=True, choices=(1, 2),
                        help='retained plan index: 1 for master-1, 2 for master-2')
    args = parser.parse_args()
    os.umask(0o077)
    index = args.index
    node_name = 'master-' + str(index)
    intent_path = BASE / ('boot-added-' + node_name + '-intent.json')
    result_path = BASE / ('boot-added-' + node_name + '.json')
    require(not intent_path.exists() and not result_path.exists(),
            'This added-node boot was already attempted; inspect actual state')

    plan, plan_bytes, plan_sha = read_plan()
    node = plan['nodes'][index]
    binding = plan['retained_bindings'][index]
    marker_path = BASE / 'first-mutation.json'
    require(marker_path.is_file() and not marker_path.is_symlink(),
            'Immutable first-addition marker is missing or invalid')
    marker_stat = marker_path.stat()
    require(stat.S_ISREG(marker_stat.st_mode) and stat.S_IMODE(marker_stat.st_mode) == 0o600,
            'First-addition marker must be a private regular file')
    marker_bytes = marker_path.read_bytes()
    marker = json.loads(marker_bytes)
    marker_sha = sha256_bytes(marker_bytes)
    baseline = json.loads((BASE / 'http-baseline-600-result.json').read_text())
    platform = json.loads((BASE / 'pre-add-platform.json').read_text())
    etcd = json.loads((BASE / 'pre-add-etcd.json').read_text())
    now = dt.datetime.now(dt.timezone.utc)
    first_mutation = validate_pre_add_receipts(marker, baseline, platform, etcd,
                    plan=plan, plan_sha256=plan_sha, index=index, now=now)
    window = json.loads((BASE / 'window.json').read_text())
    deadline = utc(window['deadline_utc'], 'lab parking deadline')
    http_header = read_http_header()
    http_end = validate_observation_budget(http_header, marker['http'], window, first_mutation, now=now)
    verify_observer_proofs(marker, http_header)
    verify_host_budget(node, deadline)
    verify_storage()
    require(call(['systemctl', 'is-active', 'gobase-proxy.service']) == 'active', 'Existing proxy is not ready')
    require(call(['sudo', 'virsh', 'net-info', 'gobasebm']).split('Active:')[1].splitlines()[0].strip() == 'yes',
            'Retained network is not active')
    verify_guest_state(plan, index, before_boot=True)
    verify_old_disks_and_nvram(plan)

    media_source, media_sha = validate_join_media_receipt(BASE, node, plan_sha, marker_sha, first_mutation)
    original_xml = call(['sudo', 'virsh', 'dumpxml', node['name'], '--inactive'])
    require(hashlib.sha256(original_xml.encode()).hexdigest() == binding['xml_sha256'],
            'Target retained XML no longer matches its original offline binding')
    staged_xml = transform_retained_domain_xml(original_xml, guest_off=True, trusted_binding=binding,
                    new_disk_path=node['disk_path'], new_nvram_path=node['nvram_path'],
                    new_media_path=node['media_path'], new_serial_log_path=node['serial_log'])
    verify_new_xml(staged_xml, node, binding, plan['pool_root'])
    xml_path = BASE / (node_name + '-added.xml')
    path_absent(xml_path)
    with xml_path.open('x') as stream:
        os.chmod(xml_path, 0o600)
        stream.write(staged_xml)
        stream.flush()
        os.fsync(stream.fileno())
    subprocess.run(['virt-xml-validate', str(xml_path), 'domain'], capture_output=True,
                   text=True, check=True, timeout=20)
    for key in ('disk_path', 'nvram_path', 'media_path', 'serial_log'):
        path_absent(node[key])

    # Recheck the time-sensitive gates immediately before the durable intent.
    now = dt.datetime.now(dt.timezone.utc)
    require(sha256_bytes((BASE / 'plan.json').read_bytes()) == plan_sha,
            'Plan changed during preflight')
    require(sha256_bytes(marker_path.read_bytes()) == marker_sha,
            'First-mutation marker changed during preflight')
    validate_pre_add_receipts(marker, baseline, platform, etcd,
                    plan=plan, plan_sha256=plan_sha, index=index, now=now)
    http_header = read_http_header()
    http_end = validate_observation_budget(http_header, marker['http'], window, first_mutation, now=now)
    verify_observer_proofs(marker, http_header)
    verify_host_budget(node, deadline)
    verify_storage()
    verify_guest_state(plan, index, before_boot=True)
    verify_old_disks_and_nvram(plan)

    # Potentially slow disk/guest checks above must not age the mutation budget.
    now = dt.datetime.now(dt.timezone.utc)
    validate_pre_add_receipts(marker, baseline, platform, etcd,
                    plan=plan, plan_sha256=plan_sha, index=index, now=now)
    http_header = read_http_header()
    http_end = validate_observation_budget(http_header, marker['http'], window, first_mutation, now=now)
    verify_observer_proofs(marker, http_header)
    require(not (BASE / 'resource-floor-breach.json').exists(), 'Earlier resource floor breach prevents another addition')
    validate_resource_observation(json.loads((BASE / 'resource-latest.json').read_text()), now=now)
    verify_host_budget(node, deadline)

    write_new(intent_path, {
        'run': RUN, 'node_index': index, 'hostname': node_name,
        'started_utc': now.isoformat(), 'first_mutation_utc': marker['first_mutation_utc'],
        'first_mutation_sha256': marker_sha, 'plan_sha256': plan_sha,
        'original_http_end_utc': http_end.isoformat(),
        'pre_add_platform_observed_utc': platform['observed_utc'],
        'pre_add_etcd_observed_utc': etcd['observed_utc'],
        'accepted_first_baseline': {'window_seconds': 600, 'samples': 600,
                                     'failed': 0, 'missing': 0, 'duplicates': 0},
        'retained_uuid': node['uuid'], 'guest_disk_serial': binding['guest_disk_serial'],
        'retained_xml_sha256': binding['xml_sha256'], 'new_xml_sha256': sha256_bytes(staged_xml.encode()),
        'join_iso_sha256': media_sha, 'join_iso_source': str(media_source),
        'scope': 'Create and boot this one retained guest only; installation, enrollment and topology remain unqualified.',
    })

    _copy_exclusive(media_source, node['media_path'])
    require(sha256_host_path(node['media_path']) == media_sha, 'Copied join ISO digest mismatch')
    call(['sudo', 'python3', '-c',
          'import os,sys;fd=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)',
          node['disk_path']])
    call(['sudo', 'qemu-img', 'create', '-f', 'qcow2', node['disk_path'], str(node['disk_gib']) + 'G'])
    call(['sudo', 'chown', 'qemu:qemu', node['disk_path']])
    call(['sudo', 'chmod', '0600', node['disk_path']])
    call(['sudo', 'restorecon', node['media_path'], node['disk_path']])
    disk_info = json.loads(call(['sudo', 'qemu-img', 'info', '--output=json', node['disk_path']]))
    require(disk_info.get('format') == 'qcow2'
            and disk_info.get('virtual-size') == node['disk_gib'] * GIB
            and not disk_info.get('backing-filename'), 'New guest disk must be blank qcow2 without a backing file')
    call(['sudo', 'virsh', 'define', str(xml_path)])
    require(call(['sudo', 'virsh', 'domuuid', node['name']]) == node['uuid'], 'Retained guest UUID changed')
    require('disable' in call(['sudo', 'virsh', 'dominfo', node['name']]).split('Autostart:')[1].splitlines()[0],
            'Retained guest autostart changed')
    call(['sudo', 'virsh', 'start', node['name']])
    require(call(['sudo', 'virsh', 'domstate', node['name']]) == 'running', 'Added retained guest did not boot')
    defined_xml = call(['sudo', 'virsh', 'dumpxml', node['name'], '--inactive'])
    verify_new_xml(defined_xml, node, binding, plan['pool_root'])
    require(sha256_host_path(node['media_path']) == media_sha, 'Installed join media changed after boot')
    require(subprocess.run(['sudo', 'test', '-s', node['nvram_path']]).returncode == 0,
            'New NVRAM was not created at the bound pool path')
    require(subprocess.run(['sudo', 'test', '-f', node['serial_log']]).returncode == 0,
            'New serial log was not created at the bound pool path')
    verify_guest_state(plan, index, before_boot=False)
    verify_old_disks_and_nvram(plan)
    require(call(['systemctl', 'is-active', 'lab-autostop.timer']) == 'active', 'Auto-stop timer changed')

    receipt = {
        'run': RUN, 'node_index': index, 'hostname': node_name,
        'plan_sha256': plan_sha, 'first_mutation_utc': marker['first_mutation_utc'],
        'first_mutation_sha256': marker_sha,
        'booted_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'domain_running': True, 'retained_uuid_verified': True,
        'join_iso_sha256': media_sha, 'blank_disk_virtual_gib': node['disk_gib'],
        'disk_has_no_backing_file': True, 'old_disks_present': True,
        'old_nvram_unchanged': True, 'remaining_retained_guests_off': True,
        'node_installation_complete': False, 'node_registered': False,
        'topology_transition_invoked': False,
        'scope': 'One added guest booted on retained virtual hardware; no installation, enrollment, or transition verdict.',
    }
    write_new(result_path, receipt)
    print(json.dumps(receipt))


if __name__ == '__main__':
    main()
