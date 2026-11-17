#!/usr/bin/env python3
"""Read-only, fail-closed final audit for the original LVMS-01 case.

The controller captures live API/host/guest state, re-evaluates retained raw
evidence, and writes lvms01-assessment.json exclusively after every gate passes.
It performs no guest, service, policy, storage, or cluster writes.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET

import lvms_added_probes as added
import lvms_operator_install
import lvms_operator_runtime
import lvms_park_setup as park
import lvms_primary_observation as primary
import lvms_resume_setup as resume
import lvms_resource_evidence as resource_evidence
import lvms_topology_control as topology

POLICY_SHA = 'ff6c1d618a2f5cef9b5e3b41ebff031391e8ded762f4631ca313c659d537234f'
INITIAL_NODE_UID = '68cd2902-c54c-46df-a891-c688b6763760'
CLUSTER_UID = '61321bd3-0fb3-430b-acb6-f814f5be8189'
SOURCES = ('lvms_primary_final_audit.py', 'lvms_primary_observation.py',
           'lvms_observer_binding.py', 'check_lvms_io_observation.py',
           'lvms_added_probes.py', 'render_lvms_new_node_probe.py', 'lvms_data_probe.py',
           'lvms_witness.py', 'check_lvms_data_window.py', 'check_lvms_new_node_provisioning.py',
           'check_lvms_volume_identity.py', 'lvms_platform_capture.py', 'lvms_topology_control.py',
           'lvms_operator_runtime.py', 'lvms_operator_install.py',
           'lvms_device_inventory.py', 'render_lvms_fixture.py',
           'lvms_park_setup.py', 'lvms_resume_setup.py', 'lvms_resource_evidence.py', 'safe_storage.py')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def validate_confirmation_receipt(confirmation):
    before = confirmation.get('infrastructure_before', {})
    after = confirmation.get('infrastructure_after_confirmation', {})
    require(confirmation.get('confirmed') is True and confirmation.get('exit') == 0 and
            confirmation.get('requested_state_observed') is True and
            all(before.get('status', {}).get(k) == 'SingleReplica' for k in
                ('controlPlaneTopology', 'infrastructureTopology')),
            'Native topology confirmation did not record success from original SingleReplica state')
    topology.validate_requested_state(before, after)
    return True


def check_case_receipts(base, plan, primary_archive):
    contract = park.read_json(base / 'primary-observation-contract.json', 'Original observation contract')
    observation = park.read_plain_bytes(base / 'primary-observation.jsonl', 'Original observation')
    archive = park.read_plain_bytes(base / park.safe_direct_filename(primary_archive, 'Primary archive'),
                                    'Independent full archive')
    full = added.validate_primary(contract, observation, archive)
    require(full.get('assessment') == 'Observed' and full.get('timing_verdict') == 'Not graded',
            'Natural 10,800-second LVMS-01 and full independent archive did not qualify')
    archive_path = base / park.safe_direct_filename(primary_archive, 'Primary archive')
    binding = park.read_json(archive_path.with_suffix('.binding.json'), 'Independent archive binding')
    require(binding.get('archive_sha256') == digest(archive) and
            binding.get('readonly_mount', {}).get('readonly') is True and
            binding['readonly_mount'].get('uid', 0) > 0 and binding.get('pod_uid'),
            'Full archive is not bound to the actual independent read-only reader')
    final_files = sorted(base.glob('primary-final-observation-*.json'))
    require(len(final_files) == 1, 'Require exactly one preserved original final observation receipt')
    saved_final = park.read_json(final_files[0], 'Saved original final result')
    require(saved_final == full, 'Saved final result does not re-evaluate from current raw observation/archive')
    confirmation = park.read_json(base / 'lvms-topology-confirmation-result.json', 'Native topology confirmation')
    validate_confirmation_receipt(confirmation)
    admissions = {}
    for index in (1, 2):
        receipt = park.read_json(base / f'added-master-{index}-admitted.json', 'Added-node admission')
        require(receipt.get('applied') is True and receipt.get('index') == index and
                receipt.get('result', {}).get('metadata', {}).get('labels', {}).get(
                    'operator-lab/lvms-data-admitted') == plan['run'] and
                receipt['result']['metadata'].get('uid'),
                f'Actual admission receipt for master-{index} is absent or mismatched')
        park.safe_direct_filename(receipt['device_receipt_filename'], 'Added-node device receipt')
        admissions[index] = receipt
    require((base / 'first-mutation.json').is_file(), 'Original first-mutation marker is missing')
    return {'primary': full, 'primary_archive_sha256': digest(archive),
            'primary_observation_sha256': digest(observation),
            'final_receipt': final_files[0].name,
            'confirmation': confirmation, 'admissions': admissions}


def validate_singleton(plan, cluster):
    fixture = __import__('render_lvms_fixture').render(
        plan['run'], [n['hostname'] for n in plan['nodes']],
        ['/dev/disk/by-id/virtio-lvms-master-' + str(i) + '-data' for i in range(3)], 600, 'final-audit')['items'][1]
    require(cluster['metadata'].get('uid') == CLUSTER_UID and
            cluster['metadata'].get('name') == 'operator-lab' and
            cluster['metadata'].get('namespace') == 'openshift-lvm-storage',
            'Original LVMS singleton identity changed')
    actual_spec = json.loads(json.dumps(cluster['spec']))
    actual_classes = actual_spec.get('storage', {}).get('deviceClasses', [])
    require(len(actual_classes) == 1 and actual_classes[0].get('default', False) is False,
            'Original singleton class default flag changed')
    actual_classes[0].pop('default', None)
    actual_thin = actual_classes[0].get('thinPoolConfig', {})
    # Exact pinned defaults observed from the LVMS API admission response.
    for key, value in {'chunkSizeCalculationPolicy': 'Static',
                       'metadataSizeCalculationPolicy': 'Host'}.items():
        require(actual_thin.get(key) == value, 'Original singleton thin-pool default changed: ' + key)
        actual_thin.pop(key)
    storage_options = actual_classes[0].pop('storageClassOptions', None)
    require(storage_options == {'additionalParameters': {}, 'reclaimPolicy': 'Delete',
                                'volumeBindingMode': 'WaitForFirstConsumer'},
            'Original singleton StorageClass defaults changed')
    expected_spec = json.loads(json.dumps(fixture['spec']))
    expected_spec['storage']['deviceClasses'][0].pop('default', None)
    require(actual_spec == expected_spec,
            'Original singleton spec, labvg selector, device paths, or forceWipe=false changed')
    require(cluster['status'].get('ready') is True and cluster['status'].get('state') == 'Ready',
            'Original LVMS singleton is not Ready')
    statuses = cluster['status'].get('deviceClassStatuses', [])
    require(len(statuses) == 1 and statuses[0].get('name') == 'labvg',
            'Original singleton does not report exactly the labvg class')
    return statuses[0].get('nodeStatus', [])


def validate_actual_nodes(plan, nodes, admissions):
    require({n['metadata']['name'] for n in nodes} == {n['hostname'] for n in plan['nodes']},
            'Current Kubernetes node set differs from the planned three masters')
    out = {}
    for planned in plan['nodes']:
        name = planned['hostname']; index = int(name[-1])
        node = next(n for n in nodes if n['metadata']['name'] == name)
        expected_uid = INITIAL_NODE_UID if index == 0 else admissions[index]['result']['metadata']['uid']
        info = node.get('status', {}).get('nodeInfo', {})
        require(node['metadata'].get('uid') == expected_uid and
                info.get('systemUUID', '').lower() == planned['uuid'].lower() and
                info.get('architecture') == 'amd64' and info.get('bootID') and
                node['metadata'].get('labels', {}).get('operator-lab/lvms-data-admitted') == plan['run'] and
                any(c.get('type') == 'Ready' and c.get('status') == 'True'
                    for c in node.get('status', {}).get('conditions', [])),
                f'Current node identity, boot, readiness, or admission differs for {name}')
        out[name] = node
    return out


def validate_guest_boot_binding(capture, node):
    """Bind the strict current guest capture to this Node's current boot."""
    info = node.get('status', {}).get('nodeInfo', {})
    require(capture.get('boot_id') and capture.get('boot_id') == info.get('bootID'),
            'Strict SSH guest boot ID differs from current Node status')
    return True


