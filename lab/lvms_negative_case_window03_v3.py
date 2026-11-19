#!/usr/bin/env python3
"""Guarded LVMS-03 missing-mandatory-path case on the existing singleton.

Default previews one tested JSON Patch. `--apply` appends only the retained
non-default class; `--capture` evaluates raw operator, guest and capacity
evidence; `--cleanup` previews removal of only that exact appended class, with
`--cleanup --apply` requiring a captured Observed negative case. This script
never creates a second LVMCluster, deletes volumes, or force-wipes a disk.
"""
import argparse
import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

import check_lvms_new_node_provisioning as provisioning
import check_lvms_volume_identity as volume_identity
import lvms_added_admission as admission
import lvms_added_probes as added
import lvms_data_probe
import lvms_negative_fixture as fixture
import lvms_park_setup as park
import lvms_witness
import lvms_resume_data_binding

OPERATOR_IMAGE = admission.OPERATOR
TEMP_CLASS = fixture.DEVICE_CLASS_NAME
TEMP_SC = 'lvms-' + TEMP_CLASS
EXPECTED_REASON = 'failed to resolve symlink to determine available or setup path'
POLL_SECONDS = 120
SOURCES = (
    'lvms_negative_case_window03_v3.py', 'lvms_resume_data_binding.py', 'lvms_negative_fixture.py', 'lvms_added_probes.py',
    'lvms_frozen_primary_audit.py',
    'lvms_added_admission.py', 'lvms_platform_capture.py', 'lvms_park_setup.py',
    'lvms_primary_final_audit.py',
    'check_lvms_volume_identity.py', 'check_lvms_new_node_provisioning.py',
    'lvms_data_probe.py', 'lvms_witness.py', 'check_lvms_data_window.py',
    'render_lvms_fixture.py', 'collect_lvms_guest_disk.py',
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def file_hash(path):
    return sha(park.read_plain_bytes(path, 'Evidence file'))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def safe_name(value, label):
    return park.safe_direct_filename(value, label)


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def oc_base(base):
    return ['oc', '--kubeconfig=' + str(base / 'install/auth/kubeconfig'), '--request-timeout=30s']


def run_capture(command, timeout=60):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return {'argv': command, 'exit': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr}
    except (OSError, subprocess.TimeoutExpired) as exc:
        stdout = getattr(exc, 'stdout', '') or ''
        stderr = getattr(exc, 'stderr', '') or str(exc)
        if isinstance(stdout, bytes):
            stdout = stdout.decode(errors='replace')
        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors='replace')
        return {'argv': command, 'exit': 124 if isinstance(exc, subprocess.TimeoutExpired) else None,
                'stdout': stdout, 'stderr': stderr, 'error': type(exc).__name__}


def get_json(base, args):
    result = run_capture(oc_base(base) + args)
    require(result['exit'] == 0, 'Kubernetes read failed: ' + result['stderr'][-800:])
    try:
        return json.loads(result['stdout'])
    except json.JSONDecodeError as exc:
        raise ValueError('Kubernetes returned malformed JSON: ' + result['argv'][-1]) from exc


def api_snapshot(base):
    """Keep raw API responses, including optional capacity-query failures."""
    commands = {
        'lvmclusters': ['get', 'lvmclusters.lvm.topolvm.io', '-A', '-o', 'json'],
        'lvmvolumegroups': ['get', 'lvmvolumegroups.lvm.topolvm.io', '-A', '-o', 'json'],
        'lvmvolumegroupnodestatuses': ['get', 'lvmvolumegroupnodestatuses.lvm.topolvm.io', '-A', '-o', 'json'],
        'logicalvolumes': ['get', 'logicalvolumes.topolvm.io', '-A', '-o', 'json'],
        'storageclasses': ['get', 'storageclasses', '-o', 'json'],
        'persistentvolumes': ['get', 'persistentvolumes', '-o', 'json'],
        'persistentvolumeclaims': ['get', 'persistentvolumeclaims', '-A', '-o', 'json'],
        'csistoragecapacities': ['get', 'csistoragecapacities.storage.k8s.io', '-A', '-o', 'json'],
    }
    raw = {name: run_capture(oc_base(base) + args) for name, args in commands.items()}
    values = {}
    for name, result in raw.items():
        if result['exit'] == 0:
            try:
                values[name] = json.loads(result['stdout'])
            except json.JSONDecodeError:
                values[name] = None
        else:
            values[name] = None
    cap = raw['csistoragecapacities']
    if cap['exit'] == 0:
        raw['csistoragecapacities']['availability'] = 'Available'
    elif 'the server doesn\'t have a resource type' in cap['stderr'].lower() or \
            ('csistoragecapacities' in cap['stderr'].lower() and 'not found' in cap['stderr'].lower()):
        raw['csistoragecapacities']['availability'] = 'NotPublished'
    else:
        raw['csistoragecapacities']['availability'] = 'CaptureUnavailable'
    return {'captured_utc': utc(), 'raw': raw, 'objects': values}


def source_hashes(source_dir):
    return {name: file_hash(source_dir / name) for name in SOURCES}


def baseline_volume(base):
    contract = park.read_json(base / 'primary-initial-volume-contract.json', 'Original volume contract')
    initial = park.read_json(base / 'primary-initial-volume-identity.json', 'Original volume capture')
    result = volume_identity.evaluate(contract, initial, initial)
    require(result.get('verdict') == 'Observed', 'Original baseline PVC/PV/CSI identity is incomplete')
    return {'contract': contract, 'capture': initial, 'identity': result}


def stable_provisioning_assessment(value):
    result = copy.deepcopy(value)
    for name in ('master-1', 'master-2'):
        verification = result.get('nodes', {}).get(name, {}).get('data_verification', {})
        timestamp = verification.pop('verified_at', None)
        require(isinstance(timestamp, str), 'Provisioning verification timestamp is absent')
        observed = dt.datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
        require(observed.tzinfo is not None and observed.utcoffset() is not None,
                'Provisioning verification timestamp must include a timezone')
    return result


def validate_lvms02(base, plan):
    stored_path = base / 'lvms02-assessment.json'
    stored = park.read_json(stored_path, 'LVMS-02 assessment')
    require(stored.get('assessment') == 'Observed', 'LVMS-02 is not Observed')
    image = added.workload_image_binding(base)
    entries = {}
    captures = {}
    for index, node in ((1, 'master-1'), (2, 'master-2')):
        capture = park.read_json(base / f'lvms02-master-{index}-capture.json', 'LVMS-02 node capture')
        captures[node] = capture
        entries[node] = added.validate_saved_capture(
            base, index, capture, image, plan['run'] + '-p' + str(index))
    baseline = baseline_volume(base)['identity']['before']
    evidence = {'schema': provisioning.INPUT_SCHEMA,
                'baseline': {'pv_uid': baseline['pv_uid'], 'volume_handle': baseline['volume_handle'],
                             'storage_class_uid': baseline['storage_class_uid']},
                'expected_image': added.IMAGE, 'nodes': entries}
    reevaluated = provisioning.evaluate(evidence)
    require(reevaluated.get('assessment') == 'Observed' and
            stable_provisioning_assessment(reevaluated) == stable_provisioning_assessment(stored),
            'LVMS-02 raw captures do not reproduce the stored Observed result')
    return {'assessment': reevaluated, 'assessment_sha256': file_hash(stored_path),
            'capture_sha256': {str(i): file_hash(base / f'lvms02-master-{i}-capture.json')
                               for i in (1, 2)}, 'captures': captures}


