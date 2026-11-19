"""Isolated regression for the frozen v5 audit's dynamic import closure."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = ROOT / 'lab/private/lvms-full-20261116-policy1/closed-window03-evidence'
V3 = EVIDENCE / 'case-negative-window03-v3'
V5 = EVIDENCE / 'case-post-v5'
V2 = ROOT / 'repos/transition-readiness/lab/lvms03_cleanup_successor_v2.py'


class FrozenAuditImportClosureTests(unittest.TestCase):
    def run_isolated(self, code):
        return subprocess.run([sys.executable, '-I', '-c', code], capture_output=True,
                              text=True, timeout=30, check=False)

    def test_v1_dynamic_audit_edge_reproduces_missing_project_import(self):
        code = f"""
import importlib.util,sys
v3={str(V3)!r}; v5={str(V5)!r}
sys.path.insert(0,v3)
import lvms_added_probes,lvms_park_setup
sys.path.remove(v3)
try:
    lvms_park_setup.load_local_module(__import__('pathlib').Path(v5)/'lvms_primary_final_audit.py','repro_v1')
except ModuleNotFoundError as exc:
    assert exc.name == 'lvms_operator_install', exc.name
else:
    raise AssertionError('Legacy import context unexpectedly found the missing v5 project helper')
"""
        result = self.run_isolated(code)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_v2_verified_closure_imports_all_v5_audit_dependencies_under_isolated_python(self):
        code = f"""
import importlib.util
from pathlib import Path
spec=importlib.util.spec_from_file_location('cleanup_v2_smoke',{str(V2)!r})
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
v3=module.validate_frozen_v3_manifest(Path({str(V3)!r}))
v5=module.validate_frozen_v5_manifest(Path({str(V5)!r}))
result=module.smoke_import_frozen_v5_audit(Path({str(V3)!r}),v3['files_sha256'],Path({str(V5)!r}),v5)
assert result['audit_sha256'] == v5['files_sha256']['lvms_primary_final_audit.py']
assert 'lvms_operator_install.py' in result['imported_project_modules']
assert 'lvms_operator_runtime.py' in result['imported_project_modules']
"""
        result = self.run_isolated(code)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
