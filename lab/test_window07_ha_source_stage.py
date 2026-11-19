"""Offline checks for the staged Window07 HA resume/stop source."""
import datetime as dt
import hashlib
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
BASE_SOURCE = PRIVATE / 'closed-window06-combined'
STAGE = PRIVATE / 'window07-source-stage/ha-source-v1'
PREVIOUS_STAGE = PRIVATE / 'window06-source-stage/ha-source-v1'


def load_source(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def copy_client_refs(records, source_root, target_root):
    for record in records:
        refs = record.get('inputs', {}).values()
        for ref in refs:
            if ref.get('origin') != 'owner_client_workspace':
                continue
            source, target = source_root / ref['path'], target_root / ref['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


class Window07HAStageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_context = tempfile.TemporaryDirectory(prefix='window07-ha-source-')
        cls.temp = Path(cls.temp_context.name)
        cls.base = cls.temp / 'lvms-full-20261116-policy1'
        shutil.copytree(BASE_SOURCE, cls.base)
        cls.sidecar = cls.base / 'closed-history-sidecar'
        cls.sidecar.mkdir()
        source_inputs = WORKSPACE / 'repos/transition-readiness/lab/lvms-policy-run-20261116'
        inventory_path = source_inputs / 'closed-host-input-inventory-v1.json'
        events_path = source_inputs / 'host-only-event-inputs-v1.json'
        inventory = json.loads(inventory_path.read_bytes())
        event_inventory = json.loads(events_path.read_bytes())
        shutil.copy2(inventory_path, cls.sidecar / inventory_path.name)
        shutil.copy2(events_path, cls.sidecar / events_path.name)
        copy_client_refs(inventory['epochs'], PRIVATE, cls.sidecar)
        copy_client_refs([{'inputs': {'preceding_cloud_stop': event_inventory['preceding_cloud_stop']}},
                          *event_inventory['events']], PRIVATE, cls.sidecar)

        cls.resume = load_source('staged_resume_ha_window07', STAGE / 'resume-ha-window07.py')
        cls.plan = cls.resume.read_json(cls.base / 'plan.json', 'Retained plan')
        cls.stop_result = cls.base / 'case-window-06/lvms-final-ha-stop-window06-v3-result.json'
        cls.stop_raw = cls.base / 'case-window-06/final-ha-offline-host-raw-v3.json'
        cls.stop_bytes, cls.raw_bytes = cls.stop_result.read_bytes(), cls.stop_raw.read_bytes()
        cls.stop_value, cls.raw_value = json.loads(cls.stop_bytes), json.loads(cls.raw_bytes)

        host = cls.resume.park.load_local_module(STAGE / 'lvms_closed_host_epochs.py',
                                                'test_window07_closed_host_epochs')
        cls.host_facts = host.validate_closed_host_chain(
            cls.sidecar / 'closed-host-input-inventory-v1.json',
            inventory_sha256=cls.resume.HOST_INVENTORY_SHA,
            archive_root=cls.base, client_root=cls.sidecar)
        last = cls.host_facts['closed_epochs'][-1]
        cls.events = host.validate_host_only_interventions(
            cls.sidecar / 'host-only-event-inputs-v1.json',
            inventory_sha256=cls.resume.HOST_EVENTS_SHA, client_root=cls.sidecar,
            guest_epoch_boot_id=last['host_boot_id'], guest_epoch_deadline=last['deadline'],
            guest_epoch_stop_result_sha256=last['stop_sha256'],
            expected_terminal_boot_id=cls.resume.PREVIOUS_HOST_BOOT_ID)

    @classmethod
    def tearDownClass(cls):
        cls.temp_context.cleanup()

    def window(self, *, previous=None, start=None, stop_sha=None, raw_sha=None):
        deadline = self.resume.resume.parse_aware(self.events['last_deadline_utc'], 'Test host deadline')
        return {
            'started_utc': (start or deadline + dt.timedelta(seconds=1)).isoformat(),
            'previous_host_boot_id': previous or self.resume.PREVIOUS_HOST_BOOT_ID,
            'prior_stop_result_sha256': stop_sha or self.resume.EXPECTED_GUEST_STOP_SHA,
            'prior_host_raw_sha256': raw_sha or self.resume.EXPECTED_GUEST_RAW_SHA,
            'ha_source_manifest_sha256': hashlib.sha256((STAGE / 'source-manifest.json').read_bytes()).hexdigest(),
        }

    def test_stop_evidence_uses_actual_window06_guest_epoch_boot(self):
        result = self.resume.validate_stop_evidence(self.base, self.plan, self.stop_value,
            self.raw_value, self.stop_bytes, self.raw_bytes)
        self.assertEqual(result['stop_result_sha256'], self.resume.STOP_SHA256)
        self.assertEqual(result['host_raw_sha256'], self.resume.HOST_RAW_SHA256)
        self.assertEqual(self.raw_value['host_boot_id'], '43a0c4e1-f4f5-41b3-ae58-1059497ab387')

    def test_stop_evidence_rejects_host_only_boot_as_guest_epoch(self):
        raw = dict(self.raw_value)
        raw['host_boot_id'] = self.resume.PREVIOUS_HOST_BOOT_ID
        with self.assertRaisesRegex(ValueError, 'previous host boot'):
            self.resume.validate_stop_evidence(self.base, self.plan, self.stop_value,
                raw, self.stop_bytes, self.raw_bytes)

    def test_source_manifest_preserves_all_frozen_dependencies(self):
        before = json.loads((PREVIOUS_STAGE / 'source-manifest.json').read_bytes())['files_sha256']
        after = json.loads((STAGE / 'source-manifest.json').read_bytes())['files_sha256']
        for name, digest in before.items():
            if name == 'resume-ha-window06.py':
                self.assertNotEqual(after['resume-ha-window07.py'], digest)
                self.assertEqual(after['resume-ha-window07.py'], hashlib.sha256(
                    (STAGE / 'resume-ha-window07.py').read_bytes()).hexdigest())
                continue
            elif name == 'park-final-ha-window06-v3.py':
                self.assertNotEqual(after['park-final-ha-window07-v3.py'], digest)
                self.assertEqual(after['park-final-ha-window07-v3.py'], hashlib.sha256(
                    (STAGE / 'park-final-ha-window07-v3.py').read_bytes()).hexdigest())
                continue
            self.assertEqual(after[name], digest, name)
        self.assertEqual(after['lvms_closed_host_epochs.py'], hashlib.sha256(
            (HERE / 'lvms_closed_host_epochs.py').read_bytes()).hexdigest())

    def test_closed_history_joins_real_epoch_events_and_future_window(self):
        window = self.window()
        source = self.resume.validate_source_manifest(window)
        self.assertEqual(source['manifest_sha256'], window['ha_source_manifest_sha256'])
        facts = self.resume.validate_closed_history(self.base, self.plan, window)
        self.assertEqual(facts['host']['last_guest_epoch'], 'case-window-06')
        self.assertEqual(facts['host_only']['last_host_boot_id'], self.resume.PREVIOUS_HOST_BOOT_ID)
        self.assertEqual(facts['guest_stop_result_sha256'], self.resume.STOP_SHA256)

    def test_closed_history_rejects_wrong_previous_host_or_window06_stop_join(self):
        mutations = (
            {'previous': self.resume.GUEST_EPOCH_BOOT_ID},
            {'stop_sha': '0' * 64},
            {'raw_sha': '0' * 64},
        )
        for changes in mutations:
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(ValueError, 'Window07 does not join'):
                    self.resume.validate_closed_history(self.base, self.plan, self.window(**changes))

    def test_closed_history_rejects_window_start_before_host_only_deadline(self):
        deadline = self.resume.resume.parse_aware(self.events['last_deadline_utc'], 'Test host deadline')
        window = self.window(start=deadline)
        with self.assertRaisesRegex(ValueError, 'Window07 does not join'):
            self.resume.validate_closed_history(self.base, self.plan, window)


if __name__ == '__main__':
    unittest.main()