def prerequisite_gate(base, plan, archive_name, platform_name):
    archive_name = safe_name(archive_name, 'Full LVMS-01 archive')
    platform_name = safe_name(platform_name, 'Fresh platform receipt')
    contract_path = base / 'primary-observation-contract.json'
    contract = park.read_json(contract_path, 'Primary observation contract')
    observation = park.read_plain_bytes(base / 'primary-observation.jsonl', 'Primary observation')
    archive = park.read_plain_bytes(base / archive_name, 'Full LVMS-01 read-only archive')
    primary = added.validate_primary(contract, observation, archive)
    lvms01_audit = added.validate_primary_final_audit(base, plan, archive_name)
    platform_proof = added.verify_platform(base, plan, platform_name, dt.datetime.now(dt.timezone.utc))
    original = added.live_original(base, plan)
    negative02 = validate_lvms02(base, plan)
    return {'primary': primary, 'primary_archive': {'filename': archive_name,
                'sha256': sha(archive), 'observation_sha256': sha(observation),
                'contract_sha256': file_hash(contract_path)},
            'platform': platform_proof, 'original': original, 'lvms01_audit': lvms01_audit,
            'lvms02': negative02, 'sources': source_hashes(Path(__file__).resolve().parent)}


def current_cluster_node(base, plan, index):
    node_plan = plan['nodes'][index]
    all_clusters = get_json(base, ['get', 'lvmclusters.lvm.topolvm.io', '-A', '-o', 'json'])
    require(len(all_clusters.get('items', [])) == 1, 'Exactly one LVMCluster singleton is required')
    cluster = all_clusters['items'][0]
    node = get_json(base, ['get', 'node', node_plan['hostname'], '-o', 'json'])
    expected_uid = park.read_json(base / f'added-master-{index}-admitted.json', 'Node admission')['result']['metadata']['uid']
    require(node['metadata']['uid'] == expected_uid and
            node['status']['nodeInfo']['systemUUID'].lower() == node_plan['uuid'].lower() and
            node['metadata'].get('labels', {}).get('operator-lab/lvms-data-admitted') == plan['run'] and
            any(c.get('type') == 'Ready' and c.get('status') == 'True'
                for c in node['status']['conditions']),
            'Selected added Node UID, UUID, admission or Ready state changed')
    return cluster, node


def validate_operator_binding(base):
    csv = get_json(base, ['get', 'csv', 'lvms-operator.v5.0.0', '-n', 'openshift-lvm-storage', '-o', 'json'])
    require(csv.get('status', {}).get('phase') == 'Succeeded' and
            csv.get('metadata', {}).get('annotations', {}).get('containerImage') == OPERATOR_IMAGE,
            'Pinned LVMS operator CSV/image is not current')
    return csv


def validate_original_class(plan, cluster):
    admission.validate_cluster(plan, cluster)


def guest_script(node, plan):
    hostname, guest_uuid, path = node['hostname'], node['uuid'], fixture.MISSING_PATH
    data_id = '/dev/disk/by-id/virtio-lvms-master-' + str(plan['nodes'].index(node)) + '-data'
    return '''import datetime,json,os,subprocess
commands={}
def run(k,a):
 try:
  p=subprocess.run(a,capture_output=True,text=True,timeout=30)
  commands[k]={'argv':a,'exit':p.returncode,'stdout':p.stdout,'stderr':p.stderr}
 except Exception as e: commands[k]={'argv':a,'exit':None,'stdout':'','stderr':str(e)}
for k,a in [('hostname',['hostname']),('dmi_uuid',['cat','/sys/class/dmi/id/product_uuid']),('boot_id',['cat','/proc/sys/kernel/random/boot_id']),('lsblk',['lsblk','--json','--bytes','--tree','--paths','--output','NAME,PATH,TYPE,SIZE,SERIAL,RO,FSTYPE,MOUNTPOINTS,PKNAME']),('pvs',['pvs','--reportformat','json','-o','pv_name,pv_uuid,vg_name,pv_size,pv_free,pv_attr']),('vgs',['vgs','--reportformat','json','-o','vg_name,vg_uuid,pv_count,lv_count,vg_size,vg_free,vg_attr']),('lvs',['lvs','--reportformat','json','-a','-o','lv_name,vg_name,lv_uuid,lv_size,lv_attr,devices'])]: run(k,a)
target=__MISSING_PATH__
try:
 st=os.lstat(target); path_state={'lexists':True,'exists':os.path.exists(target),'is_symlink':os.path.islink(target),'mode':st.st_mode,'realpath':os.path.realpath(target)}
except FileNotFoundError: path_state={'lexists':False,'exists':False,'is_symlink':False,'mode':None,'realpath':os.path.realpath(target)}
run('readlink_missing',['readlink','-f','--',target])
data_resolved=os.path.realpath(__DATA_ID__)
print(json.dumps({'observed_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'expected_hostname':__HOST__,'expected_guest_uuid':__UUID__,'missing_path':target,'missing_path_state':path_state,'data_by_id':__DATA_ID__,'data_resolved':data_resolved,'commands':commands},sort_keys=True))
'''.replace('__MISSING_PATH__', repr(path)).replace('__HOST__', repr(hostname)).replace(
        '__UUID__', repr(guest_uuid)).replace('__DATA_ID__', repr(data_id))


def capture_guest(base, plan, index):
    node = plan['nodes'][index]
    domain = node['name']
    require(park.domain_state(domain) == 'running', 'Selected admitted guest is not running')
    xml = park.command(['sudo', 'virsh', 'dumpxml', domain])
    root = ET.fromstring(xml)
    require(root.findtext('uuid', '').lower() == node['uuid'].lower(), 'Live domain UUID differs from plan')
    disks = [d for d in root.findall('./devices/disk') if d.get('device') == 'disk']
    target_data = str(Path(plan['pool_root']) / f'master-{index}-lvms-data.qcow2')
    require(len(disks) == 2, 'Live guest does not have exactly the owned OS and data disks')
    found = {}
    for disk in disks:
        source, target = disk.find('source'), disk.find('target')
        require(source is not None and target is not None, 'Live disk XML is incomplete')
        path, serial = source.get('file'), disk.findtext('serial')
        found[path] = {'target': target.get('dev'), 'serial': serial,
                       'read_only': disk.find('readonly') is not None}
    require(found.get(node['disk_path']) == {'target': 'sda', 'serial': 'gobase-' + node['hostname'] + '-root', 'read_only': False} and
            found.get(target_data, {}).get('serial') == 'lvms-' + node['hostname'] + '-data' and
            found.get(target_data, {}).get('read_only') is False,
            'Live guest disk map differs from owned OS/data identity')
    admitted = park.read_json(base / f'added-master-{index}-admitted.json', 'Added disk admission')
    receipt_name = safe_name(admitted['device_receipt_filename'], 'Device receipt')
    device_receipt = park.read_json(base / receipt_name, 'Original host/guest disk receipt')
    attachment = park.read_json(base / f'added-master-{index}-disk-attached.json', 'Owned data attachment')
    candidate, resume_rebind = lvms_resume_data_binding.rebind_candidate(base, plan, device_receipt['host']['candidate'])
    admission.recheck_host_map(node, candidate, attachment['serial'])
    ssh = ['ssh', '-F', '/dev/null', '-i', '/home/ec2-user/.ssh/id_rsa', '-o', 'IdentitiesOnly=yes',
           '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'HostKeyAlgorithms=ssh-ed25519',
           '-o', 'UserKnownHostsFile=' + str(base / f'known_hosts.master-{index}'),
           '-o', 'HostKeyAlias=' + plan['run'] + '-master-' + str(index), '-o', 'ConnectTimeout=10',
           'core@' + node['ip']]
    script = guest_script(node, plan)
    encoded = __import__('base64').b64encode(script.encode()).decode()
    remote = ['sudo', 'python3', '-c', 'import base64;exec(base64.b64decode(' + repr(encoded) + '))']
    raw = json.loads(park.command(ssh + [shlex.join(remote)], timeout=90))
    return {'captured_utc': utc(), 'domain_xml': xml, 'host_candidate': candidate,
            'guest': raw, 'guest_ssh_exit': 0,
            'resume_device_rebind': resume_rebind,
            'host_backing_receipt_sha256': file_hash(base / receipt_name),
            'admission_receipt_sha256': file_hash(base / f'added-master-{index}-admitted.json')}


