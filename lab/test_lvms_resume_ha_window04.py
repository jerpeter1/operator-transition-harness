import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).with_name('lvms-policy-run-20261116') / 'resume-ha-window04.py'
SPEC = importlib.util.spec_from_file_location('lvms_resume_ha_window04', SOURCE)
ha = importlib.util.module_from_spec(SPEC)
_prior_safe_storage = sys.modules.get('safe_storage')
_stub_safe_storage = types.ModuleType('safe_storage')
_stub_safe_storage.transform_retained_domain_xml = lambda *args, **kwargs: ''
sys.modules['safe_storage'] = _stub_safe_storage
try:
    SPEC.loader.exec_module(ha)
finally:
    if _prior_safe_storage is None:
        sys.modules.pop('safe_storage', None)
    else:
        sys.modules['safe_storage'] = _prior_safe_storage


class ResumeHAWindow04Tests(unittest.TestCase):
    def test_closed_window03_stop_and_raw_are_validated_from_pinned_sources(self):
        lab = SOURCE.parents[4] / 'lab'
        base = lab / 'private/lvms-full-20261116-policy1'
        closed = base / 'closed-window03-evidence/case-window-03'
        stop_raw = (closed / 'lvms-final-ha-stop-window03-v3-result.json').read_bytes()
        host_raw = (closed / 'final-ha-offline-host-raw.json').read_bytes()
        plan = json.loads((base / 'plan.json').read_bytes())
        stop, raw = json.loads(stop_raw), json.loads(host_raw)

        proof = ha.validate_stop_evidence(base, plan, stop, raw, stop_raw, host_raw)

        self.assertEqual(proof['stop_result_sha256'], ha.STOP_SHA256)
        self.assertEqual(proof['host_raw_sha256'], ha.HOST_RAW_SHA256)
        self.assertEqual(set(proof['domain_uuid']), set(ha.DOMAINS))
        self.assertTrue(raw['auto_stop_timer']['active'])
        self.assertEqual(raw['auto_stop_timer']['on_boot_interval_us'], 4 * 60 * 60 * 1_000_000)
        self.assertEqual(raw['auto_stop_timer']['target_service'], 'lab-autostop.service')
        self.assertEqual(len(stop['media_sha256']), 3)

    def test_offline_prior_stop_rejects_any_byte_change(self):
        lab = SOURCE.parents[4] / 'lab'
        base = lab / 'private/lvms-full-20261116-policy1'
        closed = base / 'closed-window03-evidence/case-window-03'
        stop_raw = (closed / 'lvms-final-ha-stop-window03-v3-result.json').read_bytes()
        host_raw = (closed / 'final-ha-offline-host-raw.json').read_bytes()
        plan = json.loads((base / 'plan.json').read_bytes())
        stop, raw = json.loads(stop_raw), json.loads(host_raw)
        with self.assertRaisesRegex(ValueError, 'pinned closed evidence'):
            ha.validate_stop_evidence(base, plan, stop, raw, stop_raw + b' ', host_raw)

    def test_device_number_rebind_requires_exact_filesystem_proof_and_preserves_ctime(self):
        path = '/pool/current/master-0.qcow2'
        prior = {path: {'path': path, 'realpath': path, 'inode': 9, 'size': 500,
                        'mode': 0o600, 'mtime_ns': 10, 'ctime_ns': 11,
                        'regular_file': True, 'symlink': False, 'device': 100}}
        current = json.loads(json.dumps(prior))
        current[path]['device'] = 101
        with self.assertRaisesRegex(ValueError, 'device-number change'):
            ha.validate_device_rebinds(prior, current, '/pool/current', True, [])
        mapped = [{'mountpoint': '/pool/current', 'volume_id': 'vol-test',
                   'filesystem_uuid': 'uuid-test'}]
        self.assertEqual(ha.validate_device_rebinds(prior, current, '/pool/current', True, mapped),
                         [path])
        current[path]['ctime_ns'] += 1
        with self.assertRaisesRegex(ValueError, 'Stable retained-file metadata changed'):
            ha.validate_device_rebinds(prior, current, '/pool/current', True, mapped)

    def test_connectivity_normalizes_raw_permanent_firewall_stdout(self):
        with patch.object(ha.resume, 'restore_network', return_value={'rules': []}) as restore:
            self.assertEqual(ha.restore_initial_connectivity({'run': 'x'}, 600, 'rule-a\n'),
                             {'rules': []})
        restore.assert_called_once_with({'run': 'x'}, 600, 'rule-a')

    def test_source_is_scoped_to_case_window04_and_previous_stopped_boot(self):
        source = SOURCE.read_text()
        self.assertIn("window.get('window_id') == 'case-window-04'", source)
        self.assertIn("window_path == base / 'case-window-04' / 'window.json'", source)
        self.assertIn("OLD_BOOT_ID = 'cc30f599-3708-4a4d-86c7-8ccf9aca245d'", source)
        self.assertIn('cutoff == start + dt.timedelta(minutes=30)', source)
        self.assertIn('deadline == start + dt.timedelta(minutes=45)', source)
        self.assertNotIn('boot-v1-prestart-refusal-migration', source)


if __name__ == '__main__':
    unittest.main()
