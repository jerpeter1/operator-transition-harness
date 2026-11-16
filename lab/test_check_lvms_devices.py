import copy
import datetime as dt
import unittest

from check_lvms_devices import evaluate


class DeviceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 11, 16, 15, tzinfo=dt.timezone.utc)
        self.inventory = {'schema': 'lvms-device-inventory-v1',
                          'captured_at': self.now.isoformat(), 'nodes': [],
                          'protected_backing_ids': ['retained-os', 'host-root', 'lso-backing']}
        for index in range(3):
            self.inventory['nodes'].append({
                'node': f'node-{index}', 'guest_uuid': f'guest-{index}',
                'role': 'initial' if index == 0 else 'addition',
                'protected_device_ids': ['os', 'retained', 'lso'],
                'devices': [{'canonical_id': 'test', 'path': '/dev/disk/by-id/test',
                             'backing_id': f'backing-{index}', 'owner': 'lvms-test',
                             'whole_disk': True, 'read_only': False, 'size_bytes': 10737418240,
                             'mountpoints': [], 'signatures': [], 'holders': [], 'partitions': []}]})

    def check(self, inventory):
        return evaluate(inventory, self.now, 60)

    def test_eligible_snapshot_never_passes_a_case(self):
        result = self.check(self.inventory)
        self.assertEqual(result['assessment'], 'Eligible snapshot')
        self.assertEqual(set(result['case_status'].values()), {'Not run'})

    def test_shared_backing_and_protected_aliases_block(self):
        for field, value in [('backing_id', 'backing-0'), ('canonical_id', 'os'),
                             ('canonical_id', 'lso'), ('owner', 'lso-test'),
                             ('backing_id', 'retained-os'), ('backing_id', 'host-root')]:
            with self.subTest(field=field, value=value):
                inventory = copy.deepcopy(self.inventory)
                inventory['nodes'][1]['devices'][0][field] = value
                self.assertEqual(self.check(inventory)['assessment'], 'Blocked')

    def test_nonempty_or_unknown_disk_state_blocks(self):
        for field in ('mountpoints', 'signatures', 'holders', 'partitions'):
            for value in (None, ['present']):
                with self.subTest(field=field, value=value):
                    inventory = copy.deepcopy(self.inventory)
                    inventory['nodes'][0]['devices'][0][field] = value
                    self.assertEqual(self.check(inventory)['assessment'], 'Blocked')

    def test_unsafe_or_ambiguous_paths_block(self):
        for path in ('/dev/sdb', '/dev/disk/by-id/', '/dev/disk/by-id/../sda'):
            inventory = copy.deepcopy(self.inventory)
            inventory['nodes'][0]['devices'][0]['path'] = path
            self.assertEqual(self.check(inventory)['assessment'], 'Blocked')

    def test_stale_future_and_naive_captures_block(self):
        for offset in (-61, 1):
            inventory = copy.deepcopy(self.inventory)
            inventory['captured_at'] = (self.now + dt.timedelta(seconds=offset)).isoformat()
            self.assertEqual(self.check(inventory)['assessment'], 'Blocked')
        self.inventory['captured_at'] = '2026-11-16T15:00:00'
        self.assertEqual(self.check(self.inventory)['assessment'], 'Blocked')

    def test_missing_inventory_and_duplicate_guests_block(self):
        for inventory in ({}, None, [], {'schema': 'unknown'}):
            self.assertEqual(self.check(inventory)['assessment'], 'Blocked')
        self.inventory['nodes'][1]['guest_uuid'] = 'guest-0'
        self.assertEqual(self.check(self.inventory)['assessment'], 'Blocked')

    def test_explicit_positive_freshness_required(self):
        for age in (None, 0, -1, True):
            self.assertEqual(evaluate(self.inventory, self.now, age)['assessment'], 'Blocked')

    def test_each_added_node_is_qualified_blank_before_label_admission(self):
        inventory = copy.deepcopy(self.inventory)
        inventory['nodes'] = inventory['nodes'][1:2]
        self.assertEqual(evaluate(inventory, self.now, 60, stage='addition')['assessment'], 'Eligible snapshot')
        self.assertEqual(evaluate(inventory, self.now, 60, stage='sno')['assessment'], 'Blocked')
        inventory['nodes'][0]['devices'][0]['signatures'] = ['LVM2_member']
        self.assertEqual(evaluate(inventory, self.now, 60, stage='addition')['assessment'], 'Blocked')

    def test_added_node_cannot_alias_an_already_admitted_backing(self):
        inventory = copy.deepcopy(self.inventory)
        inventory['nodes'] = inventory['nodes'][1:2]
        inventory['protected_backing_ids'] += ['backing-0']
        inventory['nodes'][0]['devices'][0]['backing_id'] = 'backing-0'
        self.assertEqual(evaluate(inventory, self.now, 60, stage='addition')['assessment'], 'Blocked')

    def test_sno_stage_is_explicit_and_cannot_qualify_three_node_devices(self):
        self.inventory['nodes'] = self.inventory['nodes'][:1]
        result = evaluate(self.inventory, self.now, 60, stage='sno')
        self.assertEqual(result['assessment'], 'Eligible snapshot')
        self.assertEqual(result['stage'], 'sno')
        self.assertEqual(set(result['case_status'].values()), {'Not run'})
        self.assertEqual(self.check(self.inventory)['assessment'], 'Blocked')


if __name__ == '__main__':
    unittest.main()