def semantic_guest(capture, plan, index):
    guest = capture['guest']
    require(guest.get('expected_hostname') == plan['nodes'][index]['hostname'] and
            guest.get('expected_guest_uuid', '').lower() == plan['nodes'][index]['uuid'].lower(),
            'Guest capture expected identity changed')
    commands = guest.get('commands', {})
    for key in ('hostname', 'dmi_uuid', 'boot_id', 'lsblk', 'pvs', 'vgs', 'lvs'):
        require(commands.get(key, {}).get('exit') == 0, 'Guest read-only inventory command missing/failed: ' + key)
    actual_hostname = commands['hostname']['stdout'].strip()
    actual_uuid = commands['dmi_uuid']['stdout'].strip().lower()
    boot_id = commands['boot_id']['stdout'].strip()
    require(actual_hostname == plan['nodes'][index]['hostname'] and
            actual_uuid == plan['nodes'][index]['uuid'].lower(), 'Live guest hostname/DMI UUID differs')
    target = guest['missing_path_state']
    require(target.get('lexists') is False and target.get('exists') is False and target.get('is_symlink') is False,
            'Missing mandatory path exists or is a dangling symlink')
    block = json.loads(commands['lsblk']['stdout'])
    flat = []
    def visit(row):
        flat.append(row)
        for child in row.get('children') or []:
            visit(child)
    for row in block.get('blockdevices', []):
        visit(row)
    expected_data_serial = 'lvms-master-' + str(index) + '-data'
    expected_root_serial = 'gobase-' + plan['nodes'][index]['hostname'] + '-root'
    disks = [row for row in flat if row.get('type') == 'disk']
    data_rows = [row for row in disks if row.get('serial') == expected_data_serial]
    root_rows = [row for row in disks if row.get('serial') == expected_root_serial]
    require(len(disks) == 2 and {row.get('serial') for row in disks} ==
            {expected_data_serial, expected_root_serial} and
            len(data_rows) == len(root_rows) == 1 and data_rows[0].get('size') == 10 * 1024**3 and
            root_rows[0].get('size') == 120 * 1024**3 and
            guest.get('data_resolved') == data_rows[0].get('path'),
            'Protected OS/data disk inventory differs from the admitted guest identity')
    inventory = sorted([{field: row.get(field) for field in
                         ('path', 'type', 'size', 'serial', 'ro', 'fstype', 'pkname')}
                        for row in flat], key=lambda row: (row.get('path') or '', row.get('type') or ''))
    lvm = {key: commands[key]['stdout'] for key in ('pvs', 'vgs', 'lvs')}
    return {'hostname': actual_hostname, 'guest_uuid': actual_uuid, 'boot_id': boot_id,
            'missing_path_state': target, 'protected_disk_inventory': inventory,
            'lvm_reports': lvm}


def resource_items(snapshot, key):
    raw = snapshot['raw'][key]
    require(raw.get('exit') == 0 and isinstance(snapshot['objects'].get(key), dict),
            'Required raw Kubernetes resource capture is unavailable: ' + key)
    items = snapshot['objects'][key].get('items')
    require(isinstance(items, list), 'Raw Kubernetes list is malformed: ' + key)
    return items


def ensure_pre_add_absence(snapshot):
    clusters = resource_items(snapshot, 'lvmclusters')
    require(len(clusters) == 1 and
            clusters[0].get('metadata', {}).get('uid') == '61321bd3-0fb3-430b-acb6-f814f5be8189' and
            clusters[0].get('metadata', {}).get('name') == 'operator-lab',
            'Unexpected LVMCluster inventory')
    sc = resource_items(snapshot, 'storageclasses')
    require(not any(x.get('metadata', {}).get('name') == TEMP_SC for x in sc),
            'Generated negative StorageClass already exists')
    require(not any(x.get('spec', {}).get('storageClassName') == TEMP_SC
                    for x in resource_items(snapshot, 'persistentvolumeclaims')) and
            not any(x.get('spec', {}).get('storageClassName') == TEMP_SC
                    for x in resource_items(snapshot, 'persistentvolumes')),
            'Negative-class PVC/PV already exists; do not adopt or clean it')
    require(not any(v.get('spec', {}).get('deviceClass') == TEMP_CLASS
                    for v in resource_items(snapshot, 'logicalvolumes')),
            'Negative-class LogicalVolume already exists; inspect before action')
    require(not any(TEMP_CLASS in json.dumps(v, sort_keys=True)
                    for v in resource_items(snapshot, 'lvmvolumegroups')),
            'Negative-class VolumeGroup data already exists; inspect before action')
    require(not any(TEMP_CLASS in json.dumps(v, sort_keys=True)
                    for v in resource_items(snapshot, 'lvmvolumegroupnodestatuses')),
            'Negative-class per-node VG status already exists; inspect before action')


def cluster_status_entry(cluster, name):
    rows = cluster.get('status', {}).get('deviceClassStatuses')
    require(isinstance(rows, list), 'LVMCluster deviceClassStatuses is missing')
    matches = [row for row in rows if row.get('name') == name]
    require(len(matches) == 1, 'Expected exactly one LVMCluster status for class ' + name)
    return matches[0]


def expected_original_devices(base, plan):
    result = {'master-0': park.read_json(base / 'initial-device-20261116T202217626684Z-qualified.json',
                                         'Initial admitted disk')['guest']['device']['resolved_path']}
    for index in (1, 2):
        proof = park.read_json(base / f'added-master-{index}-admitted.json', 'Added disk admission')
        result['master-' + str(index)] = proof['live_blank_and_policy']['capture']['device']['resolved_path']
    return result


def original_status_projection(cluster):
    status = cluster_status_entry(cluster, 'labvg')
    rows = status.get('nodeStatus')
    require(isinstance(rows, list), 'Original labvg per-node status is missing')
    fields = ('node', 'status', 'reason', 'devices', 'excluded')
    return sorted([{field: row.get(field) for field in fields} for row in rows], key=lambda row: row.get('node', ''))


def validate_original_status(cluster, expected):
    status = cluster_status_entry(cluster, 'labvg')
    rows = status.get('nodeStatus')
    require(isinstance(rows, list) and len(rows) == 3 and
            {row.get('node') for row in rows} == set(expected),
            'Original class does not report the exact three admitted nodes')
    for row in rows:
        node = row['node']
        require(row.get('status') == 'Ready' and row.get('devices') == [expected[node]],
                'Original labvg class changed status or device placement on ' + node)


def validate_negative_status(cluster, target_node, original_projection):
    require(cluster.get('status', {}).get('ready') is False and
            cluster.get('status', {}).get('state') == 'Failed',
            'Pinned aggregate LVMCluster negative state is not Failed')
    conditions = {c.get('type'): c for c in cluster.get('status', {}).get('conditions', [])}
    ready = conditions.get('VolumeGroupsReady', {})
    require(ready.get('status') == 'False' and ready.get('reason') == 'VGsFailed' and
            ready.get('message') == 'One or more VGs are failed',
            'Pinned aggregate VolumeGroupsReady condition differs')
    negative = cluster_status_entry(cluster, TEMP_CLASS)
    rows = negative.get('nodeStatus')
    require(isinstance(rows, list), 'Negative class per-node status is missing')
    target = [r for r in rows if r.get('node') == target_node]
    require(len(target) == 1, 'Negative class target node status is missing or ambiguous')
    item = target[0]
    devices = item.get('devices', [])
    excluded = item.get('excluded', [])
    require(isinstance(excluded, list), 'Negative class excluded-device records are malformed')
    excluded_names = [entry if isinstance(entry, str) else
                      entry.get('name', entry.get('path')) if isinstance(entry, dict) else None
                      for entry in excluded]
    require(item.get('status') == 'Failed' and EXPECTED_REASON in item.get('reason', '') and
            (devices == [] or 'devices' not in item) and fixture.MISSING_PATH not in excluded_names,
            'Pinned missing-mandatory-path failure or empty device set differs')
    validate_original_status(cluster, {row['node']: row['devices'][0] for row in original_projection})
    require(original_status_projection(cluster) == original_projection,
            'Original labvg per-node status changed during negative case')
    classes = cluster.get('spec', {}).get('storage', {}).get('deviceClasses', [])
    require(len(classes) == 2 and classes[0].get('name') == 'labvg' and
            classes[1].get('name') == TEMP_CLASS,
            'Exactly the preserved original class plus one appended negative class is required')
    return {'aggregate_state': cluster['status']['state'], 'volume_groups_ready': ready,
            'negative_node_status': item, 'original_class_status': original_projection}


