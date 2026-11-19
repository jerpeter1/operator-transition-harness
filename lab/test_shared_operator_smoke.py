#!/usr/bin/env python3
"""Offline tests for the shared-controller smoke demonstration."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

import shared_operator_smoke as uut


class SharedOperatorSmokeTests(unittest.TestCase):
    def test_offline_smoke_runs_real_virtualization_and_injected_gitops_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            result, manifest = uut.run_smoke(output)
            self.assertEqual(result["overall"], "Failed")
            self.assertEqual(result["summary"], {
                "Passed": 1, "Failed": 1, "Blocked": 0, "Not run": 0,
                "cleanup_failed": 0,
            })
            by_case = {case["case_id"]: case for case in result["cases"]}
            virt = by_case["VIRT-01"]
            gitops = by_case["GITOPS-01"]
            self.assertEqual(virt["verdict"], "Passed")
            self.assertEqual(virt["platform_condition"], "Passed")
            self.assertEqual(gitops["verdict"], "Failed")
            self.assertEqual(gitops["diagnostics_outcome"], "Passed")
            self.assertEqual(
                [item["outcome"] for item in gitops["assertions"]],
                ["Failed", "Failed", "Blocked"],
            )
            self.assertEqual(manifest["overall"], "Failed")
            self.assertIn("virtualization_input", manifest["artifacts"])
            self.assertIn("gitops_failure_input", manifest["artifacts"])
            self.assertIn("virtualization_adapter_source", manifest["artifacts"])
            self.assertIn("gitops_smoke_adapter_source", manifest["artifacts"])

    def test_smoke_reports_are_complete_and_parseable(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            _result, manifest = uut.run_smoke(output)
            expected = [
                "attempt.json", "gitops-failure.json", "gitops_smoke_adapter.py",
                "junit.xml", "result.json", "run-manifest.json",
                "virtualization.json", "virtualization_adapter.py",
            ]
            self.assertEqual(sorted(path.name for path in output.iterdir()), expected)
            parsed_result = json.loads((output / "result.json").read_text())
            parsed_manifest = json.loads((output / "run-manifest.json").read_text())
            root = ET.parse(output / "junit.xml").getroot()
            self.assertEqual(parsed_result["overall"], "Failed")
            self.assertEqual(parsed_manifest["result_sha256"], manifest["result_sha256"])
            self.assertEqual(root.attrib["tests"], "2")
            self.assertEqual(root.attrib["failures"], "1")
            self.assertEqual(root.attrib["skipped"], "0")
            virtualization = json.loads((output / "virtualization.json").read_text())
            self.assertEqual(
                virtualization["schema"], "virtualization-readonly-observation-v1"
            )

    def test_smoke_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            uut.run_smoke(output)
            with self.assertRaisesRegex(ValueError, "must be empty"):
                uut.run_smoke(output)

    def test_smoke_attempt_is_offline_and_binds_current_controller_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (
                manifest_raw, _controller, _virt_adapter, _gitops_adapter,
                _virt, _gitops,
            ) = uut._build_attempt(root)
            manifest = json.loads(manifest_raw)
            self.assertEqual(manifest["mode"], "offline")
            self.assertFalse(manifest["authorization"]["runtime_allowed"])
            source = (root / manifest["controller"]["source"]["path"]).read_bytes()
            current = (uut.LAB / "shared_operator_contract.py").read_bytes()
            self.assertEqual(manifest["controller"]["source"]["sha256"], uut.contract.sha256(current))
            self.assertEqual(source, current)
            virtualization_source = (root / "virtualization_adapter.py").read_bytes()
            gitops_source = (root / "gitops_smoke_adapter.py").read_bytes()
            self.assertEqual(
                virtualization_source,
                (uut.LAB / "virtualization_readonly_adapter.py").read_bytes(),
            )
            self.assertEqual(gitops_source, (uut.LAB / "gitops_offline_smoke_adapter.py").read_bytes())


if __name__ == "__main__":
    unittest.main()
