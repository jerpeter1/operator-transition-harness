import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import lvms_negative_case as case
import lvms_negative_fixture as fixture


def cluster():
    return {
        'apiVersion': 'lvm.topolvm.io/v1alpha1', 'kind': 'LVMCluster',
        'metadata': {'name': 'operator-lab', 'namespace': 'openshift-lvm-storage',
                     'uid': '61321bd3-0fb3-430b-acb6-f814f5be8189', 'resourceVersion': '3417'},
        'spec': {'storage': {'deviceClasses': [{'name': 'labvg', 'default': False,
            'deviceSelector': {'optionalPaths': ['/dev/disk/by-id/virtio-lvms-master-0-data'],
                               'forceWipeDevicesAndDestroyAllData': False},
            'thinPoolConfig': {'name': 'thin-pool-1', 'sizePercent': 80,
                               'overprovisionRatio': 1}}]}, 'tolerations': []},
        'status': {'ready': True, 'state': 'Ready', 'conditions': [
            {'type': 'ResourcesAvailable', 'status': 'True', 'reason': 'ResourcesAvailable'},
            {'type': 'VolumeGroupsReady', 'status': 'True', 'reason': 'VGsReady'}]},
    }


def node():
    return {'apiVersion': 'v1', 'kind': 'Node', 'metadata': {
        'name': 'master-1', 'uid': 'node-uid-1',
        'labels': {'kubernetes.io/hostname': 'master-1',
                   'operator-lab/lvms-data-admitted': 'run-1'}},
        'status': {'nodeInfo': {'systemUUID': '45676c97-1d12-4174-b2d5-ef893735a395',
                                'bootID': '8f1e2ed4-c21d-459b-a514-d309787df0a6'}}}


def server_defaulted_class(value):
    actual = copy.deepcopy(value)
    actual.pop('default', None)  # Go JSON omitempty for false
    actual['deviceSelector'].pop('forceWipeDevicesAndDestroyAllData', None)
    actual['fstype'] = 'xfs'
    actual['storageClassOptions'] = {'reclaimPolicy': 'Delete',
        'volumeBindingMode': 'WaitForFirstConsumer', 'additionalParameters': {}}
    return actual


def observed_negative_cluster():
    value = cluster()
    value['metadata']['resourceVersion'] = '3418'
    value['spec'] = case._append_class(value['spec'], fixture.render(cluster(), node())[-1]['value'])
    value['status'] = {'ready': False, 'state': 'Failed', 'conditions': [
        {'type': 'ResourcesAvailable', 'status': 'True', 'reason': 'ResourcesAvailable'},
        {'type': 'VolumeGroupsReady', 'status': 'False', 'reason': 'VGsFailed',
         'message': 'One or more VGs are failed'}], 'deviceClassStatuses': [
        {'name': 'labvg', 'nodeStatus': [
            {'node': f'master-{i}', 'status': 'Ready', 'reason': '',
             'devices': [f'/dev/disk/by-id/virtio-lvms-master-{i}-data'], 'excluded': []}
            for i in range(3)]},
        {'name': fixture.DEVICE_CLASS_NAME, 'nodeStatus': [
            {'node': 'master-1', 'status': 'Failed',
             'reason': 'failed to resolve symlink to determine available or setup path: '
                       + fixture.MISSING_PATH,
             'devices': [], 'excluded': []}]}]}
    return value


def resources(capacity=None, cap_exit=0):
    raw = {key: {'exit': 0, 'stdout': '', 'stderr': ''} for key in (
        'lvmclusters', 'lvmvolumegroups', 'lvmvolumegroupnodestatuses', 'logicalvolumes',
        'storageclasses', 'persistentvolumes', 'persistentvolumeclaims')}
    raw['csistoragecapacities'] = {'exit': cap_exit, 'stdout': '', 'stderr': '',
           'availability': 'Available' if cap_exit == 0 else 'NotPublished'}
    objects = {key: {'items': []} for key in (
        'lvmclusters', 'lvmvolumegroups', 'lvmvolumegroupnodestatuses',
        'logicalvolumes', 'storageclasses', 'persistentvolumes', 'persistentvolumeclaims')}
    objects['csistoragecapacities'] = {'items': capacity or []}
    return {'raw': raw, 'objects': objects}