def validate_no_capacity(snapshot):
    capture = snapshot['raw']['csistoragecapacities']
    if capture.get('availability') == 'NotPublished':
        return {'availability': 'NotPublished', 'claim': 'No capacity object evidence; absence is not a zero-capacity claim'}
    require(capture.get('exit') == 0, 'CSIStorageCapacity query failed; cannot establish advertised capacity')
    matches = [v for v in resource_items(snapshot, 'csistoragecapacities')
               if v.get('storageClassName') == TEMP_SC]
    for obj in matches:
        capacity = obj.get('capacity')
        require(isinstance(capacity, str), 'CSI capacity is missing/unknown for negative class')
        require(capacity.strip() in ('0', '0B', '0Ki', '0Mi', '0Gi', '0Ti'),
                'Positive/unknown usable CSI capacity was advertised for the failed class')
    return {'availability': 'Available', 'negative_class_rows': matches,
            'positive_capacity_advertised': False}


def validate_resources(snapshot):
    ensure_no = TEMP_SC
    lvs = [v for v in resource_items(snapshot, 'logicalvolumes')
           if v.get('spec', {}).get('deviceClass') == TEMP_CLASS]
    pvcs = [v for v in resource_items(snapshot, 'persistentvolumeclaims')
            if v.get('spec', {}).get('storageClassName') == ensure_no]
    pvs = [v for v in resource_items(snapshot, 'persistentvolumes')
           if v.get('spec', {}).get('storageClassName') == ensure_no]
    require(not lvs and not pvcs and not pvs,
            'Negative class unexpectedly has a LogicalVolume, PVC or PV')
    cap = validate_no_capacity(snapshot)
    return {'negative_class_logicalvolumes': lvs, 'negative_class_pvcs': pvcs,
            'negative_class_pvs': pvs, 'capacity': cap}


def start_intent(base, plan, index, archive_name, platform_name, cluster, node, guest,
                 guest_state, gates, snapshot):
    sources = source_hashes(Path(__file__).resolve().parent)
    rendered = fixture.render(cluster, node)
    return {'schema': 'lvms03-start-intent-v1', 'created_utc': utc(), 'run': plan['run'],
            'index': index, 'node': node['metadata']['name'], 'node_uid': node['metadata']['uid'],
            'guest_uuid': guest_state['guest_uuid'],
            'guest_boot_id': guest_state['boot_id'],
            'plan_sha256': file_hash(base / 'plan.json'), 'source_sha256': sources,
            'primary': gates['primary_archive'], 'lvms01_audit_binding': gates['lvms01_audit'],
            'platform_receipt_filename': platform_name,
            'platform_receipt_sha256': gates['platform']['receipt_sha256'],
            'lvms02_assessment_sha256': gates['lvms02']['assessment_sha256'],
            'lvms02_capture_sha256': gates['lvms02']['capture_sha256'],
            'original_volume_identity': added.identity_binding(gates['original']['identity']),
            'original_volume_contract_sha256': file_hash(base / 'primary-initial-volume-contract.json'),
            'original_volume_capture_sha256': file_hash(base / 'primary-initial-volume-identity.json'),
            'cluster_uid': cluster['metadata']['uid'], 'initial_spec': cluster['spec'],
            'initial_spec_sha256': sha(json.dumps(cluster['spec'], sort_keys=True,
                                                  separators=(',', ':')).encode()),
            'initial_raw_capture_sha256': sha(json.dumps(snapshot, sort_keys=True,
                                                       separators=(',', ':')).encode()),
            'rendered_patch_sha256': sha(json.dumps(rendered, sort_keys=True,
                                                     separators=(',', ':')).encode()),
            'scope': 'LVMS-03 one missing-path DeviceClass on one admitted added node'}


def verify_original_binding(gates, intent):
    current = added.identity_binding(gates['original']['identity'])
    require(current == intent.get('original_volume_identity'),
            'Current original PVC/PV/CSI identity differs from the frozen LVMS-03 start intent')
    return current


def verify_lvms01_audit_binding(gates, intent):
    require(gates.get('lvms01_audit') == intent.get('lvms01_audit_binding'),
            'Revalidated LVMS-01 final audit binding differs from the frozen start intent')


def verify_intent(base, plan, index, archive_name, platform_name, source_dir):
    intent = park.read_json(base / 'lvms03-start-intent.json', 'LVMS-03 start intent')
    require(intent.get('schema') == 'lvms03-start-intent-v1' and intent.get('run') == plan['run'] and
            intent.get('index') == index and intent.get('plan_sha256') == file_hash(base / 'plan.json'),
            'Frozen LVMS-03 plan binding changed')
    require(intent.get('source_sha256') == source_hashes(source_dir),
            'LVMS-03 source/helper hashes changed')
    require(intent.get('primary', {}).get('filename') == safe_name(archive_name, 'Full LVMS-01 archive') and
            file_hash(base / archive_name) == intent['primary']['sha256'] and
            file_hash(base / 'primary-observation.jsonl') == intent['primary']['observation_sha256'] and
            file_hash(base / 'primary-observation-contract.json') == intent['primary']['contract_sha256'] and
            file_hash(base / 'primary-initial-volume-contract.json') == intent['original_volume_contract_sha256'] and
            file_hash(base / 'primary-initial-volume-identity.json') == intent['original_volume_capture_sha256'],
            'Frozen LVMS-01/original-volume inputs changed')
    safe_name(platform_name, 'Fresh platform receipt')
    require(file_hash(base / intent['preview_raw_filename']) == intent['preview_raw_sha256'],
            'Frozen initial raw preview capture changed')
    initial = park.read_json(base / intent['preview_raw_filename'], 'Frozen LVMS-03 initial raw capture')
    require(initial.get('schema') == 'lvms03-preview-raw-v1' and
            initial.get('cluster', {}).get('metadata', {}).get('uid') == intent.get('cluster_uid') and
            initial.get('cluster', {}).get('spec') == intent.get('initial_spec') and
            initial.get('guest_semantic', {}).get('guest_uuid') == intent.get('guest_uuid') and
            initial.get('guest_semantic', {}).get('boot_id') == intent.get('guest_boot_id'),
            'Frozen initial raw capture does not bind the singleton and actual guest identity')
    initial_node = initial.get('node')
    require(isinstance(initial_node, dict), 'Frozen initial raw Node capture is missing')
    rendered = fixture.render(initial['cluster'], initial_node)
    require(sha(json.dumps(rendered, sort_keys=True, separators=(',', ':')).encode()) ==
            intent.get('rendered_patch_sha256'), 'Frozen rendered singleton patch changed')
    require(initial.get('original_volume_identity') == intent.get('original_volume_identity'),
            'Frozen raw preview original PVC/PV/CSI identity differs from start intent')
    require(sha(json.dumps(intent['initial_spec'], sort_keys=True, separators=(',', ':')).encode()) ==
            intent.get('initial_spec_sha256'), 'Frozen initial singleton spec hash differs')
    initial_platform_name = safe_name(intent['platform_receipt_filename'], 'Initial platform receipt')
    require(file_hash(base / initial_platform_name) == intent['platform_receipt_sha256'],
            'Frozen initial platform receipt changed')
    added.verify_platform(base, plan, initial_platform_name, dt.datetime.now(dt.timezone.utc),
                          max_age=None)
    stored02 = base / 'lvms02-assessment.json'
    require(file_hash(stored02) == intent['lvms02_assessment_sha256'] and
            {str(i): file_hash(base / f'lvms02-master-{i}-capture.json') for i in (1, 2)} ==
            intent['lvms02_capture_sha256'], 'Frozen LVMS-02 inputs changed')
    return intent


