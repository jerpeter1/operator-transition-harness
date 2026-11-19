"""Offline Window04→05→06 cleanup bridge checks on closed evidence."""
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LAB = ROOT / 'repos/transition-readiness/lab'
EVIDENCE = ROOT / 'lab/private/lvms-full-20261116-policy1/closed-window05-combined'
W4 = EVIDENCE / 'case-window-04'
W5 = EVIDENCE / 'case-window-05'
V3 = EVIDENCE / 'case-negative-window03-v3'
SOURCE = LAB / 'lvms03_cleanup_successor_window06.py'


def load_module():
    spec = importlib.util.spec_from_file_location('cleanup_window06_under_test', SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Window06BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load_module()
        sys.path.insert(0, str(LAB))
        import lvms03_supplemental_offline
        sys.path.insert(0, str(V3))
        manifest = json.loads((V3 / 'source-manifest.json').read_text())
        for name in manifest['files_sha256']:
            sys.modules.pop(Path(name).stem, None)
        cls.original = lvms03_supplemental_offline.load_original(V3)
        cls.plan = json.loads((EVIDENCE / 'plan.json').read_text())
        cls.intent = json.loads((EVIDENCE / 'lvms03-start-intent.json').read_text())

    @classmethod
    def tearDownClass(cls):
        while str(V3) in sys.path:
            sys.path.remove(str(V3))
        while str(LAB) in sys.path:
            sys.path.remove(str(LAB))

    def call_w5(self, base):
        return self.module.validate_window05_bridge(base, self.plan, self.intent, self.original)

    def fixture(self, root):
        """Copy required closed inputs; mutations in tests never touch the archive."""
        w5 = root / 'case-window-05'
        w5.mkdir()
        names = ('cleanup-ha-live-check-20261117T054610342002Z.json',
                 'cleanup-ha-live-check-20261117T054610342002Z-raw.json', 'window.json',
                 'ha-resume-boot-result.json', 'ha-resume-boot-prestart-capture.json',
                 'lvms-final-ha-stop-window05-v3-result.json', 'final-ha-offline-host-raw-v3.json',
                 'identity-stability-qualified-summary.json', 'cleanup05-no-mutation-closure.json',
                 'source-review.json', 'cloud-binding.json')
        for name in names:
            shutil.copy2(W5 / name, w5 / name)
        shutil.copytree(W5 / 'cleanup05-held-final-readonly', w5 / 'cleanup05-held-final-readonly')
        shutil.copytree(W5 / 'cleanup05-execution', w5 / 'cleanup05-execution')
        shutil.copytree(W5 / 'qualified-identity-stability-20261117T053443643688Z',
                        w5 / 'qualified-identity-stability-20261117T053443643688Z')
        for dirname in ('ha-source-v1', 'cleanup-source-v1'):
            target = w5 / dirname
            target.mkdir()
            for path in (W5 / dirname).iterdir():
                if path.is_file():
                    shutil.copy2(path, target / path.name)
        for name in ('lvms03-window05-outcome.json', 'lvms-window04-offline-host-raw-v3.json'):
            shutil.copy2(EVIDENCE / name, root / name)
        for name in ('plan.json', 'lvms03-start-intent.json',
                     'added-master-1-admitted.json', 'added-master-2-admitted.json'):
            shutil.copy2(EVIDENCE / name, root / name)
        for idx in (1, 2):
            admission = json.loads((root / f'added-master-{idx}-admitted.json').read_text())
            shutil.copy2(EVIDENCE / admission['device_receipt_filename'],
                         root / admission['device_receipt_filename'])

    def test_actual_window04_and_window05_bridges_pass(self):
        bridge04 = self.module.validate_window04_bridge(EVIDENCE, self.plan, self.intent, self.original)
        bridge05 = self.call_w5(EVIDENCE)
        self.assertEqual(bridge04['runtime_sha256'], self.module.WINDOW04_RUNTIME_SHA256)
        self.assertEqual(bridge05['runtime_sha256'], self.module.WINDOW05_RUNTIME_RECEIPT_SHA256)
        self.assertFalse(bridge05['window05_data_reread'])
        self.assertEqual(bridge05['node_bindings']['master-2']['data_inode'], 146)

    def test_actual_mint_bridge_output_matches_consumer_filenames_hashes_and_scopes(self):
        helper_path = ROOT / 'lab/private/lvms-full-20261116-policy1/cleanup06_bridge_inputs.py'
        spec = importlib.util.spec_from_file_location('cleanup06_bridge_input_producer', helper_path)
        producer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(producer)
        bindings = producer.historical_bridge_bindings(EVIDENCE)
        self.assertEqual(bindings['window04_runtime_receipt_sha256'], self.module.WINDOW04_RUNTIME_SHA256)
        self.assertEqual(bindings['window04_stop_result_sha256'], self.module.STOP04_RESULT_SHA256)
        self.assertEqual(bindings['window04_stop_raw_sha256'], self.module.STOP04_RAW_SHA256)
        self.assertEqual(bindings['window05_runtime_receipt_sha256'], self.module.WINDOW05_RUNTIME_RECEIPT_SHA256)
        self.assertEqual(bindings['window05_stop_result_sha256'], self.module.WINDOW05_STOP_RESULT_SHA256)
        self.assertEqual(bindings['window05_stop_raw_sha256'], self.module.WINDOW05_STOP_RAW_SHA256)
        self.assertEqual(bindings['window05_runtime_raw_sha256'], self.module.WINDOW05_RUNTIME_RAW_SHA256)
        self.assertEqual(bindings['window05_primary_blocked_result_sha256'],
                         self.module.WINDOW05_BLOCKED_RESULT_SHA256)
        self.assertEqual(bindings['window05_outcome_sha256'], self.module.WINDOW05_OUTCOME_SHA256)
        self.assertEqual(bindings['window05_identity_summary_sha256'], self.module.WINDOW05_IDENTITY_SUMMARY_SHA256)
        self.assertEqual(bindings['window05_no_mutation_closure_sha256'],
                         self.module.WINDOW05_NO_MUTATION_CLOSURE_SHA256)
        self.assertEqual(bindings['window05_held_runtime_summary_sha256'], self.module.WINDOW05_HELD_SUMMARY_SHA256)
        self.assertEqual(bindings['window05_held_runtime_summary_filename'], self.module.WINDOW05_HELD_SUMMARY_NAME)
        for filename_field, scope in self.module.RECEIPT_FIELDS.items():
            if not filename_field.startswith(('window04_', 'window05_')):
                continue
            self.assertIn(filename_field, bindings)
            parent = EVIDENCE
            if scope == 'window04':
                parent = EVIDENCE / 'case-window-04'
            elif scope == 'window05':
                parent = EVIDENCE / 'case-window-05'
            filename = bindings[filename_field]
            digest_field = filename_field.removesuffix('_filename') + '_sha256'
            self.assertEqual(bindings[digest_field], self.module.sha((parent / filename).read_bytes()))

    def test_actual_window05_bridge_rejects_tampered_file_facts_and_markers(self):
        mutations = (
            ('window.json', lambda x: x.update(host_boot_id='wrong-boot')),
            ('ha-resume-boot-result.json', lambda x: x.update(completed_utc='2000-01-01T00:00:00Z')),
            ('final-ha-offline-host-raw-v3.json', lambda x: x['pool_mount'].update(uuid='wrong-xfs')),
            ('final-ha-offline-host-raw-v3.json', lambda x: x['backing_file_metadata']['/var/lib/libvirt/images/lvms-full-20261116-policy1/master-2-lvms-data.qcow2'].update(inode=999)),
            ('final-ha-offline-host-raw-v3.json', lambda x: x['backing_file_metadata']['/var/lib/libvirt/images/lvms-full-20261116-policy1/master-2-lvms-data.qcow2'].update(mode=0)),
            ('final-ha-offline-host-raw-v3.json', lambda x: x['backing_file_metadata']['/var/lib/libvirt/images/lvms-full-20261116-policy1/master-2-lvms-data.qcow2'].update(regular_file=False)),
            ('final-ha-offline-host-raw-v3.json', lambda x: x['backing_file_metadata']['/var/lib/libvirt/images/lvms-full-20261116-policy1/master-2-lvms-data.qcow2'].update(symlink=True)),
            ('cleanup05-no-mutation-closure.json', lambda x: x.update(data_contents_reread_in_window05=True)),
        )
        for filename, mutation in mutations:
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.fixture(root)
                path = root / 'case-window-05' / filename
                content = json.loads(path.read_text())
                mutation(content)
                path.write_text(json.dumps(content))
                with self.assertRaises(ValueError):
                    self.call_w5(root)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root)
            (root / 'case-window-05' / 'final-ha-offline-host-raw-v3.json').unlink()
            with self.assertRaises(ValueError):
                self.call_w5(root)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root)
            (root / 'case-window-05' / 'cleanup05-readers-apply-intent.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'mutation marker'):
                self.call_w5(root)

    def test_window05_to_06_candidate_translation_allows_only_device_change(self):
        path = '/var/lib/libvirt/images/lvms-full-20261116-policy1/master-2-lvms-data.qcow2'
        admission = json.loads((EVIDENCE / 'added-master-2-admitted.json').read_text())
        receipt = json.loads((EVIDENCE / admission['device_receipt_filename']).read_text())
        frozen_candidate = dict(receipt['host']['candidate'])
        candidate = dict(frozen_candidate, device=66306, mode=384)
        runtime = json.loads((W5 / 'cleanup-ha-live-check-20261117T054610342002Z.json').read_text())
        raw = json.loads((W5 / runtime['raw_filename']).read_text())
        prestart = json.loads((W5 / 'ha-resume-boot-prestart-capture.json').read_text())
        stop = json.loads((W5 / 'lvms-final-ha-stop-window05-v3-result.json').read_text())
        stop_raw = json.loads((W5 / 'final-ha-offline-host-raw-v3.json').read_text())
        pre05 = prestart['host_capture']['backing_file_metadata'][path]
        stop_meta = stop_raw['backing_file_metadata'][path]
        stop_result_meta = stop['final_backing_file_metadata'][path]
        runtime_stat = next(row for row in raw['host']['stat'] if row['path'] == path)
        runtime_rebind = runtime['preboot_device_rebinds']['2']
        pre06 = dict(pre05, device=99101)
        current = dict(pre05, device=99101)
        history = {'original_device': 66308, 'window03_device': 66306,
                   'stop03_device': 66306, 'window04_device': 66306}
        translated, binding = self.module.derive_window05_stop_candidate(
            candidate, history, runtime_rebind, runtime_stat, pre05, stop_meta,
            stop_result_meta, pre06, current, 146)
        self.assertEqual(translated['device'], 66306)
        self.assertEqual(frozen_candidate['device'], 66308)
        self.assertEqual(binding['window06_device'], 99101)
        self.assertFalse(binding['cross_window05_to_06_st_dev_equal_required'])
        bad_candidates = [dict(candidate, **{field: value}) for field, value in (
            ('device', 77), ('inode', 999), ('path', '/tmp/replaced'),
            ('realpath', '/tmp/replaced'))]
        for bad in bad_candidates:
            with self.assertRaises(ValueError):
                self.module.derive_window05_stop_candidate(bad, history, runtime_rebind,
                    runtime_stat, pre05, stop_meta, stop_result_meta, pre06, current, 146)
        for changed in ('mode', 'inode', 'regular_file', 'symlink', 'device'):
            bad_stop = dict(stop_meta)
            bad_stop[changed] = {'mode': 0, 'inode': 999, 'regular_file': False,
                                 'symlink': True, 'device': 7}[changed]
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.module.derive_window05_stop_candidate(candidate, history, runtime_rebind,
                    runtime_stat, pre05, bad_stop, stop_result_meta, pre06, current, 146)
        with self.assertRaises(ValueError):
            self.module.derive_window05_stop_candidate(candidate, history, runtime_rebind,
                runtime_stat, pre05, stop_meta, stop_result_meta, dict(pre06, inode=999),
                current, 146)

    def test_original_to_window06_candidate_chain_uses_each_epoch_capture(self):
        m, base, idx = self.module, EVIDENCE, 2
        supp = json.loads((base / 'lvms03-supplemental-offline-followup-v1.json').read_text())
        raw_name = next(name for name in supp['input_sha256'] if name.startswith('lvms03-case-raw-'))
        raw = json.loads((base / raw_name).read_text())
        admission_path = base / f'added-master-{idx}-admitted.json'
        admission = json.loads(admission_path.read_text())
        receipt_path = base / admission['device_receipt_filename']
        receipt = json.loads(receipt_path.read_text())
        original_candidate = receipt['host']['candidate']
        w3 = base / 'case-window-03'
        win3_path = w3 / 'window.json'
        win3 = json.loads(win3_path.read_text())
        prior_path = base / win3['prior_host_raw_filename']
        prior = json.loads(prior_path.read_text())
        pre3_path = w3 / 'ha-resume-boot-v2-prestart-capture.json'
        pre3 = json.loads(pre3_path.read_text())
        boot3_path = w3 / 'ha-resume-boot-v2-result.json'
        boot3 = json.loads(boot3_path.read_text())
        intent3 = (w3 / 'ha-resume-boot-v2-intent.json').read_bytes()
        stop3_raw = json.loads((base / 'lvms-window03-offline-host-raw.json').read_text())
        stop3_result = json.loads((base / 'lvms-window03-stop-v3-result.json').read_text())
        path = original_candidate['path']
        pre4 = json.loads((W4 / 'ha-resume-boot-prestart-capture.json').read_text())
        hist_candidate = raw['guest_after']['host_candidate']
        candidate, hist = m.derive_window03_stop_candidate(original_candidate,
            raw['guest_after'], m._file_sha(receipt_path), m._file_sha(admission_path),
            win3, m._file_sha(win3_path), prior, m._file_sha(prior_path), pre3,
            m._file_sha(pre3_path), boot3, m._file_sha(boot3_path), intent3,
            hist_candidate, stop3_raw['backing_file_metadata'][path],
            stop3_result['final_backing_file_metadata'][path],
            pre4['host_capture']['backing_file_metadata'][path], self.plan['pool_root'], idx)
        runtime4 = json.loads((W4 / 'cleanup-ha-live-check-20261117T043828942756Z.json').read_text())
        runtime4_raw = json.loads((W4 / runtime4['raw_filename']).read_text())
        stop4 = json.loads((W4 / 'lvms-final-ha-stop-window04-v3-result.json').read_text())
        stop4_raw = json.loads((W4 / 'final-ha-offline-host-raw-v3.json').read_text())
        pre4_meta = pre4['host_capture']['backing_file_metadata'][path]
        candidate, epoch4 = m.derive_window04_stop_candidate(candidate,
            hist, runtime4['preboot_device_rebinds']['2'],
            next(row for row in runtime4_raw['host']['stat'] if row['path'] == path),
            pre4_meta, stop4_raw['backing_file_metadata'][path],
            stop4['final_backing_file_metadata'][path], pre4_meta, pre4_meta,
            original_candidate['inode'])
        runtime5 = json.loads((W5 / 'cleanup-ha-live-check-20261117T054610342002Z.json').read_text())
        runtime5_raw = json.loads((W5 / runtime5['raw_filename']).read_text())
        pre5 = json.loads((W5 / 'ha-resume-boot-prestart-capture.json').read_text())
        stop5 = json.loads((W5 / 'lvms-final-ha-stop-window05-v3-result.json').read_text())
        stop5_raw = json.loads((W5 / 'final-ha-offline-host-raw-v3.json').read_text())
        pre5_meta = pre5['host_capture']['backing_file_metadata'][path]
        history = {**hist, **epoch4}
        pre6_meta = dict(pre5_meta, device=99101)
        translated, epoch5 = m.derive_window05_stop_candidate(candidate, history,
            runtime5['preboot_device_rebinds']['2'],
            next(row for row in runtime5_raw['host']['stat'] if row['path'] == path),
            pre5_meta, stop5_raw['backing_file_metadata'][path],
            stop5['final_backing_file_metadata'][path], pre6_meta,
            dict(pre6_meta), original_candidate['inode'])
        self.assertEqual([hist['original_device'], epoch4['window04_device'],
                          epoch5['window05_device']], [66308, 66306, 66306])
        self.assertEqual(translated['inode'], original_candidate['inode'])
        self.assertEqual(epoch5['window06_device'], 99101)

    def test_window06_stale_proof_and_wrong_epoch_are_rejected(self):
        now = self.module.dt.datetime.now(self.module.dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            window_dir = root / 'case-window-06'
            window_dir.mkdir()
            proof = root / 'continuity.json'
            proof.write_text(json.dumps({'schema': self.module.SCHEMA, 'run': self.module.RUN,
                                         'observed_utc': (now - self.module.dt.timedelta(seconds=301)).isoformat()}))
            with self.assertRaisesRegex(ValueError, 'stale or future'):
                self.module.validate_continuity(root, window_dir, proof, now=now)
            window = {'schema': self.module.WINDOW_SCHEMA, 'run': self.module.RUN,
                      'window_id': 'case-window-06', 'instance_id': self.module.INSTANCE_ID,
                      'previous_host_boot_id': self.module.OLD_BOOT_ID,
                      'host_boot_id': self.module.OLD_BOOT_ID,
                      'started_utc': (now - self.module.dt.timedelta(minutes=2)).isoformat(),
                      'preparation_cutoff_utc': (now + self.module.dt.timedelta(minutes=10)).isoformat(),
                      'deadline_utc': (now + self.module.dt.timedelta(minutes=60)).isoformat()}
            (window_dir / 'window.json').write_text(json.dumps(window))
            proof.write_text(json.dumps({'schema': self.module.SCHEMA, 'run': self.module.RUN,
                                         'observed_utc': now.isoformat(), 'host_boot_id': self.module.OLD_BOOT_ID}))
            with self.assertRaisesRegex(ValueError, 'identity/current host boot'):
                self.module.validate_continuity(root, window_dir, proof, now=now)


if __name__ == '__main__':
    unittest.main()
