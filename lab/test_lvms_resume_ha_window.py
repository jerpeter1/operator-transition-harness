import importlib.util
import json
from pathlib import Path
import tempfile
import sys
import types
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).with_name('lvms-policy-run-20261116') / 'resume-ha-window.py'
SPEC = importlib.util.spec_from_file_location('lvms_resume_ha_window', SOURCE)
ha = importlib.util.module_from_spec(SPEC)
_prior_safe_storage = sys.modules.get('safe_storage')
_stub_safe_storage = types.ModuleType('safe_storage')
_stub_safe_storage.transform_retained_domain_xml = lambda *args, **kwargs: ''
sys.modules['safe_storage'] = _stub_safe_storage
try:
    SPEC.loader.exec_module(ha)
finally:
    if _prior_safe_storage is None:
        sys.modules.pop('safe_storage', None)
    else:
        sys.modules['safe_storage'] = _prior_safe_storage


class ResumeHAWindowTests(unittest.TestCase):
    def test_device_number_rebind_requires_verified_filesystem_mapping(self):
        prior = {'/var/lib/libvirt/images/run/master-0.qcow2': {
            'path': '/var/lib/libvirt/images/run/master-0.qcow2', 'realpath': '/var/lib/libvirt/images/run/master-0.qcow2',
            'inode': 4, 'size': 500, 'mode': 0o600, 'mtime_ns': 10, 'ctime_ns': 11,
            'regular_file': True, 'symlink': False, 'device': 66308}}
        current = json.loads(json.dumps(prior))
        current[next(iter(current))]['device'] = 66312
        with self.assertRaisesRegex(ValueError, 'file device-number change'):
            ha.validate_device_rebinds(prior, current, '/var/lib/libvirt/images/run', True, [])
        changed = ha.validate_device_rebinds(prior, current, '/var/lib/libvirt/images/run', True,
            [{'mountpoint': '/var/lib/libvirt/images/run', 'volume_id': 'vol-x',
              'filesystem_uuid': 'uuid-x'}])
        self.assertEqual(changed, ['/var/lib/libvirt/images/run/master-0.qcow2'])
        current[next(iter(current))]['size'] += 1
        with self.assertRaisesRegex(ValueError, 'Stable retained-file metadata changed'):
            ha.validate_device_rebinds(prior, current, '/var/lib/libvirt/images/run', True,
                [{'mountpoint': '/var/lib/libvirt/images/run'}])

    def test_root_device_rebind_requires_verified_root_filesystem(self):
        prior = {'/var/lib/libvirt/qemu/nvram/domain.fd': {
            'path': '/var/lib/libvirt/qemu/nvram/domain.fd', 'realpath': '/var/lib/libvirt/qemu/nvram/domain.fd',
            'inode': 5, 'size': 20, 'mode': 0o600, 'mtime_ns': 10, 'ctime_ns': 11,
            'regular_file': True, 'symlink': False, 'device': 66312}}
        current = json.loads(json.dumps(prior))
        current[next(iter(current))]['device'] = 66315
        with self.assertRaisesRegex(ValueError, 'Root-backed file device-number change'):
            ha.validate_device_rebinds(prior, current, '/var/lib/libvirt/images/run', False, [])
        self.assertEqual(ha.validate_device_rebinds(
            prior, current, '/var/lib/libvirt/images/run', True, []),
            ['/var/lib/libvirt/qemu/nvram/domain.fd'])

    def test_all_mount_targets_are_qualified_before_any_mount(self):
        pools = [{'volume_id': 'vol-a', 'filesystem_uuid': 'uuid-a', 'mountpoint': '/pool/a',
                  'mode': 'ro', 'device': {'path': '/dev/nvme1n1'}},
                 {'volume_id': 'vol-b', 'filesystem_uuid': 'uuid-b', 'mountpoint': '/pool/b',
                  'mode': 'ro', 'device': {'path': '/dev/nvme2n1'}}]
        with patch.object(ha.resume, 'mounted_at', return_value=None), \
             patch.object(ha.resume, 'inspect_pool_target', return_value={
                 'is_directory': True, 'is_symlink': False, 'empty': True}) as inspect:
            result = ha.validate_mount_targets(pools)
        self.assertEqual(len(result), 2)
        self.assertEqual(inspect.call_count, 2)
        with patch.object(ha.resume, 'mounted_at', return_value=None), \
             patch.object(ha.resume, 'inspect_pool_target', side_effect=[
                 {'is_directory': True, 'is_symlink': False, 'empty': True},
                 {'is_directory': True, 'is_symlink': False, 'empty': False}]), \
             self.assertRaisesRegex(ValueError, 'not empty and nonsymlink'):
            ha.validate_mount_targets(pools)

    def test_each_guest_start_requires_individual_memory_reserve(self):
        node = {'name': 'gobase_master_1', 'memory_mib': 16384}
        passing = ha.validate_memory_headroom(16384 * 1024 + 4608 * 1024, node)
        self.assertEqual(passing['reserve_kib'], 4608 * 1024)
        with self.assertRaisesRegex(ValueError, 'headroom is insufficient'):
            ha.validate_memory_headroom(16384 * 1024 + 4608 * 1024 - 1, node)

    def test_file_mount_binding_uses_longest_verified_pool_else_root(self):
        root = {'target': '/', 'uuid': 'root-u', 'fstype': 'xfs', 'source': '/dev/root'}
        pools = [{'mountpoint': '/var/lib/images/old', 'filesystem_uuid': 'old-u',
                  'fstype': 'xfs', 'source': '/dev/old'},
                 {'mountpoint': '/var/lib/images/old/nested', 'filesystem_uuid': 'nested-u',
                  'fstype': 'xfs', 'source': '/dev/nested'}]
        metadata = {}
        resolved = {
            '/var/lib/images/old/a.qcow2': {'target': '/var/lib/images/old', 'uuid': 'old-u',
                                            'fstype': 'xfs', 'source': '/dev/old'},
            '/var/lib/images/old/nested/b.qcow2': {'target': '/var/lib/images/old/nested',
                'uuid': 'nested-u', 'fstype': 'xfs', 'source': '/dev/nested'},
            '/etc/domain.xml': {'target': '/', 'uuid': 'root-u', 'fstype': 'xfs', 'source': '/dev/root'}}
        for path in resolved:
            metadata[path] = {'path': path, 'realpath': path, 'regular_file': True, 'symlink': False}
        self.assertTrue(ha.validate_file_mount_bindings(metadata, root, pools, resolved.__getitem__))
        resolved['/var/lib/images/old/nested/b.qcow2']['uuid'] = 'wrong-u'
        with self.assertRaisesRegex(ValueError, 'filesystem UUID differs'):
            ha.validate_file_mount_bindings(metadata, root, pools, resolved.__getitem__)

    def test_boot_preview_revalidates_stable_evidence_but_not_volatile_capacity(self):
        saved = {'schema': 'v1', 'run': 'run', 'window_sha256': 'a',
                 'mount_result_sha256': 'b', 'stop_binding': {'stop': 'c'},
                 'window_binding': {'deadline': 'd'}, 'source_sha256': {'source': 'e'},
                 'postboot_host_capture_sha256': 'f', 'metadata_validation': {'stable': True},
                 'pool_mounts': [{'uuid': 'pool-u'}], 'permanent_firewall_sha256': 'g',
                 'runtime_firewall_before': 'limited rules', 'scope': 'exact guests',
                 'memory_available_kib': 100, 'pool_available_bytes': 200}
        fresh = dict(saved, memory_available_kib=90, pool_available_bytes=190,
                     initial_memory_gate={'reserve_kib': 10})
        self.assertTrue(ha.same_boot_preview_binding(saved, fresh))
        fresh['metadata_validation'] = {'stable': False}
        self.assertFalse(ha.same_boot_preview_binding(saved, fresh))

    def test_source_bundle_hashes_resolve_helpers_from_expected_paths(self):
        hashes = ha.source_hashes()
        self.assertEqual(set(hashes), {'resume-ha-window.py', 'lvms_park_setup.py',
            'lvms_resume_setup.py', 'safe_storage.py', 'lvms_boot_added.py', 'park-final-ha.py'})
        self.assertEqual(Path(ha.park.__file__).resolve(), ha.source_file('lvms_park_setup.py').resolve())
        self.assertEqual(Path(ha.resume.__file__).resolve(), ha.source_file('lvms_resume_setup.py').resolve())

    def test_stop_result_must_bind_raw_host_capture_and_plan(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            plan = {'run': 'run', 'pool_root': '/pool', 'nodes': [
                {'name': 'gobase_master_0', 'uuid': '00000000-0000-0000-0000-000000000001',
                 'disk_path': '/pool/master-0.qcow2', 'nvram_path': '/pool/master-0-VARS.fd'},
                {'name': 'gobase_master_1', 'uuid': '00000000-0000-0000-0000-000000000002',
                 'disk_path': '/pool/master-1.qcow2', 'nvram_path': '/pool/master-1-VARS.fd'},
                {'name': 'gobase_master_2', 'uuid': '00000000-0000-0000-0000-000000000003',
                 'disk_path': '/pool/master-2.qcow2', 'nvram_path': '/pool/master-2-VARS.fd'}]}
            (base / 'plan.json').write_text('{}')
            plan_sha = ha.digest((base / 'plan.json').read_bytes())
            old = {f'ostest_master_{i}': {'uuid': f'10000000-0000-0000-0000-00000000000{i}'}
                   for i in range(3)}
            timer = {'unit_sha256': '9' * 64, 'on_boot_interval_us': 4 * 60 * 60 * 1_000_000,
                     'target_service': 'lab-autostop.service'}
            root = {'target': '/', 'uuid': 'root-u', 'fstype': 'xfs', 'options': 'rw'}
            pool = {'target': '/pool', 'uuid': 'pool-u', 'fstype': 'xfs', 'options': 'rw'}
            (base / 'lvms-setup-parked-snapshot.json').write_text(json.dumps(
                {'inactive_domains': old, 'auto_stop_timer': timer,
                 'current_sno_and_files': {'backing_mounts': {'/root-file': [root]}},
                 'owned_pool': {'filesystem_uuid': 'pool-u', 'path': '/pool'}}))
            domains = {}
            uuids, xml_hashes = {}, {}
            metadata = {}
            for node in plan['nodes']:
                name, uuid = node['name'], node['uuid']
                h = 'a' * 64
                index = int(name[-1])
                data_path = f'/pool/master-{index}-lvms-data.qcow2'
                domains[name] = {'state': 'shut off', 'uuid': uuid, 'xml_sha256': h,
                    'xml': {'inactive': {'sha256': h, 'nvram_path': node['nvram_path']}},
                    'disk_sources': [{'path': node['disk_path'], 'serial': None},
                                     {'path': data_path, 'serial': f'lvms-master-{index}-data'}]}
                for path in (node['disk_path'], data_path):
                    metadata[path] = {'path': path, 'realpath': path, 'inode': 1, 'device': 2,
                        'size': 3, 'mode': 0o600, 'mtime_ns': 4, 'ctime_ns': 5,
                        'regular_file': True, 'symlink': False}
                uuids[name], xml_hashes[name] = uuid, h
            for name, record in old.items():
                h = 'b' * 64
                domains[name] = {'state': 'shut off', 'uuid': record['uuid'], 'xml_sha256': h,
                    'xml': {'inactive': {'sha256': h}}, 'disk_sources': []}
                uuids[name], xml_hashes[name] = record['uuid'], h
            raw = {'domains': domains, 'backing_file_metadata': metadata,
                   'root_mount': root, 'pool_mount': pool, 'plan_sha256': plan_sha}
            stop = {'schema': 'lvms-final-ha-stop-recovery-v1', 'run': 'run',
                    'all_six_domains_off': True, 'host_stop_performed': False,
                    'destroy_or_force_performed': False, 'auto_stop_timer_unchanged': True,
                    'native_alternative_held_before_any_power_command': True,
                    'domain_uuid': uuids, 'final_domain_xml_sha256': xml_hashes,
                    'final_backing_file_metadata': metadata, 'root_mount': root, 'pool_mount': pool,
                    'auto_stop_timer': timer,
                    'original_acpi_intent_sha256': 'f' * 64,
                    'original_120second_operational_cutoff_exceeded': True}
            proof = ha.validate_stop_evidence(base, plan, stop, raw, b'stop', b'host')
            self.assertEqual(proof['domain_uuid'], uuids)
            changed = json.loads(json.dumps(raw))
            changed['backing_file_metadata']['/pool/master-0.qcow2']['ctime_ns'] += 1
            with self.assertRaisesRegex(ValueError, 'raw host metadata'):
                ha.validate_stop_evidence(base, plan, stop, changed, b'stop', b'host')


if __name__ == '__main__':
    unittest.main()
