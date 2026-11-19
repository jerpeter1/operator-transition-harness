import hashlib
import importlib.util
import json
import datetime as dt
from pathlib import Path
import unittest
from unittest import mock


SOURCE = Path(__file__).with_name('lvms-policy-run-20261116') / 'park-final-ha.py'
SPEC = importlib.util.spec_from_file_location('park_final_ha', SOURCE)
park_final_ha = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(park_final_ha)


class ParkFinalHATests(unittest.TestCase):
    def test_case_result_pin_requires_all_three_named_cases_and_exact_bytes(self):
        with self.assertRaisesRegex(ValueError, 'Pin one explicit'):
            park_final_ha.validate_case_results(Path('.'), [], 'run')
        with self.assertRaisesRegex(ValueError, 'label must be'):
            park_final_ha.parse_case_result('LVMS04=case.json:' + 'a' * 64)
        with self.assertRaisesRegex(ValueError, 'direct filename'):
            park_final_ha.parse_case_result('LVMS01=../case.json:' + 'a' * 64)

    def test_case_result_pins_accept_observed_and_blocked_without_reinterpreting_them(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as temporary:
            base = Path(temporary)
            docs = {'LVMS01': {'run': 'run', 'assessment': 'Observed'},
                    'LVMS02': {'run': 'run', 'assessment': 'Blocked'},
                    'LVMS03': {'run': 'run', 'status': 'Blocked'}}
            args = []
            for case, value in docs.items():
                raw = json.dumps(value).encode()
                name = case.lower() + '.json'
                (base / name).write_bytes(raw)
                args.append(f'{case}={name}:{hashlib.sha256(raw).hexdigest()}')
            result = park_final_ha.validate_case_results(base, args, 'run')
            self.assertEqual(result['LVMS01']['reported_status'], 'Observed')
            self.assertEqual(result['LVMS02']['reported_status'], 'Blocked')
            (base / 'lvms02.json').write_text('{"run":"run","assessment":"Observed"}')
            with self.assertRaisesRegex(ValueError, 'digest differs'):
                park_final_ha.validate_case_results(base, args, 'run')

    def test_terminal_window_allows_shutdown_after_a_failed_observation(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as temporary:
            base = Path(temporary)
            start = dt.datetime(2026, 11, 16, 22, 21, 8, tzinfo=dt.timezone.utc)
            finish = start + dt.timedelta(seconds=10800)
            source = 'a' * 64
            contract = {'run_id': 'run', 'duration_seconds': 10800, 'interval_seconds': 1,
                        'sequence_offset': 0, 'observer_source_sha256': source}
            rows = [{'kind': 'start', 'schema': 'lvms-io-observation-v1', 'run_id': 'run',
                     'duration_seconds': 10800, 'interval_seconds': 1, 'sequence_offset': 0,
                     'expected_slots': 10800, 'source_sha256': source,
                     'started_at': start.isoformat()},
                    {'kind': 'sample', 'slot': 7, 'not_sent': True},
                    {'kind': 'finish', 'run_id': 'run', 'natural_completion': True,
                     'expected_slots': 10800, 'elapsed_seconds': 10800,
                     'finished_at': finish.isoformat()}]
            raw_observation = ('\n'.join(json.dumps(row) for row in rows) + '\n').encode()
            archive = b'captured archive bytes'
            (base / 'contract.json').write_text(json.dumps(contract))
            (base / 'primary-observation-contract.json').write_text(json.dumps(contract))
            (base / 'primary-observation.jsonl').write_bytes(raw_observation)
            (base / 'archive.jsonl').write_bytes(archive)
            (base / 'archive.binding.json').write_text(json.dumps({
                'archive_sha256': hashlib.sha256(archive).hexdigest(),
                'readonly_mount': {'readonly': True, 'uid': 1000}, 'pod_uid': 'reader-uid'}))
            evidence = park_final_ha.validate_primary_terminal(base, {'run': 'run'}, 'archive.jsonl')
            self.assertTrue(evidence['natural_finish_verified'])
            self.assertEqual(evidence['timing_verdict'], 'Not graded')

    def test_no_active_named_case_processes_and_deadline_budget_are_enforced(self):
        output = '10 python3 lvms_added_probes.py --apply\n11 park-final-ha.py\n'
        with self.assertRaisesRegex(ValueError, 'Active named'):
            park_final_ha.require_no_active_case_processes(output, own_pid=99)
        self.assertEqual(park_final_ha.require_no_active_case_processes('11 park-final-ha.py\n'), [])
        now = park_final_ha.HARD_DEADLINE.replace(microsecond=0)
        with self.assertRaisesRegex(ValueError, 'does not fit'):
            park_final_ha.require_shutdown_window(now)

    def test_exact_six_domain_set_is_required(self):
        self.assertTrue(park_final_ha.validate_domain_inventory(park_final_ha.DOMAINS))
        with self.assertRaisesRegex(ValueError, 'exactly the six'):
            park_final_ha.validate_domain_inventory(list(park_final_ha.DOMAINS[:-1]) + ['unexpected'])

    def test_preview_identity_match_covers_domain_uuid_xml_files_and_mounts(self):
        domains = {name: {'uuid': name + '-uuid', 'xml_sha256': name + '-xml'}
                   for name in park_final_ha.DOMAINS}
        before = {'plan_sha256': 'plan', 'domains': domains,
                  'backing_file_metadata': {'disk': {'path': 'disk', 'realpath': 'disk', 'inode': 9,
                      'device': 3, 'mode': 0o600, 'regular_file': True, 'symlink': False,
                      'size': 100, 'mtime_ns': 10, 'ctime_ns': 11}},
                  'root_mount': {'uuid': 'root'}, 'pool_mount': {'uuid': 'pool'}}
        preview = {'plan_sha256': 'plan',
                   'domain_uuid': {name: value['uuid'] for name, value in domains.items()},
                   'domain_xml_sha256': {name: value['xml_sha256'] for name, value in domains.items()},
                   'backing_file_metadata': {'disk': dict(before['backing_file_metadata']['disk'])},
                   'root_mount': before['root_mount'], 'pool_mount': before['pool_mount']}
        preview['backing_file_metadata']['disk'].update(size=90, mtime_ns=8, ctime_ns=9)
        self.assertTrue(park_final_ha.fresh_matches_preview(before, preview))
        preview['backing_file_metadata']['disk']['inode'] = 99
        self.assertFalse(park_final_ha.fresh_matches_preview(before, preview))
        preview['backing_file_metadata']['disk']['inode'] = 9
        before['domains']['gobase_master_0']['uuid'] = 'changed'
        self.assertFalse(park_final_ha.fresh_matches_preview(before, preview))

    def test_live_inspection_accepts_pre_stop_and_post_stop_states(self):
        plan = {'pool_root': '/pool', 'nodes': [{'name': name, 'nvram_path': '/nvram/' + name}
                                                for name in park_final_ha.DOMAINS[:3]]}
        expected = {name: name + '-uuid' for name in park_final_ha.DOMAINS}
        checkpoint = {'inactive_domains': {name: {'nvram_path': '/nvram/' + name}
                                           for name in park_final_ha.OLD_DOMAINS}}
        def read_json(path, label):
            if Path(path).name == park_final_ha.park.SNAPSHOT_NAME:
                return checkpoint
            return {'filesystem_uuid': 'fs'}
        states = {name: ('running' if name in park_final_ha.DOMAINS[:3] else 'shut off')
                  for name in park_final_ha.DOMAINS}
        volume_xml = ('<domain><name>ostest_master_0</name><uuid>' +
                      expected['ostest_master_0'] + '</uuid><os><nvram>/nvram/ostest_master_0</nvram></os>' +
                      '<devices><disk type="volume" device="disk"><source pool="legacy-pool" '
                      'volume="master-0-root"/><target dev="vda"/></disk></devices></domain>')
        unsupported_xml = volume_xml.replace('type="volume"', 'type="network"')
        xml_mode = {'unsupported': False}
        def mock_command(args, timeout=10):
            if args[1:4] == ['virsh', 'list', '--all']:
                return '\n'.join(park_final_ha.DOMAINS) + '\n'
            if args[1:3] == ['virsh', 'domstate']:
                return states[args[3]] + '\n'
            if args[1:3] == ['virsh', 'dominfo']:
                return 'Autostart: disable\n'
            if args[1:3] == ['virsh', 'domuuid']:
                return expected[args[3]] + '\n'
            if args[1:3] == ['virsh', 'vol-path']:
                self.assertEqual(args[3:], ['--pool', 'legacy-pool', 'master-0-root'])
                return '/pool/legacy/master-0-root.qcow2\n'
            if args[1:3] == ['virsh', 'dumpxml']:
                name = args[3]
                if name == 'ostest_master_0':
                    return unsupported_xml if xml_mode['unsupported'] else volume_xml
                return (f'<domain><name>{name}</name><uuid>{expected[name]}</uuid><os>'
                        f'<nvram>/nvram/{name}</nvram></os><devices/></domain>')
            raise AssertionError(args)
        def mock_json_command(args, timeout=10):
            if args[1] == 'findmnt':
                target = args[4]
                return {'filesystems': [{'target': target, 'source': '/dev/xvdf',
                    'uuid': 'root-fs' if target == '/' else 'fs',
                    'fstype': 'xfs', 'options': 'rw'}]}
            if args[1:3] == ['python3', '-c']:
                paths = json.loads(args[-1])
                return [{'path': path, 'realpath': path, 'inode': i + 100, 'device': 8,
                         'size': 4096, 'mode': 0o600, 'mtime_ns': 1, 'ctime_ns': 1,
                         'regular_file': True, 'symlink': False}
                        for i, path in enumerate(paths)]
            raise AssertionError(args)
        with mock.patch.object(park_final_ha, 'command', side_effect=mock_command), \
             mock.patch.object(park_final_ha, 'json_command', side_effect=mock_json_command), \
             mock.patch.object(park_final_ha.park, 'read_json', side_effect=read_json), \
             mock.patch.object(park_final_ha.park, 'read_plain_bytes', return_value=b'plan'):
            before = park_final_ha.inspect_host(Path('.'), plan, expected)
            self.assertEqual(before['domains']['gobase_master_0']['state'], 'running')
            self.assertEqual(before['domains']['ostest_master_0']['disk_sources'], [{
                'type': 'volume', 'pool': 'legacy-pool', 'volume': 'master-0-root',
                'path': '/pool/legacy/master-0-root.qcow2', 'serial': None}])
            self.assertIn('/pool/legacy/master-0-root.qcow2', before['backing_file_metadata'])
            states['ostest_master_0'] = 'running'
            with self.assertRaisesRegex(ValueError, 'Unexpected domain power state'):
                park_final_ha.inspect_host(Path('.'), plan, expected)
            states['ostest_master_0'] = 'shut off'
            xml_mode['unsupported'] = True
            with self.assertRaisesRegex(ValueError, 'Unsupported retained domain disk type'):
                park_final_ha.inspect_host(Path('.'), plan, expected)
            xml_mode['unsupported'] = False
        def stopped_command(args, timeout=10):
            if args[1:3] == ['virsh', 'domstate']:
                return 'shut off\n'
            return mock_command(args, timeout)
        with mock.patch.object(park_final_ha, 'command', side_effect=stopped_command), \
             mock.patch.object(park_final_ha, 'json_command', side_effect=mock_json_command), \
             mock.patch.object(park_final_ha.park, 'read_json', side_effect=read_json), \
             mock.patch.object(park_final_ha.park, 'read_plain_bytes', return_value=b'plan'):
            after = park_final_ha.inspect_host(Path('.'), plan, expected,
                {name: 'shut off' for name in park_final_ha.DOMAINS})
            self.assertTrue(all(value['state'] == 'shut off' for value in after['domains'].values()))


if __name__ == '__main__':
    unittest.main()
