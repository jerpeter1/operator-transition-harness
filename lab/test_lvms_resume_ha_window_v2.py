import importlib.util
import json
from pathlib import Path
import tempfile
import sys
import types
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).with_name('lvms-policy-run-20261116') / 'resume-ha-window-v2.py'
SPEC = importlib.util.spec_from_file_location('lvms_resume_ha_window', SOURCE)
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


class ResumeHAV2WindowTests(unittest.TestCase):
    def test_connectivity_compares_same_stdout_convention(self):
        with patch.object(ha.resume, 'restore_network', return_value={'ok': True}) as network:
            self.assertEqual(ha.restore_initial_connectivity({'run':'x'}, 600, 'reject\n'), {'ok': True})
            network.assert_called_once_with({'run':'x'}, 600, 'reject')

    def test_predecessor_pin_changes_only_controller(self):
        ctx={'source_sha256':{'resume-ha-window-v2.py':'new','dependency.py':'same'}}
        expected=ha.predecessor_mount_sources(ctx)
        self.assertEqual(expected['dependency.py'],'same')
        self.assertNotIn('resume-ha-window-v2.py',expected)
        self.assertEqual(expected['resume-ha-window.py'],'30f1b32d342954831b10edc2308c3d49569b06c542f30bf90729fa5d173367b9')

    def test_actual_prior_start_blocks_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            ctx={'window_path':root/'window.json','source_sha256':{'resume-ha-window-v2.py':'new'}}
            (root/'ha-resume-boot-intent.json').write_text(json.dumps({'one_shot':True,'source_sha256':ha.predecessor_mount_sources(ctx)}))
            (root/'ha-resume-booted-gobase_master_0.json').write_text('{}')
            with self.assertRaisesRegex(ValueError,'progressed beyond'):
                ha.validate_preboot_refusal(ctx)
