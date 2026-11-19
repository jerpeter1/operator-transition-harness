#!/usr/bin/env python3
"""Offline tests for shared-operator JUnit and run-manifest reporting."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

import shared_operator_reporting as uut


def _case(**overrides):
    value = {
        "case_id": "VIRT-01",
        "operator": "virtualization",
        "verdict": "Passed",
        "platform_condition": "Passed",
        "evidence_completeness": "Complete",
        "diagnostics_outcome": "Not required",
        "safe_stop_outcome": "Not required",
        "cleanup_outcome": "Not required",
        "assertions": [
            {"id": "vm_identity", "scope": "workload", "outcome": "Passed"},
            {"id": "hco_ha_detection", "scope": "platform", "outcome": "Passed"},
        ],
    }
    value.update(overrides)
    return value


def _result():
    return {
        "schema": uut.RESULT_SCHEMA,
        "attempt_id": "operator-transition-20261119-attempt-002",
        "controller_revision": "a" * 64,
        "attempt_digest": "b" * 64,
        "cases": [
            _case(),
            _case(
                case_id="GITOPS-01",
                operator="gitops",
                verdict="Failed",
                diagnostics_outcome="Passed",
                safe_stop_outcome="Passed",
                cleanup_outcome="Passed",
                reason="workload assertion failed",
                assertions=[
                    {"id": "workload_before", "scope": "workload", "outcome": "Failed"},
                    {"id": "platform_condition", "scope": "platform", "outcome": "Passed"},
                ],
            ),
            _case(
                case_id="LSTOR-01",
                operator="local_storage",
                verdict="Not run",
                platform_condition="Not checked",
                evidence_completeness="Unknown",
                diagnostics_outcome="Not attempted",
                safe_stop_outcome="Not attempted",
                cleanup_outcome="Not attempted",
                reason="operator adapter is incomplete",
                assertions=[],
            ),
        ],
        "overall": "Failed",
        "summary": {"Passed": 1, "Failed": 1, "Blocked": 0, "Not run": 1, "cleanup_failed": 0, "safe_stop_failed": 0},
    }


class SharedOperatorReportingTests(unittest.TestCase):
    def test_valid_result_and_stable_digest(self):
        result = _result()
        first = uut.result_sha256(result)
        second = uut.result_sha256(copy.deepcopy(result))
        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)

    def test_junit_maps_each_verdict_and_assertion(self):
        raw = uut.junit_xml(_result())
        root = ET.fromstring(raw)
        self.assertEqual(root.tag, "testsuite")
        self.assertEqual(root.attrib["tests"], "3")
        self.assertEqual(root.attrib["failures"], "1")
        self.assertEqual(root.attrib["skipped"], "1")
        self.assertEqual(root.attrib["errors"], "0")
        cases = root.findall("testcase")
        self.assertEqual([item.attrib["name"] for item in cases], ["VIRT-01", "GITOPS-01", "LSTOR-01"])
        self.assertEqual(cases[0].find("failure"), None)
        self.assertEqual(cases[0].find("skipped"), None)
        self.assertIn('name="assertion.vm_identity" value="Passed"', ET.tostring(cases[0], encoding="unicode"))
        self.assertEqual(cases[1].find("failure").attrib["type"], "AssertionFailure")
        self.assertIn("workload_before", cases[1].find("failure").text)
        self.assertEqual(cases[2].find("skipped").attrib["message"], "Not run")

    def test_junit_escapes_untrusted_text(self):
        result = _result()
        result["cases"][1]["reason"] = "<untrusted & reason>"
        raw = uut.junit_xml(result)
        root = ET.fromstring(raw)
        self.assertIn("<untrusted & reason>", root.findall("testcase")[1].find("failure").text)

    def test_run_manifest_binds_result_and_junit(self):
        result = _result()
        result_digest = uut.result_sha256(result)
        manifest = uut.run_manifest(result, {
            "result": {"path": "result.json", "sha256": "c" * 64},
            "junit": {"path": "junit.xml", "sha256": "d" * 64},
        })
        self.assertEqual(manifest["schema"], uut.MANIFEST_SCHEMA)
        self.assertEqual(manifest["result_sha256"], result_digest)
        self.assertEqual(manifest["artifacts"]["junit"]["sha256"], "d" * 64)
        self.assertEqual([case["case_id"] for case in manifest["cases"]], ["VIRT-01", "GITOPS-01", "LSTOR-01"])

    def test_artifact_path_escape_rejected(self):
        with self.assertRaisesRegex(ValueError, "path"):
            uut.run_manifest(_result(), {
                "result": {"path": "result.json", "sha256": "c" * 64},
                "junit": {"path": "../junit.xml", "sha256": "d" * 64},
            })

    def test_summary_mismatch_rejected(self):
        result = _result()
        result["summary"]["Passed"] = 2
        with self.assertRaisesRegex(ValueError, "summary Passed"):
            uut.validate_result(result)

    def test_write_reports_creates_deterministic_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            manifest = uut.write_reports(_result(), output, attempt_manifest=b"{}\n")
            self.assertEqual(
                sorted(path.name for path in output.iterdir()),
                ["attempt.json", "junit.xml", "result.json", "run-manifest.json"],
            )
            self.assertEqual(manifest["artifacts"]["attempt"]["path"], "attempt.json")
            parsed = ET.parse(output / "junit.xml")
            self.assertEqual(parsed.getroot().attrib["tests"], "3")
            with self.assertRaisesRegex(ValueError, "must be empty"):
                uut.write_reports(_result(), output)

    def test_write_reports_binds_extra_input_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "reports"
            manifest = uut.write_reports(
                _result(), output,
                extra_artifacts={
                    "virtualization": {"path": "virtualization.json", "bytes": b"{}\n"}
                },
            )
            self.assertEqual(
                manifest["artifacts"]["virtualization"]["path"], "virtualization.json"
            )
            self.assertTrue((output / "virtualization.json").exists())

    def test_unknown_result_field_rejected(self):
        result = _result()
        result["surprise"] = True
        with self.assertRaisesRegex(ValueError, "extra=\\['surprise'\\]"):
            uut.validate_result(result)


if __name__ == "__main__":
    unittest.main()