def validate_guest_map(capture, planned, index):
    """Require all LVM PVs to be the node-owned 10-GiB data disk, never OS."""
    require(capture.get('hostname') == planned['hostname'] and
            capture.get('system_uuid', '').lower() == planned['uuid'].lower() and
            capture.get('boot_id') and capture.get('policy_sha256') == POLICY_SHA,
            'Guest boot, UUID, or approved image policy binding differs')
    serial = f'lvms-master-{index}-data'
    by_id = '/dev/disk/by-id/virtio-' + serial
    require(capture.get('data_by_id') == by_id and capture.get('data_realpath'),
            'Guest-owned data disk by-id identity is absent')
    lsblk = capture.get('lsblk', {}).get('blockdevices', [])
    require(isinstance(lsblk, list), 'Guest lsblk capture malformed')
    flat = []
    def visit(rows, disk=None):
        for row in rows:
            owner = row['path'] if row.get('type') == 'disk' else disk
            flat.append((row, owner)); visit(row.get('children', []), owner)
    visit(lsblk)
    data_rows = [r for r, _ in flat if r.get('path') == capture['data_realpath'] and
                 r.get('type') == 'disk' and r.get('serial') == serial]
    root_mount = capture.get('root_mount', {})
    sysroot_mount = capture.get('sysroot_mount', {})
    root_mount_source = root_mount.get('source', '').split('[', 1)[0]
    sysroot_source = sysroot_mount.get('source', '').split('[', 1)[0]
    root_majmin = (sysroot_mount if root_mount_source == 'composefs' else root_mount).get('maj_min')
    root_source = (sysroot_mount if root_mount_source == 'composefs' else root_mount).get('resolved_source')
    root_rows = [(r, owner) for r, owner in flat if
                 (root_majmin and r.get('maj:min') == root_majmin) or
                 (root_source and r.get('path') == root_source)]
    roots = {owner for _, owner in root_rows if owner}
    require(len(data_rows) == 1 and len(roots) == 1 and data_rows[0]['path'] not in roots and
            int(data_rows[0].get('size', 0)) == 10 * 1024**3,
            'Guest OS/data disk geometry or identity is ambiguous')
    pvs = capture.get('pvs', {}).get('report', [{}])[0].get('pv', [])
    lab = [p for p in pvs if p.get('vg_name', '').strip() == 'labvg']
    require(len(lab) == len(pvs) == 1 and lab[0].get('pv_name', '').strip() == capture['data_realpath'],
            'labvg must have exactly one PV on its owned data disk')
    require(all(p.get('pv_name', '').strip() == capture['data_realpath'] and
                p.get('vg_name', '').strip() == 'labvg' for p in pvs),
            'An OS or unrelated disk is an LVM physical volume')
    vgs = capture.get('vgs', {}).get('report', [{}])[0].get('vg', [])
    require(len(vgs) == 1 and vgs[0].get('vg_name', '').strip() == 'labvg' and
            int(vgs[0].get('pv_count', 0)) == 1,
            'Guest VG set is not exactly the single owned labvg')
    lvs = capture.get('lvs', {}).get('report', [{}])[0].get('lv', [])
    pool_name = 'thin-pool-1'
    pools = [v for v in lvs if v.get('lv_name', '').strip('[]') == pool_name and
             v.get('segtype', '').strip() == 'thin-pool']
    require(len(pools) == 1 and pools[0].get('vg_name', '').strip() == 'labvg',
            'Guest labvg does not have exactly the expected thin pool')
    for lv in lvs:
        name = lv.get('lv_name', '').strip()
        require(lv.get('vg_name', '').strip() == 'labvg',
                'A logical volume is outside the owned labvg')
        segtype = lv.get('segtype', '').strip()
        devices = lv.get('devices', '').strip()
        if segtype == 'thin-pool' and name == pool_name:
            # LVM reports the public pool against its internal data LV.
            require(devices.split('(', 1)[0].strip('[]') == pool_name + '_tdata',
                    'Thin-pool device chain differs from the expected internal data LV')
        elif segtype == 'thin':
            require(lv.get('pool_lv', '').strip() == pool_name,
                    'Thin logical volume is not in the expected thin pool')
        elif name in ('[' + pool_name + '_tdata]', '[' + pool_name + '_tmeta]', '[lvol0_pmspare]'):
            require(segtype == 'linear' and capture['data_realpath'] in devices,
                    'Internal thin-pool data/metadata is not on the owned disk')
        else:
            require(False, 'Unexpected logical-volume type or pool relationship')
    thin_volumes = [v for v in lvs if v.get('segtype', '').strip() == 'thin']
    if index == 0:
        require(bool(thin_volumes), 'Expected provisioned thin logical volume is missing')
    else:
        # Added-node provisioning belongs to LVMS-02, after this audit freezes.
        require(not thin_volumes, 'Unexpected added-node thin volume before LVMS-02')
    return {'hostname': planned['hostname'], 'system_uuid': planned['uuid'],
            'node_boot_id': capture['boot_id'], 'policy_sha256': capture['policy_sha256'],
            'root_disk_path': next(iter(roots)), 'data_disk_path': data_rows[0]['path'],
            'data_serial': serial, 'labvg_pv': lab[0]['pv_name'].strip(), 'pv_count': len(pvs)}


def validate_added_os_backings(base, plan, admissions, host_capture):
    """Bind added OS files to the one-shot marker-owned boot and current host map."""
    marker_raw = park.read_plain_bytes(base / 'first-mutation.json', 'First-mutation marker')
    marker = json.loads(marker_raw)
    plan_sha = digest(park.read_plain_bytes(base / 'plan.json', 'Plan'))
    require(marker.get('run') == plan['run'] and marker.get('plan_sha256') == plan_sha,
            'Added OS boot evidence is not under the retained first-mutation marker')
    stat_by_path = {row.get('path'): row for row in host_capture.get('stat', [])}
    qemu_by_path = {row.get('path'): row for row in host_capture.get('qemu', [])}
    result = {}
    for index in (1, 2):
        node = plan['nodes'][index]
        intent_name = f'added-master-{index}-boot-intent.json'
        receipt_name = f'added-master-{index}-booted.json'
        intent = park.read_json(base / intent_name, 'Marker-owned added-node boot intent')
        receipt = park.read_json(base / receipt_name, 'Marker-owned added-node boot receipt')
        data_path = str(Path(plan['pool_root']) / f'master-{index}-lvms-data.qcow2')
        expected_paths = [node['disk_path'], node['nvram_path'], node['media_path'],
                          node['serial_log'], data_path]
        admission = admissions[index]
        admitted_node = admission.get('result', {}).get('metadata', {})
        require(intent.get('run') == plan['run'] and intent.get('index') == index and
                intent.get('plan_sha256') == plan_sha and
                intent.get('first_mutation_sha256') == digest(marker_raw) and
                intent.get('new_paths') == expected_paths and intent.get('applied') is False and
                receipt.get('applied') is True and receipt.get('booted_utc') and
                all(receipt.get(key) == value for key, value in intent.items() if key != 'applied') and
                admission.get('applied') is True and admission.get('index') == index and
                admitted_node.get('name') == node['hostname'] and admitted_node.get('uid') and
                admitted_node.get('labels', {}).get('operator-lab/lvms-data-admitted') == plan['run'],
                f'Added OS path is not bound to the exact marker-owned boot/admission for master-{index}')
        path = node['disk_path']
        statrow = stat_by_path.get(path)
        qemu = qemu_by_path.get(path)
        require(statrow and statrow.get('regular_file') is True and statrow.get('symlink') is False and
                statrow.get('realpath') == path and statrow.get('inode', 0) > 0 and
                statrow.get('mode') == 0o600 and
                qemu and qemu.get('format') == 'qcow2' and
                qemu.get('virtual-size') == 120 * 1024**3 and not qemu.get('backing-filename'),
                f'Current added OS backing is not the marker-owned independent qcow2 for master-{index}')
        result[path] = {'inode': statrow['inode'], 'mode': statrow['mode'],
                        'boot_intent_filename': intent_name,
                        'boot_intent_sha256': digest(park.read_plain_bytes(base / intent_name,
                                                                          'Added-node boot intent')),
                        'boot_receipt_filename': receipt_name,
                        'boot_receipt_sha256': digest(park.read_plain_bytes(base / receipt_name,
                                                                           'Added-node boot receipt')),
                        'admitted_node_uid': admitted_node['uid']}
    return result


