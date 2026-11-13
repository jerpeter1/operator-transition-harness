import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from boot_sno import POOL
from resume_sno import (GIB, RUN, proxy_state_is_active, validate_inventory_unchanged,
                        validate_plan, validate_retained_xml_hashes, validate_snapshot,
                        validate_window, boot_mode)
from safe_storage import GuardError


def sample_plan():
    nodes = []
    bindings = []
    for index in range(3):
        name = f'gobase_master_{index}'
        storage_name = f'master-{index}'
        nodes.append({
            'name': name, 'hostname': f'master-{index}', 'uuid': f'uuid-{index}',
            'ip': f'192.168.112.{80 + index}', 'vcpus': 8 if index == 0 else 4,
            'memory_mib': 24576 if index == 0 else 16384, 'disk_gib': 120,
            'disk_path': str(POOL / (storage_name + '.qcow2')),
            'nvram_path': str(POOL / (storage_name + '-VARS.fd')),
            'media_path': str(POOL / (storage_name + '.iso')),
            'serial_log': str(POOL / (storage_name + '-serial0.log')),
        })
        bindings.append({
            'xml_sha256': f'{index + 1:064x}', 'old_root_disk': f'/old/{name}.qcow2',
            'old_nvram': f'/old/{name}-VARS.fd', 'old_nvram_sha256': f'{index + 11:064x}',
            'new_pool_root': str(POOL),
        })
    return {'run': RUN, 'cluster': 'gobase',
            'fixture_model': 'Fresh OS installations on exact retained virtual hardware',
            'pool_root': str(POOL), 'old_domains_retained_offline': [
                'ostest_master_0', 'ostest_master_1', 'ostest_master_2'],
            'nodes': nodes, 'retained_bindings': bindings}


def sample_snapshot(plan):
    domains = {name: f'{i + 21:064x}' for i, name in enumerate(
        ['ostest_master_0', 'ostest_master_1', 'ostest_master_2'] +
        [node['name'] for node in plan['nodes']])}
    domains[plan['nodes'][1]['name']] = plan['retained_bindings'][1]['xml_sha256']
    domains[plan['nodes'][2]['name']] = plan['retained_bindings'][2]['xml_sha256']
    disk = {'path': plan['nodes'][0]['disk_path'], 'format': 'qcow2',
            'virtual_size': 120 * GIB, 'actual_size': 16 * GIB, 'backing_filename': None}
    nvram_sha = 'a' * 64
    proxy = {'config_path': '/etc/haproxy/gobase/haproxy.cfg', 'config_sha256': 'b' * 64,
             'ca_path': '/etc/haproxy/gobase/api-ca.pem', 'ca_sha256': 'c' * 64,
             'network': 'gobasebm', 'network_xml_sha256': 'd' * 64}
    old_data = []
    for index, binding in enumerate(plan['retained_bindings']):
        old_data.append({'index': index, 'root_disk': binding['old_root_disk'],
                         'root_disk_present': True, 'root_disk_format': 'qcow2',
                         'root_disk_virtual_size': 120 * GIB, 'root_disk_actual_size': 20 * GIB,
                         'nvram': binding['old_nvram'], 'nvram_present': True,
                         'nvram_sha256': binding['old_nvram_sha256']})
    return {
        'schema_version': 1, 'run': RUN,
        'observed_utc': '2026-11-12T16:00:00Z', 'plan_sha256': 'f' * 64,
        'host_boot_id': '12345678-1234-5678-1234-567812345678',
        'inactive_xml_sha256': domains, 'all_xml_sha256': copy.deepcopy(domains),
        'current_sno_xml_sha256': domains[plan['nodes'][0]['name']],
        'sno_disk': disk,
        'current_sno_disk_info': {'format': 'qcow2', 'virtual-size': 120 * GIB,
                                  'actual-size': 16 * GIB, 'backing-filename': None},
        'sno_nvram': {'path': plan['nodes'][0]['nvram_path'], 'sha256': nvram_sha},
        'current_sno_nvram_sha256': nvram_sha, 'old_data': old_data,
        'pool': {'path': str(POOL), 'volume_id': 'vol-1234567890abcdef0',
                 'root_volume_id': 'vol-abcdef1234567890a', 'filesystem_uuid': 'uuid-xfs',
                 'filesystem': 'xfs'},
        'pool_filesystem_uuid': 'uuid-xfs', 'proxy': proxy,
        'proxy_config_sha256': proxy['config_sha256'], 'proxy_ca_sha256': proxy['ca_sha256'],
        'window': {'started_utc': '2026-11-12T15:00:00Z',
                   'parking_start_utc': '2026-11-12T18:30:00Z',
                   'deadline_utc': '2026-11-12T18:45:00Z'},
        'no_addition_mutation': True, 'no_http_probe': True, 'all_guests_off': True,
        'timer_active': True,
    }


