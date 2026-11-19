"""Regression for the Window06 continuity hash keys at the live guard boundary."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

LAB = Path(__file__).resolve().parent
V1 = LAB / 'lvms03_cleanup_successor_window06.py'
V2 = LAB / 'lvms03_cleanup_successor_window06_v2.py'


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    module.__file__ = str(path)
    # Compile the current source directly so a same-second stale pyc cannot
    # make the frozen-v1 comparison accidentally execute another revision.
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


class ReachedPlatformCheck(Exception):
    pass


class PlatformReceiptHashContractTests(unittest.TestCase):
    def run_to_platform_binding(self, module):
        """Run _read_current through its actual platform hash comparison.

        Only surrounding I/O/preconditions are stubbed. The proof hash map uses
        the real validate_continuity contract: receipt filename fields are its
        keys, as established by the implementation's RECEIPT_FIELDS loop.
        """
        with tempfile.TemporaryDirectory() as td:
            stop = Path(td) / 'stop.json'
            raw = Path(td) / 'raw.json'
            stop.write_text('{}')
            raw.write_text('{}')
            proof = {
                'proof_sha256': 'proof-digest',
                'window': {'deadline_utc': '2999-01-01T00:00:00Z'},
                'hashes': {'platform_receipt_filename': 'platform-digest'},
                'runtime': {},
            }
            bridge04, bridge05 = {'w04': 1}, {'w05': 1}

            class Park:
                def capture_timer(self, now, required_remaining):
                    return {'active': True, 'unit_sha256': 'unit',
                            'on_boot_interval_us': 4 * 60 * 60 * 1_000_000,
                            'target_service': 'lab-autostop.service',
                            'projected_wall_deadline_utc': '3000-01-01T00:00:00Z'}

                def read_json(self, path, label):
                    if 'start-intent' in str(path):
                        return {'primary': {'filename': 'archive.json'}}
                    if 'stop result' in label.lower():
                        return {'schema': 'lvms-final-ha-stop-window05-v3-result-v1',
                                'auto_stop_timer_unchanged': True}
                    return {'auto_stop_timer': {'unit_sha256': 'unit'}}

            class Original:
                park = Park()

                def prerequisite_gate(self, *args):
                    return {'platform': {'receipt_sha256': 'platform-digest'}}

                def verify_original_binding(self, *args):
                    return None

                def verify_lvms01_audit_binding(self, *args):
                    return None

                def current_cluster_node(self, *args):
                    raise ReachedPlatformCheck()

            original = Original()
            ctx = {
                'original': original, 'base': Path(td), 'plan': {}, 'index': 2,
                'continuity': proof, 'own_source_dir': Path(td), 'own_source': {'m': 1},
                'window_dir': Path(td), 'continuity_path': Path(td) / 'continuity.json',
                'intent': {}, 'raw': {'cluster_after': {'spec': {'storage': {'deviceClasses': [{}]}}}},
                'source_dir': Path(td), 'frozen_source': {'files_sha256': {}},
                'frozen_v5_dir': Path(td), 'frozen_v5': {'files_sha256': {}},
                'window04_bridge': bridge04, 'window05_bridge': bridge05,
            }

            def direct_file(_directory, name, _label):
                return stop if 'result' in name else raw

            def file_sha(path):
                return module.WINDOW05_STOP_RESULT_SHA256 if Path(path) == stop else module.WINDOW05_STOP_RAW_SHA256

            with mock.patch.object(module, 'validate_own_source_manifest', return_value=ctx['own_source']), \
                 mock.patch.object(module, 'validate_continuity', return_value=proof), \
                 mock.patch.object(module, 'validate_window04_bridge', return_value=bridge04), \
                 mock.patch.object(module, 'validate_window05_bridge', return_value=bridge05), \
                 mock.patch.object(module, 'direct_file', side_effect=direct_file), \
                 mock.patch.object(module, '_file_sha', side_effect=file_sha), \
                 mock.patch.object(module, 'load_json', return_value={'platform_receipt_filename': 'platform.json'}), \
                 mock.patch.object(module, 'smoke_import_frozen_v5_audit'), \
                 mock.patch.object(module.Path, 'read_text', return_value='current-boot'):
                with self.assertRaises(ReachedPlatformCheck):
                    module._read_current(ctx, run_dry_run=False)

    def test_actual_current_guard_uses_filename_key_from_continuity_hash_map(self):
        v1 = load(V1, 'cleanup_window06_v1_regression')
        v2 = load(V2, 'cleanup_window06_v2_regression')
        with self.assertRaisesRegex(KeyError, 'platform_receipt_sha256'):
            self.run_to_platform_binding(v1)
        # The v2 path passes the exact same guard and reaches the next binding
        # check, proving that _read_current consumed the existing map contract.
        self.run_to_platform_binding(v2)


if __name__ == '__main__':
    unittest.main()