def validate_host_map(plan, initial_receipt, admissions, addition_receipts, domains, stat_rows,
                      qemu_rows, resume_pool_binding, added_os_backings=None):
    expected = {}
    initial = initial_receipt['host']['candidate']
    require(resume_pool_binding.get('mountpoint') == plan['pool_root'] and
            resume_pool_binding.get('mode') == 'rw' and
            resume_pool_binding.get('volume_id') == initial.get('volume_id') and
            resume_pool_binding.get('filesystem_uuid') == initial.get('filesystem_uuid') and
            resume_pool_binding.get('path') == initial['path'] and
            resume_pool_binding.get('initial_data_inode') == initial.get('inode'),
            'Verified post-resume EBS/XFS mount does not bind the original data backing')
    expected['master-0'] = {'path': initial['path'], 'inode': initial['inode'],
                            'device': None, 'serial': 'lvms-master-0-data'}
    for i in (1, 2):
        host = addition_receipts[i]['host']['candidate']
        expected[f'master-{i}'] = {'path': host['path'], 'inode': host['inode'],
            'device': host['device'], 'serial': 'lvms-master-' + str(i) + '-data'}
    require(set(domains) == {n['name'] for n in plan['nodes']}, 'Host domain XML set differs from plan')
    by_path = {v['path']: v for v in stat_rows}
    for i, node in enumerate(plan['nodes']):
        node_key = node['hostname']
        binding = expected[node_key]
        path, inode, device, serial = (binding['path'], binding['inode'],
                                       binding['device'], binding['serial'])
        require(path == str(Path(plan['pool_root']) / f'master-{i}-lvms-data.qcow2'),
                f'Host data backing path for master-{i} differs from plan')
        statrow = by_path.get(path)
        require(statrow and statrow.get('regular_file') is True and statrow.get('symlink') is False and
                statrow.get('realpath') == path and statrow.get('inode', 0) > 0,
                f'Current data backing for master-{i} is not the exact regular owned file')
        if inode is not None:
            require(statrow['inode'] == inode and (device is None or statrow['device'] == device),
                    f'LVMS data backing inode/device changed for {node_key}')
        if node_key == 'master-0':
            require(statrow.get('mode') == resume_pool_binding.get('initial_data_mode'),
                    'Original LVMS-01 data backing mode changed since parked snapshot')
        qemu = next((q for q in qemu_rows if q.get('path') == path), None)
        require(qemu and qemu.get('format') == 'qcow2' and
                qemu.get('virtual-size') == 10 * 1024**3 and not qemu.get('backing-filename'),
                f'Current data backing geometry or backing chain differs for master-{i}')
        for view in ('live', 'inactive'):
            parsed = ET.fromstring(domains[node['name']][view])
            require(parsed.findtext('uuid') == node['uuid'], 'Current guest UUID differs from plan')
            require(parsed.findtext('./os/nvram') == node['nvram_path'],
                    f'{view} NVRAM binding differs from the retained plan for master-{i}')
            disks = [d for d in parsed.findall('./devices/disk') if d.get('device') == 'disk']
            found = [d for d in disks if d.find('source') is not None and
                     d.find('source').get('file') == path]
            os_disks = [d for d in disks if d.find('source') is not None and
                        d.find('source').get('file') == node['disk_path']]
            require(len(disks) == 2 and len(found) == 1 and len(os_disks) == 1 and
                    found[0].findtext('serial') == serial and found[0].find('readonly') is None,
                    f'{view} XML attachment for master-{i} is not the existing writable data disk')
        os_stat = by_path.get(node['disk_path'])
        os_qemu = next((q for q in qemu_rows if q.get('path') == node['disk_path']), None)
        if node_key == 'master-0':
            os_proof = resume_pool_binding.get('os_backings', {}).get(node['disk_path'], {})
        else:
            os_proof = (added_os_backings or {}).get(node['disk_path'], {})
        require(os_stat and os_stat.get('regular_file') is True and os_stat.get('symlink') is False and
                os_stat.get('realpath') == node['disk_path'] and os_stat.get('inode', 0) > 0 and
                os_stat.get('inode') == os_proof.get('inode') and
                os_stat.get('mode') == os_proof.get('mode') and
                os_qemu and os_qemu.get('format') == 'qcow2' and not os_qemu.get('backing-filename'),
                f'Protected OS backing is not the planned independent regular qcow2 for master-{i}')
    return expected


def guest_probe_code(index):
    return ("import hashlib,json,pathlib,subprocess,os;run=lambda a:subprocess.check_output(a,text=True);"
          "p='/dev/disk/by-id/virtio-lvms-master-" + str(index) + "-data';"
          "mount=lambda path:(lambda v:dict(source=v[0],fstype=v[1],maj_min=v[2],resolved_source=(os.path.realpath(v[0].split('[',1)[0]) if v[0].startswith('/dev/') else v[0])))(run(['findmnt','-n','-o','SOURCE,FSTYPE,MAJ:MIN',path]).strip().split());"
          "print(json.dumps({'hostname':run(['hostname','-s']).strip(),"
          "'system_uuid':pathlib.Path('/sys/class/dmi/id/product_uuid').read_text().strip(),"
          "'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),"
          "'policy_sha256':hashlib.sha256(pathlib.Path('/etc/containers/policy.json').read_bytes()).hexdigest(),"
          "'data_by_id':p,'data_realpath':str(pathlib.Path(p).resolve()),"
          "'root_mount':mount('/'),'sysroot_mount':mount('/sysroot'),"
          "'lsblk':json.loads(run(['lsblk','--json','--bytes','--paths','--output','NAME,PATH,TYPE,SIZE,SERIAL,MAJ:MIN,MOUNTPOINTS'])),"
          "'pvs':json.loads(run(['pvs','--reportformat','json','-o','pv_name,vg_name,pv_size'])),"
          "'vgs':json.loads(run(['vgs','--reportformat','json','-o','vg_name,pv_count,lv_count'])),"
          "'lvs':json.loads(run(['lvs','-a','--reportformat','json','-o','lv_name,vg_name,lv_attr,pool_lv,devices,lv_role,segtype']))}))")


def collect_guest(plan, index, node):
    i = index; planned = plan['nodes'][i]
    ssh = ['ssh', '-F', '/dev/null', '-i', '/home/ec2-user/.ssh/id_rsa',
           '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
           '-o', 'HostKeyAlgorithms=ssh-ed25519',
           '-o', 'UserKnownHostsFile=' + str(Path('/home/ec2-user') / plan['run'] /
              f'known_hosts.master-{i}'), '-o', 'HostKeyAlias=' + plan['run'] + f'-master-{i}',
           '-o', 'ConnectTimeout=10', 'core@' + planned['ip']]
    py = guest_probe_code(i)
    command = ['sudo', 'python3', '-c', 'import base64;exec(base64.b64decode(' +
               repr(__import__('base64').b64encode(py.encode()).decode()) + '))']
    output = subprocess.run(ssh + [shlex.join(command)], capture_output=True, text=True, timeout=90)
    require(output.returncode == 0, 'Strict known-hosts read-only guest capture failed: ' + planned['hostname'])
    return json.loads(output.stdout)


def host_stat_probe_code():
    return ('import json,os,stat,sys;paths=json.loads(sys.argv[1]);'
       'print(json.dumps([dict(path=p,realpath=os.path.realpath(p),inode=(s:=os.lstat(p)).st_ino,'
       'device=s.st_dev,mode=stat.S_IMODE(s.st_mode),size=s.st_size,'
       'regular_file=stat.S_ISREG(s.st_mode),symlink=stat.S_ISLNK(s.st_mode)) for p in paths]))')