def save_snapshot(base, prefix, value):
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    name = f'{prefix}-{stamp}.json'
    park.save_exclusive(base / name, value)
    return name, file_hash(base / name)


def apply_patch(base, patch, intent_path, intent, label):
    park.save_exclusive(intent_path, intent)
    command = oc_base(base) + ['patch', 'lvmcluster', 'operator-lab', '-n',
        'openshift-lvm-storage', '--type=json', '-p',
        json.dumps(patch, separators=(',', ':')), '-o', 'json']
    result = run_capture(command, timeout=90)
    result_record = {'schema': 'lvms03-patch-command-v1', 'label': label,
                     'at': utc(), 'command': command, **result}
    park.save_exclusive(base / f'lvms03-{label}-command-result.json', result_record)
    require(result['exit'] == 0, 'Guarded singleton patch failed/uncertain; preserve intent/result and do not replay')
    try:
        returned = json.loads(result['stdout'])
    except json.JSONDecodeError as exc:
        raise ValueError('Guarded patch returned malformed JSON; preserve result, never replay') from exc
    return returned, result_record


def class_expected(cluster, node):
    patch = fixture.render(cluster, node)
    require(len(patch) == 4 and patch[-1].get('path') == '/spec/storage/deviceClasses/-' and
            patch[-1].get('value', {}).get('name') == TEMP_CLASS and
            patch[-1]['value'].get('default') is False and
            patch[-1]['value'].get('deviceSelector', {}).get('paths') == [fixture.MISSING_PATH] and
            patch[-1]['value'].get('deviceSelector', {}).get('forceWipeDevicesAndDestroyAllData') is False and
            patch[-1]['value'].get('nodeSelector', {}).get('nodeSelectorTerms', [{}])[0].get(
                'matchExpressions', [{}])[0].get('values') == [node['metadata']['name']],
            'Pinned renderer did not produce exactly the expected nondestructive class')
    return patch, patch[-1]['value']


def patch_preview(base, patch):
    command = oc_base(base) + ['patch', 'lvmcluster', 'operator-lab', '-n',
        'openshift-lvm-storage', '--type=json', '-p', json.dumps(patch, separators=(',', ':')),
        '-o', 'json', '--dry-run=server']
    result = run_capture(command, timeout=90)
    require(result['exit'] == 0, 'Server-side LVMCluster patch preview refused: ' + result['stderr'][-1000:])
    dry = json.loads(result['stdout'])
    require(dry.get('metadata', {}).get('uid') == patch[0].get('value'),
            'Dry-run did not return the UID-bound singleton')
    require(len(patch) == 4 and patch[0].get('path') == '/metadata/uid' and
            patch[1].get('path') == '/metadata/resourceVersion' and patch[2].get('path') == '/spec',
            'Dry-run patch lacks complete UID/RV/spec tests')
    expected_spec = copy.deepcopy(patch[2]['value'])
    operation = patch[3]
    if operation.get('op') == 'add' and operation.get('path') == '/spec/storage/deviceClasses/-':
        actual_classes = dry.get('spec', {}).get('storage', {}).get('deviceClasses')
        require(isinstance(actual_classes, list) and
                len(actual_classes) == len(expected_spec['storage']['deviceClasses']) + 1,
                'Server-side defaulting changed class count')
        actual_class = actual_classes[-1]
        require(canonical_class(actual_class) == canonical_class(operation['value']),
                'Server-side class differs beyond documented CRD defaults/false omission')
        expected_spec['storage']['deviceClasses'].append(copy.deepcopy(actual_class))
    elif operation.get('op') == 'remove' and operation.get('path', '').startswith('/spec/storage/deviceClasses/'):
        parts = operation['path'].split('/')
        require(len(parts) == 5 and parts[4].isdigit(), 'Cleanup dry-run path is malformed')
        del expected_spec['storage']['deviceClasses'][int(parts[4])]
    else:
        raise ValueError('Dry-run operation is outside the guarded add/remove class scope')
    require(dry.get('spec') == expected_spec,
            'Server-side dry-run spec differs from the single rendered class operation')
    return {'command': command, 'exit': result['exit'], 'stdout': result['stdout'],
            'stderr': result['stderr'], 'dry_run_object': dry,
            'server_defaulted_class': (dry['spec']['storage']['deviceClasses'][-1]
                if operation.get('op') == 'add' else None)}


def canonical_class(value):
    """Normalize only LVMS CRD defaults and Go omitempty false booleans."""
    require(isinstance(value, dict), 'DeviceClass must be an object')
    normalized = copy.deepcopy(value)
    require(normalized.get('default', False) is False,
            'DeviceClass default flag is not false')
    normalized['default'] = False
    selector = normalized.get('deviceSelector')
    require(isinstance(selector, dict), 'DeviceClass deviceSelector is missing')
    require(selector.get('forceWipeDevicesAndDestroyAllData', False) is False,
            'DeviceClass force-wipe flag is not false')
    selector['forceWipeDevicesAndDestroyAllData'] = False
    require(normalized.get('fstype', 'xfs') == 'xfs',
            'DeviceClass fstype differs from the pinned CRD xfs default')
    normalized['fstype'] = 'xfs'
    options = normalized.get('storageClassOptions', {})
    require(isinstance(options, dict), 'DeviceClass storageClassOptions is malformed')
    require(options.get('reclaimPolicy', 'Delete') == 'Delete' and
            options.get('volumeBindingMode', 'WaitForFirstConsumer') == 'WaitForFirstConsumer' and
            options.get('additionalParameters', {}) == {} and
            set(options).issubset({'reclaimPolicy', 'volumeBindingMode', 'additionalParameters'}),
            'DeviceClass storageClassOptions differs from pinned CRD defaults')
    normalized['storageClassOptions'] = {'reclaimPolicy': 'Delete',
        'volumeBindingMode': 'WaitForFirstConsumer', 'additionalParameters': {}}
    return normalized


def collect_all(base, plan, index, archive_name, platform_name):
    gates = prerequisite_gate(base, plan, archive_name, platform_name)
    cluster, node = current_cluster_node(base, plan, index)
    validate_operator_binding(base)
    validate_original_class(plan, cluster)
    require(cluster.get('metadata', {}).get('uid') == '61321bd3-0fb3-430b-acb6-f814f5be8189',
            'Original singleton UID changed')
    resources = api_snapshot(base)
    ensure_pre_add_absence(resources)
    guest = capture_guest(base, plan, index)
    state = semantic_guest(guest, plan, index)
    require(node.get('status', {}).get('nodeInfo', {}).get('bootID') == state['boot_id'],
            'Actual guest boot ID differs from the registered Node')
    expected = expected_original_devices(base, plan)
    validate_original_status(cluster, expected)
    return gates, cluster, node, guest, state, resources


def node_binding(node):
    info = node.get('status', {}).get('nodeInfo', {})
    return {'name': node.get('metadata', {}).get('name'),
            'uid': node.get('metadata', {}).get('uid'),
            'system_uuid': str(info.get('systemUUID', '')).lower(),
            'boot_id': info.get('bootID'),
            'admission_label': node.get('metadata', {}).get('labels', {}).get('operator-lab/lvms-data-admitted')}


