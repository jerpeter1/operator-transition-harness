"""Focused offline tests for corrected Window08 bindings (no live execution).

Verifies:
- prior stop/raw must be actual Window07 files at closed-window07-combined/...
- GUEST_EPOCH 27e2..., PREVIOUS_HOST 1ee..., Window08 host 77fed...
- validate_stop_evidence expects schema lvms-final-ha-stop-window07-v3-result-v1
- validate_closed_history consumes unqualified epoch07 adapter + growth receipt host binding
- real controllers are not skeletons and adapt case-window-08 + 300-GiB gate
- source manifest + staging path exist
"""
import hashlib, json, pathlib, re, unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
LAB = REPO / 'lab'
WINDOW08 = REPO / 'lab/lvms-policy-run-20261116'
STAGE = WINDOW08 / 'window08-source-stage'

GUEST = '27e2a924-96e9-4f65-8533-868248e731ad'
PREVIOUS = '1ee01b00-bae0-447d-92fb-f916ba41cfb1'
GROWTH_HOST = '77fed472-6960-4d3e-bd76-5a92c579cd22'
STOP_PATH = 'closed-window07-combined/case-window-07/lvms-final-ha-stop-window07-v3-result.json'
RAW_PATH = 'closed-window07-combined/case-window-07/final-ha-offline-host-raw-v3.json'
STOP_SHA = '066e9226dd8b7fc721d5f37aed8c77338e8c91c79e37093783f2296c9ada2065'
RAW_SHA = '49e44c39e7bbc4fc387f38dd9a593b00214be108338ba066916e19c4617a43f7'

