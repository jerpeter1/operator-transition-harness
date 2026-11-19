import importlib.util
import json
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest import mock


LAB = Path(__file__).parent
SOURCE = LAB / 'lvms-policy-run-20261116' / 'park-final-ha-window03-v2.py'
sys.path[:0] = [str(LAB), str(SOURCE.parent)]
SPEC = importlib.util.spec_from_file_location('park_final_ha_window03_v2', SOURCE)
park_window03 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(park_window03)


class Window03ParkingV2MediaTests(unittest.TestCase):
    def setup_media_receipts(self, base):
        nodes = [{'name': f'gobase_master_{i}', 'hostname': f'master-{i}',
                  'uuid': f'uuid-{i}', 'media_path': f'/pool/master-{i}.iso'} for i in range(3)]
        plan = {'run': 'lvms-full-20261116-policy1', 'nodes': nodes}
        plan_raw = json.dumps(plan, sort_keys=True).encode()
        (base / 'plan.json').write_bytes(plan_raw)
        (base / 'boot-sno-intent.json').write_text(json.dumps({
            'retained_uuid': 'uuid-0', 'iso_sha256': 'a' * 64}))
        (base / 'boot-sno.json').write_text(json.dumps({
            'new_sno_running': True, 'domain_uuid_bound': True, 'iso_sha256': 'a' * 64}))
        outputs = []
        for i in (1, 2):
            media_sha = str(i) * 64
            (base / f'added-master-{i}-boot-intent.json').write_text(json.dumps({
                'run': plan['run'], 'plan_sha256': park_window03.sha(plan_raw), 'index': i,
                'media_sha256': media_sha, 'new_paths': [nodes[i]['media_path']], 'applied': False}))
            (base / f'added-master-{i}-booted.json').write_text(json.dumps({
                'run': plan['run'], 'media_sha256': media_sha, 'applied': True}))
            outputs.append({'hostname': f'master-{i}', 'iso_filename': f'master-{i}.iso',
                            'iso_sha256': media_sha})
        (base / 'join-media-receipt.json').write_text(json.dumps({
            'schema': 'lvms-join-media-v1', 'run': plan['run'], 'outputs': outputs}))
        return plan

    def test_only_three_original_boot_pins_are_accepted(self):
        with TemporaryDirectory() as temporary:
            base = Path(temporary)
            plan = self.setup_media_receipts(base)
            expected = park_window03.media_hash_bindings(base, plan)
            self.assertEqual(expected, {node['media_path']: ('a' if i == 0 else str(i)) * 64
                                        for i, node in enumerate(plan['nodes'])})
            (base / 'boot-sno.json').write_text(json.dumps({
                'new_sno_running': True, 'domain_uuid_bound': True, 'iso_sha256': 'b' * 64}))
            with self.assertRaisesRegex(ValueError, 'master-0 boot receipts'):
                park_window03.media_hash_bindings(base, plan)

    def test_iso_hash_validation_requires_exact_readonly_live_and_inactive_xml(self):
        plan = {'nodes': [{'name': f'gobase_master_{i}', 'media_path': f'/pool/master-{i}.iso'}
                          for i in range(3)]}
        expected = {node['media_path']: f'{i + 1:064x}'
                    for i, node in enumerate(plan['nodes'])}
        xml = lambda path: (f"<domain><devices><disk device='cdrom'><source file='{path}'/>"
                            '<readonly/></disk></devices></domain>')
        host = {'domains': {node['name']: {'xml': {'live': {'xml': xml(node['media_path'])},
                                                       'inactive': {'xml': xml(node['media_path'])}}}
                            for node in plan['nodes']}}
        with mock.patch.object(park_window03, 'command',
                               side_effect=lambda args, **kwargs: expected[args[-1]] + '  ' + args[-1] + '\n'):
            self.assertEqual(park_window03.validate_media_hashes(plan, host, expected), expected)
        with mock.patch.object(park_window03, 'command',
                               side_effect=lambda args, **kwargs: ('0' * 64) + '  ' + args[-1] + '\n'):
            with self.assertRaisesRegex(ValueError, 'bytes differ'):
                park_window03.validate_media_hashes(plan, host, expected)
        host['domains']['gobase_master_0']['xml']['live']['xml'] = xml('/pool/changed.iso')
        with mock.patch.object(park_window03, 'command'):
            with self.assertRaisesRegex(ValueError, 'read-only live/inactive CD-ROM'):
                park_window03.validate_media_hashes(plan, host, expected)

    def test_only_active_iso_ctime_may_differ_and_only_with_original_hash_pin(self):
        active = tuple('gobase_master_' + str(i) for i in range(3))
        nodes = [{'name': name, 'uuid': 'uuid-' + str(i),
                  'disk_path': f'/pool/master-{i}.qcow2', 'media_path': f'/pool/master-{i}.iso',
                  'nvram_path': f'/pool/master-{i}-VARS.fd'} for i, name in enumerate(active)]
        plan = {'pool_root': '/pool', 'nodes': nodes}
        rows = {}
        for i in range(3):
            for suffix in ('.qcow2', '-lvms-data.qcow2', '-VARS.fd', '.iso'):
                path = f'/pool/master-{i}' + suffix
                rows[path] = {'path': path, 'realpath': path, 'inode': 100 + len(rows),
                              'device': 12, 'size': 200, 'mode': 0o600,
                              'mtime_ns': 11, 'ctime_ns': 12,
                              'regular_file': True, 'symlink': False}
        old = json.loads(json.dumps(rows))
        prestart = json.loads(json.dumps(rows))
        current = json.loads(json.dumps(rows))
        for i in range(3):
            for suffix in ('.qcow2', '-lvms-data.qcow2', '-VARS.fd'):
                path = f'/pool/master-{i}' + suffix
                current[path]['mtime_ns'] += 1
                current[path]['ctime_ns'] += 1
            media = f'/pool/master-{i}.iso'
            current[media]['ctime_ns'] += 7
        expected = {name: 'uuid-' + str(i) if i < 3 else 'uuid-' + name
                    for i, name in enumerate(park_window03.DOMAINS)}
        prior_domains = {name: {'uuid': expected[name]} for name in park_window03.DOMAINS}
        pre_domains = {name: {'disk_sources': [], 'xml': {'inactive': {'nvram_path': ''}}}
                       for name in park_window03.DOMAINS}
        for i, node in enumerate(nodes):
            data = f'/pool/master-{i}-lvms-data.qcow2'
            pre_domains[node['name']] = {'disk_sources': [
                {'path': node['disk_path']}, {'path': data, 'serial': f'lvms-master-{i}-data'}],
                'xml': {'inactive': {'nvram_path': node['nvram_path']}}}
        pool_mounts = [{'mountpoint': '/pool', 'volume_id': 'vol-pool', 'filesystem_uuid': 'pool-fs'},
                       {'mountpoint': '/prior1', 'volume_id': 'vol-prior1', 'filesystem_uuid': 'fs1'},
                       {'mountpoint': '/prior2', 'volume_id': 'vol-prior2', 'filesystem_uuid': 'fs2'}]
        binding = {'prior_stop_result': {'domain_uuid': expected},
                   'prior_host_raw': {'domains': prior_domains, 'backing_file_metadata': old,
                                      'root_mount': {'uuid': 'root-fs', 'fstype': 'xfs'},
                                      'pool_mount': {'uuid': 'pool-fs', 'fstype': 'xfs'}},
                   'prestart': {'host_capture': {'backing_file_metadata': prestart,
                                                 'domains': pre_domains},
                                'metadata_validation': {'device_number_changes': []},
                                'pool_mounts': pool_mounts},
                   'cloud_binding_volume_ids': {'vol-pool', 'vol-prior1', 'vol-prior2'},
                   'media_sha256': {node['media_path']: f'{i + 1:064x}'
                                    for i, node in enumerate(nodes)}}
        current_host = {'backing_file_metadata': current,
                        'root_mount': {'uuid': 'root-fs', 'fstype': 'xfs'},
                        'pool_mount': {'uuid': 'pool-fs', 'fstype': 'xfs'}}
        self.assertTrue(park_window03.validate_prior_metadata(current_host, binding, expected, plan))
        current['/pool/master-0.iso']['mtime_ns'] += 1
        with self.assertRaisesRegex(ValueError, 'Inactive guest or media'):
            park_window03.validate_prior_metadata(current_host, binding, expected, plan)

    def test_current_followon_and_negative_workers_are_blocked(self):
        for marker in ('continue-followon-window03', 'fresh-readchecks',
                       'lvms_negative_case_window03_v2.py', 'negative-only-worker.py'):
            self.assertIn(marker, park_window03.ACTIVE_PROCESS_MARKERS)


if __name__ == '__main__':
    unittest.main()