def verify_preview_logical_binding(preview, cluster, node, state, preview_raw):
    require(cluster.get('metadata', {}).get('uid') == preview['cluster_uid'] and
            sha(json.dumps(cluster.get('spec'), sort_keys=True, separators=(',', ':')).encode()) ==
            preview['cluster_spec_sha256'],
            'LVMCluster UID/spec changed after exact preview')
    require(node.get('metadata', {}).get('uid') == preview['node_uid'] and
            node_binding(node) == preview['node_binding'] and state == preview['guest_semantic'],
            'Selected guest identity/path/protected inventory changed after preview')
    old_cluster = preview_raw.get('cluster', {})
    require(old_cluster.get('metadata', {}).get('uid') == cluster['metadata']['uid'] and
            old_cluster.get('spec') == cluster['spec'] and
            node_binding(preview_raw.get('node', {})) == node_binding(node) and
            preview_raw.get('guest_semantic') == state,
            'Preview raw evidence changed or no longer matches current actual state')


def make_start_preview(base, plan, index, archive_name, platform_name):
    require(not os.path.lexists(base / 'lvms03-start-intent.json'),
            'LVMS-03 start intent already exists; preserve it and do not replay')
    gates, cluster, node, guest, state, resources = collect_all(base, plan, index, archive_name, platform_name)
    patch, temporary = class_expected(cluster, node)
    dry = patch_preview(base, patch)
    snap = {'schema': 'lvms03-preview-raw-v1', 'captured_utc': utc(), 'cluster': cluster,
            'node': node, 'guest_capture': guest, 'guest_semantic': state,
            'resources_before': resources, 'platform_receipt_filename': platform_name,
            'platform_receipt_sha256': gates['platform']['receipt_sha256'],
            'original_volume_identity': added.identity_binding(gates['original']['identity']),
            'lvms01_audit_binding': gates['lvms01_audit'],
            'original_volume_capture': gates['original']['capture'],
            'lvms02_assessment_sha256': gates['lvms02']['assessment_sha256']}
    raw_name, raw_digest = save_snapshot(base, 'lvms03-add-preview-raw', snap)
    server_class = dry['server_defaulted_class']
    intent = start_intent(base, plan, index, archive_name, platform_name, cluster, node,
                          guest, state, gates, resources)
    intent['preview_raw_filename'] = raw_name
    intent['preview_raw_sha256'] = raw_digest
    park.save_exclusive(base / 'lvms03-start-intent.json', intent)
    patch_hash = sha(json.dumps(patch, sort_keys=True, separators=(',', ':')).encode())
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    preview_name = f'lvms03-add-preview-{stamp}.json'
    preview = {'schema': 'lvms03-add-preview-v1', 'run': plan['run'], 'index': index,
        'at': utc(), 'patch': patch, 'patch_sha256': patch_hash, 'dry_run': dry,
        'cluster_uid': cluster['metadata']['uid'], 'cluster_resource_version': cluster['metadata']['resourceVersion'],
        'cluster_spec_sha256': sha(json.dumps(cluster['spec'], sort_keys=True, separators=(',', ':')).encode()),
        'node_uid': node['metadata']['uid'], 'node_binding': node_binding(node), 'guest_semantic': state,
        'guest_capture_sha256': sha(json.dumps(guest, sort_keys=True, separators=(',', ':')).encode()),
        'raw_capture_filename': raw_name, 'raw_capture_sha256': raw_digest,
        'start_intent_sha256': file_hash(base / 'lvms03-start-intent.json'),
        'temporary_class': server_class}
    park.save_exclusive(base / preview_name, preview)
    return {'preview_filename': preview_name, 'preview': preview, 'start_intent': intent}


def ensure_live_matches_preview(base, plan, index, archive_name, platform_name, preview):
    gates, cluster, node, guest, state, resources = collect_all(base, plan, index, archive_name, platform_name)
    raw_name = safe_name(preview['raw_capture_filename'], 'Preview raw capture')
    preview_guest = park.read_json(base / raw_name, 'Preview raw capture')
    require(file_hash(base / raw_name) == preview['raw_capture_sha256'],
            'Preview raw evidence changed')
    verify_preview_logical_binding(preview, cluster, node, state, preview_guest)
    return gates, cluster, node, guest, state, resources


def add_class(base, plan, index, archive_name, platform_name, preview_name):
    intent = verify_intent(base, plan, index, archive_name, platform_name, Path(__file__).resolve().parent)
    preview_name = safe_name(preview_name, 'Add preview receipt')
    preview = park.read_json(base / preview_name, 'Exact add preview')
    require(preview.get('schema') == 'lvms03-add-preview-v1' and
            preview.get('index') == index and preview.get('run') == plan['run'] and
            preview.get('start_intent_sha256') == file_hash(base / 'lvms03-start-intent.json'),
            'Add preview does not bind this run/start intent')
    gates, cluster, node, guest, state, resources = ensure_live_matches_preview(
        base, plan, index, archive_name, platform_name, preview)
    verify_original_binding(gates, intent)
    verify_lvms01_audit_binding(gates, intent)
    raw_name, raw_hash = save_snapshot(base, 'lvms03-add-preapply-raw',
        {'cluster': cluster, 'node': node, 'guest': guest, 'guest_semantic': state,
         'resources': resources, 'platform_receipt_sha256': gates['platform']['receipt_sha256']})
    # Re-read singleton RV/spec after the longer evidence collection. The JSON
    # Patch tests this latest RV, and server-side dry-run is immediately before
    # the exclusive apply intent; the earlier preview remains an immutable
    # logical class/spec binding, not a stale RV authorization.
    latest = get_json(base, ['get', 'lvmcluster', 'operator-lab', '-n',
                             'openshift-lvm-storage', '-o', 'json'])
    require(latest.get('metadata', {}).get('uid') == preview['cluster_uid'] and
            latest.get('spec') == intent['initial_spec'] and
            latest.get('status', {}).get('ready') is True and
            latest.get('status', {}).get('state') == 'Ready',
            'Latest singleton UID/spec/readiness changed before apply')
    cluster = latest
    patch, requested_class = class_expected(cluster, node)
    require(canonical_class(requested_class) == canonical_class(preview['temporary_class']),
            'Current rendered class differs from the earlier logical class preview')
    current_dry = patch_preview(base, patch)
    current_server_class = current_dry['server_defaulted_class']
    require(canonical_class(current_server_class) == canonical_class(preview['temporary_class']),
            'Current server-defaulted class differs from frozen class preview')
    current_patch_hash = sha(json.dumps(patch, sort_keys=True, separators=(',', ':')).encode())
    patch_intent = {'schema': 'lvms03-add-apply-intent-v1', 'at': utc(), 'run': plan['run'],
                    'index': index, 'preview_filename': preview_name,
                    'preview_sha256': file_hash(base / preview_name),
                    'patch': patch, 'patch_sha256': current_patch_hash,
                    'current_resource_version': cluster['metadata']['resourceVersion'],
                    'current_cluster': cluster, 'current_dry_run': current_dry,
                    'current_node_binding': node_binding(node),
                    'temporary_class': current_server_class, 'raw_capture_filename': raw_name,
                    'raw_capture_sha256': raw_hash,
                    'platform_receipt_filename': platform_name,
                    'platform_receipt_sha256': gates['platform']['receipt_sha256'],
                    'start_intent_sha256': file_hash(base / 'lvms03-start-intent.json')}
    returned, command_result = apply_patch(base, patch,
        base / 'lvms03-add-apply-intent.json', patch_intent, 'add')
    require(returned.get('metadata', {}).get('uid') == cluster['metadata']['uid'] and
            returned.get('spec') == _append_class(intent['initial_spec'], current_server_class),
            'Patch returned an unexpected singleton/spec; preserve response and inspect')
    park.save_exclusive(base / 'lvms03-add-result.json', {'schema': 'lvms03-add-result-v1',
        'at': utc(), 'run': plan['run'], 'index': index, 'applied': True,
        'patch_result': returned, 'command_result_sha256': file_hash(base / 'lvms03-add-command-result.json'),
        'preview_filename': preview_name, 'start_intent_sha256': file_hash(base / 'lvms03-start-intent.json')})
    return returned