def guest_capture(dangling=False):
    disk_json = {'blockdevices': [
        {'name': '/dev/sda', 'path': '/dev/sda', 'type': 'disk', 'size': 120 * 1024**3,
         'serial': 'gobase-master-1-root', 'children': []},
        {'name': '/dev/vda', 'path': '/dev/vda', 'type': 'disk', 'size': 10 * 1024**3,
         'serial': 'lvms-master-1-data', 'children': []}]}
    commands = {key: {'exit': 0, 'stdout': ''} for key in
                ('hostname', 'dmi_uuid', 'boot_id', 'lsblk', 'pvs', 'vgs', 'lvs')}
    commands['hostname']['stdout'] = 'master-1\n'
    commands['dmi_uuid']['stdout'] = '45676c97-1d12-4174-b2d5-ef893735a395\n'
    commands['boot_id']['stdout'] = '8f1e2ed4-c21d-459b-a514-d309787df0a6\n'
    commands['lsblk']['stdout'] = json.dumps(disk_json)
    return {'guest': {'expected_hostname': 'master-1',
        'expected_guest_uuid': '45676c97-1d12-4174-b2d5-ef893735a395',
        'missing_path_state': {'lexists': dangling, 'exists': False, 'is_symlink': dangling},
        'data_resolved': '/dev/vda', 'commands': commands}}


