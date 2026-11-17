"""Closed-host identity regressions; immutable evidence is never edited."""
from pathlib import Path
import copy
import hashlib
import importlib.util
import json
import shutil
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[3]
PRIVATE = PROJECT / 'lab/private/lvms-full-20261116-policy1'
ARCHIVE = PRIVATE / 'closed-window06-combined'
INVENTORY = Path(__file__).parent / 'lvms-policy-run-20261116/closed-host-input-inventory-v1.json'
SOURCE = Path(__file__).with_name('lvms_closed_host_epochs.py')
ACTUAL_INVENTORY_SHA256 = '5bb8b7e05836b6097933c7aad32a45a54d6fdc030b287ccc314640e4ee83b970'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, indent=2))


class ClosedHostEpochTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('closed_host_epochs_under_test', SOURCE)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)
        cls.inventory = json.loads(INVENTORY.read_bytes())
        cls.raw6 = json.loads((ARCHIVE / 'case-window-06/final-ha-offline-host-raw-v3.json').read_bytes())

    def validate(self, inventory, archive=ARCHIVE, client=PRIVATE):
        return self.module.validate_closed_host_chain(inventory, inventory_sha256=digest(inventory),
                                                     archive_root=archive, client_root=client)

    def fixture(self, temp):
        archive, client = temp / 'archive', temp / 'client'
        roots = {'combined_archive': (ARCHIVE, archive), 'owner_client_workspace': (PRIVATE, client)}
        for epoch in self.inventory['epochs']:
            for role, ref in epoch['inputs'].items():
                original, target = roots[ref['origin']]
                source, dest = original / ref['path'], target / ref['path']
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, dest)
                if role.endswith('source_manifest'):
                    for name in json.loads(source.read_bytes())['files_sha256']:
                        shutil.copy2(source.parent / name, dest.parent / name)
        shutil.copy2(ARCHIVE / 'plan.json', archive / 'plan.json')
        inventory = temp / 'inventory.json'
        write(inventory, self.inventory)
        return inventory, archive, client

    def test_actual_four_epochs_pass_without_guest_or_current_verdict(self):
        self.assertEqual(digest(INVENTORY), ACTUAL_INVENTORY_SHA256)
        result = self.module.validate_closed_host_chain(
            INVENTORY, inventory_sha256=ACTUAL_INVENTORY_SHA256,
            archive_root=ARCHIVE, client_root=PRIVATE)
        self.assertEqual([x['window_id'] for x in result['closed_epochs']],
                         [f'case-window-{i:02d}' for i in range(3, 7)])
        last = result['closed_epochs'][-1]
        self.assertEqual(len(last['files']), 19)
        self.assertEqual(len(last['domains']), 6)
        self.assertEqual(len(last['pools']), 3)
        self.assertEqual(result['guest_csi_data_or_current_health_verdict'], 'Not evaluated')
        self.assertNotIn('assessment', result)
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertIn('no file-content continuity claim', result['scope'])

    def test_actual_inventory_rejects_wrong_caller_pin(self):
        with self.assertRaisesRegex(ValueError, 'caller pin'):
            self.module.validate_closed_host_chain(
                INVENTORY, inventory_sha256='0' * 64,
                archive_root=ARCHIVE, client_root=PRIVATE)

    def test_missing_duplicated_reordered_epochs_are_rejected(self):
        variants = [self.inventory['epochs'][:-1],
                    self.inventory['epochs'] + [self.inventory['epochs'][-1]],
                    list(reversed(self.inventory['epochs']))]
        for epochs in variants:
            with self.subTest(order=[e['window_id'] for e in epochs]), tempfile.TemporaryDirectory() as tmp:
                value = copy.deepcopy(self.inventory)
                value['epochs'] = epochs
                path = Path(tmp) / 'inventory.json'
                write(path, value)
                with self.assertRaisesRegex(ValueError, 'missing, duplicated or reordered'):
                    self.validate(path)

    def test_reference_escape_is_rejected_with_rebound_inventory_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            value = copy.deepcopy(self.inventory)
            value['epochs'][0]['inputs']['window']['path'] = '../outside.json'
            path = Path(tmp) / 'inventory.json'
            write(path, value)
            with self.assertRaisesRegex(ValueError, 'Unsafe closed-input path'):
                self.validate(path)

    def test_changed_source_dependency_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            inventory, archive, client = self.fixture(Path(tmp))
            source = archive / 'case-window-06/cleanup-source-v1/cleanup-coordinator6.py'
            source.write_bytes(source.read_bytes() + b'\n# changed only in the isolated fixture\n')
            with self.assertRaisesRegex(ValueError, 'Frozen source dependency changed'):
                self.validate(inventory, archive, client)

    def test_substituted_fifth_ebs_is_rejected_before_summary_hash_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            inventory, archive, client = self.fixture(Path(tmp))
            value = json.loads(inventory.read_bytes())
            ref = value['epochs'][-1]['inputs']['cloud_binding']
            path = archive / ref['path']
            cloud = json.loads(path.read_bytes())
            cloud['volume_ids'][0] = 'vol-substituted-unrelated-disk'
            write(path, cloud)
            ref['sha256'] = digest(path)
            write(inventory, value)
            with self.assertRaisesRegex(ValueError, 'five-volume identity differs'):
                self.validate(inventory, archive, client)

    def test_same_epoch_device_drift_fails_with_rebound_raw_and_result_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            inventory, archive, client = self.fixture(Path(tmp))
            value = json.loads(inventory.read_bytes())
            refs = value['epochs'][-1]['inputs']
            raw_path, stop_path = archive / refs['stop_raw']['path'], archive / refs['stop_result']['path']
            raw = json.loads(raw_path.read_bytes())
            data_path = next(k for k in raw['backing_file_metadata'] if k.endswith('master-2-lvms-data.qcow2'))
            raw['backing_file_metadata'][data_path]['device'] += 100
            write(raw_path, raw)
            refs['stop_raw']['sha256'] = digest(raw_path)
            stop = json.loads(stop_path.read_bytes())
            stop['final_backing_file_metadata'] = raw['backing_file_metadata']
            write(stop_path, stop)
            refs['stop_result']['sha256'] = digest(stop_path)
            write(inventory, value)
            with self.assertRaisesRegex(ValueError, 'Backing-file identity changed'):
                self.validate(inventory, archive, client)

    def test_cross_boot_translation_allows_only_device_number(self):
        before = self.module.file_facts(self.raw6)
        after = copy.deepcopy(before)
        for row in after.values():
            row['device'] += 100
        with self.assertRaises(ValueError):
            self.module.compare_files(before, after, cross_boot=False)
        self.module.compare_files(before, after, cross_boot=True)
        path = next(iter(after))
        for field in ('inode', 'mode', 'realpath'):
            changed = copy.deepcopy(after)
            changed[path][field] = 'different' if field == 'realpath' else changed[path][field] + 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.module.compare_files(before, changed, cross_boot=True)

    def test_mount_and_pool_sources_bind_within_epoch_but_nvme_aliases_may_change_between_epochs(self):
        epoch = self.inventory['epochs'][-1]
        refs = epoch['inputs']
        pre = json.loads((ARCHIVE / refs['prestart']['path']).read_bytes())
        raw = json.loads((ARCHIVE / refs['stop_raw']['path']).read_bytes())
        pools = self.module.pool_facts(pre)
        self.module.bind_current_pool_mount(pre['host_capture'], pools)
        before, after = self.module.mounts(pre['host_capture']), self.module.mounts(raw)
        self.module.compare_mounts(before, after, cross_boot=False)
        translated = copy.deepcopy(after)
        translated['pool_mount']['source'] = '/dev/nvme99n1'
        with self.assertRaisesRegex(ValueError, 'Mount identity changed'):
            self.module.compare_mounts(before, translated, cross_boot=False)
        self.module.compare_mounts(before, translated, cross_boot=True)
        duplicate = copy.deepcopy(pools)
        duplicate['vol-02f0cb57ffb7fd959']['source'] = duplicate['vol-0feed281b9c216829']['source']
        with self.assertRaisesRegex(ValueError, 'missing or duplicated'):
            self.module.bind_current_pool_mount(pre['host_capture'], duplicate)
        mismatch = copy.deepcopy(pools)
        mismatch['vol-0feed281b9c216829']['options'] += ',discard'
        with self.assertRaisesRegex(ValueError, 'Current pool row'):
            self.module.bind_current_pool_mount(pre['host_capture'], mismatch)

    def test_next_epoch_must_start_strictly_after_prior_deadline(self):
        from datetime import datetime, timezone, timedelta
        deadline = datetime(2026, 11, 17, 6, 3, 27, tzinfo=timezone.utc)
        self.module.require_epoch_after(deadline, deadline + timedelta(microseconds=1))
        for start in (deadline, deadline - timedelta(seconds=1)):
            with self.subTest(start=start), self.assertRaisesRegex(ValueError, 'previous deadline'):
                self.module.require_epoch_after(deadline, start)

    def test_nonlink_path_type_and_complete_inventory_are_mandatory(self):
        path = next(iter(self.raw6['backing_file_metadata']))
        for field, value in [('symlink', True), ('regular_file', False), ('inode', 0),
                             ('device', 0), ('mode', 0), ('realpath', '/different/file')]:
            raw = copy.deepcopy(self.raw6)
            raw['backing_file_metadata'][path][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.module.file_facts(raw)
        raw = copy.deepcopy(self.raw6)
        del raw['backing_file_metadata'][path]
        with self.assertRaises(ValueError):
            self.module.file_facts(raw)

    def test_domain_uuid_is_checked_against_hashed_raw_xml(self):
        raw = copy.deepcopy(self.raw6)
        raw['domains']['gobase_master_0']['uuid'] = 'different-uuid'
        with self.assertRaisesRegex(ValueError, 'Raw domain XML identity'):
            self.module.domain_facts(raw)


class HostOnlyInterventionTests(unittest.TestCase):
    INVENTORY = Path(__file__).parent/'lvms-policy-run-20261116/host-only-event-inputs-v1.json'
    PIN = '0a8176b7bd46246d4502a90aa2bc2e546eec8a3b7745e27d460acc551aa2a9fc'

    @classmethod
    def setUpClass(cls):
        spec=importlib.util.spec_from_file_location('host_events_under_test',SOURCE)
        cls.module=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.module)

    def validate(self,path,client=PRIVATE,pin=None):
        return self.module.validate_host_only_interventions(path,
            inventory_sha256=pin or (self.PIN if path==self.INVENTORY else digest(path)),
            client_root=client,guest_epoch_boot_id='43a0c4e1-f4f5-41b3-ae58-1059497ab387',
            guest_epoch_deadline='2026-11-17T07:04:18.815616+00:00',
            guest_epoch_stop_result_sha256='873a25c0fa5cf147c8b7ee1d8bdfb946a518f5f6ba53668fa28feb43a879d982',
            expected_terminal_boot_id='f72cd037-e08d-4cc2-8449-d96c450f39e4')

    def fixture(self,temp):
        value=json.loads(self.INVENTORY.read_bytes());client=temp/'client'
        refs=[value['preceding_cloud_stop']]+[ref for event in value['events'] for ref in event['inputs'].values()]
        for ref in refs:
            dest=client/ref['path'];dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(PRIVATE/ref['path'],dest)
        path=temp/'events.json';write(path,value);return path,client,value

    def test_actual_host_only_events_are_explicit_and_json_serializable(self):
        result=self.validate(self.INVENTORY)
        self.assertEqual(len(result['events']),2)
        self.assertEqual(result['events'][0]['previous_host_boot_id'],'43a0c4e1-f4f5-41b3-ae58-1059497ab387')
        self.assertEqual(result['last_host_boot_id'],'f72cd037-e08d-4cc2-8449-d96c450f39e4')
        self.assertEqual(result['guest_or_data_verdict'],'Not evaluated')
        self.assertEqual(json.loads(json.dumps(result)),result)

    def test_wrong_inventory_pin_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'differs from caller pin'):
            self.validate(self.INVENTORY,pin='0'*64)

    def test_omitted_reordered_or_duplicate_host_boot_fails(self):
        original=json.loads(self.INVENTORY.read_bytes())
        for events in (original['events'][:1],original['events'][1:],list(reversed(original['events'])),original['events']+[original['events'][-1]]):
            with tempfile.TemporaryDirectory() as tmp:
                value=copy.deepcopy(original);value['events']=events;path=Path(tmp)/'events.json';write(path,value)
                with self.assertRaises(ValueError):self.validate(path)

    def test_mounted_pool_or_changed_timer_fails_with_rebound_input_hash(self):
        for field in ('pool_mounts_absent','timer'):
            with tempfile.TemporaryDirectory() as tmp:
                path,client,value=self.fixture(Path(tmp));ref=value['events'][-1]['inputs']['after_guard'];guard_path=client/ref['path'];guard=json.loads(guard_path.read_bytes())
                if field=='timer':guard['native_timer']['unit_sha256']='0'*64
                else:guard[field]=False
                write(guard_path,guard);ref['sha256']=digest(guard_path);write(path,value)
                with self.assertRaisesRegex(ValueError,'Host-only guard'):
                    self.validate(path,client)

    def test_substituted_attachment_or_guest_epoch_splice_fails(self):
        for field in ('volume','guest_boot'):
            with tempfile.TemporaryDirectory() as tmp:
                path,client,value=self.fixture(Path(tmp));ref=value['events'][-1]['inputs']['cloud_stop' if field=='volume' else 'intent'];file=client/ref['path'];record=json.loads(file.read_bytes())
                if field=='volume':record['retained_volume_ids'][0]='vol-foreign'
                else:record['prior_guest_epoch_host_boot_id']='other-guest-epoch'
                write(file,record);ref['sha256']=digest(file);write(path,value)
                with self.assertRaises(ValueError):self.validate(path,client)


if __name__ == '__main__':
    unittest.main()