def _append_class(original_spec, value):
    expected = copy.deepcopy(original_spec)
    expected['storage']['deviceClasses'].append(copy.deepcopy(value))
    return expected


def validate_case_capture(base, plan, index, cluster_before, cluster_after, resources_before,
                          resources_after, guest_before, guest_after, node_after):
    target_node = plan['nodes'][index]['hostname']
    _, requested_class = class_expected(cluster_before, node_after)
    actual_classes = cluster_after.get('spec', {}).get('storage', {}).get('deviceClasses', [])
    require(len(actual_classes) == 2 and
            canonical_class(actual_classes[-1]) == canonical_class(requested_class),
            'Observed class differs from rendered class beyond documented CRD defaults')
    expected_class = actual_classes[-1]
    require(cluster_before['metadata']['uid'] == cluster_after['metadata']['uid'] and
            cluster_after.get('spec') == _append_class(cluster_before['spec'], expected_class),
            'Singleton spec is not exact original plus one rendered negative class')
    expected = expected_original_devices(base, plan)
    original_projection = original_status_projection(cluster_before)
    negative = validate_negative_status(cluster_after, target_node, original_projection)
    before_semantic = semantic_guest(guest_before, plan, index)
    after_semantic = semantic_guest(guest_after, plan, index)
    require(before_semantic['boot_id'] == after_semantic['boot_id'] and
            before_semantic['protected_disk_inventory'] == after_semantic['protected_disk_inventory'] and
            before_semantic['lvm_reports'] == after_semantic['lvm_reports'],
            'Guest identity, protected disk inventory, or raw PV/VG/LV reports changed')
    validate_original_status(cluster_after, expected)
    ensure_pre_add_absence(resources_before)
    resource_check = validate_resources(resources_after)
    return {'negative_status': negative, 'original_devices': expected,
            'guest_inventory_unchanged': True, 'resources': resource_check,
            'capacity_publication_scope': resource_check['capacity']}


def capture_case(base, plan, index, archive_name, platform_name):
    intent = verify_intent(base, plan, index, archive_name, platform_name, Path(__file__).resolve().parent)
    applied = park.read_json(base / 'lvms03-add-result.json', 'Applied LVMS-03 addition')
    require(applied.get('applied') is True and applied.get('index') == index and
            applied.get('start_intent_sha256') == file_hash(base / 'lvms03-start-intent.json'),
            'LVMS-03 add operation is not bound to this start intent')
    gates = prerequisite_gate(base, plan, archive_name, platform_name)
    current_original = verify_original_binding(gates, intent)
    verify_lvms01_audit_binding(gates, intent)
    before_name = safe_name(intent['preview_raw_filename'], 'Initial preview raw capture')
    preview_raw = park.read_json(base / before_name, 'Initial LVMS-03 raw capture')
    cluster_before = preview_raw['cluster']
    guest_before = preview_raw['guest_capture']
    resources_before = preview_raw['resources_before']
    observations = []
    deadline = time.monotonic() + POLL_SECONDS
    cluster = None
    while time.monotonic() < deadline:
        cluster = get_json(base, ['get', 'lvmcluster', 'operator-lab', '-n', 'openshift-lvm-storage', '-o', 'json'])
        observations.append({'at': utc(), 'resourceVersion': cluster.get('metadata', {}).get('resourceVersion'),
                             'state': cluster.get('status', {}).get('state'),
                             'ready': cluster.get('status', {}).get('ready')})
        try:
            validate_negative_status(cluster, plan['nodes'][index]['hostname'],
                                     original_status_projection(cluster_before))
            break
        except ValueError:
            time.sleep(5)
    snapshot = api_snapshot(base)
    cluster_after, node_after = current_cluster_node(base, plan, index)
    guest_after = capture_guest(base, plan, index)
    validate_original_status(cluster_after, expected_original_devices(base, plan))
    raw = {'schema': 'lvms03-case-raw-v1', 'captured_utc': utc(),
           'cluster_before': cluster_before, 'cluster_after': cluster_after,
           'node_after': node_after, 'guest_before': guest_before, 'guest_after': guest_after,
           'resources_before': resources_before, 'resources_after': snapshot,
           'status_poll_samples': observations, 'primary': gates['primary'],
           'original_volume_identity': current_original,
           'original_volume_capture': gates['original']['capture'],
           'lvms02_sha256': gates['lvms02']['assessment_sha256'],
           'platform_receipt_sha256': gates['platform']['receipt_sha256']}
    raw_name, raw_digest = save_snapshot(base, 'lvms03-case-raw', raw)
    try:
        checks = validate_case_capture(base, plan, index, cluster_before, cluster_after,
                                       resources_before, snapshot, guest_before, guest_after, node_after)
        assessment = 'Observed'
        problems = []
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        assessment = 'Blocked'
        checks = None
        problems = [str(exc)]
    result = {'schema': 'lvms03-case-result-v1', 'assessment': assessment,
              'timing_verdict': 'Not graded', 'run': plan['run'], 'index': index,
              'node': plan['nodes'][index]['hostname'], 'raw_capture_filename': raw_name,
              'start_intent_sha256': file_hash(base / 'lvms03-start-intent.json'),
              'raw_capture_sha256': raw_digest, 'checks': checks, 'problems': problems,
              'capacity_note': ('CSI capacity API unavailable is recorded as unavailable, not as zero; '
                                'all other negative-path, raw LVM and no-PVC/PV evidence is independently checked')}
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    result_name = f'lvms03-case-result-{stamp}.json'
    park.save_exclusive(base / result_name, result)
    return {'result_filename': result_name, 'result': result}


def cleanup_patch(cluster, initial_spec, expected_class):
    meta = cluster['metadata']
    classes = cluster.get('spec', {}).get('storage', {}).get('deviceClasses', [])
    require(cluster['spec'] == _append_class(initial_spec, expected_class) and
            len(classes) == len(initial_spec['storage']['deviceClasses']) + 1 and
            classes[-1] == expected_class and classes[-1].get('name') == TEMP_CLASS,
            'Cleanup target is not exactly the appended owned class')
    idx = len(classes) - 1
    return [{'op': 'test', 'path': '/metadata/uid', 'value': meta['uid']},
            {'op': 'test', 'path': '/metadata/resourceVersion', 'value': meta['resourceVersion']},
            {'op': 'test', 'path': '/spec', 'value': cluster['spec']},
            {'op': 'remove', 'path': f'/spec/storage/deviceClasses/{idx}'}]