class NegativeCaseTests(unittest.TestCase):
    def test_renderer_shape_is_one_nondefault_missing_mandatory_class(self):
        patch, value = case.class_expected(cluster(), node())
        self.assertEqual([item['op'] for item in patch], ['test', 'test', 'test', 'add'])
        self.assertEqual(value['deviceSelector'], {
            'paths': [fixture.MISSING_PATH], 'forceWipeDevicesAndDestroyAllData': False})
        self.assertIs(value['default'], False)
        self.assertEqual(value['nodeSelector']['nodeSelectorTerms'][0]['matchExpressions'][0]['values'],
                         ['master-1'])

    def test_failure_status_and_original_class_are_both_checked(self):
        raw = observed_negative_cluster()
        projection = case.original_status_projection(raw)
        checked = case.validate_negative_status(raw, 'master-1', projection)
        self.assertEqual(checked['negative_node_status']['devices'], [])
        changed = copy.deepcopy(raw)
        changed['status']['deviceClassStatuses'][1]['nodeStatus'][0]['devices'] = ['/dev/sda']
        with self.assertRaisesRegex(ValueError, 'failure or empty device set'):
            case.validate_negative_status(changed, 'master-1', projection)

    def test_failed_status_accepts_omitted_devices_but_checks_excluded_record_names(self):
        raw = observed_negative_cluster()
        row = raw['status']['deviceClassStatuses'][1]['nodeStatus'][0]
        row.pop('devices')
        row['excluded'] = [{'name': '/dev/other-device'}]
        projection = case.original_status_projection(raw)
        case.validate_negative_status(raw, 'master-1', projection)
        row['excluded'].append({'name': fixture.MISSING_PATH})
        with self.assertRaisesRegex(ValueError, 'failure or empty device set'):
            case.validate_negative_status(raw, 'master-1', projection)
        row['excluded'] = []
        row['devices'] = None
        with self.assertRaisesRegex(ValueError, 'failure or empty device set'):
            case.validate_negative_status(raw, 'master-1', projection)

    def test_cleanup_patch_removes_only_appended_class_and_tests_uid_rv_spec(self):
        original = cluster()['spec']
        value = fixture.render(cluster(), node())[-1]['value']
        after = copy.deepcopy(cluster())
        after['spec'] = case._append_class(original, value)
        patch = case.cleanup_patch(after, original, value)
        self.assertEqual([operation['op'] for operation in patch], ['test', 'test', 'test', 'remove'])
        self.assertEqual(patch[-1]['path'], '/spec/storage/deviceClasses/1')
        self.assertEqual(patch[0]['value'], after['metadata']['uid'])
        self.assertEqual(patch[1]['value'], after['metadata']['resourceVersion'])
        self.assertEqual(patch[2]['value'], after['spec'])
        self.assertEqual(case._append_class(original, value)['tolerations'], [])

    def test_cleanup_refuses_any_unowned_or_modified_spec(self):
        original = cluster()['spec']
        value = fixture.render(cluster(), node())[-1]['value']
        current = copy.deepcopy(cluster())
        current['spec'] = case._append_class(original, value)
        current['spec']['tolerations'].append({'key': 'changed'})
        with self.assertRaisesRegex(ValueError, 'exactly the appended owned class'):
            case.cleanup_patch(current, original, value)

    def test_guest_semantics_require_absent_non_dangling_path_and_exact_protected_disks(self):
        plan = {'nodes': [None, {'hostname': 'master-1',
            'uuid': '45676c97-1d12-4174-b2d5-ef893735a395'}, None]}
        proof = guest_capture()
        observed = case.semantic_guest(proof, plan, 1)
        self.assertEqual(observed['protected_disk_inventory'][0]['serial'], 'gobase-master-1-root')
        dangling = guest_capture(dangling=True)
        with self.assertRaisesRegex(ValueError, 'exists or is a dangling symlink'):
            case.semantic_guest(dangling, plan, 1)

    def test_guest_semantics_reject_changed_or_extra_disk(self):
        plan = {'nodes': [None, {'hostname': 'master-1',
            'uuid': '45676c97-1d12-4174-b2d5-ef893735a395'}, None]}
        proof = guest_capture()
        rows = json.loads(proof['guest']['commands']['lsblk']['stdout'])['blockdevices']
        rows.append({'name': '/dev/sdb', 'path': '/dev/sdb', 'type': 'disk', 'size': 1,
                     'serial': 'unexpected', 'children': []})
        proof['guest']['commands']['lsblk']['stdout'] = json.dumps({'blockdevices': rows})
        with self.assertRaisesRegex(ValueError, 'Protected OS/data disk inventory'):
            case.semantic_guest(proof, plan, 1)

    def test_capacity_absence_is_not_claimed_as_zero_and_positive_is_rejected(self):
        unavailable = resources(cap_exit=1)
        self.assertEqual(case.validate_no_capacity(unavailable)['availability'], 'NotPublished')
        positive = resources([{'storageClassName': case.TEMP_SC, 'capacity': '1Gi'}])
        with self.assertRaisesRegex(ValueError, 'Positive/unknown usable CSI capacity'):
            case.validate_no_capacity(positive)
        zero = resources([{'storageClassName': case.TEMP_SC, 'capacity': '0'}])
        self.assertFalse(case.validate_no_capacity(zero)['positive_capacity_advertised'])

    def test_resource_capture_blocks_negative_lvs_pvcs_and_pvs(self):
        empty = resources()
        self.assertEqual(case.validate_resources(empty)['negative_class_pvs'], [])
        for key, obj in [('logicalvolumes', {'spec': {'deviceClass': case.TEMP_CLASS}}),
                         ('persistentvolumeclaims', {'spec': {'storageClassName': case.TEMP_SC}}),
                         ('persistentvolumes', {'spec': {'storageClassName': case.TEMP_SC}})]:
            changed = resources()
            changed['objects'][key]['items'].append(obj)
            with self.subTest(resource=key), self.assertRaisesRegex(ValueError, 'LogicalVolume, PVC or PV'):
                case.validate_resources(changed)

    def test_pre_add_gate_refuses_existing_generated_objects(self):
        before = resources()
        before['objects']['lvmclusters']['items'] = [{'metadata': {
            'name': 'operator-lab', 'uid': '61321bd3-0fb3-430b-acb6-f814f5be8189'}}]
        before['objects']['logicalvolumes']['items'].append({'spec': {'deviceClass': case.TEMP_CLASS}})
        with self.assertRaisesRegex(ValueError, 'LogicalVolume already exists'):
            case.ensure_pre_add_absence(before)

    def test_dry_run_uid_must_match_the_tested_uid(self):
        patch = [{'op': 'test', 'path': '/metadata/uid', 'value': 'expected'}]
        payload = {'metadata': {'uid': 'different'}}
        from pathlib import Path
        with mock.patch.object(case, 'run_capture', return_value={
                'exit': 0, 'stdout': json.dumps(payload), 'stderr': '', 'argv': []}):
            with self.assertRaisesRegex(ValueError, 'UID-bound singleton'):
                case.patch_preview(Path('/tmp/state'), patch)

    def test_preview_binding_ignores_heartbeat_and_resource_version_churn(self):
        old_cluster, current_cluster = cluster(), cluster()
        old_node, current_node = node(), node()
        state = {'guest_uuid': current_node['status']['nodeInfo']['systemUUID'],
                 'boot_id': current_node['status']['nodeInfo']['bootID'], 'protected_disk_inventory': []}
        old_raw = {'cluster': old_cluster, 'node': old_node, 'guest_semantic': state}
        preview = {'cluster_uid': old_cluster['metadata']['uid'],
            'cluster_spec_sha256': case.sha(json.dumps(old_cluster['spec'], sort_keys=True,
                                                       separators=(',', ':')).encode()),
            'node_uid': old_node['metadata']['uid'], 'node_binding': case.node_binding(old_node),
            'guest_semantic': state}
        current_cluster['metadata']['resourceVersion'] = '9999'
        current_cluster['status']['heartbeat'] = 'new-status'
        current_node['metadata']['resourceVersion'] = '9998'
        current_node['status']['conditions'] = [{'type': 'Ready', 'status': 'True', 'heartbeat': 'new'}]
        case.verify_preview_logical_binding(preview, current_cluster, current_node, state, old_raw)
        current_cluster['spec']['tolerations'].append({'key': 'unexpected'})
        with self.assertRaisesRegex(ValueError, 'UID/spec changed'):
            case.verify_preview_logical_binding(preview, current_cluster, current_node, state, old_raw)

    def test_server_defaulted_class_accepts_only_pinned_defaults(self):
        current = cluster()
        patch, requested = case.class_expected(current, node())
        actual = server_defaulted_class(requested)
        current['spec'] = case._append_class(current['spec'], actual)
        with mock.patch.object(case, 'run_capture', return_value={
                'exit': 0, 'stdout': json.dumps(current), 'stderr': '', 'argv': []}):
            output = case.patch_preview(Path('/tmp/state'), patch)
        self.assertEqual(output['server_defaulted_class'], actual)
        changed = copy.deepcopy(current)
        changed['spec']['storage']['deviceClasses'][-1]['storageClassOptions']['reclaimPolicy'] = 'Retain'
        with mock.patch.object(case, 'run_capture', return_value={
                'exit': 0, 'stdout': json.dumps(changed), 'stderr': '', 'argv': []}):
            with self.assertRaisesRegex(ValueError, 'pinned CRD defaults'):
                case.patch_preview(Path('/tmp/state'), patch)

    def test_start_preview_uses_real_guest_capture_shape(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            for name, value in (('plan.json', b'plan'),
                                ('primary-initial-volume-contract.json', b'contract'),
                                ('primary-initial-volume-identity.json', b'identity')):
                (base / name).write_bytes(value)
            plan = {'run': 'run-1', 'nodes': [None, {'hostname': 'master-1',
                    'uuid': '45676c97-1d12-4174-b2d5-ef893735a395'}, None]}
            live_cluster, live_node = cluster(), node()
            capture = guest_capture()
            semantic = case.semantic_guest(capture, plan, 1)
            gates = {'primary': {'assessment': 'Observed'},
                'primary_archive': {'filename': 'final.jsonl', 'sha256': 'a' * 64,
                    'observation_sha256': 'b' * 64, 'contract_sha256': 'c' * 64},
                'platform': {'receipt_sha256': 'd' * 64},
                'lvms01_audit': {'assessment_sha256': '0' * 64, 'raw_capture_sha256': '1' * 64},
                'lvms02': {'assessment_sha256': 'e' * 64, 'capture_sha256': {'1': 'f' * 64}},
                'original': {'identity': {'verdict': 'Observed', 'before': {}, 'after': {}},
                             'capture': {'pvc': {'metadata': {'uid': 'pvc'}}}}
            }
            snapshot = resources()
            appended = server_defaulted_class(fixture.render(live_cluster, live_node)[-1]['value'])
            dry = {'server_defaulted_class': appended,
                   'dry_run_object': {'spec': case._append_class(live_cluster['spec'], appended)}}
            with mock.patch.object(case, 'collect_all', return_value=(
                    gates, live_cluster, live_node, capture, semantic, snapshot)), \
                 mock.patch.object(case, 'patch_preview', return_value=dry):
                result = case.make_start_preview(base, plan, 1, 'final.jsonl', 'platform.json')
            intent = result['start_intent']
            self.assertEqual(intent['guest_uuid'], semantic['guest_uuid'])
            self.assertEqual(intent['guest_boot_id'], semantic['boot_id'])
            self.assertEqual(result['preview']['temporary_class'], appended)


if __name__ == '__main__':
    unittest.main()