def verify_resume_pool_binding(base, plan, *, live=True):
    """Bind the current owned pool to the exact stop/start mount and EBS/XFS identity."""
    snapshot_path = base / 'lvms-setup-parked-snapshot.json'
    inventory_path = base / 'resume-mount-inventory.json'
    resume_receipts = sorted(base.glob('case-window-*/resume-setup-*/resume-setup-receipt.json'))
    require(len(resume_receipts) == 1, 'Require one successful retained-SNO resume receipt')
    receipt_path = resume_receipts[0]
    window_dir = receipt_path.parent
    window_id = window_dir.parent.name
    require(window_id.startswith('case-window-') and window_dir.name.startswith('resume-setup-'),
            'Resume receipt is outside a private case-window attempt')
    receipt = park.read_json(receipt_path, 'Successful SNO resume receipt')
    attempt_intent_path = window_dir / 'resume-setup-intent.json'
    attempt_intent_raw = park.read_plain_bytes(attempt_intent_path, 'Resume attempt intent')
    attempt_intent = json.loads(attempt_intent_raw)
    require(receipt.get('schema') == 'lvms-resume-setup-receipt-v1' and
            receipt.get('run') == plan['run'] and receipt.get('window_id') == window_id and
            receipt.get('attempt_id') == attempt_intent.get('attempt_id') and
            receipt.get('sno_running') is True and receipt.get('other_five_off') is True and
            receipt.get('disk_recreated') is False and receipt.get('first_mutation_marker_created') is False and
            attempt_intent.get('window_id') == window_id,
            'Resume receipt is not bound to the retained initial SNO and five stopped guests')
    global_intents = []
    for name in ('lvms-resume-setup-intent.json', 'lvms-resume-mount-recovery-intent.json'):
        path = base / name
        if os.path.lexists(path):
            global_intents.append((name, park.read_json(path, 'Global resume intent')))
    matching = [(name, value) for name, value in global_intents
                if value.get('window_id') == window_id and
                value.get('intent_sha256') == digest(attempt_intent_raw)]
    require(len(matching) == 1, 'Resume attempt intent is not exclusively bound to its global one-shot intent')
    global_name, global_intent = matching[0]
    snapshot_raw = park.read_plain_bytes(snapshot_path, 'Parked SNO snapshot')
    snapshot = json.loads(snapshot_raw)
    inventory_raw = park.read_plain_bytes(inventory_path, 'Resume mount inventory')
    inventory = json.loads(inventory_raw)
    snapshot_sha = digest(snapshot_raw); inventory_sha = digest(inventory_raw)
    require(attempt_intent.get('snapshot_sha256') == snapshot_sha and
            receipt.get('snapshot_sha256') == snapshot_sha and
            attempt_intent.get('mount_inventory_sha256') == inventory_sha and
            receipt.get('mount_inventory_sha256') == inventory_sha and
            snapshot.get('run') == plan['run'] and
            snapshot.get('plan_sha256') == digest(park.read_plain_bytes(base / 'plan.json', 'Plan')),
            'Resume intent/receipt no longer binds the exact parked snapshot and mount inventory')
    require(global_intent.get('snapshot_sha256', snapshot_sha) == snapshot_sha,
            'Global resume intent snapshot binding differs')
    resume.validate_mount_inventory(snapshot, inventory, resume.pool_specs(base, plan, snapshot))
    specs = resume.pool_specs(base, plan, snapshot)
    live_pools = None
    if live:
        safe_storage = park.load_local_module(Path(__file__).with_name('safe_storage.py'), 'lvms_final_audit_safe_storage')
        _, live_pools = resume.validate_live_inventory(inventory, specs, safe_storage)
    receipt_mounts = receipt.get('mounts', [])
    require(len(receipt_mounts) == len(specs) and (not live or len(live_pools) == len(specs)),
            'Resume receipt does not record all three mounted pools')
    inventory_devices = resume.flatten_tree(inventory.get('lsblk', {}).get('blockdevices', []))
    inventory_mounts = resume.flatten_tree(inventory.get('mounts', {}).get('filesystems', []))
    current_mounts = []
    for spec in specs:
        prior = next((m for m in receipt_mounts if m.get('mountpoint') == spec['mountpoint']), None)
        inv_mount = next((m for m in inventory_mounts if m.get('target') == spec['mountpoint']), None)
        device_rows = [d for d in inventory_devices if
                       resume.canonical_volume_id(d.get('serial')) ==
                       resume.canonical_volume_id(spec['volume_id'])]
        require(prior is not None and inv_mount is not None and len(device_rows) == 1,
                'Resume receipt or stopped-host inventory omits a pool mapping')
        inventory_source = inv_mount.get('source', '')
        device_path = device_rows[0].get('path')
        if live:
            live_pool = next((p for p in live_pools if p.get('mountpoint') == spec['mountpoint']), None)
            current = resume.mounted_at(spec['mountpoint'])
            require(live_pool is not None and current is not None and
                    current.get('target') == spec['mountpoint'] and current.get('fstype') == 'xfs' and
                    current.get('uuid') == spec['filesystem_uuid'] and
                    os.path.realpath(current.get('source', '')) == os.path.realpath(live_pool['device']['path']),
                    'Current pool mount does not match retained EBS serial and XFS UUID')
            device_path = os.path.realpath(live_pool['device']['path'])
            resumed_source = current.get('source', '')
        else:
            current = prior
            require(prior.get('source') and inv_mount.get('uuid') == spec['filesystem_uuid'] and
                    inv_mount.get('fstype') == 'xfs' and
                    os.path.isabs(prior['source']) and os.path.isabs(inventory_source),
                    'Saved resume mount or stopped-host EBS/XFS mapping is incomplete')
            # NVMe enumeration can change across a host reboot. The retained
            # inventory proves the pre-reboot EBS serial/XFS UUID mapping;
            # the resume receipt proves the post-reboot mapping. Their device
            # path strings are observations, not stable identity keys.
            device_path = os.path.realpath(prior['source'])
            resumed_source = prior['source']
        require(prior.get('volume_id') == spec['volume_id'] and
                prior.get('filesystem_uuid') == spec['filesystem_uuid'] and prior.get('mode') == spec['mode'],
                'Resume mount receipt does not bind this pool identity/mode')
        options = set(current.get('options', '').split(','))
        if spec['mode'] == 'rw':
            require('rw' in options and 'ro' not in options, 'Owned data pool is not mounted read-write')
        else:
            require('ro' in options and 'norecovery' in options,
                    'Protected prior pool is not mounted read-only with norecovery')
        current_mounts.append({'volume_id': spec['volume_id'], 'filesystem_uuid': spec['filesystem_uuid'],
            'mountpoint': spec['mountpoint'], 'mode': spec['mode'], 'source': current['source'],
            'options': current['options'], 'device_path': device_path,
            'inventory_source': inventory_source, 'resumed_source': resumed_source})
    owned = next(m for m in current_mounts if m['mountpoint'] == plan['pool_root'])
    initial_path = str(Path(plan['pool_root']) / 'master-0-lvms-data.qcow2')
    snapshot_files = {row['path']: row for row in snapshot['current_sno_and_files'].get('file_metadata', [])}
    root_path = plan['nodes'][0]['disk_path']
    require(initial_path in snapshot_files and root_path in snapshot_files and
            snapshot_files[initial_path].get('regular_file') is True and
            snapshot_files[initial_path].get('symlink') is False and
            snapshot_files[root_path].get('regular_file') is True and
            snapshot_files[root_path].get('symlink') is False,
            'Parked checkpoint omits the original OS/data backing file identities')
    require(owned['mode'] == 'rw' and
            snapshot.get('owned_pool', {}).get('volume_id') == owned['volume_id'] and
            snapshot.get('owned_pool', {}).get('filesystem_uuid') == owned['filesystem_uuid'] and
            Path(initial_path).parent == Path(owned['mountpoint']),
            'Current writable LVMS data backing is outside the verified retained EBS/XFS pool')
    data_metadata = snapshot_files[initial_path]
    return {'resume_receipt_filename': receipt_path.relative_to(base).as_posix(),
            'resume_receipt_sha256': digest(park.read_plain_bytes(receipt_path, 'Resume receipt')),
            'resume_attempt_intent_filename': attempt_intent_path.relative_to(base).as_posix(),
            'global_intent_filename': global_name, 'global_intent_sha256': digest(
                park.read_plain_bytes(base / global_name, 'Global resume intent')),
            'snapshot_filename': snapshot_path.name, 'snapshot_sha256': snapshot_sha,
            'mount_inventory_filename': inventory_path.name, 'mount_inventory_sha256': inventory_sha,
            'window_id': window_id, 'mounts': current_mounts, **owned,
            'path': initial_path, 'root_disk_path': root_path,
            'os_backings': {root_path: {'inode': snapshot_files[root_path]['inode'],
                                        'mode': snapshot_files[root_path]['mode'] }},
            'initial_data_inode': data_metadata['inode'], 'initial_data_mode': data_metadata['mode']}


