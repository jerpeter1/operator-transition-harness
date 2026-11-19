"""Offline protocol test for the Window04 bridge producer and Window05 consumer."""
import datetime as dt
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

LAB = Path(__file__).parent
ROOT = LAB.parents[2]
sys.path.insert(0, str(LAB))
import test_lvms03_cleanup_successor as legacy_fixture

CONSUMER_SOURCE = LAB / 'lvms03_cleanup_successor_window05.py'
PRIVATE = ROOT / 'lab/private/lvms-full-20261116-policy1'
EVIDENCE = PRIVATE / 'closed-window04-combined'
PRODUCER_SOURCE = PRIVATE / 'cleanup05_bridge_inputs.py'


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


consumer = load_module(CONSUMER_SOURCE, 'cleanup05_bridge_consumer_under_test')
producer = load_module(PRODUCER_SOURCE, 'cleanup05_bridge_producer_under_test')


class Cleanup05BridgeProtocolTests(unittest.TestCase):
    def setUp(self):
        self.fixture_builder = legacy_fixture.CleanupSuccessorTests()

    def make_fixture(self, root, include_bridge=True, tamper_historical=False):
        old_window_dir, receipt_path, proof = self.fixture_builder.fixture(root)
        window_dir = root / 'case-window-05'
        old_window_dir.rename(window_dir)
        now = dt.datetime.now(dt.timezone.utc)

        window_path = window_dir / 'window.json'
        window = json.loads(window_path.read_text())
        window.update({'window_id': 'case-window-05',
                       'previous_host_boot_id': consumer.OLD_BOOT_ID,
                       'host_boot_id': 'fresh-host-boot-05',
                       'started_utc': (now - dt.timedelta(minutes=5)).isoformat(),
                       'preparation_cutoff_utc': (now + dt.timedelta(minutes=25)).isoformat(),
                       'deadline_utc': (now + dt.timedelta(minutes=40)).isoformat()})
        window_hash = legacy_fixture.dump(window_path, window)

        boot_path = window_dir / 'ha-resume-boot-result.json'
        boot_hash = consumer.sha(boot_path.read_bytes())
        proof.update({'schema': consumer.SCHEMA, 'run': consumer.RUN,
                      'observed_utc': now.isoformat(),
                      'host_boot_id': window['host_boot_id'],
                      'window_sha256': window_hash,
                      'boot_result_sha256': boot_hash})

        actual_window04 = EVIDENCE / 'case-window-04'
        shutil.copytree(actual_window04, root / 'case-window-04')
        for name in ('lvms03-window04-outcome.json', 'cleanup04-supplemental-parent-outcome.json'):
            shutil.copy2(EVIDENCE / name, root / name)

        if tamper_historical:
            path = root / 'case-window-04/lvms-final-ha-stop-window04-v3-result.json'
            value = json.loads(path.read_text())
            value['all_six_domains_off'] = False
            path.write_text(json.dumps(value, indent=2))

        if include_bridge:
            proof.update(producer.window04_bridge_bindings(root))
        legacy_fixture.dump(receipt_path, proof)
        return root, window_dir, receipt_path, proof

    def test_producer_bridge_output_passes_real_window05_consumer(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, window_dir, receipt, proof = self.make_fixture(Path(temporary))
            validated = consumer.validate_continuity(
                root, window_dir, receipt, now=dt.datetime.now(dt.timezone.utc),
                current_boot_id=proof['host_boot_id'])
            self.assertEqual(validated['window']['window_id'], 'case-window-05')
            for name in ('window04_runtime_receipt_filename',
                         'window04_stop_result_filename', 'window04_stop_raw_filename',
                         'window04_runtime_raw_sha256', 'window04_window_sha256',
                         'window04_boot_result_sha256', 'window04_prestart_sha256',
                         'window04_primary_blocked_result_sha256',
                         'window04_supplemental_blocked_result_sha256'):
                self.assertIn(name, proof)

    def test_consumer_rejects_missing_window04_bridge_fields(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, window_dir, receipt, proof = self.make_fixture(
                Path(temporary), include_bridge=False)
            with self.assertRaisesRegex(ValueError, 'window04_runtime_receipt_filename must be a direct filename'):
                consumer.validate_continuity(
                    root, window_dir, receipt, now=dt.datetime.now(dt.timezone.utc),
                    current_boot_id=proof['host_boot_id'])

    def test_consumer_rejects_tampered_historical_stop_receipt(self):
        with tempfile.TemporaryDirectory() as temporary:
            root, window_dir, receipt, proof = self.make_fixture(
                Path(temporary), tamper_historical=True)
            with self.assertRaisesRegex(ValueError, 'does not hash-bind the Window04 runtime and final stop pair'):
                consumer.validate_continuity(
                    root, window_dir, receipt, now=dt.datetime.now(dt.timezone.utc),
                    current_boot_id=proof['host_boot_id'])


if __name__ == '__main__':
    unittest.main()
