import copy
import datetime as dt
import hashlib
from pathlib import Path
import tempfile
import unittest

from lvms_resume_setup import (DOMAINS, MIN_WINDOW_SECONDS, compare_file_metadata,
    validate_existing_runtime_rules, validate_firewall_scope, validate_fresh_window,
    validate_mount_inventory, validate_one_shot_marker, validate_qemu_geometry,
    validate_preresume_markers, validate_resume_window, validate_snapshot_digest,
    validate_timer, validate_xml, read_live_xml, validate_pool_target_probe,
    validate_recovery_evidence, validate_recovery_marker_absent, inspect_pool_target)


class SnapshotAndFileIdentityTests(unittest.TestCase):
    def test_xml_capture_preserves_the_same_raw_bytes_as_park(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        raw='<domain><name>guest</name></domain>\n\n'
        with patch('lvms_resume_setup.command',side_effect=['shut off','Autostart: disable']),patch('lvms_resume_setup.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=raw)):
            self.assertEqual(read_live_xml(['guest'])['guest'],raw)

    def test_exact_snapshot_hash_is_required(self):
        raw = b'{"parked":true}\n'
        sha = hashlib.sha256(raw).hexdigest()
        self.assertEqual(validate_snapshot_digest(raw, sha), sha)
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            validate_snapshot_digest(raw + b'changed', sha)

    def test_xml_must_match_every_guest_and_initial_os_data_binding(self):
        xml = {}
        inactive = {}
        for index, name in enumerate(DOMAINS):
            uuid = '00000000-0000-0000-0000-' + str(index + 1).zfill(12)
            disk_xml = ''
            if index == 0:
                disk_xml = (
                    '<disk type="file" device="disk"><source file="/pool/master-0.qcow2"/>'
                    '<target dev="sda"/><serial></serial></disk>'
                    '<disk type="file" device="disk"><source file="/pool/master-0-lvms-data.qcow2"/>'
                    '<target dev="vdb"/><serial>lvms-master-0-data</serial></disk>')
            raw = (f'<domain><name>{name}</name><uuid>{uuid}</uuid><os><nvram>/pool/{index}-VARS.fd</nvram></os>'
                   f'<devices>{disk_xml}</devices></domain>')
            xml[name] = raw
            inactive[name] = {'uuid': uuid, 'nvram_path': f'/pool/{index}-VARS.fd',
                               'xml_sha256': hashlib.sha256(raw.encode()).hexdigest()}
        snapshot = {'inactive_domains': inactive,
                    'current_sno_and_files': {'current_sno': {
                        'root_disk': {'path': '/pool/master-0.qcow2', 'target': 'sda'},
                        'data_disk': {'path': '/pool/master-0-lvms-data.qcow2',
                                      'target': 'vdb', 'serial': 'lvms-master-0-data'}}}}
        self.assertTrue(validate_xml(snapshot, xml))
        changed = dict(xml, **{'gobase_master_0': xml['gobase_master_0'].replace('dev="vdb"', 'dev="vdc"')})
        with self.assertRaisesRegex(ValueError, 'XML changed'):
            validate_xml(snapshot, changed)

    def test_protected_file_metadata_compares_inode_and_times_but_not_device(self):
        expected = [{'path': '/pool/os.qcow2', 'realpath': '/pool/os.qcow2',
                     'regular_file': True, 'symlink': False, 'size': 99, 'inode': 12,
                     'device': 5, 'mtime_ns': 100, 'ctime_ns': 101, 'mode': 0o600}]
        current = copy.deepcopy(expected)
        current[0]['device'] = 42
        self.assertTrue(compare_file_metadata(expected, current))
        for field, value in (('inode', 13), ('size', 100), ('mtime_ns', 99),
                             ('ctime_ns', 99), ('mode', 0o640)):
            altered = copy.deepcopy(current)
            altered[0][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'metadata changed'):
                compare_file_metadata(expected, altered)

    def test_qemu_geometry_and_independent_backing_are_required(self):
        snapshot = {'current_sno_and_files': {'current_sno': {
            'root_disk_info': {'format': 'qcow2', 'virtual-size': 120 * 1024**3},
            'data_disk_info': {'format': 'qcow2', 'virtual-size': 10 * 1024**3}}}}
        self.assertTrue(validate_qemu_geometry(snapshot,
            {'format': 'qcow2', 'virtual-size': 120 * 1024**3},
            {'format': 'qcow2', 'virtual-size': 10 * 1024**3}))
        with self.assertRaisesRegex(ValueError, 'backing chain'):
            validate_qemu_geometry(snapshot,
                {'format': 'qcow2', 'virtual-size': 120 * 1024**3,
                 'backing-filename': '/other/base.qcow2'},
                {'format': 'qcow2', 'virtual-size': 10 * 1024**3})


class StorageAndWindowGuardTests(unittest.TestCase):
    def setUp(self):
        self.spec = {'volume_id': 'vol-12345678', 'filesystem_uuid': 'fs-owned',
                     'mountpoint': '/var/lib/libvirt/images/owned', 'mode': 'rw'}
        self.inventory = {'guest_states': {name: 'shut off' for name in DOMAINS},
            'lsblk': {'blockdevices': [{'name': 'nvme1n1', 'path': '/dev/nvme1n1',
                'serial': 'vol12345678', 'type': 'disk', 'size': 200 * 1024**3,
                'fstype': 'xfs', 'uuid': 'fs-owned'}]},
            'mounts': {'filesystems': [{'target': '/', 'source': '/dev/rootp4',
                'uuid': 'root-fs', 'fstype': 'xfs', 'options': 'rw,relatime'},
                {'target': self.spec['mountpoint'], 'source': '/dev/nvme1n1',
                 'uuid': 'fs-owned', 'fstype': 'xfs', 'options': 'rw,relatime'}]}}
        self.snapshot = {'owned_pool': {'volume_id': self.spec['volume_id'],
            'filesystem_uuid': self.spec['filesystem_uuid'], 'path': self.spec['mountpoint']},
            'current_sno_and_files': {'backing_mounts': {
                '/': [{'target': '/', 'uuid': 'root-fs', 'fstype': 'xfs'}]}}}

    def test_mount_inventory_binds_volume_serial_uuid_source_and_mode(self):
        self.assertTrue(validate_mount_inventory(self.snapshot, self.inventory, [self.spec]))
        for path, mutate in (
            ('wrong-volume', lambda x: x['lsblk']['blockdevices'][0].update(serial='vol87654321')),
            ('wrong-uuid', lambda x: x['lsblk']['blockdevices'][0].update(uuid='other')),
            ('wrong-source', lambda x: x['mounts']['filesystems'][1].update(source='/dev/nvme9n1')),
            ('wrong-mode', lambda x: x['mounts']['filesystems'][1].update(options='ro,norecovery'))):
            altered = copy.deepcopy(self.inventory)
            mutate(altered)
            with self.subTest(path=path), self.assertRaises(ValueError):
                validate_mount_inventory(self.snapshot, altered, [self.spec])

    def test_prior_pool_requires_read_only_norecovery_mount(self):
        old = {'volume_id': 'vol-abcdef12', 'filesystem_uuid': 'fs-old',
               'mountpoint': '/var/lib/libvirt/images/old', 'mode': 'ro'}
        inventory = copy.deepcopy(self.inventory)
        inventory['lsblk']['blockdevices'].append({'name': 'nvme2n1', 'path': '/dev/nvme2n1',
            'serial': 'volabcdef12', 'type': 'disk', 'size': 200 * 1024**3,
            'fstype': 'xfs', 'uuid': 'fs-old'})
        inventory['mounts']['filesystems'].append({'target': old['mountpoint'],
            'source': '/dev/nvme2n1', 'uuid': 'fs-old', 'fstype': 'xfs',
            'options': 'ro,relatime,norecovery'})
        self.assertTrue(validate_mount_inventory(self.snapshot, inventory, [self.spec, old]))
        inventory['mounts']['filesystems'][2]['options'] = 'ro,relatime'
        with self.assertRaisesRegex(ValueError, 'norecovery'):
            validate_mount_inventory(self.snapshot, inventory, [self.spec, old])

    def test_timer_hash_boot_id_and_new_deadline_are_bound(self):
        now = dt.datetime.now(dt.timezone.utc)
        snapshot_timer = {'unit_sha256': 'a' * 64, 'host_boot_id': 'old-boot'}
        current = {'active': True, 'unit_sha256': 'a' * 64,
            'on_boot_interval_us': 14400000000, 'target_service': 'lab-autostop.service',
            'remaining_seconds': MIN_WINDOW_SECONDS + 20,
            'projected_wall_deadline_utc': (now + dt.timedelta(seconds=MIN_WINDOW_SECONDS + 20)).isoformat(),
            'next_elapse_monotonic_us': 1000000000, 'observed_monotonic_us': 100}
        self.assertTrue(validate_timer(snapshot_timer, current, 'new-boot', now, 'old-boot'))
        for boot, key, value in (('old-boot', None, None), ('new-boot', 'unit_sha256', 'b' * 64),
                                 ('new-boot', 'remaining_seconds', 1)):
            changed = copy.deepcopy(current)
            if key:
                changed[key] = value
            with self.subTest(boot=boot, key=key), self.assertRaises(ValueError):
                validate_timer(snapshot_timer, changed, boot, now, 'old-boot')

    def test_expired_or_short_resume_window_is_rejected(self):
        now = dt.datetime.now(dt.timezone.utc)
        with self.assertRaisesRegex(ValueError, 'expired or too short'):
            validate_fresh_window(now, now - dt.timedelta(seconds=1))
        with self.assertRaisesRegex(ValueError, 'expired or too short'):
            validate_fresh_window(now, now + dt.timedelta(seconds=MIN_WINDOW_SECONDS - 1))

    def test_fresh_case_window_matches_host_and_timer_deadlines(self):
        now = dt.datetime.now(dt.timezone.utc)
        window = {'started_utc': now.isoformat(), 'instance_id': 'i-retained',
            'parking_start_utc': (now + dt.timedelta(minutes=210)).isoformat(),
            'deadline_utc': (now + dt.timedelta(minutes=225)).isoformat()}
        timer_deadline = now + dt.timedelta(minutes=240)
        result = validate_resume_window(window, now, timer_deadline.isoformat(), 'i-retained')
        self.assertEqual(result['instance_id'], 'i-retained')
        for bad_window, bad_timer in (
                ({**window, 'instance_id': 'i-other'}, timer_deadline),
                ({**window, 'parking_start_utc': (now + dt.timedelta(minutes=211)).isoformat(), 'deadline_utc': (now + dt.timedelta(minutes=226)).isoformat()}, timer_deadline),
                ({**window, 'parking_start_utc': (now + dt.timedelta(minutes=100)).isoformat()}, timer_deadline),
                (window, now + dt.timedelta(minutes=220))):
            with self.subTest(window=bad_window, timer=bad_timer), self.assertRaises(ValueError):
                validate_resume_window(bad_window, now, bad_timer.isoformat(), 'i-retained')

    def test_existing_one_shot_intent_prevents_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            self.assertEqual(validate_one_shot_marker(base), base / 'lvms-resume-setup-intent.json')
            (base / 'lvms-resume-setup-intent.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'rather than replaying'):
                validate_one_shot_marker(base)

    def test_case_artifact_prevents_setup_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            for name in ('primary-observation.jsonl','primary-observation-launch-intent.json'):
                path=base/name;path.write_text('')
                with self.assertRaisesRegex(ValueError, 'case or first-mutation'):
                    validate_preresume_markers(base)
                path.unlink()

    def test_prior_global_intent_requires_explicit_one_shot_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            marker = base / 'lvms-resume-setup-intent.json'
            marker.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'already exists'):
                validate_preresume_markers(base)
            self.assertTrue(validate_preresume_markers(base, allow_prior_resume_intent=True))
            recovery = validate_recovery_marker_absent(base)
            recovery.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'never replay'):
                validate_recovery_marker_absent(base)

    def test_recovery_evidence_is_bound_to_exact_refusal_and_unmounted_state(self):
        import json
        pool_specs = [{'mountpoint': '/owned/pool'}, {'mountpoint': '/old/gitops'},
                      {'mountpoint': '/old/failed'}]
        snapshot_sha = 'a' * 64
        prior_raw = json.dumps({'snapshot_sha256': snapshot_sha}).encode()
        global_intent = {'window_id': 'case-window-01',
            'intent_sha256': hashlib.sha256(prior_raw).hexdigest(),
            'snapshot_sha256': snapshot_sha}
        global_raw = json.dumps(global_intent).encode()
        stderr_raw = (json.dumps({'assessment': 'Blocked',
            'reason': "[Errno 13] Permission denied: '/owned/pool'"}) + '\n').encode()
        result = {'exit': 2, 'command': ['python3',
            '/home/ec2-user/lab/lvms_resume_setup.py', '--window',
            '/home/ec2-user/lab/case-window-01/window.json', '--apply']}
        result_raw = json.dumps(result).encode()
        diag = {'resume_intent_sha256': hashlib.sha256(global_raw).hexdigest(),
            'apply_result_sha256': hashlib.sha256(result_raw).hexdigest(),
            'apply_stderr_sha256': hashlib.sha256(stderr_raw).hexdigest(),
            'reason': 'Unprivileged pre-mount directory iteration refused; no pool mounted and no guest booted. Preserve permissions and original intent; use read-only privileged metadata recovery.',
            'all_guests_off': True, 'guest_states': {name: 'shut off' for name in DOMAINS},
            'pool_mounts': {spec['mountpoint']: [] for spec in pool_specs},
            'all_three_pools_unmounted': True,
            'directory_metadata': [{'path': spec['mountpoint'], 'directory': True,
                'symlink': False, 'mode': 0o700, 'uid': 0, 'gid': 0} for spec in pool_specs]}

        def check(changes=()):
            changed = json.loads(json.dumps(diag))
            for field, value in changes:
                changed[field] = value
            return validate_recovery_evidence(global_intent, global_raw,
                json.loads(prior_raw), prior_raw, changed, result_raw, stderr_raw,
                snapshot_sha, pool_specs)

        self.assertTrue(check()['all_three_pools_unmounted'])
        failures = [
            (('apply_result_sha256', '0' * 64),),
            (('apply_stderr_sha256', '0' * 64),),
            (('pool_mounts', {'/owned/pool': ['/dev/nvme1n1'],
                              '/old/gitops': [], '/old/failed': []}),),
            (('all_guests_off', False),),
            (('guest_states', {**diag['guest_states'], DOMAINS[0]: 'running'}),),
        ]
        for change in failures:
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(change)
        wrong = b'{"assessment":"Blocked","reason":"another error"}\n'
        wrong_diag=dict(diag,apply_stderr_sha256=hashlib.sha256(wrong).hexdigest())
        with self.assertRaisesRegex(ValueError, 'exact owned-pool permission'):
            validate_recovery_evidence(global_intent, global_raw, json.loads(prior_raw),
                prior_raw, wrong_diag, result_raw, wrong, snapshot_sha, pool_specs)

    def test_protected_pool_target_uses_privileged_metadata_probe(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        answer = {'is_directory': True, 'is_symlink': False, 'empty': True}
        with patch('lvms_resume_setup.subprocess.run', return_value=SimpleNamespace(
                returncode=0, stdout=__import__('json').dumps(answer))) as mocked:
            self.assertEqual(inspect_pool_target('/owned/protected'), answer)
        command = mocked.call_args.args[0]
        self.assertEqual(command[:3], ['sudo', 'python3', '-c'])
        self.assertEqual(command[-1], '/owned/protected')
        for invalid in ({'is_directory': False, 'is_symlink': False, 'empty': True},
                        {'is_directory': True, 'is_symlink': True, 'empty': True},
                        {'is_directory': True, 'is_symlink': False, 'empty': False}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_pool_target_probe(invalid)

    def test_future_data_disk_paths_are_checked_with_other_new_node_paths(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from lvms_resume_setup import validate_future_paths
        plan = {'pool_root': '/owned/pool', 'nodes': [
            {'name': 'master-0'},
            {'disk_path': '/owned/pool/master-1-root.qcow2', 'nvram_path': '/owned/pool/master-1.fd',
             'media_path': '/owned/pool/master-1.iso', 'serial_log': '/owned/pool/master-1.log'},
            {'disk_path': '/owned/pool/master-2-root.qcow2', 'nvram_path': '/owned/pool/master-2.fd',
             'media_path': '/owned/pool/master-2.iso', 'serial_log': '/owned/pool/master-2.log'}]}
        with patch('lvms_resume_setup.subprocess.run', return_value=SimpleNamespace(returncode=1)) as mocked:
            validate_future_paths(plan)
        tested = [call.args[0][-1] for call in mocked.call_args_list if call.args[0][1] == 'test']
        self.assertIn('/owned/pool/master-1-lvms-data.qcow2', tested)
        self.assertIn('/owned/pool/master-2-lvms-data.qcow2', tested)
        self.assertEqual(len(tested), 20)


class ConnectivityScopeTests(unittest.TestCase):
    def test_only_initial_sno_gateway_32_rules_and_unchanged_permanent_rules_pass(self):
        self.assertTrue(validate_firewall_scope('192.168.112.80/32', '192.168.112.1/32',
            ['6443', '22623'], 'existing', 'existing'))
        for source, destination, permanent in (
                ('192.168.112.0/24', '192.168.112.1/32', 'existing'),
                ('192.168.112.80/32', '192.168.112.0/24', 'existing'),
                ('192.168.112.80/32', '192.168.112.1/32', 'changed')):
            with self.subTest(source=source, destination=destination, permanent=permanent), \
                    self.assertRaises(ValueError):
                validate_firewall_scope(source, destination, ['6443', '22623'],
                                        'existing', permanent)

    def test_preexisting_broad_api_rule_fails_closed(self):
        exact = 'rule source address="192.168.112.80/32" destination address="192.168.112.1/32" port port="6443"'
        self.assertTrue(validate_existing_runtime_rules(exact))
        broad = 'rule source address="192.168.112.0/24" destination address="192.168.112.1/32" port port="6443"'
        with self.assertRaisesRegex(ValueError, 'broader'):
            validate_existing_runtime_rules(broad)


if __name__ == '__main__':
    unittest.main()