def validate_hash_manifests(source_hashes, input_hashes, required_inputs):
    require(isinstance(source_hashes, dict) and set(source_hashes) == set(SOURCES),
            'Assessment source-hash set is incomplete or contains unexpected sources')
    require(isinstance(input_hashes, dict) and set(required_inputs).issubset(input_hashes),
            'Assessment input-hash set omits a consumed prerequisite')
    for group in (source_hashes, input_hashes):
        require(all(isinstance(name, str) and isinstance(value, str) and
                    re.fullmatch(r'[0-9a-f]{64}', value) for name, value in group.items()),
                'Assessment contains a malformed source/input SHA-256')
    return True


def select_latest_runtime_receipt(paths):
    candidates = sorted(Path(p) for p in paths)
    require(bool(candidates), 'No preserved qualified operator-runtime receipt exists')
    return candidates[-1]


def admission_device_receipt_names(admissions):
    return {park.safe_direct_filename(admissions[i]['device_receipt_filename'],
                                      'Added-node device receipt') for i in (1, 2)}


def validate_workload_pod(pods, app, run, image_binding, expected_node):
    selected = [p for p in pods if p.get('metadata', {}).get('labels', {}).get('app') == app and
                p['metadata'].get('labels', {}).get('operator-lab/run') == run and
                not p['metadata'].get('deletionTimestamp')]
    require(len(selected) == 1, 'Original workload Pod is missing or ambiguous: ' + app)
    pod = selected[0]
    require(pod.get('status', {}).get('phase') == 'Running' and
            any(c.get('type') == 'Ready' and c.get('status') == 'True'
                for c in pod.get('status', {}).get('conditions', [])) and
            pod.get('spec', {}).get('nodeName') == expected_node,
            'Original workload Pod is not Running/Ready on its expected Node: ' + app)
    ids = [c.get('imageID') for c in pod.get('status', {}).get('containerStatuses', [])]
    require(ids and all(added.verify_image_id(value, image_binding) for value in ids) and
            all(c.get('image') == added.IMAGE for c in pod.get('spec', {}).get('containers', [])),
            'Actual workload image ID is outside the bound pinned index/leaf: ' + app)
    return {'pod_uid': pod['metadata']['uid'], 'node': pod['spec']['nodeName'], 'image_ids': ids}


def owned_manager_node(deployment, replicasets, pods, namespace, planned_nodes):
    deployment_uid = deployment.get('metadata', {}).get('uid')
    require(deployment_uid, 'Current manager Deployment UID is missing')
    rs_uids = {r['metadata']['uid'] for r in replicasets
        if r.get('metadata', {}).get('namespace') == namespace and
        any(o.get('kind') == 'Deployment' and o.get('uid') == deployment_uid
            for o in r.get('metadata', {}).get('ownerReferences', []))}
    owned = [p for p in pods if p.get('metadata', {}).get('namespace') == namespace and
        not p.get('metadata', {}).get('deletionTimestamp') and
        any(o.get('kind') == 'ReplicaSet' and o.get('uid') in rs_uids
            for o in p.get('metadata', {}).get('ownerReferences', []))]
    require(len(owned) == 1, 'Current manager Pod ownership is missing or ambiguous')
    node_name = owned[0].get('spec', {}).get('nodeName')
    require(node_name in planned_nodes, 'Current manager Pod runs on an unplanned Node')
    return node_name


def validate_resource_evidence(base, summary_filename, observation_raw, plan, resume_binding):
    summary_name = park.safe_direct_filename(summary_filename, 'Resource summary')
    summary_path = base / summary_name
    summary_raw = park.read_plain_bytes(summary_path, 'Resource summary')
    summary = json.loads(summary_raw)
    snapshot_name = park.safe_direct_filename(summary.get('snapshot_filename'), 'Resource sample snapshot')
    launch_name = park.safe_direct_filename(summary.get('sampler_launch_filename'), 'Sampler launch receipt')
    snapshot_raw = park.read_plain_bytes(base / snapshot_name, 'Resource sample snapshot')
    launch_raw = park.read_plain_bytes(base / launch_name, 'Sampler launch receipt')
    resume_receipt = park.read_json(base / resume_binding['resume_receipt_filename'], 'Current resume receipt')
    host_boot_id = resume_receipt.get('new_host_boot_id')
    require(host_boot_id and resume_binding.get('filesystem_uuid'),
            'Verified resume receipt omits current host boot or owned pool filesystem UUID')
    verified = resource_evidence.verify_bundle(summary_raw, snapshot_raw, launch_raw, observation_raw,
        host_boot_id, resume_binding['filesystem_uuid'], plan['pool_root'],
        [node['hostname'] for node in plan['nodes']])
    require(verified.get('host_floor_status') == 'Clear',
            'Sampled host resource floors are breached or unknown; preserve evidence before follow-on cases')
    return {'summary_filename': summary_name, **verified}


def validate_original_volume_capture(base, capture, expected):
    contract = park.read_json(base / 'primary-initial-volume-contract.json', 'Original volume contract')
    initial = park.read_json(base / 'primary-initial-volume-identity.json', 'Original volume identity')
    reevaluated = added.volume_identity.evaluate(contract, initial, capture)
    require(reevaluated.get('verdict') == 'Observed' and reevaluated == expected,
            'Frozen original PVC/PV/CSI/placement capture no longer reproduces the audit')
    return reevaluated


