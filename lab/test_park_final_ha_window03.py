import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest import mock


LAB = Path(__file__).parent
SOURCE = LAB / 'lvms-policy-run-20261116' / 'park-final-ha-window03.py'
sys.path[:0] = [str(LAB), str(SOURCE.parent)]
SPEC = importlib.util.spec_from_file_location('park_final_ha_window03', SOURCE)
park_window03 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(park_window03)


def digest(value):
    return hashlib.sha256(value).hexdigest()


class Window03ParkingTests(unittest.TestCase):
    def write_window_fixture(self, root):
        run = 'lvms-full-20261116-policy1'
        window_dir = root / 'case-window-03'
        window_dir.mkdir()
        active = tuple('gobase_master_' + str(i) for i in range(3))
        domain_uuids = {name: 'uuid-' + name for name in park_window03.DOMAINS}
        nodes = [{'name': name, 'uuid': domain_uuids[name],
                  'disk_path': f'/pool/master-{i}.qcow2',
                  'nvram_path': f'/pool/master-{i}-VARS.fd'} for i, name in enumerate(active)]
        plan = {'run': run, 'pool_root': '/pool', 'nodes': nodes}
        metadata = {'/pool/master-0.qcow2': {
            'path': '/pool/master-0.qcow2', 'realpath': '/pool/master-0.qcow2',
            'inode': 101, 'device': 12, 'size': 200, 'mode': 0o600,
            'mtime_ns': 11, 'ctime_ns': 12, 'regular_file': True, 'symlink': False}}
        for index in range(18):
            path = f'/retained/file-{index}'
            metadata[path] = {'path': path, 'realpath': path, 'inode': 200 + index,
                              'device': 12, 'size': 100, 'mode': 0o600,
                              'mtime_ns': 1, 'ctime_ns': 2,
                              'regular_file': True, 'symlink': False}
        domains = {}
        for name in park_window03.DOMAINS:
            index = int(name[-1])
            path = f'/pool/master-{index}.qcow2' if name in active else '/media/' + name + '.qcow2'
            domains[name] = {'state': 'shut off', 'uuid': domain_uuids[name],
                              'xml_sha256': 'xml-' + name,
                              'disk_sources': [{'path': path, 'serial': None}],
                              'xml': {'inactive': {'nvram_path': nodes[index]['nvram_path']
                                                  if name in active else '/nvram/' + name}}}
        root_mount = {'uuid': 'root-uuid', 'fstype': 'xfs'}
        pool_mount = {'uuid': 'pool-uuid', 'fstype': 'xfs'}
        stop = {'schema': 'lvms-final-ha-stop-recovery-v1', 'run': run,
                'all_six_domains_off': True, 'host_stop_performed': False,
                'destroy_or_force_performed': False, 'auto_stop_timer_unchanged': True,
                'auto_stop_timer': {'active': True, 'unit_sha256': 'timer-hash',
                                    'on_boot_interval_us': 4 * 60 * 60 * 1_000_000,
                                    'target_service': 'lab-autostop.service'},
                'domain_uuid': domain_uuids, 'final_backing_file_metadata': metadata,
                'root_mount': root_mount, 'pool_mount': pool_mount}
        host = {'domains': domains, 'backing_file_metadata': metadata,
                'root_mount': root_mount, 'pool_mount': pool_mount}
        stop_raw = json.dumps(stop, sort_keys=True).encode()
        host_raw = json.dumps(host, sort_keys=True).encode()
        (root / 'prior-stop.json').write_bytes(stop_raw)
        (root / 'prior-host.json').write_bytes(host_raw)
        (root / 'host-binding.json').write_text(json.dumps({
            'instance_id': 'i-05679c215e5176bbb', 'instance_type': 'r7i.2xlarge',
            'root_volume_id': 'vol-root'}))
        (root / 'volume-binding.json').write_text(json.dumps({
            'root_volume_id': 'vol-root', 'volume_id': 'vol-current'}))
        (root / 'prior-storage.json').write_text(json.dumps({
            'binding': {'volume_id': 'vol-prior1', 'root_volume_id': 'vol-root'},
            'format_intent': {'pool': '/prior1', 'filesystem_uuid': 'prior-uuid1'}}))
        (root / 'failed-setup-storage.json').write_text(json.dumps({
            'binding': {'volume_id': 'vol-prior2', 'root_volume_id': 'vol-root'},
            'format_intent': {'pool': '/prior2', 'filesystem_uuid': 'prior-uuid2'}}))
        (root / 'format-intent.json').write_text(json.dumps({'filesystem_uuid': 'pool-uuid'}))

        host_binding = {'instance_id': 'i-05679c215e5176bbb', 'instance_type': 'r7i.2xlarge',
                        'root_volume_id': 'vol-root'}
        volume_ids = ['vol-root', 'vol-current', 'vol-prior1', 'vol-prior2', 'vol-extra']
        cloud = {'instance_id': host_binding['instance_id'], 'instance_type': 'r7i.2xlarge',
                 'state': 'running', 'host_boot_id': 'new-boot',
                 'attachment_set_unchanged': True, 'previous_volume_ids': volume_ids,
                 'current_volume_ids': volume_ids, 'volume_ids': volume_ids}
        cloud_raw = json.dumps(cloud, sort_keys=True).encode()
        (window_dir / 'cloud-binding.json').write_bytes(cloud_raw)
        window = {'schema': park_window03.WINDOW_SCHEMA, 'run': run,
                  'window_id': 'case-window-03', 'instance_id': host_binding['instance_id'],
                  'previous_host_boot_id': 'old-boot', 'host_boot_id': 'new-boot',
                  'started_utc': '2026-11-17T02:14:05+00:00',
                  'preparation_cutoff_utc': '2026-11-17T02:59:05+00:00',
                  'deadline_utc': '2026-11-17T03:14:05+00:00',
                  'cloud_binding_filename': 'cloud-binding.json',
                  'cloud_binding_sha256': digest(cloud_raw),
                  'prior_stop_result_filename': 'prior-stop.json',
                  'prior_stop_result_sha256': digest(stop_raw),
                  'prior_host_raw_filename': 'prior-host.json',
                  'prior_host_raw_sha256': digest(host_raw)}
        window_path = window_dir / 'window.json'
        window_path.write_text(json.dumps(window, sort_keys=True))
        window_sha = digest(window_path.read_bytes())
        pool_mounts = [{'mountpoint': '/pool', 'volume_id': 'vol-current',
                        'filesystem_uuid': 'pool-uuid'},
                       {'mountpoint': '/prior1', 'volume_id': 'vol-prior1',
                        'filesystem_uuid': 'prior-uuid1'},
                       {'mountpoint': '/prior2', 'volume_id': 'vol-prior2',
                        'filesystem_uuid': 'prior-uuid2'}]
        capture = {'domains': domains, 'backing_file_metadata': metadata,
                   'root_mount': root_mount, 'pool_mount': pool_mount}
        capture_sha = park_window03.canonical_sha(capture)
        source_sha = {'resume-ha-window-v2.py': 'source-hash'}
        prestart = {'schema': 'lvms-ha-resume-prestart-capture-v1',
                    'window_sha256': window_sha, 'host_capture_sha256': capture_sha,
                    'host_capture': capture,
                    'metadata_validation': {'stable_metadata_match': True,
                                           'root_volume_verified': True,
                                           'verified_current_pool_count': 3,
                                           'device_number_changes': []},
                    'pool_mounts': pool_mounts, 'source_sha256': source_sha,
                    'timer_definition': {'active': True, 'unit_sha256': 'timer-hash',
                                         'on_boot_interval_us': 4 * 60 * 60 * 1_000_000,
                                         'target_service': 'lab-autostop.service'}}
        prestart_raw = json.dumps(prestart, sort_keys=True).encode()
        (window_dir / park_window03.PRESTART_NAME).write_bytes(prestart_raw)
        intent = {'schema': 'lvms-ha-resume-boot-intent-v1', 'one_shot': True,
                  'source_sha256': source_sha,
                  'guest_uuids': {node['name']: node['uuid'] for node in nodes},
                  'revalidation_host_capture_sha256': capture_sha,
                  'revalidation_host_capture': capture}
        intent_raw = json.dumps(intent, sort_keys=True).encode()
        (window_dir / 'ha-resume-boot-v2-intent.json').write_bytes(intent_raw)
        boot_result = {'schema': 'lvms-ha-resume-boot-result-v1',
                       'intent_sha256': digest(intent_raw),
                       'source_sha256': source_sha,
                       'running_guest_uuids': {node['name']: node['uuid'] for node in nodes},
                       'old_guests_remain_off': True}
        (window_dir / park_window03.BOOT_RESULT_NAME).write_text(json.dumps(boot_result))
        return window_dir, plan

    def with_boot_id(self, value='new-boot'):
        original = Path.read_text
        def read_text(path, *args, **kwargs):
            if str(path) == '/proc/sys/kernel/random/boot_id':
                return value + '\n'
            return original(path, *args, **kwargs)
        return mock.patch.object(Path, 'read_text', read_text)

    def test_window_binds_boot_cloud_prior_receipts_and_v2_prestart_chain(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            window_dir, plan = self.write_window_fixture(root)
            with self.with_boot_id():
                binding = park_window03.validate_window_binding(root, window_dir, plan)
            self.assertEqual(binding['window']['host_boot_id'], 'new-boot')
            self.assertEqual(len(binding['cloud_binding_volume_ids']), 5)
            self.assertEqual(binding['prestart']['metadata_validation']['verified_current_pool_count'], 3)

    def test_window_rejects_cloud_digest_or_old_boot_replay(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            window_dir, plan = self.write_window_fixture(root)
            window_path = window_dir / 'window.json'
            window = json.loads(window_path.read_text())
            window['cloud_binding_sha256'] = '0' * 64
            window_path.write_text(json.dumps(window))
            with self.with_boot_id():
                with self.assertRaisesRegex(ValueError, 'cloud binding digest'):
                    park_window03.validate_window_binding(root, window_dir, plan)

    def test_prestart_intent_chain_binds_devices_without_requiring_stat_time_equality(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            window_dir, plan = self.write_window_fixture(root)
            intent_path = window_dir / 'ha-resume-boot-v2-intent.json'
            intent = json.loads(intent_path.read_text())
            row = next(iter(intent['revalidation_host_capture']['backing_file_metadata'].values()))
            row['size'] += 1
            row['mtime_ns'] += 1
            row['ctime_ns'] += 1
            intent['revalidation_host_capture_sha256'] = park_window03.canonical_sha(
                intent['revalidation_host_capture'])
            intent_raw = json.dumps(intent, sort_keys=True).encode()
            intent_path.write_bytes(intent_raw)
            boot_path = window_dir / park_window03.BOOT_RESULT_NAME
            boot = json.loads(boot_path.read_text())
            boot['intent_sha256'] = digest(intent_raw)
            boot_path.write_text(json.dumps(boot))
            with self.with_boot_id():
                self.assertTrue(park_window03.validate_window_binding(root, window_dir, plan))

    def test_360_second_shutdown_must_fit_inside_window_deadline(self):
        deadline = park_window03.dt.datetime(2026, 11, 17, 3, 14, 5,
                                              tzinfo=park_window03.dt.timezone.utc)
        now = deadline - park_window03.dt.timedelta(seconds=376)
        self.assertGreater(park_window03.require_shutdown_window(now, deadline), 375)
        with self.assertRaisesRegex(ValueError, 'does not fit'):
            park_window03.require_shutdown_window(deadline - park_window03.dt.timedelta(seconds=375),
                                                 deadline)

    def test_native_timer_must_match_the_original_four_hour_unit(self):
        timer = {'active': True, 'unit_sha256': 'timer-hash',
                 'on_boot_interval_us': 4 * 60 * 60 * 1_000_000,
                 'target_service': 'lab-autostop.service'}
        binding = {'prior_stop_result': {'auto_stop_timer': dict(timer)},
                   'prestart': {'timer_definition': dict(timer)}}
        self.assertTrue(park_window03.validate_native_timer(timer, binding))
        timer['on_boot_interval_us'] -= 1
        with self.assertRaisesRegex(ValueError, 'Native four-hour'):
            park_window03.validate_native_timer(timer, binding)

    def test_new_receipt_names_and_successor_workers_are_protected(self):
        self.assertNotEqual(park_window03.INTENT_NAME, 'lvms-final-ha-stop-intent.json')
        self.assertNotEqual(park_window03.RESULT_NAME, 'lvms-final-ha-stop-result.json')
        self.assertIn('lvms_negative_case_window03.py', park_window03.ACTIVE_PROCESS_MARKERS)
        self.assertIn('continue-followon-window03.py', park_window03.ACTIVE_PROCESS_MARKERS)
        self.assertIn('check-resumed', park_window03.ACTIVE_PROCESS_MARKERS)

    def test_metadata_allows_only_active_disk_data_nvram_mutations_from_prestart(self):
        active = ('gobase_master_0', 'gobase_master_1', 'gobase_master_2')
        nodes = [{'name': name, 'uuid': 'uuid-' + name,
                  'disk_path': f'/pool/master-{i}.qcow2',
                  'nvram_path': f'/pool/master-{i}-VARS.fd'} for i, name in enumerate(active)]
        plan = {'pool_root': '/pool', 'nodes': nodes}
        paths = {}
        for index in range(3):
            for path in (f'/pool/master-{index}.qcow2',
                         f'/pool/master-{index}-lvms-data.qcow2',
                         f'/pool/master-{index}-VARS.fd', f'/pool/master-{index}.iso'):
                paths[path] = {'path': path, 'realpath': path, 'inode': 100 + len(paths),
                               'device': 12, 'size': 200, 'mode': 0o600,
                               'mtime_ns': 11, 'ctime_ns': 12,
                               'regular_file': True, 'symlink': False}
        paths['/media/ostest_master_0.qcow2'] = {
            'path': '/media/ostest_master_0.qcow2', 'realpath': '/media/ostest_master_0.qcow2',
            'inode': 200, 'device': 19, 'size': 300, 'mode': 0o600,
            'mtime_ns': 21, 'ctime_ns': 22, 'regular_file': True, 'symlink': False}
        old_rows = json.loads(json.dumps(paths))
        prestart_rows = json.loads(json.dumps(paths))
        for path, row in prestart_rows.items():
            if path.startswith('/pool/'):
                row['device'] = 12
                old_rows[path]['device'] = 10
        current = json.loads(json.dumps(prestart_rows))
        current['/pool/master-0.qcow2']['size'] += 1
        current['/pool/master-0.qcow2']['mtime_ns'] += 1
        current['/pool/master-0.qcow2']['ctime_ns'] += 1
        expected = {name: 'uuid-' + name for name in park_window03.DOMAINS}
        prior_domains = {name: {'uuid': expected[name]} for name in park_window03.DOMAINS}
        mount_rows = [{'mountpoint': '/pool', 'volume_id': 'vol-pool', 'filesystem_uuid': 'pool-fs'},
                      {'mountpoint': '/prior1', 'volume_id': 'vol-prior1',
                       'filesystem_uuid': 'prior-fs1'},
                      {'mountpoint': '/prior2', 'volume_id': 'vol-prior2',
                       'filesystem_uuid': 'prior-fs2'}]
        binding = {'prior_stop_result': {'domain_uuid': expected},
                   'prior_host_raw': {'domains': prior_domains, 'backing_file_metadata': old_rows,
                                      'root_mount': {'uuid': 'root-fs', 'fstype': 'xfs'},
                                      'pool_mount': {'uuid': 'pool-fs', 'fstype': 'xfs'}},
                   'prestart': {'host_capture': {'backing_file_metadata': prestart_rows,
                                                'domains': {name: {'disk_sources': [
                                                    {'path': f'/pool/master-{i}.qcow2'},
                                                    {'path': f'/pool/master-{i}-lvms-data.qcow2',
                                                     'serial': f'lvms-master-{i}-data'}],
                                                    'xml': {'inactive': {'nvram_path': f'/pool/master-{i}-VARS.fd'}}}
                                                    for i, name in enumerate(active)}},
                                'metadata_validation': {'device_number_changes': sorted(
                                    path for path in old_rows if path.startswith('/pool/'))},
                                'pool_mounts': mount_rows},
                   'cloud_binding_volume_ids': {'vol-pool', 'vol-prior1', 'vol-prior2'}}
        current_host = {'backing_file_metadata': current,
                        'root_mount': {'uuid': 'root-fs', 'fstype': 'xfs'},
                        'pool_mount': {'uuid': 'pool-fs', 'fstype': 'xfs'}}
        self.assertTrue(park_window03.validate_prior_metadata(current_host, binding, expected, plan))
        current['/pool/master-0.iso']['mtime_ns'] += 1
        with self.assertRaisesRegex(ValueError, 'Inactive guest or media'):
            park_window03.validate_prior_metadata(current_host, binding, expected, plan)
        current['/pool/master-0.iso']['mtime_ns'] -= 1
        current['/pool/master-0.qcow2']['device'] += 1
        with self.assertRaisesRegex(ValueError, 'prestart device binding'):
            park_window03.validate_prior_metadata(current_host, binding, expected, plan)


if __name__ == '__main__':
    unittest.main()
