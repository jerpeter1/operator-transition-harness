#!/usr/bin/env python3
"""Offline tests for the shared-controller smoke demonstration (five operators)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

import shared_operator_smoke as uut


class SharedOperatorSmokeTests(unittest.TestCase):
    def test_offline_smoke_runs_five_operators_with_expected_verdicts(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            result, manifest = uut.run_smoke(output)
            self.assertEqual(result["overall"], "Failed")
            self.assertEqual(result["summary"], {
                "Passed": 3, "Failed": 1, "Blocked": 1, "Not run": 0,
                "cleanup_failed": 0, "safe_stop_failed": 0,
            })
            by_case = {case["case_id"]: case for case in result["cases"]}
            virt = by_case["VIRT-01"]
            gitops = by_case["GITOPS-01"]
            lvms = by_case["LVMS-01"]
            lstr = by_case["LSTR-01"]
            sriov = by_case["SRIOV-01"]
            self.assertEqual(virt["verdict"], "Passed")
            self.assertEqual(virt["platform_condition"], "Passed")
            self.assertEqual(gitops["verdict"], "Failed")
            self.assertEqual(gitops["diagnostics_outcome"], "Passed")
            self.assertEqual(
                [item["outcome"] for item in gitops["assertions"]],
                ["Failed", "Failed", "Blocked"],
            )
            self.assertEqual(lvms["verdict"], "Passed")
            self.assertEqual(lvms["operator"], "lvms")
            self.assertTrue(all(a["outcome"] == "Passed" for a in lvms["assertions"]))
            self.assertEqual(lstr["verdict"], "Passed")
            self.assertEqual(lstr["operator"], "local_storage")
            self.assertTrue(all(a["outcome"] == "Passed" for a in lstr["assertions"]))
            self.assertEqual(sriov["verdict"], "Blocked")
            self.assertEqual(sriov["operator"], "sr_iov")
            # Missing hardware is Unknown at adapter level; controller maps verdict to Blocked
            self.assertTrue(all(a["outcome"] == "Unknown" for a in sriov["assertions"]))
            self.assertEqual(sriov["evidence_completeness"], "Unknown")
            self.assertEqual(manifest["overall"], "Failed")
            self.assertIn("virtualization_input", manifest["artifacts"])
            self.assertIn("gitops_failure_input", manifest["artifacts"])
            self.assertIn("virtualization_adapter_source", manifest["artifacts"])
            self.assertIn("gitops_smoke_adapter_source", manifest["artifacts"])
            self.assertIn("lvms_storage_input", manifest["artifacts"])
            self.assertIn("local_storage_input", manifest["artifacts"])
            self.assertIn("sr_iov_missing_input", manifest["artifacts"])
            self.assertIn("lvms_storage_adapter_source", manifest["artifacts"])
            self.assertIn("local_storage_adapter_source", manifest["artifacts"])
            self.assertIn("sr_iov_adapter_source", manifest["artifacts"])

    def test_smoke_reports_are_complete_and_parseable(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            _result, manifest = uut.run_smoke(output)
            expected = [
                "attempt.json", "gitops-failure.json", "gitops_smoke_adapter.py",
                "junit.xml", "local-storage.json", "local_storage_adapter.py",
                "lvms-storage.json", "lvms_storage_adapter.py",
                "result.json", "run-manifest.json",
                "sr-iov-missing.json", "sr_iov_adapter.py",
                "virtualization.json", "virtualization_adapter.py",
            ]
            self.assertEqual(sorted(path.name for path in output.iterdir()), expected)
            parsed_result = json.loads((output / "result.json").read_text())
            parsed_manifest = json.loads((output / "run-manifest.json").read_text())
            root = ET.parse(output / "junit.xml").getroot()
            self.assertEqual(parsed_result["overall"], "Failed")
            self.assertEqual(parsed_manifest["result_sha256"], manifest["result_sha256"])
            self.assertEqual(root.attrib["tests"], "5")
            self.assertEqual(root.attrib["failures"], "1")
            self.assertEqual(root.attrib["skipped"], "1")
            # Verify one skipped case corresponds to SR-IOV Blocked
            by_case = {c.attrib["name"]: c for c in root.findall("testcase")}
            self.assertIsNotNone(by_case["SRIOV-01"].find("skipped"))
            virtualization = json.loads((output / "virtualization.json").read_text())
            self.assertEqual(
                virtualization["schema"], "virtualization-readonly-observation-v1"
            )
            lvms = json.loads((output / "lvms-storage.json").read_text())
            self.assertEqual(lvms["schema"], "storage-readonly-observation-v1")
            sriov = json.loads((output / "sr-iov-missing.json").read_text())
            self.assertEqual(sriov["schema"], "sr-iov-readonly-observation-v1")
            self.assertFalse(sriov["hardware_present"])

    def test_smoke_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            uut.run_smoke(output)
            with self.assertRaisesRegex(ValueError, "must be empty"):
                uut.run_smoke(output)

    def test_smoke_attempt_is_offline_and_binds_current_controller_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            unpacked = uut._build_attempt(root)
            manifest_raw = unpacked[0]
            manifest = json.loads(manifest_raw)
            self.assertEqual(manifest["mode"], "offline")
            self.assertFalse(manifest["authorization"]["runtime_allowed"])
            self.assertEqual(len(manifest["operators"]), 5)
            operators = {op["operator"] for op in manifest["operators"]}
            self.assertEqual(operators, {"gitops", "virtualization", "lvms", "local_storage", "sr_iov"})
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
            # Storage adapter is shared but bound via two distinct paths
            lvms_adapter = (root / "lvms_storage_adapter.py").read_bytes()
            local_adapter = (root / "local_storage_adapter.py").read_bytes()
            expected_storage = (uut.LAB / "storage_readonly_adapter.py").read_bytes()
            self.assertEqual(lvms_adapter, expected_storage)
            self.assertEqual(local_adapter, expected_storage)
            sriov_adapter = (root / "sr_iov_adapter.py").read_bytes()
            self.assertEqual(sriov_adapter, (uut.LAB / "sr_iov_readonly_adapter.py").read_bytes())


if __name__ == "__main__":
    unittest.main()