def validate_saved_assessment(base, plan, archive_name):
    """Recheck the saved LVMS-01 freeze and every retained file binding; no live calls."""
    base = Path(base)
    assessment_path = base / 'lvms01-assessment.json'
    assessment_stat = os.lstat(assessment_path)
    require(stat.S_ISREG(assessment_stat.st_mode) and stat.S_IMODE(assessment_stat.st_mode) == 0o600,
            'Saved LVMS-01 assessment must remain a private regular file')
    result = park.read_json(assessment_path, 'LVMS-01 final assessment')
    require(result.get('schema') == 'lvms01-final-audit-v1' and
            result.get('assessment') == 'Observed' and result.get('timing_verdict') == 'Not graded' and
            result.get('run') == plan.get('run') and
            result.get('plan_sha256') == digest(park.read_plain_bytes(base / 'plan.json', 'Plan')),
            'Saved LVMS-01 assessment schema, status, timing, run, or plan binding differs')
    resource = result.get('resource_evidence', {})
    required_inputs = {'plan.json', 'primary-observation-contract.json', 'primary-observation.jsonl',
        archive_name, Path(archive_name).with_suffix('.binding.json').name,
        result.get('platform_receipt_filename'), result.get('primary_final_receipt'),
        'lvms-topology-confirmation-result.json', 'lvms-topology-confirmation-intent.json',
        'initial-device-20261116T202217626684Z-qualified.json', 'primary-initial-volume-contract.json',
        'primary-initial-volume-identity.json', 'first-mutation.json', 'olm-approve-intent.json',
        'olm-approve-result.json', 'lvms-workload-image-binding.json',
        'olm-setup-source-v2/release-candidate.json', 'volume-binding.json', 'format-intent.json',
        'storage-mounted.json', 'prior-storage.json', 'failed-setup-storage.json',
        'lvms-setup-parked-snapshot.json', 'resume-mount-inventory.json',
        resource.get('summary_filename'), resource.get('snapshot_filename'),
        resource.get('sampler_launch_filename')}
    required_inputs.update((result.get('operator_runtime_receipt_filename'),
                            result.get('operator_capture_filename')))
    resume_binding = result.get('resume_pool_binding', {})
    required_inputs.update(resume_binding.get(k) for k in
        ('resume_receipt_filename', 'resume_attempt_intent_filename', 'global_intent_filename'))
    required_inputs.discard(None)
    admissions_for_hashes = {i: park.read_json(base / f'added-master-{i}-admitted.json', 'Added-node admission')
                             for i in (1, 2)}
    required_inputs.update(f'added-master-{i}-admitted.json' for i in (1, 2))
    required_inputs.update(f'added-master-{i}-boot-intent.json' for i in (1, 2))
    required_inputs.update(f'added-master-{i}-booted.json' for i in (1, 2))
    required_inputs.update(admission_device_receipt_names(admissions_for_hashes))
    validate_hash_manifests(result.get('source_sha256'), result.get('input_sha256'), required_inputs)
    for name, expected in result.get('source_sha256', {}).items():
        park.safe_direct_filename(name, 'Audit source filename')
        require(digest(park.read_plain_bytes(Path(__file__).with_name(name), 'Audit source')) == expected,
                'Final audit source changed: ' + name)
    for name, expected in result.get('input_sha256', {}).items():
        rel = Path(name)
        path = base / rel
        require(not rel.is_absolute() and '..' not in rel.parts and path.resolve().is_relative_to(base) and
                all(not parent.is_symlink() for parent in (path, *path.parents) if parent != base.parent) and
                digest(park.read_plain_bytes(path, 'Retained audit input')) == expected,
                'Final audit input changed: ' + name)
    archive_path = base / park.safe_direct_filename(archive_name, 'Primary archive')
    archive = park.read_plain_bytes(archive_path, 'Independent full archive')
    observation = park.read_plain_bytes(base / 'primary-observation.jsonl', 'Original observation')
    contract = park.read_json(base / 'primary-observation-contract.json', 'Original observation contract')
    primary_result = added.validate_primary(contract, observation, archive)
    require(primary_result == result.get('primary') and digest(archive) == result.get('primary_archive_sha256') and
            digest(observation) == result.get('primary_observation_sha256'),
            'Original full natural observation/archive no longer re-evaluates to the frozen result')
    binding = park.read_json(archive_path.with_suffix('.binding.json'), 'Independent archive binding')
    require(binding.get('archive_sha256') == digest(archive) and
            binding.get('readonly_mount', {}).get('readonly') is True and
            binding.get('readonly_mount', {}).get('uid', 0) > 0 and binding.get('pod_uid'),
            'Independent full archive binding changed')
    raw_name = park.safe_direct_filename(result.get('raw_capture_filename'), 'Raw capture filename')
    raw_path = base / raw_name
    raw_stat = os.lstat(raw_path)
    require(stat.S_ISREG(raw_stat.st_mode) and stat.S_IMODE(raw_stat.st_mode) == 0o600,
            'Final audit raw capture must remain a private regular file')
    raw = park.read_plain_bytes(raw_path, 'Final audit raw capture')
    require(digest(raw) == result.get('raw_capture_sha256'), 'Final audit raw capture changed')
    capture = json.loads(raw)
    validate_original_volume_capture(base, capture.get('original_volume_capture'),
                                     result.get('original_volume_identity'))
    require(capture.get('cluster', {}).get('metadata', {}).get('uid') == result.get('singleton_uid') and
            capture.get('host', {}).get('domains') == result.get('host_backings', {}).get('domain_xml') and
            capture.get('current_etcd') == result.get('etcd_current'),
            'Frozen raw host, singleton, or etcd capture differs from the assessment')
    saved_resume = verify_resume_pool_binding(base, plan, live=False)
    require(saved_resume == result.get('resume_pool_binding') == capture.get('resume_pool_binding'),
            'Saved resume EBS/XFS mount binding no longer re-evaluates from retained checkpoint evidence')
    rechecked_resource = validate_resource_evidence(base, resource.get('summary_filename'), observation,
                                                      plan, saved_resume)
    require(rechecked_resource == resource and
            result.get('resource_coverage') == rechecked_resource.get('coverage'),
            'Saved resource coverage, summary, or immutable sample binding no longer re-evaluates')
    admissions = {i: park.read_json(base / f'added-master-{i}-admitted.json', 'Added-node admission')
                  for i in (1, 2)}
    current_nodes = validate_actual_nodes(plan, capture.get('nodes', []), admissions)
    statuses = validate_singleton(plan, capture['cluster'])
    expected_paths = {'master-0': park.read_json(base / 'initial-device-20261116T202217626684Z-qualified.json',
                     'Initial admission')['guest']['device']['resolved_path']}
    for i in (1, 2):
        expected_paths[f'master-{i}'] = admissions[i]['live_blank_and_policy']['capture']['device']['resolved_path']
    topology.validate_class_devices(statuses, expected_paths)
    additions = {i: park.read_json(base / admissions[i]['device_receipt_filename'], 'Added-node device receipt')
                 for i in (1, 2)}
    added_os_backings = validate_added_os_backings(base, plan, admissions, capture['host'])
    expected_host = validate_host_map(plan,
        park.read_json(base / 'initial-device-20261116T202217626684Z-qualified.json', 'Initial admission'),
        admissions, additions, capture['host']['domains'], capture['host']['stat'],
        capture['host']['qemu'], saved_resume, added_os_backings)
    require(expected_host == result.get('host_backings', {}).get('expected'),
            'Current host data/OS attachment proof no longer re-evaluates')
    for i, node in enumerate(plan['nodes']):
        guest_name = node['hostname']
        guest_capture = capture['host']['guest_raw'][guest_name]
        validate_guest_boot_binding(guest_capture, current_nodes[guest_name])
        guest_proof = validate_guest_map(guest_capture, node, i)
        require(guest_proof == result.get('guest_storage', {}).get(guest_name),
                'Captured guest OS/LVM map no longer re-evaluates: ' + guest_name)
    image_binding = added.workload_image_binding(base)
    require(image_binding == result.get('workload_image_binding'), 'Bound workload index/leaf evidence changed')
    live_operator_capture = capture.get('live_operator_capture', {})
    approval = park.read_json(base / 'olm-approve-intent.json', 'Pinned operator approval intent')
    approved_plan = approval.get('plan', {})
    live_plan = live_operator_capture.get('install_plan', {})
    require(live_operator_capture.get('expected_csv') == approval.get('resolved_csv') and
            live_plan.get('metadata', {}).get('uid') == approved_plan.get('metadata', {}).get('uid') and
            live_plan.get('spec', {}).get('approved') is True and
            live_plan.get('status', {}).get('phase') == 'Complete',
            'Saved current operator snapshot is not bound to the exact approved InstallPlan')
    manager_node = owned_manager_node(live_operator_capture.get('deployment', {}),
        live_operator_capture.get('replicasets', []), live_operator_capture.get('pods', []),
        'openshift-lvm-storage', current_nodes)
    require(live_operator_capture.get('node', {}).get('metadata', {}).get('name') == manager_node and
            live_operator_capture.get('node') == current_nodes[manager_node],
            'Saved manager runtime Node differs from the current captured owned Pod Node')
    current_operator = lvms_operator_runtime.evaluate(
        lvms_operator_install.binding(base / 'olm-setup-source-v2/release-candidate.json'),
        live_operator_capture.get('expected_csv'), live_operator_capture.get('csv'),
        live_operator_capture.get('deployment'), live_operator_capture.get('replicasets'),
        live_operator_capture.get('pods'), live_operator_capture.get('node'))
    require(current_operator == result.get('operator_runtime') and
            current_operator.get('assessment') == 'Operator snapshot qualified',
            'Saved current manager ownership/image/runtime proof no longer re-evaluates')
    frozen_workload = {app: validate_workload_pod(capture.get('workload_pods', []), app,
        plan['run'], image_binding, 'master-0') for app in ('lvms-io', 'lvms-reader')}
    require(frozen_workload == result.get('workload_actual_images'),
            'Saved original workload actual image proof no longer re-evaluates')
    platform_receipt = park.safe_direct_filename(result['platform_receipt_filename'], 'Platform receipt')
    platform_state = added.verify_platform(base, plan, platform_receipt,
                                           dt.datetime.now(dt.timezone.utc), max_age=None)
    require(platform_state['receipt_sha256'] == result.get('platform_receipt_sha256') and
            platform_state['receipt'].get('snapshot_hashes') == result.get('platform_snapshot_hashes'),
            'Saved HA/exact-etcd/node platform proof changed')
    return {'schema': result['schema'], 'assessment': result['assessment'], 'run': result['run'],
            'assessment_sha256': digest(park.read_plain_bytes(assessment_path, 'LVMS-01 assessment')),
            'raw_capture_sha256': result['raw_capture_sha256'],
            'primary_archive_sha256': result['primary_archive_sha256'],
            'source_sha256': result['source_sha256'], 'input_sha256': result['input_sha256']}


