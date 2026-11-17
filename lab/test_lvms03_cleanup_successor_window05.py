"""Offline Window04→05 cleanup bridge regressions using closed evidence shapes."""
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LAB = ROOT / 'repos/transition-readiness/lab'
EVIDENCE = ROOT / 'lab/private/lvms-full-20261116-policy1/closed-window04-combined'
SOURCE = LAB / 'lvms03_cleanup_successor_window05.py'
V3 = EVIDENCE / 'case-negative-window03-v3'
W4 = EVIDENCE / 'case-window-04'


def load_module():
    spec = importlib.util.spec_from_file_location('cleanup_window05_under_test', SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Window05BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load_module()
        sys.path.insert(0, str(LAB))
        import lvms03_supplemental_offline
        sys.path.insert(0, str(V3))
        cls.original = lvms03_supplemental_offline.load_original(V3)
        cls.plan = json.loads((EVIDENCE / 'plan.json').read_text())
        cls.intent = json.loads((EVIDENCE / 'lvms03-start-intent.json').read_text())

    @classmethod
    def tearDownClass(cls):
        while str(V3) in sys.path:
            sys.path.remove(str(V3))
        while str(LAB) in sys.path:
            sys.path.remove(str(LAB))

    def bridge_fixture(self, root):
        """Copy only direct bridge inputs so tampering cannot touch archive evidence."""
        (root / 'case-window-04').mkdir()
        for name in ('cleanup-ha-live-check-20261117T043828942756Z.json',
                     'cleanup-ha-live-check-20261117T043828942756Z-raw.json',
                     'window.json', 'ha-resume-boot-result.json',
                     'ha-resume-boot-prestart-capture.json',
                     'lvms-final-ha-stop-window04-v3-result.json',
                     'final-ha-offline-host-raw-v3.json'):
            shutil.copy2(W4 / name, root / 'case-window-04' / name)
        for name in ('lvms03-window04-outcome.json', 'cleanup04-supplemental-parent-outcome.json'):
            shutil.copy2(EVIDENCE / name, root / name)
        shutil.copytree(W4 / 'cleanup-execution', root / 'case-window-04' / 'cleanup-execution')
        shutil.copytree(W4 / 'supplemental-cleanup04-execution-v1',
                        root / 'case-window-04' / 'supplemental-cleanup04-execution-v1')
        for idx in (1, 2):
            name = f'added-master-{idx}-admitted.json'
            shutil.copy2(EVIDENCE / name, root / name)
            admission = json.loads((root / name).read_text())
            shutil.copy2(EVIDENCE / admission['device_receipt_filename'],
                         root / admission['device_receipt_filename'])

    def call_bridge(self, root):
        return self.module.validate_window04_bridge(root, self.plan, self.intent, self.original)

    def test_actual_closed_window04_bridge_shape_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.bridge_fixture(root)
            result = self.call_bridge(root)
        self.assertEqual(result['runtime_sha256'], self.module.WINDOW04_RUNTIME_SHA256)
        self.assertEqual(result['stop_result_sha256'], self.module.STOP04_RESULT_SHA256)
        self.assertEqual(result['node_bindings']['1']['inode'], 141)
        self.assertEqual(result['node_bindings']['2']['inode'], 146)

    def test_bridge_rejects_tampered_boot_chronology_or_existing_cleanup_intent(self):
        for filename, mutation in (
            ('window.json', lambda x: x.update(host_boot_id='wrong-boot')),
            ('ha-resume-boot-result.json', lambda x: x.update(completed_utc='2000-01-01T00:00:00Z')),
            ('final-ha-offline-host-raw-v3.json', lambda x: x.update(host_boot_id='wrong-boot')),
            ('final-ha-offline-host-raw-v3.json', lambda x: x['pool_mount'].update(uuid='wrong-xfs')),
            ('final-ha-offline-host-raw-v3.json', lambda x: x['backing_file_metadata']['/var/lib/libvirt/images/lvms-full-20261116-policy1/master-2-lvms-data.qcow2'].update(inode=999)),
            ('final-ha-offline-host-raw-v3.json', lambda x: x['backing_file_metadata']['/var/lib/libvirt/images/lvms-full-20261116-policy1/master-2-lvms-data.qcow2'].update(mode=0)),
            ('final-ha-offline-host-raw-v3.json', lambda x: x['backing_file_metadata']['/var/lib/libvirt/images/lvms-full-20261116-policy1/master-2-lvms-data.qcow2'].update(regular_file=False)),
            ('final-ha-offline-host-raw-v3.json', lambda x: x['backing_file_metadata']['/var/lib/libvirt/images/lvms-full-20261116-policy1/master-2-lvms-data.qcow2'].update(symlink=True)),
            ('cleanup-ha-live-check-20261117T043828942756Z-raw.json', lambda x: x['host'].update(current_pool_serial='wrong-ebs')),
        ):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.bridge_fixture(root)
                p = root / 'case-window-04' / filename
                data = json.loads(p.read_text())
                mutation(data)
                p.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    self.call_bridge(root)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.bridge_fixture(root)
            (root / 'case-window-04' / 'final-ha-offline-host-raw-v3.json').unlink()
            with self.assertRaises(ValueError):
                self.call_bridge(root)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.bridge_fixture(root)
            marker = root / 'case-window-04' / 'lvms03-cleanup-successor04-apply-intent.json'
            marker.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'cleanup apply marker'):
                self.call_bridge(root)

    def test_cross_epoch_candidate_translation_allows_only_device_number_change(self):
        path = '/var/lib/libvirt/images/lvms-full-20261116-policy1/master-2-lvms-data.qcow2'
        admission = json.loads((EVIDENCE / 'added-master-2-admitted.json').read_text())
        receipt = json.loads((EVIDENCE / admission['device_receipt_filename']).read_text())
        frozen_candidate = dict(receipt['host']['candidate'])
        candidate = dict(frozen_candidate, device=66306)
        pre04_capture = json.loads((W4 / 'ha-resume-boot-prestart-capture.json').read_text())
        stable = {key: pre04_capture['host_capture']['backing_file_metadata'][path][key]
                  for key in ('path', 'realpath', 'inode', 'mode', 'regular_file', 'symlink')}
        stable['device'] = 66306
        runtime = {'old_device': 66308, 'current_device': 66306, 'inode': 146}
        history = {'original_device': 66308, 'window03_device': 66306, 'stop03_device': 66306}
        pre04 = dict(stable)
        stop = dict(stable)
        stop_result = dict(stable)
        pre05 = dict(stable, device=99101)
        current = dict(stable, device=99101)
        translated, binding = self.module.derive_window04_stop_candidate(
            candidate, history, runtime, dict(stable), pre04, stop, stop_result,
            pre05, current, 146)
        self.assertEqual(translated['device'], 66306)
        self.assertEqual(frozen_candidate['device'], 66308, 'the frozen historical candidate must remain unchanged')
        self.assertEqual(binding['window05_device'], 99101)
        self.assertFalse(binding['cross_window04_to_05_st_dev_equal_required'])
        # Contradictory same-epoch or cross-epoch identity fields must hold.
        bad_cases = []
        for field, value in (('device', 7), ('mode', 0), ('inode', 999),
                             ('regular_file', False), ('symlink', True), ('realpath', '/tmp/other')):
            bad = dict(stop)
            bad[field] = value
            bad_cases.append((dict(stable), bad, dict(stable), dict(stable, device=99101)))
        bad_cases.extend([
            (dict(stable, device=8), dict(stable), dict(stable), dict(stable, device=99101)),
            (dict(stable), dict(stable), dict(stable, inode=999), dict(stable, device=99101)),
            (dict(stable), dict(stable), dict(stable), dict(stable, device=99102)),
        ])
        for runtime_stat, bad_stop, bad_result, bad_current in bad_cases:
            with self.subTest(runtime_stat=runtime_stat, stop=bad_stop, current=bad_current):
                with self.assertRaises(ValueError):
                    self.module.derive_window04_stop_candidate(candidate, history, runtime,
                        runtime_stat, pre04, bad_stop, bad_result,
                        dict(stable, device=99101), bad_current, 146)
        bad_history = dict(history, stop03_device=66399)
        with self.assertRaises(ValueError):
            self.module.derive_window04_stop_candidate(candidate, bad_history, runtime,
                dict(stable), pre04, stop, stop_result, pre05, current, 146)
        for field, value in (('device', 66399), ('path', '/tmp/replaced'),
                             ('realpath', '/tmp/replaced'), ('inode', 999)):
            mutated = dict(candidate, **{field: value})
            with self.subTest(mutated_historical_candidate=field):
                with self.assertRaises(ValueError):
                    self.module.derive_window04_stop_candidate(mutated, history, runtime,
                        dict(stable), pre04, stop, stop_result, pre05, current, 146)

    def test_stale_proof_and_wrong_window05_boot_are_rejected(self):
        now = self.module.dt.datetime.now(self.module.dt.timezone.utc)
        stale = (now - self.module.dt.timedelta(seconds=301)).isoformat()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            window_dir = root / 'case-window-05'
            window_dir.mkdir()
            receipt = root / 'proof.json'
            receipt.write_text(json.dumps({'schema': self.module.SCHEMA, 'run': self.module.RUN,
                                           'observed_utc': stale}))
            with self.assertRaisesRegex(ValueError, 'stale or future'):
                self.module.validate_continuity(root, window_dir, receipt, now=now)
            fresh = now.isoformat()
            receipt.write_text(json.dumps({'schema': self.module.SCHEMA, 'run': self.module.RUN,
                                           'observed_utc': fresh, 'host_boot_id': 'new-boot'}))
            win = {'schema': self.module.WINDOW_SCHEMA, 'run': self.module.RUN,
                   'window_id': 'case-window-06', 'instance_id': self.module.INSTANCE_ID,
                   'previous_host_boot_id': self.module.OLD_BOOT_ID, 'host_boot_id': 'new-boot',
                   'started_utc': (now - self.module.dt.timedelta(minutes=2)).isoformat(),
                   'preparation_cutoff_utc': (now + self.module.dt.timedelta(minutes=10)).isoformat(),
                   'deadline_utc': (now + self.module.dt.timedelta(minutes=60)).isoformat()}
            (window_dir / 'window.json').write_text(json.dumps(win))
            with self.assertRaisesRegex(ValueError, 'identity/current host boot'):
                self.module.validate_continuity(root, window_dir, receipt, now=now)
            win['window_id'] = self.module.WINDOW_ID
            win['host_boot_id'] = self.module.OLD_BOOT_ID
            receipt.write_text(json.dumps({'schema': self.module.SCHEMA, 'run': self.module.RUN,
                                           'observed_utc': fresh, 'host_boot_id': self.module.OLD_BOOT_ID}))
            (window_dir / 'window.json').write_text(json.dumps(win))
            with self.assertRaisesRegex(ValueError, 'identity/current host boot'):
                self.module.validate_continuity(root, window_dir, receipt, now=now)


if __name__ == '__main__':
    unittest.main()