def cleanup_action(base, plan, index, archive_name, platform_name, case_receipt_name, preview_name, apply):
    intent = verify_intent(base, plan, index, archive_name, platform_name, Path(__file__).resolve().parent)
    case_receipt_name = safe_name(case_receipt_name, 'Observed LVMS-03 case receipt')
    case_receipt = park.read_json(base / case_receipt_name, 'Observed LVMS-03 case receipt')
    raw_name = safe_name(case_receipt.get('raw_capture_filename'), 'LVMS-03 case raw capture')
    require(case_receipt.get('schema') == 'lvms03-case-result-v1' and
            case_receipt.get('assessment') == 'Observed' and case_receipt.get('index') == index and
            case_receipt.get('run') == plan['run'] and
            case_receipt.get('timing_verdict') == 'Not graded' and
            case_receipt.get('start_intent_sha256') == file_hash(base / 'lvms03-start-intent.json') and
            case_receipt.get('raw_capture_sha256') and
            file_hash(base / raw_name) == case_receipt['raw_capture_sha256'],
            'Independent Observed case receipt/raw evidence is required before cleanup')
    raw_before = park.read_json(base / raw_name, 'LVMS-03 cleanup raw evidence')
    require(raw_before.get('schema') == 'lvms03-case-raw-v1' and
            raw_before.get('lvms02_sha256') == intent['lvms02_assessment_sha256'],
            'Cleanup raw evidence does not bind this case/source assessment')
    gates = prerequisite_gate(base, plan, archive_name, platform_name)
    verify_original_binding(gates, intent)
    verify_lvms01_audit_binding(gates, intent)
    cluster, node = current_cluster_node(base, plan, index)
    require(cluster.get('metadata', {}).get('uid') == intent['cluster_uid'], 'Singleton UID changed before cleanup')
    try:
        validate_case_capture(base, plan, index, raw_before['cluster_before'], raw_before['cluster_after'],
                              raw_before['resources_before'], raw_before['resources_after'],
                              raw_before['guest_before'], raw_before['guest_after'], raw_before['node_after'])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError('Cleanup raw case evidence no longer independently validates: ' + str(exc)) from exc
    _, requested_class = class_expected(raw_before['cluster_before'], node)
    expected_classes = cluster.get('spec', {}).get('storage', {}).get('deviceClasses', [])
    require(len(expected_classes) == 2 and
            canonical_class(expected_classes[-1]) == canonical_class(requested_class),
            'Current cleanup class differs from frozen rendered class/defaults')
    expected_class = raw_before['cluster_after']['spec']['storage']['deviceClasses'][-1]
    resources = api_snapshot(base)
    no_lvs = [v for v in resource_items(resources, 'logicalvolumes')
              if v.get('spec', {}).get('deviceClass') == TEMP_CLASS]
    no_pvcs = [v for v in resource_items(resources, 'persistentvolumeclaims')
               if v.get('spec', {}).get('storageClassName') == TEMP_SC]
    no_pvs = [v for v in resource_items(resources, 'persistentvolumes')
              if v.get('spec', {}).get('storageClassName') == TEMP_SC]
    require(not no_lvs and not no_pvcs and not no_pvs,
            'LVMS-03 cleanup blocked by a LogicalVolume/PVC/PV using the temporary class')
    validate_no_capacity(resources)
    guest_now = capture_guest(base, plan, index)
    guest_state = semantic_guest(guest_now, plan, index)
    guest_before = semantic_guest(raw_before['guest_before'], plan, index)
    require(guest_state == guest_before, 'Protected guest/disk/LVM inventory changed before cleanup')
    validate_negative_status(cluster, plan['nodes'][index]['hostname'],
                             original_status_projection(raw_before['cluster_before']))
    patch = cleanup_patch(cluster, intent['initial_spec'], expected_class)
    dry = patch_preview(base, patch)
    if not apply:
        stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        name = f'lvms03-cleanup-preview-{stamp}.json'
        value = {'schema': 'lvms03-cleanup-preview-v1', 'run': plan['run'], 'index': index,
            'at': utc(), 'case_receipt_filename': case_receipt_name,
            'case_receipt_sha256': file_hash(base / case_receipt_name), 'patch': patch,
            'patch_sha256': sha(json.dumps(patch, sort_keys=True, separators=(',', ':')).encode()),
            'cluster_uid': cluster['metadata']['uid'], 'cluster_resource_version': cluster['metadata']['resourceVersion'],
            'cluster_spec_sha256': sha(json.dumps(cluster['spec'], sort_keys=True, separators=(',', ':')).encode()),
            'guest_semantic': guest_state, 'platform_receipt_sha256': gates['platform']['receipt_sha256'],
            'start_intent_sha256': file_hash(base / 'lvms03-start-intent.json'),
            'dry_run': dry}
        park.save_exclusive(base / name, value)
        return {'cleanup_preview_filename': name, 'preview': value}
    preview_name = safe_name(preview_name, 'Cleanup preview filename')
    preview = park.read_json(base / preview_name, 'Exact cleanup preview')
    require(preview.get('schema') == 'lvms03-cleanup-preview-v1' and
            preview.get('case_receipt_sha256') == file_hash(base / case_receipt_name) and
            preview.get('cluster_uid') == cluster['metadata']['uid'] and
            preview.get('cluster_resource_version') == cluster['metadata']['resourceVersion'] and
            preview.get('cluster_spec_sha256') == sha(json.dumps(cluster['spec'], sort_keys=True,
                separators=(',', ':')).encode()) and preview.get('guest_semantic') == guest_state and
            preview.get('start_intent_sha256') == file_hash(base / 'lvms03-start-intent.json') and
            preview.get('patch') == patch,
            'Cleanup preview no longer binds the exact current class/spec/guest state')
    cleanup_intent = {'schema': 'lvms03-cleanup-apply-intent-v1', 'at': utc(), 'run': plan['run'],
        'index': index, 'case_receipt_filename': case_receipt_name,
        'case_receipt_sha256': file_hash(base / case_receipt_name), 'preview_filename': preview_name,
        'preview_sha256': file_hash(base / preview_name),
        'platform_receipt_sha256': gates['platform']['receipt_sha256'],
        'cluster_uid': cluster['metadata']['uid'], 'cluster_resource_version': cluster['metadata']['resourceVersion'],
        'patch_sha256': preview['patch_sha256']}
    returned, _ = apply_patch(base, patch, base / 'lvms03-cleanup-apply-intent.json',
                              cleanup_intent, 'cleanup')
    require(returned.get('metadata', {}).get('uid') == intent['cluster_uid'] and
            returned.get('spec') == intent['initial_spec'],
            'Cleanup patch did not restore the exact original singleton spec')
    readback = get_json(base, ['get', 'lvmcluster', 'operator-lab', '-n',
                               'openshift-lvm-storage', '-o', 'json'])
    require(readback.get('metadata', {}).get('uid') == intent['cluster_uid'] and
            readback.get('spec') == intent['initial_spec'],
            'Live singleton readback did not confirm exact original spec after cleanup')
    park.save_exclusive(base / 'lvms03-cleanup-result.json', {'schema': 'lvms03-cleanup-result-v1',
        'at': utc(), 'run': plan['run'], 'index': index, 'result': returned, 'live_readback': readback,
        'only_owned_class_removed': True, 'original_spec_restored': True})
    return {'cleaned': True, 'uid': returned['metadata']['uid'],
            'original_spec_restored': True, 'removed_class': TEMP_CLASS}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--index', type=int, choices=(1, 2), required=True,
                        help='selected admitted added node: 1 or 2')
    parser.add_argument('--primary-archive', required=True,
                        help='direct filename of the actual full LVMS-01 RO archive')
    parser.add_argument('--platform-receipt', required=True,
                        help='fresh three-node HA/exact-etcd receipt')
    parser.add_argument('--preview-receipt', help='exact add preview filename required for --apply')
    parser.add_argument('--capture', action='store_true', help='read-only capture/evaluate after add')
    parser.add_argument('--cleanup', action='store_true', help='cleanup preview; with --apply remove only owned class')
    parser.add_argument('--case-receipt', help='LVMS-03 Observed result filename required for cleanup')
    parser.add_argument('--apply', action='store_true', help='apply add, or cleanup when combined with --cleanup')
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        require(not (args.capture and (args.apply or args.cleanup)), '--capture cannot combine with apply/cleanup')
        require(not args.cleanup or args.case_receipt, '--cleanup requires --case-receipt')
        require(not args.apply or args.cleanup or args.preview_receipt,
                'Add --apply requires the exact --preview-receipt')
        base = args.state_dir.resolve()
        plan = park.validate_plan(base, park.read_json(base / 'plan.json', 'Retained plan'))
        source_dir = Path(__file__).resolve().parent
        if args.cleanup:
            result = cleanup_action(base, plan, args.index, args.primary_archive,
                                    args.platform_receipt, args.case_receipt,
                                    args.preview_receipt, args.apply)
        elif args.capture:
            result = capture_case(base, plan, args.index, args.primary_archive, args.platform_receipt)
        elif args.apply:
            result = add_class(base, plan, args.index, args.primary_archive,
                               args.platform_receipt, args.preview_receipt)
        else:
            result = make_start_preview(base, plan, args.index, args.primary_archive,
                                        args.platform_receipt)
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired,
            json.JSONDecodeError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'problem': str(exc)}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