class ResumeSnoGuardsTests(unittest.TestCase):
    def setUp(self):
        self.plan = validate_plan(sample_plan(), 'f' * 64)
        self.snapshot = sample_snapshot(self.plan)

    def test_snapshot_binds_six_guest_xml_and_current_sno_disk_not_old_definition(self):
        result = validate_snapshot(self.snapshot, self.plan, 'f' * 64)
        self.assertEqual(len(result['all_xml_sha256']), 6)
        self.assertNotEqual(result['current_sno_xml_sha256'], self.plan['retained_bindings'][0]['xml_sha256'])

    def test_snapshot_rejects_plan_pool_and_added_definition_changes(self):
        changed = copy.deepcopy(self.snapshot)
        changed['plan_sha256'] = '0' * 64
        with self.assertRaisesRegex(GuardError, 'exact retained plan'):
            validate_snapshot(changed, self.plan, 'f' * 64)
        changed = copy.deepcopy(self.snapshot)
        changed['pool']['volume_id'] = changed['pool']['root_volume_id']
        with self.assertRaisesRegex(GuardError, 'owned XFS volume'):
            validate_snapshot(changed, self.plan, 'f' * 64)
        changed = copy.deepcopy(self.snapshot)
        changed['inactive_xml_sha256']['gobase_master_2'] = '0' * 64
        changed['all_xml_sha256'] = copy.deepcopy(changed['inactive_xml_sha256'])
        with self.assertRaisesRegex(GuardError, 'retained plan'):
            validate_snapshot(changed, self.plan, 'f' * 64)

    def test_snapshot_requires_prebaseline_flags_and_blank_base_sno_disk(self):
        changed = copy.deepcopy(self.snapshot)
        changed['no_addition_mutation'] = False
        with self.assertRaisesRegex(GuardError, 'pre-baseline phase bindings'):
            validate_snapshot(changed, self.plan, 'f' * 64)
        changed = copy.deepcopy(self.snapshot)
        changed['sno_disk']['backing_filename'] = '/old/disk.qcow2'
        changed['current_sno_disk_info']['backing-filename'] = '/old/disk.qcow2'
        with self.assertRaisesRegex(GuardError, 'blank-base SNO disk geometry'):
            validate_snapshot(changed, self.plan, 'f' * 64)

    def test_window_must_follow_snapshot_and_fit_original_bounded_allowance(self):
        now = dt.datetime.fromisoformat('2026-11-12T16:01:00+00:00')
        valid = {'started_utc': '2026-11-12T16:00:01Z',
                 'parking_start_utc': '2026-11-12T19:30:00Z',
                 'deadline_utc': '2026-11-12T19:45:00Z'}
        validate_window(valid, '2026-11-12T16:00:00Z', now=now)
        with self.assertRaisesRegex(GuardError, 'after the parked snapshot'):
            validate_window({**valid, 'started_utc': '2026-11-12T15:59:59Z'},
                            '2026-11-12T16:00:00Z', now=now)
        with self.assertRaisesRegex(GuardError, '210/225-minute limits'):
            validate_window({**valid, 'parking_start_utc': '2026-11-12T19:31:00Z'},
                            '2026-11-12T16:00:00Z', now=now)
        with self.assertRaisesRegex(GuardError, '8,100-second'):
            validate_window({**valid, 'parking_start_utc': '2026-11-12T18:15:00Z'},
                            '2026-11-12T16:00:00Z', now=now)
        with self.assertRaisesRegex(GuardError, 'expired'):
            validate_window({**valid, 'started_utc': '2026-11-12T15:00:00Z',
                             'parking_start_utc': '2026-11-12T15:59:00Z',
                             'deadline_utc': '2026-11-12T16:30:00Z'},
                            '2026-11-12T14:00:00Z', now=now)
        with self.assertRaisesRegex(GuardError, 'invalid'):
            validate_window({**valid, 'deadline_utc': 'not-a-date'},
                            '2026-11-12T16:00:00Z', now=now)

    def test_resume_inventory_fails_closed_on_xml_disk_nvram_or_proxy_changes(self):
        current = {
            'inactive_xml_sha256': copy.deepcopy(self.snapshot['inactive_xml_sha256']),
            'sno_disk': copy.deepcopy(self.snapshot['sno_disk']),
            'sno_nvram': copy.deepcopy(self.snapshot['sno_nvram']),
            'old_data': copy.deepcopy(self.snapshot['old_data']),
            'pool': {key: self.snapshot['pool'][key] for key in
                     ('volume_id', 'root_volume_id', 'filesystem_uuid', 'filesystem')},
            'proxy': {key: self.snapshot['proxy'][key] for key in
                      ('config_sha256', 'ca_sha256', 'network_xml_sha256')},
        }
        validate_inventory_unchanged(self.snapshot, current)
        for section, key in (('inactive_xml_sha256', 'gobase_master_0'),
                             ('sno_nvram', 'sha256'), ('proxy', 'ca_sha256')):
            changed = copy.deepcopy(current)
            changed[section][key] = '0' * 64
            with self.subTest(section=section), self.assertRaises(GuardError):
                validate_inventory_unchanged(self.snapshot, changed)

    def test_resumed_sno_xml_is_snapshotted_while_only_additions_match_original_xml(self):
        xmls = dict(self.snapshot['inactive_xml_sha256'])
        validate_retained_xml_hashes(self.plan, xmls)
        xmls[self.plan['nodes'][0]['name']] = 'e' * 64
        validate_retained_xml_hashes(self.plan, xmls)
        xmls[self.plan['nodes'][1]['name']] = 'e' * 64
        with self.assertRaisesRegex(GuardError, 'Remaining added guest XML'):
            validate_retained_xml_hashes(self.plan, xmls)

    def test_inactive_or_failed_proxy_unit_can_be_started_without_changing_config(self):
        self.assertTrue(proxy_state_is_active(0, 'active\n'))
        self.assertFalse(proxy_state_is_active(3, 'inactive\n'))
        self.assertFalse(proxy_state_is_active(3, 'failed\n'))
        with self.assertRaisesRegex(GuardError, 'state could not be read'):
            proxy_state_is_active(4, 'failed\n')

    def test_boot_writes_intent_before_mount_then_rechecks_after_mount(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            plan_raw = json.dumps(self.plan, sort_keys=True).encode()
            plan_sha = hashlib.sha256(plan_raw).hexdigest()
            (base / 'plan.json').write_bytes(plan_raw)
            now = dt.datetime.now(dt.timezone.utc)
            snapshot_at = now - dt.timedelta(minutes=10)
            started = now - dt.timedelta(minutes=1)
            parking = now + dt.timedelta(minutes=180)
            deadline = now + dt.timedelta(minutes=190)
            snapshot = sample_snapshot(self.plan)
            snapshot['plan_sha256'] = plan_sha
            snapshot['observed_utc'] = snapshot_at.isoformat()
            snapshot['window'] = {'started_utc': (now - dt.timedelta(minutes=20)).isoformat(),
                                  'parking_start_utc': (now + dt.timedelta(minutes=180)).isoformat(),
                                  'deadline_utc': (now + dt.timedelta(minutes=195)).isoformat()}
            network_xml_sha = hashlib.sha256(b'<network/>').hexdigest()
            snapshot['proxy']['network_xml_sha256'] = network_xml_sha
            snapshot_path = base / 'prebaseline-parked.json'
            snapshot_path.write_text(json.dumps(snapshot))
            snapshot_path.chmod(0o600)
            (base / 'window.json').write_text(json.dumps({
                'started_utc': started.isoformat(), 'parking_start_utc': parking.isoformat(),
                'deadline_utc': deadline.isoformat(),
            }))
            events = []
            binding = {'volume_id': snapshot['pool']['volume_id'],
                       'root_volume_id': snapshot['pool']['root_volume_id']}
            mounted = {'filesystem_uuid': snapshot['pool']['filesystem_uuid']}
            device = {'path': '/dev/nvme2n1', 'mountpoints': []}
            proxy_record = {**snapshot['proxy'], 'network_active': False, 'proxy_active': False}
            call_log = []

            def fake_call(args, timeout=30):
                call_log.append(tuple(args))
                if 'net-start' in args:
                    events.append('network-start')
                if args[-2:] == ['start', 'gobase_master_0']:
                    events.append('sno-start')
                if args[:3] == ['systemctl', 'is-active', 'lab-autostop.timer']:
                    return 'active'
                if args[:3] == ['systemctl', 'is-active', 'gobase-proxy.service']:
                    return 'active'
                if args[:3] == ['sudo', 'virsh', 'net-info']:
                    return 'Active: yes'
                if 'net-dumpxml' in args:
                    return '<network/>'
                if 'domstate' in args:
                    return 'running' if 'gobase_master_0' in args else 'shut off'
                if 'domuuid' in args:
                    return self.plan['nodes'][0]['uuid']
                return ''

            def fake_inspect_proxy():
                events.append('proxy-inspect')
                return proxy_record, '<network/>'

            def fake_write(path, value):
                events.append('write:' + Path(path).name)

            def fake_xml(plan):
                events.append('xml-inspect')
                return self.snapshot['inactive_xml_sha256'], {}

            old_data = copy.deepcopy(snapshot['old_data'])
            sno_disk = copy.deepcopy(snapshot['sno_disk'])
            sno_nvram = copy.deepcopy(snapshot['sno_nvram'])

            with patch('resume_sno.BASE', base), \
                    patch('builtins.print'), \
                    patch('resume_sno.host_boot_id', return_value='87654321-4321-8765-4321-876543218765'), \
                    patch('resume_sno.load_plan', return_value=(self.plan, plan_sha)), \
                    patch('resume_sno.ensure_prebaseline_pristine', side_effect=lambda plan: events.append('pristine')), \
                    patch('resume_sno.require_off_autostart_disabled'), \
                    patch('resume_sno.inspect_domain_xml', side_effect=fake_xml), \
                    patch('resume_sno.inspect_old_data', side_effect=lambda plan: copy.deepcopy(old_data)), \
                    patch('resume_sno.inspect_proxy_network', side_effect=fake_inspect_proxy), \
                    patch('resume_sno.inspect_pool_binding', side_effect=lambda: (binding, mounted, device)), \
                    patch('resume_sno.verify_memory_root_floors', side_effect=lambda node: events.append('memory-root')), \
                    patch('resume_sno.verify_host_floors', side_effect=lambda node: events.append('host-floors')), \
                    patch('resume_sno.verify_new_xml'), \
                    patch('resume_sno.write_new', side_effect=fake_write), \
                    patch('resume_sno.mounted_owned_pool', side_effect=lambda snapshot, plan: events.append('mount-owned-pool')), \
                    patch('resume_sno.inspect_sno_data', side_effect=lambda plan: (events.append('sno-disk-nvram') or (copy.deepcopy(sno_disk), copy.deepcopy(sno_nvram)))), \
                    patch('resume_sno.call', side_effect=fake_call), \
                    patch('resume_sno.sha256_host_path', side_effect=lambda path: 'a' * 64 if 'VARS' in str(path) else ('b' * 64 if 'haproxy.cfg' in str(path) else 'c' * 64)), \
                    patch('resume_sno.subprocess.run', return_value=SimpleNamespace(returncode=0)), \
                    patch('resume_sno.sha256_file', return_value='d' * 64):
                boot_mode()

            self.assertLess(events.index('write:prebaseline-resume-intent.json'),
                            events.index('mount-owned-pool'))
            self.assertLess(events.index('mount-owned-pool'), events.index('pristine', 1))
            self.assertLess(events.index('pristine', 1), events.index('sno-disk-nvram'))
            self.assertLess(events.index('sno-disk-nvram'), events.index('host-floors'))
            self.assertLess(events.index('host-floors'), events.index('network-start'))
            self.assertLess(events.index('network-start'), events.index('sno-start'))


if __name__ == '__main__':
    unittest.main()
