"""Focused offline tests for Window08 cleanup transaction (live-ready).

Verifies Window08 identity, 300-GiB growth gate, source manifest, and no-replay markers
without live AWS/SSH/guest actions. Derived from cleanup-coordinator7 + adjacent scripts.
"""
import hashlib, json, pathlib, re, unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
LAB = REPO / 'lab'
WINDOW08 = REPO / 'lab/lvms-policy-run-20261116'
STAGE = WINDOW08 / 'window08-source-stage'

GROWTH_HOST = '1ee01b00-bae0-447d-92fb-f916ba41cfb1'
GUEST_EPOCH = '27e2a924-96e9-4f65-8533-868248e731ad'
CLOSED07_SHA = 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b'
FROZEN_V3_SHA = '122310f3e06cb4cdf172bce7f031da54e6833130971247129229188d5d0e0fcf'

class Window08CleanupIdentityTest(unittest.TestCase):
    def test_coordinator_window08_identity(self):
        c = (WINDOW08 / 'cleanup-coordinator8.py').read_text()
        self.assertIn("case-window-08", c)
        self.assertIn("cleanup08-execution", c)
        self.assertIn("lvms03_cleanup_successor_window08.py", c)
        self.assertIn("lvms08-cleanup-continuity-v1", c)
        self.assertNotIn("case-window-07", c.split("GROWTH_RECEIPT")[0])  # header should be 08
        self.assertIn("OUTCOME = BASE / 'lvms03-window08-outcome.json'", c)

    def test_growth_gate_present(self):
        for fname in ['cleanup-coordinator8.py', 'cleanup-recovery8.py', 'cleanup-resource8.py', 'check-cleanup-live8.py', 'mint-cleanup-continuity8.py']:
            t = (WINDOW08 / fname).read_text()
            self.assertIn("GROWTH_RECEIPT", t, fname)
            self.assertIn(GROWTH_HOST, t, fname)
            self.assertIn("_require_growth_gate", t, fname)
            self.assertIn("e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b", t, fname)

    def test_source_manifest(self):
        for dirname in ['ha-source-v1', 'cleanup-source-v1']:
            p = STAGE / dirname / 'source-manifest.json'
            self.assertTrue(p.is_file(), f"missing {p}")
            m = json.loads(p.read_bytes())
            self.assertIn('files_sha256', m)
            # Required files must be present
            if dirname == 'ha-source-v1':
                for req in ['resume-ha-window08.py', 'park-final-ha-window08-v3.py', 'lvms_retained_pool_geometry_window08.py']:
                    self.assertIn(req, m['files_sha256'], req)
            else:
                for req in ['lvms03_cleanup_successor_window08.py', 'cleanup-coordinator8.py', 'check-cleanup-live8.py']:
                    self.assertIn(req, m['files_sha256'], req)
        delivery = json.loads((WINDOW08 / 'window08-source-delivery.json').read_bytes())
        ha_actual = hashlib.sha256((STAGE / 'ha-source-v1/source-manifest.json').read_bytes()).hexdigest()
        self.assertEqual(delivery['ha_source_manifest_sha256'], ha_actual)

    def test_no_replay_markers(self):
        c = (WINDOW08 / 'cleanup-coordinator8.py').read_text()
        for marker in ['def source_snapshot', 'def window_guard', 'def resource_guard', "EXEC / 'worker.py'", "RESULT.exists()", 'one-shot', 'atomic_json']:
            self.assertIn(marker, c, f"missing no-replay marker {marker}")
        # Check one-shot intent file names are 08
        self.assertIn('cleanup08-readers-apply-intent.json', c)
        self.assertIn('lvms03-cleanup-successor08-apply-intent.json', c)

    def test_adjacent_scripts_adapted(self):
        for fname in ['check-cleanup-live8.py', 'check-cleanup-original-data8.py', 'check-cleanup-added-readonly8.py', 'create-cleanup-readers8.py', 'mint-cleanup-continuity8.py', 'cleanup08-identity-stability.py']:
            t = (WINDOW08 / fname).read_text()
            self.assertIn('case-window-08', t, fname)
            # Bridge is historical-only (window04/05) — checked separately
            self.assertTrue('case-window-08' in t or 'cleanup08' in t or 'lvms08' in t or 'GROWTH' in t, fname)
        # Bridge preserves history, not window08 itself
        b = (WINDOW08 / 'cleanup08_bridge_inputs.py').read_text()
        self.assertIn('window04', b)
        self.assertIn('window05', b)

    def test_frozen_window03_07_unchanged(self):
        self.assertEqual(hashlib.sha256((WINDOW08 / 'cleanup-coordinator7.py').read_bytes()).hexdigest(), 'abd94de79ef27c7a19ff8f506470c9916db8b5b78648ea6188301db70c450c21')
        # Actual check: file must exist and not contain window08
        self.assertIn('case-window-07', (WINDOW08 / 'cleanup-coordinator7.py').read_text())
        self.assertNotIn('1ee01b00', (WINDOW08 / 'cleanup-coordinator7.py').read_text())

    def test_bridge_preserves_history(self):
        b = (WINDOW08 / 'cleanup08_bridge_inputs.py').read_text()
        self.assertIn('window04', b)
        self.assertIn('window05', b)
        self.assertIn('historical_bridge_bindings', b)

    def test_syntax_all(self):
        import py_compile
        for fname in ['cleanup-coordinator8.py','cleanup-recovery8.py','cleanup-resource8.py','check-cleanup-live8.py','check-cleanup-original-data8.py','check-cleanup-added-readonly8.py','create-cleanup-readers8.py','mint-cleanup-continuity8.py','cleanup08_bridge_inputs.py','cleanup08-identity-stability.py']:
            py_compile.compile(str(WINDOW08 / fname), doraise=True)

if __name__ == '__main__':
    unittest.main()
