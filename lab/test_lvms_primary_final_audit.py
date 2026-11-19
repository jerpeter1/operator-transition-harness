import copy
import unittest

import lvms_primary_final_audit as audit
from render_lvms_fixture import render


def plan():
    return {'run': 'lvms-full-20261116-policy1', 'pool_root': '/pool/lvms-full-20261116-policy1',
            'nodes': [{'name': f'gobase_master_{i}', 'hostname': f'master-{i}',
                       'uuid': f'00000000-0000-0000-0000-00000000000{i}',
                       'disk_path': f'/root/master-{i}.qcow2',
                       'nvram_path': f'/root/master-{i}-VARS.fd'} for i in range(3)]}


class FinalAuditTests(unittest.TestCase):
    def cluster(self):
        spec = render(plan()['run'], [f'master-{i}' for i in range(3)],
                      [f'/dev/disk/by-id/virtio-lvms-master-{i}-data' for i in range(3)],
                      600, 'source')['items'][1]['spec']
        spec['storage']['deviceClasses'][0]['thinPoolConfig'].update({
            'chunkSizeCalculationPolicy': 'Static', 'metadataSizeCalculationPolicy': 'Host'})
        spec['storage']['deviceClasses'][0]['storageClassOptions'] = {
            'additionalParameters': {}, 'reclaimPolicy': 'Delete',
            'volumeBindingMode': 'WaitForFirstConsumer'}
        return {'metadata': {'uid': audit.CLUSTER_UID, 'name': 'operator-lab',
                             'namespace': 'openshift-lvm-storage', 'generation': 9},
                'spec': spec, 'status': {'ready': True, 'state': 'Ready',
                    'deviceClassStatuses': [{'name': 'labvg', 'nodeStatus': []}]}}

    def test_singleton_accepts_omitted_false_but_rejects_changed_class(self):
        current = self.cluster()
        del current['spec']['storage']['deviceClasses'][0]['default']
        self.assertEqual(audit.validate_singleton(plan(), current), [])
        current['spec']['storage']['deviceClasses'][0]['deviceSelector']['forceWipeDevicesAndDestroyAllData'] = True
        with self.assertRaisesRegex(ValueError, 'singleton spec'):
            audit.validate_singleton(plan(), current)

    def guest_capture(self):
        return {'hostname': 'master-0', 'system_uuid': plan()['nodes'][0]['uuid'], 'boot_id': 'boot-a',
            'policy_sha256': audit.POLICY_SHA, 'data_by_id': '/dev/disk/by-id/virtio-lvms-master-0-data',
            'data_realpath': '/dev/vda', 'root_mount': {'source': 'composefs', 'fstype': 'overlay'},
            'sysroot_mount': {'source': '/dev/disk/by-id/virtio-os-part[/sysroot]',
                              'resolved_source': '/dev/sda4', 'maj_min': '8:4', 'fstype': 'xfs'},
            'lsblk': {'blockdevices': [
                {'path': '/dev/sda', 'type': 'disk', 'serial': 'os-serial', 'size': 120*1024**3,
                 'children': [{'path': '/dev/sda4', 'maj:min': '8:4', 'type': 'part', 'mountpoints': ['/sysroot']}]},
                {'path': '/dev/vda', 'type': 'disk', 'serial': 'lvms-master-0-data',
                 'size': 10*1024**3, 'mountpoints': []}]},
            'pvs': {'report': [{'pv': [{'pv_name': '/dev/vda', 'vg_name': 'labvg', 'pv_size': '10.00g'}]}]},
            'vgs': {'report': [{'vg': [{'vg_name': 'labvg', 'pv_count': '1', 'lv_count': '1'}]}]},
            'lvs': {'report': [{'lv': [
                {'lv_name': 'thin-pool-1', 'vg_name': 'labvg', 'segtype': 'thin-pool',
                 'pool_lv': '', 'devices': 'thin-pool-1_tdata(0)'},
                {'lv_name': 'thin-user-volume', 'vg_name': 'labvg', 'segtype': 'thin',
                 'pool_lv': 'thin-pool-1', 'devices': ''},
                {'lv_name': '[thin-pool-1_tdata]', 'vg_name': 'labvg', 'segtype': 'linear',
                 'pool_lv': '', 'devices': '/dev/vda(0)'},
                {'lv_name': '[thin-pool-1_tmeta]', 'vg_name': 'labvg', 'segtype': 'linear',
                 'pool_lv': '', 'devices': '/dev/vda(100)'},
                {'lv_name': '[lvol0_pmspare]', 'vg_name': 'labvg', 'segtype': 'linear',
                 'pool_lv': '', 'devices': '/dev/vda(200)'}]}]}}

    def test_guest_map_proves_only_owned_data_disk_is_lvm(self):
        result = audit.validate_guest_map(self.guest_capture(), plan()['nodes'][0], 0)
        self.assertEqual(result['root_disk_path'], '/dev/sda')
        self.assertEqual(result['data_disk_path'], '/dev/vda')
        changed = self.guest_capture()
        changed['pvs']['report'][0]['pv'].append({'pv_name': '/dev/sda3', 'vg_name': 'labvg'})
        with self.assertRaisesRegex(ValueError, 'labvg must have exactly one PV'):
            audit.validate_guest_map(changed, plan()['nodes'][0], 0)

    def test_added_nodes_have_ready_pools_without_premature_probe_volumes(self):
        for index in (1, 2):
            guest = self.guest_capture()
            guest.update(hostname=f'master-{index}', system_uuid=plan()['nodes'][index]['uuid'],
                         data_by_id=f'/dev/disk/by-id/virtio-lvms-master-{index}-data')
            guest['lsblk']['blockdevices'][1]['serial'] = f'lvms-master-{index}-data'
            volumes = guest['lvs']['report'][0]['lv']
            with self.assertRaisesRegex(ValueError, 'before LVMS-02'):
                audit.validate_guest_map(guest, plan()['nodes'][index], index)
            guest['lvs']['report'][0]['lv'] = [v for v in volumes if v['segtype'] != 'thin']
            self.assertEqual(audit.validate_guest_map(guest, plan()['nodes'][index], index)[
                'data_disk_path'], '/dev/vda')
        initial = self.guest_capture()
        initial['lvs']['report'][0]['lv'] = [v for v in initial['lvs']['report'][0]['lv']
                                           if v['segtype'] != 'thin']
        with self.assertRaisesRegex(ValueError, 'provisioned thin logical volume is missing'):
            audit.validate_guest_map(initial, plan()['nodes'][0], 0)

    def test_guest_map_rejects_wrong_policy_or_boot_binding(self):
        changed = self.guest_capture(); changed['policy_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'policy binding'):
            audit.validate_guest_map(changed, plan()['nodes'][0], 0)

    def test_guest_boot_binding_accepts_current_native_ha_reboot(self):
        capture = self.guest_capture()
        capture['boot_id'] = '8533394f-2774-4908-bd99-e0b1c116ac66'
        node = {'status': {'nodeInfo': {'bootID': capture['boot_id']}}}
        self.assertTrue(audit.validate_guest_boot_binding(capture, node))
        node['status']['nodeInfo']['bootID'] = '6bb8eeb2-e02e-4459-bbeb-9a25d968dae6'
        with self.assertRaisesRegex(ValueError, 'differs from current Node status'):
            audit.validate_guest_boot_binding(capture, node)

    def test_thin_pool_hidden_lvs_must_map_to_the_owned_pv(self):
        changed = self.guest_capture()
        changed['lvs']['report'][0]['lv'][2]['devices'] = '/dev/sda3(0)'
        with self.assertRaisesRegex(ValueError, 'Internal thin-pool'):
            audit.validate_guest_map(changed, plan()['nodes'][0], 0)
        changed = self.guest_capture()
        changed['lvs']['report'][0]['lv'][1]['pool_lv'] = 'other-pool'
        with self.assertRaisesRegex(ValueError, 'expected thin pool'):
            audit.validate_guest_map(changed, plan()['nodes'][0], 0)

    def host_fixture(self):
        p = plan(); domains = {}; stats = []; qemu = []; initial = {'host': {'candidate': {
            'path': p['pool_root'] + '/master-0-lvms-data.qcow2', 'inode': 10, 'device': 4,
            'volume_id': 'vol-owned', 'filesystem_uuid': 'fs-owned'}}}
        admissions = {i: {'index': i} for i in (1, 2)}
        additions = {i: {'host': {'candidate': {'path': p['pool_root'] + f'/master-{i}-lvms-data.qcow2',
                                                   'inode': 20+i, 'device': 4}}} for i in (1, 2)}
        for i, n in enumerate(p['nodes']):
            data = p['pool_root'] + f'/master-{i}-lvms-data.qcow2'; serial = f'lvms-master-{i}-data'
            xml = (f'<domain><uuid>{n["uuid"]}</uuid><os><nvram>{n["nvram_path"]}</nvram></os><devices>'
                   f'<disk device="disk"><source file="{n["disk_path"]}"/><target dev="vda"/></disk>'
                   f'<disk device="disk"><source file="{data}"/><serial>{serial}</serial>'
                   '<target dev="vdb"/></disk></devices></domain>')
            domains[n['name']] = {'live': xml, 'inactive': xml}
            for path, ino in ((n['disk_path'], 100+i), (data, 10 if i == 0 else 20+i)):
                stats.append({'path': path, 'realpath': path, 'inode': ino, 'device': 4,
                              'mode': 0o600 if path == n['disk_path'] else 0o640,
                              'regular_file': True, 'symlink': False})
                qemu.append({'path': path, 'format': 'qcow2', 'virtual-size': 10*1024**3,
                             'backing-filename': None})
        resume = {'path': p['pool_root'] + '/master-0-lvms-data.qcow2', 'mountpoint': p['pool_root'],
                  'mode': 'rw', 'volume_id': 'vol-owned', 'filesystem_uuid': 'fs-owned',
                  'initial_data_inode': 10, 'initial_data_mode': 0o640,
                  'root_disk_path': '/root/master-0.qcow2',
                  'os_backings': {p['nodes'][0]['disk_path']: {'inode': 100, 'mode': 0o600}}}
        added_os = {p['nodes'][i]['disk_path']: {'inode': 100+i, 'mode': 0o600,
                    'boot_intent_filename': f'added-master-{i}-boot-intent.json',
                    'boot_receipt_filename': f'added-master-{i}-booted.json',
                    'admitted_node_uid': f'node-uid-{i}'} for i in (1, 2)}
        return p, initial, admissions, additions, domains, stats, qemu, resume, added_os

    def test_host_map_binds_both_xml_views_and_current_files(self):
        args = self.host_fixture()
        expected = audit.validate_host_map(*args)
        self.assertEqual(len(expected), 3)
        args[4]['gobase_master_1']['inactive'] = args[4]['gobase_master_1']['inactive'].replace(
            'master-1-lvms-data.qcow2', 'other.qcow2')
        with self.assertRaisesRegex(ValueError, 'inactive XML attachment'):
            audit.validate_host_map(*args)

    def test_host_map_refuses_inode_replacement(self):
        args = self.host_fixture()
        args[5][1]['inode'] += 1
        with self.assertRaisesRegex(ValueError, 'inode/device changed'):
            audit.validate_host_map(*args)

    def test_host_map_allows_device_number_shift_only_with_bound_resume_mount(self):
        args = self.host_fixture()
        args[5][1]['device'] += 500
        audit.validate_host_map(*args)
        args[7]['filesystem_uuid'] = 'wrong-fs'
        with self.assertRaisesRegex(ValueError, 'EBS/XFS mount'):
            audit.validate_host_map(*args)

    def test_added_os_paths_are_bound_to_marker_boot_admission_and_current_files(self):
        import copy
        import hashlib
        import json
        import tempfile
        from pathlib import Path

        p = plan()
        for index in (1, 2):
            p['nodes'][index]['media_path'] = f'/pool/master-{index}.iso'
            p['nodes'][index]['serial_log'] = f'/pool/master-{index}-serial0.log'
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            plan_raw = b'plan'
            plan_sha = hashlib.sha256(plan_raw).hexdigest()
            marker = {'run': p['run'], 'plan_sha256': plan_sha}
            marker_raw = json.dumps(marker).encode()
            (base / 'first-mutation.json').write_bytes(marker_raw)
            (base / 'plan.json').write_bytes(plan_raw)
            admissions = {}
            stat_rows = []
            qemu_rows = []
            for index in (1, 2):
                node = p['nodes'][index]
                data_path = str(Path(p['pool_root']) / f'master-{index}-lvms-data.qcow2')
                paths = [node['disk_path'], node['nvram_path'], node['media_path'],
                         node['serial_log'], data_path]
                intent = {'run': p['run'], 'index': index, 'plan_sha256': plan_sha,
                    'first_mutation_sha256': hashlib.sha256(marker_raw).hexdigest(),
                    'new_paths': paths, 'applied': False, 'xml_sha256': f'xml-{index}'}
                (base / f'added-master-{index}-boot-intent.json').write_text(json.dumps(intent))
                receipt = dict(intent, applied=True, booted_utc='2026-11-16T23:00:00Z')
                (base / f'added-master-{index}-booted.json').write_text(json.dumps(receipt))
                uid = f'node-uid-{index}'
                admissions[index] = {'applied': True, 'index': index, 'result': {'metadata': {
                    'name': node['hostname'], 'uid': uid,
                    'labels': {'operator-lab/lvms-data-admitted': p['run']}}}}
                stat_rows.append({'path': node['disk_path'], 'realpath': node['disk_path'],
                    'inode': 200 + index, 'mode': 0o600, 'regular_file': True, 'symlink': False})
                qemu_rows.append({'path': node['disk_path'], 'format': 'qcow2',
                    'virtual-size': 120 * 1024**3, 'backing-filename': None})
            host = {'stat': stat_rows, 'qemu': qemu_rows}
            result = audit.validate_added_os_backings(base, p, admissions, host)
            self.assertEqual(set(result), {p['nodes'][1]['disk_path'], p['nodes'][2]['disk_path']})
            saved = json.loads(json.dumps(result))
            self.assertEqual(saved, result)
            changed = copy.deepcopy(host)
            changed['stat'][0]['inode'] += 1
            self.assertNotEqual(audit.validate_added_os_backings(base, p, admissions, changed), result)
            bad_intent = json.loads((base / 'added-master-1-boot-intent.json').read_text())
            bad_intent['new_paths'][0] = '/unexpected/root.qcow2'
            (base / 'added-master-1-boot-intent.json').write_text(json.dumps(bad_intent))
            with self.assertRaisesRegex(ValueError, 'marker-owned boot/admission'):
                audit.validate_added_os_backings(base, p, admissions, host)

    def test_host_map_json_roundtrip_preserves_frozen_expected_map(self):
        import json
        args = self.host_fixture()
        expected = audit.validate_host_map(*args)
        saved = json.loads(json.dumps({'host_backings': {'expected': expected}}))
        self.assertEqual(saved['host_backings']['expected'], expected)

    def test_resume_binding_accepts_renamed_nvme_paths_and_roundtrips(self):
        import hashlib
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            p = plan()
            case_window = base / 'case-window-02'
            attempt_dir = case_window / 'resume-setup-20261116T230000000000Z'
            attempt_dir.mkdir(parents=True)
            snapshot = {'run': p['run'], 'plan_sha256': 'plan-sha',
                'owned_pool': {'volume_id': 'vol-12345678', 'filesystem_uuid': 'fs-owned',
                               'root_volume_id': 'vol-87654321', 'path': p['pool_root']},
                'guest_states': {name: 'shut off' for name in audit.resume.DOMAINS},
                'current_sno_and_files': {'backing_mounts': {'root': [
                    {'target': '/', 'uuid': 'root-fs', 'fstype': 'xfs'}]}, 'file_metadata': [
                    {'path': p['pool_root'] + '/master-0-lvms-data.qcow2',
                     'regular_file': True, 'symlink': False, 'inode': 10, 'mode': 0o640},
                    {'path': p['nodes'][0]['disk_path'],
                     'regular_file': True, 'symlink': False, 'inode': 100, 'mode': 0o600}]}}
            (base / 'plan.json').write_bytes(b'plan')
            snapshot['plan_sha256'] = hashlib.sha256(b'plan').hexdigest()
            snapshot_raw = json.dumps(snapshot, sort_keys=True).encode()
            (base / 'lvms-setup-parked-snapshot.json').write_bytes(snapshot_raw)
            inventory_sources = ['/dev/nvme3n1', '/dev/nvme2n1', '/dev/nvme4n1']
            resumed_sources = ['/dev/nvme4n1', '/dev/nvme1n1', '/dev/nvme2n1']
            specs = [
                {'volume_id': 'vol-12345678', 'root_volume_id': 'vol-87654321',
                 'filesystem_uuid': 'fs-owned', 'mountpoint': p['pool_root'], 'mode': 'rw'},
                {'volume_id': 'vol-11111111', 'root_volume_id': 'vol-87654321',
                 'filesystem_uuid': 'fs-gitops', 'mountpoint': '/old/gitops', 'mode': 'ro'},
                {'volume_id': 'vol-22222222', 'root_volume_id': 'vol-87654321',
                 'filesystem_uuid': 'fs-failed', 'mountpoint': '/old/failed', 'mode': 'ro'},
            ]
            inventory = {'guest_states': {name: 'shut off' for name in audit.resume.DOMAINS},
                'lsblk': {'blockdevices': [
                    {'path': path, 'serial': spec['volume_id'], 'fstype': 'xfs',
                     'uuid': spec['filesystem_uuid']} for path, spec in zip(inventory_sources, specs)]},
                'mounts': {'filesystems': [
                    {'target': spec['mountpoint'], 'source': source, 'fstype': 'xfs',
                     'uuid': spec['filesystem_uuid'],
                     'options': 'rw' if spec['mode'] == 'rw' else 'ro,norecovery'}
                    for source, spec in zip(inventory_sources, specs)] + [
                    {'target': '/', 'source': '/dev/root', 'fstype': 'xfs', 'uuid': 'root-fs',
                     'options': 'rw'}]}}
            inventory_raw = json.dumps(inventory, sort_keys=True).encode()
            (base / 'resume-mount-inventory.json').write_bytes(inventory_raw)
            attempt = {'window_id': case_window.name, 'attempt_id': 'attempt-1',
                       'snapshot_sha256': hashlib.sha256(snapshot_raw).hexdigest(),
                       'mount_inventory_sha256': hashlib.sha256(inventory_raw).hexdigest()}
            attempt_raw = json.dumps(attempt, sort_keys=True).encode()
            (attempt_dir / 'resume-setup-intent.json').write_bytes(attempt_raw)
            receipt = {'schema': 'lvms-resume-setup-receipt-v1', 'run': p['run'],
                'window_id': case_window.name, 'attempt_id': 'attempt-1', 'sno_running': True,
                'other_five_off': True, 'disk_recreated': False, 'first_mutation_marker_created': False,
                'snapshot_sha256': hashlib.sha256(snapshot_raw).hexdigest(),
                'mount_inventory_sha256': hashlib.sha256(inventory_raw).hexdigest(),
                'mounts': [{'volume_id': spec['volume_id'], 'filesystem_uuid': spec['filesystem_uuid'],
                    'mountpoint': spec['mountpoint'], 'mode': spec['mode'], 'source': source,
                    'options': 'rw' if spec['mode'] == 'rw' else 'ro,norecovery'}
                    for source, spec in zip(resumed_sources, specs)]}
            receipt_path = attempt_dir / 'resume-setup-receipt.json'
            receipt_path.write_text(json.dumps(receipt, sort_keys=True))
            global_intent = {'window_id': case_window.name,
                'intent_sha256': hashlib.sha256(attempt_raw).hexdigest(),
                'snapshot_sha256': hashlib.sha256(snapshot_raw).hexdigest()}
            (base / 'lvms-resume-setup-intent.json').write_text(json.dumps(global_intent))
            p['pool_root'] = p['pool_root']
            with patch.object(audit.resume, 'pool_specs', return_value=specs):
                saved = audit.verify_resume_pool_binding(base, p, live=False)
                self.assertEqual(set(saved['os_backings']), {p['nodes'][0]['disk_path']})
                live_pools = [{'mountpoint': spec['mountpoint'],
                               'device': {'path': source}}
                              for spec, source in zip(specs, resumed_sources)]
                mounts = {spec['mountpoint']: {'target': spec['mountpoint'], 'source': source,
                    'fstype': 'xfs', 'uuid': spec['filesystem_uuid'],
                    'options': 'rw' if spec['mode'] == 'rw' else 'ro,norecovery'}
                    for spec, source in zip(specs, resumed_sources)}
                with patch.object(audit.park, 'load_local_module', return_value=object()), \
                     patch.object(audit.resume, 'validate_live_inventory', return_value=([], live_pools)), \
                     patch.object(audit.resume, 'mounted_at', side_effect=lambda path: mounts[path]):
                    live = audit.verify_resume_pool_binding(base, p, live=True)
            self.assertEqual(saved, live)
            self.assertEqual([m['inventory_source'] for m in saved['mounts']], inventory_sources)
            self.assertEqual([m['resumed_source'] for m in saved['mounts']], resumed_sources)
            saved_json = json.loads(json.dumps(saved))
            self.assertEqual(saved_json, saved)

    def test_currently_used_manager_must_be_owned_and_on_a_planned_node(self):
        deployment = {'metadata': {'uid': 'dep-1'}}
        rs = [{'metadata': {'namespace': 'openshift-lvm-storage', 'uid': 'rs-1',
              'ownerReferences': [{'kind': 'Deployment', 'uid': 'dep-1'}]}}]
        pods = [{'metadata': {'namespace': 'openshift-lvm-storage', 'uid': 'pod-1',
                  'ownerReferences': [{'kind': 'ReplicaSet', 'uid': 'rs-1'}]},
                 'spec': {'nodeName': 'master-2'}}]
        self.assertEqual(audit.owned_manager_node(deployment, rs, pods,
                         'openshift-lvm-storage', {'master-0': {}, 'master-1': {}, 'master-2': {}}),
                         'master-2')
        pods[0]['spec']['nodeName'] = 'unplanned'
        with self.assertRaisesRegex(ValueError, 'unplanned Node'):
            audit.owned_manager_node(deployment, rs, pods,
                                     'openshift-lvm-storage', {'master-0': {}})

    def test_selects_latest_of_preserved_operator_receipts(self):
        selected = audit.select_latest_runtime_receipt([
            'operator-runtime-20261116T195600000000Z-qualified.json',
            'operator-runtime-20261116T202200000000Z-qualified.json',
            'operator-runtime-20261116T221700000000Z-qualified.json'])
        self.assertEqual(selected.name, 'operator-runtime-20261116T221700000000Z-qualified.json')

    def test_original_writer_label_and_reader_label_are_supported(self):
        binding = {'leaf_digest': 'sha256:' + 'a' * 64}
        pod = {'metadata': {'uid': 'pod-1', 'labels': {'app': 'lvms-io',
                    'operator-lab/run': plan()['run']}},
               'spec': {'nodeName': 'master-0', 'containers': [{'image': audit.added.IMAGE}]},
               'status': {'phase': 'Running', 'conditions': [{'type': 'Ready', 'status': 'True'}],
                    'containerStatuses': [{'imageID': audit.added.IMAGE, 'ready': True}]}}
        self.assertEqual(audit.validate_workload_pod([pod], 'lvms-io', plan()['run'],
                         binding, 'master-0')['pod_uid'], 'pod-1')
        with self.assertRaisesRegex(ValueError, 'missing or ambiguous'):
            audit.validate_workload_pod([pod], 'lvms-writer', plan()['run'], binding, 'master-0')

    def test_admission_input_names_use_the_recorded_timestamped_filenames(self):
        admissions = {1: {'device_receipt_filename':
                        'addition-device-master-1-20261116T225356333552Z-qualified.json'},
                      2: {'device_receipt_filename':
                        'addition-device-master-2-20261116T230000000000Z-qualified.json'}}
        names = audit.admission_device_receipt_names(admissions)
        self.assertEqual(names, {
            'addition-device-master-1-20261116T225356333552Z-qualified.json',
            'addition-device-master-2-20261116T230000000000Z-qualified.json'})
        sources = {name: 'a' * 64 for name in audit.SOURCES}
        hashes = {name: 'b' * 64 for name in names}
        audit.validate_hash_manifests(sources, hashes, names)
        hashes.pop(next(iter(names)))
        with self.assertRaisesRegex(ValueError, 'input-hash set'):
            audit.validate_hash_manifests(sources, hashes, names)

    def test_current_nodes_bind_uid_uuid_boot_and_admission(self):
        p = plan()
        admissions = {1: {'result': {'metadata': {'uid': 'uid-1'}}},
                      2: {'result': {'metadata': {'uid': 'uid-2'}}}}
        nodes = []
        for i, n in enumerate(p['nodes']):
            nodes.append({'metadata': {'name': n['hostname'], 'uid': audit.INITIAL_NODE_UID if i == 0 else f'uid-{i}',
                'labels': {'operator-lab/lvms-data-admitted': p['run']}},
                'status': {'nodeInfo': {'systemUUID': n['uuid'], 'architecture': 'amd64', 'bootID': f'b{i}'},
                           'conditions': [{'type': 'Ready', 'status': 'True'}]}})
        self.assertEqual(len(audit.validate_actual_nodes(p, nodes, admissions)), 3)
        nodes[2]['status']['nodeInfo']['bootID'] = ''
        with self.assertRaisesRegex(ValueError, 'identity, boot'):
            audit.validate_actual_nodes(p, nodes, admissions)

    def test_host_metadata_probe_is_executable_python(self):
        compile(audit.host_stat_probe_code(), '<host-stat-probe>', 'exec')
        compile(audit.guest_probe_code(0), '<guest-read-only-probe>', 'exec')

    def test_source_and_input_hash_sets_are_complete(self):
        sources = {name: 'a' * 64 for name in audit.SOURCES}
        audit.validate_hash_manifests(sources, {'plan.json': 'b' * 64}, ['plan.json'])
        sources.pop(next(iter(sources)))
        with self.assertRaisesRegex(ValueError, 'source-hash set'):
            audit.validate_hash_manifests(sources, {'plan.json': 'b' * 64}, ['plan.json'])
        with self.assertRaisesRegex(ValueError, 'input-hash set'):
            audit.validate_hash_manifests({name: 'a' * 64 for name in audit.SOURCES}, {}, ['plan.json'])

    def test_resource_evidence_is_bound_to_resumed_host_pool_and_original_window(self):
        import datetime as dt
        import json
        import tempfile
        from pathlib import Path

        p = plan(); start = dt.datetime(2026, 11, 16, 22, 21, 8, tzinfo=dt.timezone.utc)
        finish = start + dt.timedelta(seconds=10800)
        observation = ('\n'.join(json.dumps(row) for row in [
            {'kind': 'start', 'duration_seconds': 10800, 'expected_slots': 10800,
             'run_id': 'resource-test', 'started_at': start.isoformat()},
            {'kind': 'finish', 'elapsed_seconds': 10800, 'expected_slots': 10800,
             'run_id': 'resource-test', 'natural_completion': True,
             'finished_at': finish.isoformat()}]) + '\n').encode()
        samples = {'kind': 'sample', 'observed_utc': (start + dt.timedelta(seconds=5409)).isoformat(),
            'host_boot_id': 'new-boot', 'host_available_mib': 8192, 'host_free_gib': 80,
            'host_oom_kill_current_boot': 0, 'host_oom_kill_delta_since_sampling_start': 0,
            'pool_identity_verified': True, 'pool_free_gib': 80, 'host_floor_breached': False,
            'mount': [{'uuid': 'owned-fs', 'fstype': 'xfs', 'target': p['pool_root']}],
            'guests': {node['hostname']: {'exit': 0, 'hostname': node['hostname'], 'boot_id': 'boot',
                'available_mib': 1024, 'total_mib': 16384, 'oom_kill_current_boot': 0,
                'psi_available': True} for node in p['nodes']}, 'collection_seconds': 1.0}
        snapshot = (json.dumps(samples) + '\n').encode()
        launch = json.dumps({'source_sha256': 'a' * 64, 'pid': 22, 'proc_start_ticks': 1234,
            'started_utc': (start + dt.timedelta(seconds=5409)).isoformat(),
            'original_io_started_utc': start.isoformat(),
            'continuous_resource_sampling_gap_seconds': 5409}).encode()
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary); receipt_path = base / 'case-window-02' / 'resume' / 'receipt.json'
            receipt_path.parent.mkdir(parents=True)
            receipt_path.write_text(json.dumps({'new_host_boot_id': 'new-boot'}))
            (base / 'primary-observation.jsonl').write_bytes(observation)
            (base / 'samples.jsonl').write_bytes(snapshot); (base / 'launch.json').write_bytes(launch)
            bundle = audit.resource_evidence.make_bundle(snapshot, launch, observation, 'a' * 64,
                'new-boot', 'owned-fs', p['pool_root'], 'samples.jsonl', 'launch.json',
                [node['hostname'] for node in p['nodes']])
            (base / 'summary.json').write_text(json.dumps(bundle))
            binding = {'resume_receipt_filename': 'case-window-02/resume/receipt.json',
                       'filesystem_uuid': 'owned-fs'}
            result = audit.validate_resource_evidence(base, 'summary.json', observation, p, binding)
            self.assertEqual(result['coverage'], 'Partial')
            self.assertEqual(result['recomputed']['leading_gap_seconds'], 5409.0)
            for changed in ({'host_available_mib': 2048, 'host_floor_breached': True},
                            {'host_available_mib': None, 'host_floor_breached': None}):
                invalid = dict(samples, **changed)
                invalid_raw = (json.dumps(invalid) + '\n').encode()
                (base / 'samples.jsonl').write_bytes(invalid_raw)
                invalid_bundle = audit.resource_evidence.make_bundle(invalid_raw, launch,
                    observation, 'a' * 64, 'new-boot', 'owned-fs', p['pool_root'],
                    'samples.jsonl', 'launch.json', [node['hostname'] for node in p['nodes']])
                (base / 'summary.json').write_text(json.dumps(invalid_bundle))
                with self.assertRaisesRegex(ValueError, 'resource floors are breached or unknown'):
                    audit.validate_resource_evidence(base, 'summary.json', observation, p, binding)

    def test_frozen_raw_original_volume_must_reproduce_identity_proof(self):
        import json
        from test_check_lvms_volume_identity import VolumeIdentityTests
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import copy
        fixture = VolumeIdentityTests(); fixture.setUp()
        with TemporaryDirectory() as temporary:
            base = Path(temporary)
            (base / 'primary-initial-volume-contract.json').write_text(json.dumps(fixture.contract))
            (base / 'primary-initial-volume-identity.json').write_text(json.dumps(fixture.capture))
            expected = fixture.result()
            self.assertEqual(audit.validate_original_volume_capture(base, fixture.capture, expected), expected)
            changed = copy.deepcopy(fixture.capture)
            changed['pv']['spec']['csi']['volumeHandle'] = 'different-volume'
            with self.assertRaisesRegex(ValueError, 'no longer reproduces'):
                audit.validate_original_volume_capture(base, changed, expected)
            with self.assertRaisesRegex(ValueError, 'no longer reproduces'):
                audit.validate_original_volume_capture(base, None, expected)

    def test_native_receipt_checks_desired_spec_not_immediate_converged_status(self):
        before = {'metadata': {'generation': 9}, 'status': {
            'controlPlaneTopology': 'SingleReplica', 'infrastructureTopology': 'SingleReplica'}}
        after = {'metadata': {'generation': 10}, 'spec': {
            'controlPlaneTopology': 'HighlyAvailable', 'infrastructureTopology': 'HighlyAvailable'},
            'status': {'controlPlaneTopology': 'SingleReplica', 'infrastructureTopology': 'SingleReplica'}}
        receipt = {'confirmed': True, 'exit': 0, 'requested_state_observed': True,
                   'infrastructure_before': before, 'infrastructure_after_confirmation': after}
        self.assertTrue(audit.validate_confirmation_receipt(receipt))
        after['spec']['infrastructureTopology'] = 'SingleReplica'
        with self.assertRaisesRegex(ValueError, 'requested desired topology'):
            audit.validate_confirmation_receipt(receipt)

    def test_saved_gate_rejects_nonobserved_or_graded_receipt(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            target = base / 'lvms01-assessment.json'
            target.write_text(json.dumps({
                'schema': 'lvms01-final-audit-v1', 'assessment': 'Blocked',
                'timing_verdict': 'Not graded', 'run': plan()['run'], 'plan_sha256': '0' * 64}))
            target.chmod(0o600)
            with self.assertRaisesRegex(ValueError, 'schema, status, timing'):
                audit.validate_saved_assessment(base, plan(), 'archive.jsonl')


if __name__ == '__main__':
    unittest.main()