class CorrectedBindingsTest(unittest.TestCase):
    def test_prior_stop_raw_paths(self):
        for fname in ['resume-ha-window08.py','park-final-ha-window08-v3.py']:
            text = (WINDOW08 / fname).read_text()
            self.assertIn(STOP_PATH, text, f"{fname} must reference actual Window07 stop at {STOP_PATH}")
            self.assertIn(RAW_PATH, text, f"{fname} must reference actual raw at {RAW_PATH}")
            self.assertNotIn('lvms-window07-stop-v3-result.json', text)
            self.assertNotIn('lvms-window07-offline-host-raw.json', text)
        # start also
        start = (WINDOW08 / 'start-cleanup-window08.py').read_text()
        self.assertIn('closed-window07-combined', start)
        self.assertIn('case-window-07/lvms-final-ha-stop-window07-v3-result.json', start)

    def test_boot_ids(self):
        for fname in ['resume-ha-window08.py','park-final-ha-window08-v3.py']:
            t = (WINDOW08 / fname).read_text()
            self.assertIn(f"GUEST_EPOCH_BOOT_ID = '{GUEST}'", t)
            self.assertIn(f"PREVIOUS_HOST_BOOT_ID = '{PREVIOUS}'", t)
            self.assertIn(f"WINDOW08_HOST_BOOT_ID = '{GROWTH_HOST}'", t)
            # growth receipt binds to current Window08 boot, not separate previous
            self.assertIn("Growth receipt host_boot_id must bind to the previous growth host boot", t)
            self.assertIn("receipt.get('host_boot_id') == PREVIOUS_HOST_BOOT_ID", t)

    def test_validate_stop_evidence_schema(self):
        for fname in ['resume-ha-window08.py']:
            t = (WINDOW08 / fname).read_text()
            self.assertIn("stop.get('schema') in ('lvms-final-ha-stop-window07-v3-result-v1',", t)
            self.assertNotIn('lvms-final-ha-stop-window06-v3-result-v1', t)

    def test_validate_closed_history_consumes_epoch07_and_growth(self):
        for fname in ['resume-ha-window08.py','park-final-ha-window08-v3.py']:
            t = (WINDOW08 / fname).read_text()
            self.assertIn('validate_window08_closed_history', t)
            self.assertIn('lvms_closed_unqualified_epoch07', t)
            self.assertIn('validate_closed_unqualified_epoch07', t)
            # Must not end at Window06 shortcut only
            self.assertNotIn('case-window-06', t.split('validate_window08_closed_history')[0][-2000:] if 'validate_window08_closed_history' in t else '')

    def test_real_controllers_not_skeletons(self):
        for fname in ['start-cleanup-window08.py','finalize-cleanup-window08.py','run-cleanup08-stages.py','monitor-cleanup08.py','park-cleanup08.py','collect-window08-evidence.py','stop-window08-cloud.py']:
            t = (WINDOW08 / fname).read_text()
            self.assertNotIn('offline skeleton guard', t, f"{fname} still skeleton")
            self.assertNotIn('RuntimeError(\'Window08 offline skeleton', t)
            self.assertIn('case-window-08', t)
            # Should contain real Window07-derived logic markers
            self.assertTrue('m.aws' in t or 'remote.python' in t or 'subprocess' in t or 'BASE' in t or 'window.json' in t or 'tarfile' in t, f"{fname} lacks real controller logic")

    def test_source_manifest_and_staging(self):
        self.assertTrue((STAGE / 'ha-source-v1/source-manifest.json').is_file())
        self.assertTrue((STAGE / 'cleanup-source-v1/source-manifest.json').is_file())
        self.assertTrue((WINDOW08 / 'window08-source-delivery.json').is_file())
        ha = json.loads((STAGE / 'ha-source-v1/source-manifest.json').read_bytes())
        self.assertIn('resume-ha-window08.py', ha['files_sha256'])
        self.assertIn('park-final-ha-window08-v3.py', ha['files_sha256'])
        self.assertIn('lvms_retained_pool_geometry_window08.py', ha['files_sha256'])
        delivery = json.loads((WINDOW08 / 'window08-source-delivery.json').read_bytes())
        self.assertEqual(delivery['ha_source_manifest_sha256'], hashlib.sha256((STAGE / 'ha-source-v1/source-manifest.json').read_bytes()).hexdigest())

    def test_geometry_gate_host_binding(self):
        geo = (LAB / 'lvms_retained_pool_geometry_window08.py').read_text()
        self.assertIn(f"receipt.get('host_boot_id', '{PREVIOUS}') == '{PREVIOUS}'", geo)

    def test_syntax_and_imports(self):
        import py_compile, importlib.util
        for fname in ['lvms_retained_pool_geometry_window08.py','lvms03_cleanup_successor_window08.py']:
            py_compile.compile(str(LAB / fname), doraise=True)
        for fname in ['resume-ha-window08.py','park-final-ha-window08-v3.py','start-cleanup-window08.py','finalize-cleanup-window08.py','run-cleanup08-stages.py','monitor-cleanup08.py','collect-window08-evidence.py','stop-window08-cloud.py','park-cleanup08.py']:
            py_compile.compile(str(WINDOW08 / fname), doraise=True)
        # import check for geometry (no live deps)
        import sys
        sys.path.insert(0, str(LAB))
        import lvms_retained_pool_geometry_window08
        self.assertTrue(hasattr(lvms_retained_pool_geometry_window08, 'validate_retained_pool_geometry_window08'))
        sys.path.pop(0)

    def test_frozen_window0307_unchanged(self):
        # Spot check frozen SHAs still intact
        self.assertEqual(hashlib.sha256((LAB / 'lvms_retained_pool_geometry.py').read_bytes()).hexdigest(), '253a12d4da08d1b4209d8f5cbe23a2187aee68bdfdd1c1492cc4aed7593f2344')
        self.assertEqual(hashlib.sha256((LAB / 'fresh-retained-run/safe_storage.py').read_bytes()).hexdigest(), '4336237cc1edec46e1b9fef7d1dcce1eed530b3678e20c0f1d1b9363f9de733d')

if __name__ == '__main__':
    unittest.main()
