#!/usr/bin/env python3
"""Tests for the presence-driven live five-operator attempt."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

import shared_operator_live_attempt as uut
import sr_iov_readonly_adapter as sr_iov
import storage_readonly_adapter as storage


def _summary():
    return {
        "schema": uut.SUMMARY_SCHEMA,
        "presence": {
            "gitops": {"status": "not_run", "reason": "GitOps CRDs absent"},
            "lvms": {"status": "present", "reason": "LVMS healthy"},
            "virtualization": {"status": "not_run", "reason": "Virtualization CRDs absent"},
            "local_storage": {"status": "not_run", "reason": "Local Storage absent"},
            "sr_iov": {"status": "blocked", "reason": "SR-IOV hardware unavailable"},
        },
        "records": {
            "lvms_storage": storage.validate_record({
                "schema": storage.SCHEMA,
                "expected_pv_uid": "pv-1", "observed_pv_uid": "pv-1",
                "expected_pvc_uid": "pvc-1", "observed_pvc_uid": "pvc-1",
                "expected_node_affinity": "master-0", "observed_node_affinity": "master-0",
                "data_before_sha256": "a"*64, "data_after_sha256": "a"*64,
                "new_node_discovered": True,
                "new_node_disk_disjoint_from_existing": True,
                "controlled_restart_comparison_recorded": True,
            }),
            "sr_iov": sr_iov.validate_record({
                "schema": sr_iov.SCHEMA, "hardware_present": False,
                "existing_vf_traffic_continuous": False,
                "new_node_vf_allocated": False, "new_node_vf_traffic_observed": False,
                "expected_drain_policy": "none", "observed_drain_policy": "none",
            }),
        },
    }


class LiveAttemptTests(unittest.TestCase):
    def test_presence_driven_attempt_covers_all_five_honestly(self):
        with tempfile.TemporaryDirectory() as d:
            output = Path(d) / "reports"
            result, manifest = uut.run_live_attempt(_summary(), output)
            self.assertEqual(result["summary"], {
                "Passed": 1, "Failed": 0, "Blocked": 1, "Not run": 3,
                "cleanup_failed": 0, "safe_stop_failed": 0,
            })
            self.assertEqual(result["overall"], "Blocked")
            by_case = {case["case_id"]: case for case in result["cases"]}
            self.assertEqual(by_case["LVMS-01"]["verdict"], "Passed")
            self.assertEqual(by_case["SRIOV-01"]["verdict"], "Blocked")
            for case_id in ("GITOPS-01", "VIRT-01", "LSTR-01"):
                self.assertEqual(by_case[case_id]["verdict"], "Not run")
                self.assertEqual(by_case[case_id]["reason"], "operator adapter is incomplete")
            junit = ET.parse(output / "junit.xml").getroot()
            self.assertEqual(junit.attrib["tests"], "5")
            self.assertEqual(junit.attrib["failures"], "0")
            self.assertEqual(junit.attrib["skipped"], "4")
            self.assertIn("lvms_storage_input", manifest["artifacts"])
            self.assertIn("sr_iov_input", manifest["artifacts"])
            for name in ("gitops", "virtualization", "local_storage"):
                self.assertIn(f"{name}_absence_input", manifest["artifacts"])

    def test_real_lvms_assertions_all_pass(self):
        with tempfile.TemporaryDirectory() as d:
            result, _ = uut.run_live_attempt(_summary(), Path(d) / "reports")
            lvms = next(c for c in result["cases"] if c["case_id"] == "LVMS-01")
            self.assertTrue(all(a["outcome"] == "Passed" for a in lvms["assertions"]))
            self.assertEqual(len(lvms["assertions"]), len(storage.ASSERTIONS))

    def test_sr_iov_missing_hardware_is_blocked_not_passed(self):
        with tempfile.TemporaryDirectory() as d:
            result, _ = uut.run_live_attempt(_summary(), Path(d) / "reports")
            sr = next(c for c in result["cases"] if c["case_id"] == "SRIOV-01")
            self.assertTrue(all(a["outcome"] == "Unknown" for a in sr["assertions"]))
            self.assertEqual(sr["verdict"], "Blocked")

    def test_missing_present_lvms_record_rejected(self):
        summary = _summary()
        del summary["records"]["lvms_storage"]
        with self.assertRaisesRegex(ValueError, "no lvms_storage record"):
            uut.run_live_attempt(summary, "/tmp/unused-live-attempt-output")

    def test_invalid_presence_set_rejected(self):
        summary = _summary()
        del summary["presence"]["sr_iov"]
        with self.assertRaisesRegex(ValueError, "five supported operators"):
            uut.run_live_attempt(summary, "/tmp/unused-live-attempt-output")


if __name__ == "__main__":
    unittest.main()