def collect_host(plan):
    domains = {}; paths = []
    for i, node in enumerate(plan['nodes']):
        paths.extend((node['disk_path'], str(Path(plan['pool_root']) /
                       f'master-{i}-lvms-data.qcow2')))
        state = park.command(['sudo', 'virsh', 'domstate', node['name']]).strip()
        require(state == 'running', f'Planned guest {node["name"]} is not currently running')
        domains[node['name']] = {}
        for view, flag in (('live', []), ('inactive', ['--inactive'])):
            domains[node['name']][view] = park.command(['sudo', 'virsh', 'dumpxml', node['name']] + flag)
    stat_rows = park.json_command(['sudo', 'python3', '-c', host_stat_probe_code(), json.dumps(sorted(set(paths)))])
    qemu_rows = []
    for i in range(3):
        path = str(Path(plan['pool_root']) / f'master-{i}-lvms-data.qcow2')
        info = park.json_command(['sudo', 'qemu-img', 'info', '--force-share', '--output=json', path])
        qemu_rows.append(dict(info, path=path))
        os_path = plan['nodes'][i]['disk_path']
        os_info = park.json_command(['sudo', 'qemu-img', 'info', '--force-share', '--output=json', os_path])
        qemu_rows.append(dict(os_info, path=os_path))
    return {'domains': domains, 'stat': stat_rows, 'qemu': qemu_rows}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--primary-archive', required=True)
    parser.add_argument('--platform-receipt', required=True)
    parser.add_argument('--resource-summary', required=True,
                        help='Immutable, source-bound resource summary captured after the original run finishes')
    args = parser.parse_args(argv); os.umask(0o077)
    base = args.state_dir.resolve()
    output = base / 'lvms01-assessment.json'
    require(not os.path.lexists(output), 'Final assessment already exists; preserve it and do not overwrite')
    plan = park.validate_plan(base, park.read_json(base / 'plan.json', 'Plan'))
    archive_path = base / park.safe_direct_filename(args.primary_archive, 'Primary archive')
    now = dt.datetime.now(dt.timezone.utc)
    receipts = check_case_receipts(base, plan, args.primary_archive)
    resume_pool_binding = verify_resume_pool_binding(base, plan)
    resource = validate_resource_evidence(base, args.resource_summary,
        park.read_plain_bytes(base / 'primary-observation.jsonl', 'Original observation'),
        plan, resume_pool_binding)
    platform_proof = added.verify_platform(base, plan, args.platform_receipt, now, max_age=300)
    volume = added.live_original(base, plan)
    oc = ['oc', '--kubeconfig=' + str(base / 'install/auth/kubeconfig'), '--request-timeout=20s']
    def get(kind, name=None, namespace=None):
        return park.json_command(oc + ['get', kind] + ([name] if name else []) +
                                 (['-n', namespace] if namespace else []) + ['-o', 'json'])
    nodes_raw = get('nodes')['items']
    nodes = validate_actual_nodes(plan, nodes_raw, receipts['admissions'])
    cluster = get('lvmcluster', 'operator-lab', 'openshift-lvm-storage')
    statuses = validate_singleton(plan, cluster)
    initial_receipt = park.read_json(base / 'initial-device-20261116T202217626684Z-qualified.json',
                                     'Original initial-device admission')
    expected_paths = {'master-0': initial_receipt['guest']['device']['resolved_path']}
    for i in (1, 2):
        expected_paths[f'master-{i}'] = receipts['admissions'][i]['live_blank_and_policy']['capture']['device']['resolved_path']
    topology.validate_class_devices(statuses, expected_paths)
    etcd = [park.json_command(oc + ['exec', '-n', 'openshift-etcd', 'etcd-master-0', '-c', 'etcd', '--',
        'etcdctl', '--dial-timeout=5s', '--command-timeout=8s'] + tail) for tail in
        (['member', 'list', '-w', 'json'], ['endpoint', 'health', '--cluster', '-w', 'json'])]
    import lvms_platform_capture as platform
    require(not platform.exact_etcd(etcd[0], etcd[1], plan['nodes']),
            'Fresh live etcd proof does not show exactly the three planned healthy voters')
    candidate_path = base / 'olm-setup-source-v2/release-candidate.json'
    candidate = lvms_operator_install.binding(candidate_path)
    runtime_receipt_path = select_latest_runtime_receipt(base.glob('operator-runtime-*-qualified.json'))
    runtime_summary = park.read_json(runtime_receipt_path, 'Latest operator runtime qualified receipt')
    capture_path = Path(runtime_summary.get('capture', ''))
    require(capture_path.parent == base and not capture_path.is_symlink() and
            digest(park.read_plain_bytes(capture_path, 'Operator runtime raw capture')) ==
            runtime_summary.get('capture_sha256'),
            'Operator runtime receipt does not bind its raw capture')
    saved_operator_capture = park.read_json(capture_path, 'Operator runtime raw capture')
    approval = park.read_json(base / 'olm-approve-intent.json', 'Pinned operator approval intent')
    approval_result = park.read_json(base / 'olm-approve-result.json', 'Pinned operator approval result')
    require(approval_result.get('exit') == 0 and
            saved_operator_capture.get('approval_intent_sha256') == digest(
                park.read_plain_bytes(base / 'olm-approve-intent.json', 'Operator approval intent')) and
            saved_operator_capture.get('expected_csv') == approval.get('resolved_csv') and
            saved_operator_capture.get('plan', {}).get('metadata', {}).get('uid') ==
                approval.get('plan', {}).get('metadata', {}).get('uid') and
            saved_operator_capture.get('plan', {}).get('spec', {}).get('approved') is True and
            saved_operator_capture.get('plan', {}).get('status', {}).get('phase') == 'Complete',
            'Operator runtime capture is not bound to the successful exact native approved plan')
    expected_csv = saved_operator_capture['expected_csv']
    saved_runtime = lvms_operator_runtime.evaluate(candidate, expected_csv, saved_operator_capture['csv'],
        saved_operator_capture['deployment'], saved_operator_capture['replicasets'],
        saved_operator_capture['pods'], saved_operator_capture['node'])
    require(saved_runtime.get('assessment') == 'Operator snapshot qualified' and
            saved_operator_capture.get('assessment') == saved_runtime and
            runtime_summary.get('assessment') == 'Operator snapshot qualified' and
            runtime_summary.get('csv_uid') == saved_runtime.get('csv_uid'),
            'Retained operator runtime receipt is not bound to the approved pinned CSV/image provenance')
    expected_deployments = expected_csv.get('spec', {}).get('install', {}).get('spec', {}).get('deployments', [])
    require(len(expected_deployments) == 1, 'Approved bundle does not bind exactly one manager Deployment')
    operator_ns = candidate['installation_namespace']
    current_csv = get('clusterserviceversion', candidate['csv'], operator_ns)
    current_deployment = get('deployment', expected_deployments[0]['name'], operator_ns)
    current_replicasets = get('replicasets', namespace=operator_ns)['items']
    current_operator_pods = get('pods', namespace=operator_ns)['items']
    approved_plan = approval['plan']
    current_plan = get('installplan', approved_plan['metadata']['name'], operator_ns)
    require(current_plan.get('metadata', {}).get('uid') == approved_plan['metadata'].get('uid') and
            current_plan.get('spec', {}).get('approved') is True and
            current_plan.get('status', {}).get('phase') == 'Complete',
            'Current native InstallPlan is not the exact completed approved plan')
    manager_node_name = owned_manager_node(current_deployment, current_replicasets,
                                            current_operator_pods, operator_ns, nodes)
    live_operator_capture = {'expected_csv': expected_csv, 'csv': current_csv,
        'deployment': current_deployment, 'replicasets': current_replicasets,
        'pods': current_operator_pods, 'node': nodes[manager_node_name],
        'install_plan': current_plan,
        'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat()}
    operator = lvms_operator_runtime.evaluate(candidate, expected_csv, current_csv,
        current_deployment, current_replicasets, current_operator_pods, nodes[manager_node_name])
    require(operator.get('assessment') == 'Operator snapshot qualified' and
            operator.get('csv_uid') == saved_runtime.get('csv_uid'),
            'Current pinned operator CSV/owned manager image/readiness is not qualified')
    image_binding = added.workload_image_binding(base)
    workload_pods = get('pods', namespace='operator-lab-lvms')['items']
    actual_images = {}
    for app in ('lvms-io', 'lvms-reader'):
        actual_images[app] = validate_workload_pod(workload_pods, app, plan['run'], image_binding, 'master-0')
    host = collect_host(plan)
    addition_receipts = {i: park.read_json(base / receipts['admissions'][i]['device_receipt_filename'],
                         'Added-node device receipt') for i in (1, 2)}
    added_os_backings = validate_added_os_backings(base, plan, receipts['admissions'], host)
    host_expected = validate_host_map(plan, initial_receipt, receipts['admissions'], addition_receipts,
                                      host['domains'], host['stat'], host['qemu'], resume_pool_binding,
                                      added_os_backings)
    host['resume_pool_binding'] = resume_pool_binding
    host['added_os_backings'] = added_os_backings
    guest = {}
    for i, planned in enumerate(plan['nodes']):
        capture = collect_guest(plan, i, nodes[planned['hostname']])
        validate_guest_boot_binding(capture, nodes[planned['hostname']])
        guest[planned['hostname']] = validate_guest_map(capture, planned, i)
        host.setdefault('guest_raw', {})[planned['hostname']] = capture
    input_names = ['plan.json', 'primary-observation-contract.json', 'primary-observation.jsonl',
        args.primary_archive, args.platform_receipt, receipts['final_receipt'],
        'lvms-topology-confirmation-result.json', 'lvms-topology-confirmation-intent.json',
        'initial-device-20261116T202217626684Z-qualified.json', 'primary-initial-volume-contract.json',
        'primary-initial-volume-identity.json', 'first-mutation.json', 'olm-approve-intent.json',
        'olm-approve-result.json', 'lvms-workload-image-binding.json', runtime_receipt_path.name,
        capture_path.name, candidate_path.relative_to(base).as_posix(),
        'volume-binding.json', 'format-intent.json', 'storage-mounted.json',
        'prior-storage.json', 'failed-setup-storage.json', 'lvms-setup-parked-snapshot.json',
        'resume-mount-inventory.json', resume_pool_binding['resume_receipt_filename'],
        resume_pool_binding['resume_attempt_intent_filename'], resume_pool_binding['global_intent_filename'],
        archive_path.with_suffix('.binding.json').name, resource['summary_filename'],
        resource['snapshot_filename'], resource['sampler_launch_filename']]
    input_names += [f'added-master-{i}-admitted.json' for i in (1, 2)]
    input_names += [f'added-master-{i}-boot-intent.json' for i in (1, 2)]
    input_names += [f'added-master-{i}-booted.json' for i in (1, 2)]
    input_names += sorted(admission_device_receipt_names(receipts['admissions']))
    require(len(input_names) == len(set(input_names)), 'Duplicate retained input paths in final audit')
    for input_name in input_names:
        rel = Path(input_name); input_path = base / rel
        require(not rel.is_absolute() and '..' not in rel.parts and input_path.resolve().is_relative_to(base),
                'Unsafe final audit input path: ' + input_name)
    input_hashes = {name: digest(park.read_plain_bytes(base / name, 'Audit input')) for name in input_names}
    source_hashes = {name: digest(Path(__file__).with_name(name).read_bytes()) for name in SOURCES}
    validate_hash_manifests(source_hashes, input_hashes, input_names)
    evidence = {'schema': 'lvms01-final-audit-v1', 'assessment': 'Observed',
        'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'run': plan['run'],
        'plan_sha256': digest(park.read_plain_bytes(base / 'plan.json', 'Plan')),
        'input_sha256': input_hashes, 'source_sha256': source_hashes,
        'primary_final_receipt': receipts['final_receipt'],
        'platform_snapshot_files_sha256': platform_proof['receipt']['snapshot_hashes'],
        'primary': receipts['primary'], 'primary_archive_sha256': receipts['primary_archive_sha256'],
        'primary_observation_sha256': receipts['primary_observation_sha256'],
        'original_volume_identity': volume['identity'], 'platform_receipt_sha256': platform_proof['receipt_sha256'],
        'platform_receipt_filename': args.platform_receipt,
        'platform_snapshot_hashes': platform_proof['receipt']['snapshot_hashes'],
        'etcd_current': etcd, 'nodes': nodes, 'native_confirmation_sha256': digest(
            park.read_plain_bytes(base / 'lvms-topology-confirmation-result.json', 'Native confirmation result')),
        'admission_sha256': {str(i): digest(park.read_plain_bytes(base / f'added-master-{i}-admitted.json',
                                 'Admission receipt')) for i in (1, 2)},
        'singleton_uid': cluster['metadata']['uid'], 'singleton_generation': cluster['metadata']['generation'],
        'class_device_paths': expected_paths, 'operator_runtime': operator,
        'operator_runtime_receipt_filename': runtime_receipt_path.name,
        'operator_capture_filename': capture_path.name,
        'operator_capture_sha256': digest(park.read_plain_bytes(capture_path, 'Operator runtime raw capture')),
        'workload_image_binding': image_binding, 'workload_actual_images': actual_images,
        'guest_storage': guest, 'host_backings': {'expected': host_expected, 'stat': host['stat'],
             'qemu': host['qemu'], 'domain_xml': host['domains']},
        'resume_pool_binding': resume_pool_binding,
        'resource_coverage': resource['coverage'], 'resource_evidence': resource,
        'timing_verdict': 'Not graded', 'scope': 'Original LVMS-01 final audit/freeze only; no timing grade'}
    raw_path = base / 'lvms01-final-audit-raw.json'
    park.save_exclusive(raw_path, {'captured_utc': evidence['observed_utc'], 'host': host,
        'resume_pool_binding': resume_pool_binding,
        'nodes': nodes_raw, 'original_volume_capture': volume['capture'],
        'operator_capture': saved_operator_capture,
        'live_operator_capture': live_operator_capture, 'cluster': cluster,
        'workload_pods': workload_pods, 'current_etcd': etcd})
    evidence['raw_capture_filename'] = raw_path.name
    evidence['raw_capture_sha256'] = digest(park.read_plain_bytes(raw_path, 'Final audit raw capture'))
    park.save_exclusive(output, evidence)
    print(json.dumps({'assessment': 'Observed', 'receipt': output.name,
                      'timing_verdict': 'Not graded', 'run': plan['run']}))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'reason': str(exc)}), file=sys.stderr)
        raise SystemExit(2)
