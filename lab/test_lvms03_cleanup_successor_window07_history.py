"""Integration checks for Window07's closed-epoch/history consumer."""
import copy
import datetime as dt
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
PRIVATE = WORKSPACE / 'lab/private/lvms-full-20261116-policy1'
SOURCE_BASE = PRIVATE / 'closed-window06-combined'
CONSUMER_PATH = HERE / 'lvms03_cleanup_successor_window07.py'


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def copy_sidecar_references(inventory, source_root, target_root):
    for epoch in inventory.get('epochs', []):
        for reference in epoch.get('inputs', {}).values():
            if reference.get('origin') != 'owner_client_workspace':
                continue
            source = source_root / reference['path']
            target = target_root / reference['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def copy_event_references(event_input, source_root, target_root):
    refs = [event_input.get('preceding_cloud_stop', {})]
    refs.extend(ref for event in event_input.get('events', [])
                for ref in event.get('inputs', {}).values())
    for reference in refs:
        if reference.get('origin') != 'owner_client_workspace':
            continue
        source = source_root / reference['path']
        target = target_root / reference['path']
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


class Window07HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.consumer = load_module('window07_history_consumer', CONSUMER_PATH)
        cls.temp_context = tempfile.TemporaryDirectory(prefix='window07-history-')
        cls.temp = Path(cls.temp_context.name)
        # Mutations happen only in this disposable copy; the closed archive is read-only.
        cls.base = cls.temp / 'closed-window06-combined'
        shutil.copytree(SOURCE_BASE, cls.base)
        cls.sidecar = cls.base / 'closed-history-sidecar'
        cls.sidecar.mkdir()
        run_lab = WORKSPACE / 'repos/transition-readiness/lab/lvms-policy-run-20261116'
        inventory_src = run_lab / 'closed-host-input-inventory-v1.json'
        events_src = run_lab / 'host-only-event-inputs-v1.json'
        inventory_raw = inventory_src.read_bytes()
        events_raw = events_src.read_bytes()
        (cls.sidecar / inventory_src.name).write_bytes(inventory_raw)
        (cls.sidecar / events_src.name).write_bytes(events_raw)
        inventory = json.loads(inventory_raw)
        events_input = json.loads(events_raw)
        copy_sidecar_references(inventory, PRIVATE, cls.sidecar)
        copy_event_references(events_input, PRIVATE, cls.sidecar)

        cls.plan = json.loads((cls.base / 'plan.json').read_bytes())
        cls.intent = json.loads((cls.base / 'lvms03-start-intent.json').read_bytes())
        v3_dir = cls.base / 'case-negative-window03-v3'
        manifest = json.loads((v3_dir / 'source-manifest.json').read_bytes())
        sys.path.insert(0, str(HERE))
        sys.path.insert(0, str(v3_dir))
        for name in manifest.get('files_sha256', {}):
            sys.modules.pop(Path(name).stem, None)
        sys.modules.pop('lvms03_supplemental_offline', None)
        import lvms03_supplemental_offline
        cls.original = lvms03_supplemental_offline.load_original(v3_dir)
        cls.bridge = cls.consumer.validate_window04_bridge(
            cls.base, cls.plan, cls.intent, cls.original)

        host = cls.consumer._history_module('lvms_closed_host_epochs.py')
        host_facts = host.validate_closed_host_chain(
            cls.sidecar / 'closed-host-input-inventory-v1.json',
            inventory_sha256=cls.consumer.HOST_INVENTORY_SHA,
            archive_root=cls.base, client_root=cls.sidecar)
        last = host_facts['closed_epochs'][-1]
        cls.last_epoch = last
        cls.events = host.validate_host_only_interventions(
            cls.sidecar / 'host-only-event-inputs-v1.json',
            inventory_sha256=cls.consumer.HOST_EVENTS_SHA, client_root=cls.sidecar,
            guest_epoch_boot_id=last['host_boot_id'], guest_epoch_deadline=last['deadline'],
            guest_epoch_stop_result_sha256=last['stop_sha256'],
            expected_terminal_boot_id=cls.consumer.OLD_BOOT_ID)
        cls.window_dir = cls.temp / 'case-window-07'
        cls.window_dir.mkdir()
        cls.write_window(start=dt.datetime.fromisoformat(
            cls.events['last_deadline_utc'].replace('Z', '+00:00')) + dt.timedelta(seconds=1))

    @classmethod
    def tearDownClass(cls):
        while str(cls.base / 'case-negative-window03-v3') in sys.path:
            sys.path.remove(str(cls.base / 'case-negative-window03-v3'))
        while str(HERE) in sys.path:
            sys.path.remove(str(HERE))
        cls.temp_context.cleanup()

    @classmethod
    def write_window(cls, *, start=None, previous=None, stop=None, raw=None):
        value = {
            'schema': 'lvms-ha-followon-window-v1',
            'window_id': 'case-window-07',
            'previous_host_boot_id': previous or cls.consumer.OLD_BOOT_ID,
            'started_utc': (start or (dt.datetime.fromisoformat(
                cls.events['last_deadline_utc'].replace('Z', '+00:00')) +
                dt.timedelta(seconds=1))).isoformat(),
            'prior_stop_result_sha256': stop or cls.last_epoch['stop_sha256'],
            'prior_host_raw_sha256': raw or cls.last_epoch['raw_sha256'],
        }
        (cls.window_dir / 'window.json').write_text(json.dumps(value, sort_keys=True))

    def call(self, *, plan=None, bridge=None):
        return self.consumer.validate_closed_history(
            self.base, self.window_dir, plan or copy.deepcopy(self.plan),
            copy.deepcopy(self.intent), bridge or copy.deepcopy(self.bridge))

    def test_actual_closed_history_and_window07_join(self):
        history = self.call()
        epochs = history['host']['closed_epochs']
        self.assertEqual([e['window_id'] for e in epochs], [
            'case-window-03', 'case-window-04', 'case-window-05', 'case-window-06'])
        self.assertEqual(history['host_only']['last_host_boot_id'], 'f72cd037-e08d-4cc2-8449-d96c450f39e4')
        self.assertEqual(epochs[-1]['stop_sha256'], '873a25c0fa5cf147c8b7ee1d8bdfb946a518f5f6ba53668fa28feb43a879d982')
        self.assertEqual(epochs[-1]['raw_sha256'], '091abfd536b062dfd1a984ae799742e436df2aa460e818dc68ae8a63311d1618')
        self.assertEqual(history['runtime06']['host_boot_id'], epochs[-1]['host_boot_id'])
        self.assertEqual(history['host_only']['events'][1]['kind'], 'OriginalSourceRetrieved')

    def test_mutated_window06_runtime_raw_fields_fail_by_pinned_hash(self):
        raw_path = self.base / 'case-window-06/cleanup-ha-live-check-20261117T063533708610Z-raw.json'
        original_bytes = raw_path.read_bytes()
        mutations = (
            ('node UID', lambda raw: raw['nodes'][0]['metadata'].__setitem__('uid', 'edited-node-uid')),
            ('guest DMI', lambda raw: raw['host']['guest_raw']['master-1'].__setitem__('system_uuid', 'edited-dmi')),
            ('PV UID', lambda raw: raw['original_volume_capture']['pv']['metadata'].__setitem__('uid', 'edited-pv')),
            ('CSI handle', lambda raw: raw['original_volume_capture']['pv']['spec']['csi'].__setitem__('volumeHandle', 'edited-handle')),
            ('runtime device', lambda raw: next(row for row in raw['host']['stat']
                if row['path'].endswith('master-1-lvms-data.qcow2')).__setitem__('device', 999)),
            ('guest boot', lambda raw: raw['host']['guest_raw']['master-1'].__setitem__('boot_id', 'edited-boot')),
        )
        for label, mutate in mutations:
            with self.subTest(label=label):
                try:
                    raw = json.loads(original_bytes)
                    mutate(raw)
                    raw_path.write_text(json.dumps(raw, sort_keys=True))
                    with self.assertRaisesRegex(ValueError, 'raw hash'):
                        self.call()
                finally:
                    raw_path.write_bytes(original_bytes)

    def test_plan_change_is_rejected_by_real_runtime_join(self):
        plan = copy.deepcopy(self.plan)
        plan['nodes'][1]['uuid'] = '00000000-0000-0000-0000-000000000000'
        with self.assertRaisesRegex(ValueError, 'domain XML name/UUID|guest boot|system UUID'):
            self.call(plan=plan)

    def test_window_boot_stop_and_start_joins_are_enforced(self):
        deadline = dt.datetime.fromisoformat(self.events['last_deadline_utc'].replace('Z', '+00:00'))
        cases = (
            {'previous': 'not-f72'},
            {'stop': '0' * 64},
            {'raw': '0' * 64},
            {'start': deadline},
        )
        for changed in cases:
            with self.subTest(changed=changed):
                self.write_window(start=changed.get('start', deadline + dt.timedelta(seconds=1)),
                    previous=changed.get('previous'), stop=changed.get('stop'), raw=changed.get('raw'))
                with self.assertRaisesRegex(ValueError, 'Current window|start|join'):
                    self.call()
        self.write_window()

    def test_omitted_or_reordered_inventory_events_fail_the_pinned_sidecar_hash(self):
        path = self.sidecar / 'host-only-event-inputs-v1.json'
        original_bytes = path.read_bytes()
        for transform in (
            lambda value: value['events'].pop(),
            lambda value: value['events'].reverse(),
        ):
            value = json.loads(original_bytes)
            transform(value)
            path.write_text(json.dumps(value, sort_keys=True))
            try:
                with self.assertRaisesRegex(ValueError, 'inventory differs'):
                    self.call()
            finally:
                path.write_bytes(original_bytes)

    def test_omitted_or_reordered_guest_epochs_fail_the_pinned_sidecar_hash(self):
        path = self.sidecar / 'closed-host-input-inventory-v1.json'
        original_bytes = path.read_bytes()
        for transform in (
            lambda value: value['epochs'].pop(),
            lambda value: value['epochs'].reverse(),
        ):
            value = json.loads(original_bytes)
            transform(value)
            path.write_text(json.dumps(value, sort_keys=True))
            try:
                with self.assertRaisesRegex(ValueError, 'inventory differs'):
                    self.call()
            finally:
                path.write_bytes(original_bytes)

    def test_tampered_sidecar_payload_fails_its_referenced_hash(self):
        path = self.sidecar / 'source-retrieval-20261117-v2/host-after-retrieval.json'
        original_bytes = path.read_bytes()
        path.write_bytes(original_bytes + b' ')
        try:
            with self.assertRaisesRegex(ValueError, 'hash changed'):
                self.call()
        finally:
            path.write_bytes(original_bytes)


if __name__ == '__main__':
    unittest.main()
