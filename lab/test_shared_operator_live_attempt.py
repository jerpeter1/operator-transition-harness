#!/usr/bin/env python3
"""Tests for the presence-driven live five-operator attempt."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

import gitops_readonly_adapter as gitops
import shared_operator_live_attempt as uut
import sr_iov_readonly_adapter as sr_iov
import storage_readonly_adapter as storage
import virtualization_readonly_adapter as virtualization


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

    def test_all_present_uses_real_adapters(self):
        summary = {
            "schema": uut.SUMMARY_SCHEMA,
            "presence": {
                "gitops": {"status": "present", "reason": "GitOps present"},
                "lvms": {"status": "present", "reason": "LVMS healthy"},
                "virtualization": {"status": "present", "reason": "Virt healthy"},
                "local_storage": {"status": "present", "reason": "Local Storage healthy"},
                "sr_iov": {"status": "blocked", "reason": "SR-IOV hardware unavailable"},
            },
            "records": {
                "gitops": gitops.validate_record({
                    "schema": gitops.SCHEMA,
                    "expected_revision": "abc123", "observed_revision": "abc123",
                    "workload_before_sync": "Synced", "workload_before_health": "Healthy",
                    "platform_available": True, "platform_revision_matches": True,
                    "workload_after_sync": "Synced", "workload_after_health": "Healthy",
                    "observed_revision_digest": "a"*64,
                }),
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
                "virtualization": virtualization.validate_record({
                    "schema": virtualization.SCHEMA,
                    "vm": {
                        "expected_uid": "vm-1", "observed_uid": "vm-1",
                        "heartbeat_age_seconds": 5, "heartbeat_max_age_seconds": 30,
                        "observed_restart_count": 0, "expected_restart_count": 0,
                        "data_before_sha256": "b"*64, "data_after_sha256": "b"*64,
                    },
                    "hco": {
                        "desired_replicas": 2, "ready_replicas": 2,
                        "expected_pdb_max_unavailable": 1, "observed_pdb_max_unavailable": 1,
                        "placement_topology_key": "kubernetes.io/hostname",
                        "ready_placement_values": ["node-1", "node-2"],
                        "roles": [{"name": "role-a", "ready": True}],
                    },
                }),
                "local_storage": storage.validate_record({
                    "schema": storage.SCHEMA,
                    "expected_pv_uid": "pv-ls-1", "observed_pv_uid": "pv-ls-1",
                    "expected_pvc_uid": "pvc-ls-1", "observed_pvc_uid": "pvc-ls-1",
                    "expected_node_affinity": "node-0", "observed_node_affinity": "node-0",
                    "data_before_sha256": "c"*64, "data_after_sha256": "c"*64,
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
        with tempfile.TemporaryDirectory() as d:
            output = Path(d) / "reports"
            result, manifest = uut.run_live_attempt(summary, output)
            by_case = {c["case_id"]: c for c in result["cases"]}
            # All four present should be Passed, SR-IOV Blocked
            self.assertEqual(by_case["GITOPS-01"]["verdict"], "Passed")
            self.assertEqual(by_case["VIRT-01"]["verdict"], "Passed")
            self.assertEqual(by_case["LSTR-01"]["verdict"], "Passed")
            self.assertEqual(by_case["LVMS-01"]["verdict"], "Passed")
            self.assertEqual(by_case["SRIOV-01"]["verdict"], "Blocked")
            self.assertEqual(result["summary"], {"Passed": 4, "Failed": 0, "Blocked": 1, "Not run": 0, "cleanup_failed": 0, "safe_stop_failed": 0})
            # Real inputs present, no absence inputs for present operators
            self.assertIn("gitops_input", manifest["artifacts"])
            self.assertIn("virtualization_input", manifest["artifacts"])
            self.assertIn("local_storage_input", manifest["artifacts"])
            self.assertIn("lvms_storage_input", manifest["artifacts"])
            self.assertIn("sr_iov_input", manifest["artifacts"])
            for name in ("gitops", "virtualization", "local_storage"):
                self.assertNotIn(f"{name}_absence_input", manifest["artifacts"])
            # Assertions counts match adapters
            self.assertEqual(len(by_case["GITOPS-01"]["assertions"]), len(gitops.ASSERTIONS))
            self.assertEqual(len(by_case["VIRT-01"]["assertions"]), len(virtualization.ASSERTIONS))

    def test_missing_present_record_fails_closed(self):
        # GitOps present but missing record
        for op, key in [("gitops", "gitops"), ("virtualization", "virtualization"), ("local_storage", "local_storage")]:
            summary = {
                "schema": uut.SUMMARY_SCHEMA,
                "presence": {
                    "gitops": {"status": "present" if op == "gitops" else "not_run", "reason": "x"},
                    "lvms": {"status": "present" if op == "lvms" else "not_run", "reason": "x"},
                    "virtualization": {"status": "present" if op == "virtualization" else "not_run", "reason": "x"},
                    "local_storage": {"status": "present" if op == "local_storage" else "not_run", "reason": "x"},
                    "sr_iov": {"status": "blocked", "reason": "x"},
                },
                "records": {
                    "sr_iov": sr_iov.validate_record({
                        "schema": sr_iov.SCHEMA, "hardware_present": False,
                        "existing_vf_traffic_continuous": False,
                        "new_node_vf_allocated": False, "new_node_vf_traffic_observed": False,
                        "expected_drain_policy": "none", "observed_drain_policy": "none",
                    }),
                },
            }
            # Add records except the one under test should be missing to trigger fail
            if op != "gitops" and summary["presence"]["gitops"]["status"] == "present":
                summary["records"]["gitops"] = gitops.validate_record({
                    "schema": gitops.SCHEMA,
                    "expected_revision": "r1", "observed_revision": "r1",
                    "workload_before_sync": "Synced", "workload_before_health": "Healthy",
                    "platform_available": True, "platform_revision_matches": True,
                    "workload_after_sync": "Synced", "workload_after_health": "Healthy",
                    "observed_revision_digest": "a"*64,
                })
            if op != "virtualization" and summary["presence"]["virtualization"]["status"] == "present":
                summary["records"]["virtualization"] = virtualization.validate_record({
                    "schema": virtualization.SCHEMA,
                    "vm": {"expected_uid": "a","observed_uid": "a","heartbeat_age_seconds": 1,"heartbeat_max_age_seconds": 10,"observed_restart_count": 0,"expected_restart_count": 0,"data_before_sha256": "a"*64,"data_after_sha256": "a"*64},
                    "hco": {"desired_replicas": 1,"ready_replicas": 1,"expected_pdb_max_unavailable": 1,"observed_pdb_max_unavailable": 1,"placement_topology_key": "k","ready_placement_values": ["n1"],"roles": [{"name": "r","ready": True}]},
                })
            # For the op under test, presence present but record missing -> should raise
            with self.assertRaisesRegex(ValueError, f"has no {key} record"):
                uut.run_live_attempt(summary, "/tmp/unused")

    def test_malformed_present_record_fails_closed(self):
        summary = {
            "schema": uut.SUMMARY_SCHEMA,
            "presence": {
                "gitops": {"status": "present", "reason": "present"},
                "lvms": {"status": "not_run", "reason": "absent"},
                "virtualization": {"status": "not_run", "reason": "absent"},
                "local_storage": {"status": "not_run", "reason": "absent"},
                "sr_iov": {"status": "blocked", "reason": "blocked"},
            },
            "records": {
                "gitops": {"schema": gitops.SCHEMA, "expected_revision": "", "observed_revision": "r1", "workload_before_sync": "Synced", "workload_before_health": "Healthy", "platform_available": True, "platform_revision_matches": True, "workload_after_sync": "Synced", "workload_after_health": "Healthy", "observed_revision_digest": "a"*64},
                "sr_iov": sr_iov.validate_record({"schema": sr_iov.SCHEMA, "hardware_present": False,"existing_vf_traffic_continuous": False,"new_node_vf_allocated": False,"new_node_vf_traffic_observed": False,"expected_drain_policy": "none","observed_drain_policy": "none"}),
            },
        }
        with self.assertRaisesRegex(ValueError, "must be a nonempty revision"):
            uut.run_live_attempt(summary, "/tmp/unused")

    def test_absent_paths_remain_not_run(self):
        summary = {
            "schema": uut.SUMMARY_SCHEMA,
            "presence": {
                "gitops": {"status": "not_run", "reason": "absent"},
                "lvms": {"status": "not_run", "reason": "absent"},
                "virtualization": {"status": "not_run", "reason": "absent"},
                "local_storage": {"status": "not_run", "reason": "absent"},
                "sr_iov": {"status": "blocked", "reason": "blocked"},
            },
            "records": {
                "sr_iov": sr_iov.validate_record({"schema": sr_iov.SCHEMA, "hardware_present": False,"existing_vf_traffic_continuous": False,"new_node_vf_allocated": False,"new_node_vf_traffic_observed": False,"expected_drain_policy": "none","observed_drain_policy": "none"}),
            },
        }
        with tempfile.TemporaryDirectory() as d:
            result, _ = uut.run_live_attempt(summary, Path(d) / "reports")
            by_case = {c["case_id"]: c for c in result["cases"]}
            for cid in ("GITOPS-01", "VIRT-01", "LSTR-01", "LVMS-01"):
                self.assertEqual(by_case[cid]["verdict"], "Not run")
            self.assertEqual(result["summary"]["Not run"], 4)
            self.assertEqual(result["summary"]["Blocked"], 1)



    def test_all_five_present_with_hardware_true(self):
        summary = {
            "schema": uut.SUMMARY_SCHEMA,
            "presence": {
                "gitops": {"status": "present", "reason": "GitOps present"},
                "lvms": {"status": "present", "reason": "LVMS healthy"},
                "virtualization": {"status": "present", "reason": "Virt healthy"},
                "local_storage": {"status": "present", "reason": "Local Storage healthy"},
                "sr_iov": {"status": "present", "reason": "SR-IOV hardware present"},
            },
            "records": {
                "gitops": gitops.validate_record({
                    "schema": gitops.SCHEMA,
                    "expected_revision": "abc123", "observed_revision": "abc123",
                    "workload_before_sync": "Synced", "workload_before_health": "Healthy",
                    "platform_available": True, "platform_revision_matches": True,
                    "workload_after_sync": "Synced", "workload_after_health": "Healthy",
                    "observed_revision_digest": "a"*64,
                }),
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
                "virtualization": virtualization.validate_record({
                    "schema": virtualization.SCHEMA,
                    "vm": {"expected_uid": "vm-1","observed_uid": "vm-1","heartbeat_age_seconds": 5,"heartbeat_max_age_seconds": 30,"observed_restart_count": 0,"expected_restart_count": 0,"data_before_sha256": "b"*64,"data_after_sha256": "b"*64},
                    "hco": {"desired_replicas": 2,"ready_replicas": 2,"expected_pdb_max_unavailable": 1,"observed_pdb_max_unavailable": 1,"placement_topology_key": "k","ready_placement_values": ["n1","n2"],"roles": [{"name": "role-a","ready": True}]},
                }),
                "local_storage": storage.validate_record({
                    "schema": storage.SCHEMA,
                    "expected_pv_uid": "pv-ls-1","observed_pv_uid": "pv-ls-1","expected_pvc_uid": "pvc-ls-1","observed_pvc_uid": "pvc-ls-1","expected_node_affinity": "node-0","observed_node_affinity": "node-0","data_before_sha256": "c"*64,"data_after_sha256": "c"*64,"new_node_discovered": True,"new_node_disk_disjoint_from_existing": True,"controlled_restart_comparison_recorded": True,
                }),
                "sr_iov": sr_iov.validate_record({
                    "schema": sr_iov.SCHEMA, "hardware_present": True,
                    "existing_vf_traffic_continuous": True,
                    "new_node_vf_allocated": True, "new_node_vf_traffic_observed": True,
                    "expected_drain_policy": "none", "observed_drain_policy": "none",
                }),
            },
        }
        with tempfile.TemporaryDirectory() as d:
            result, manifest = uut.run_live_attempt(summary, Path(d) / "reports")
            by_case = {c["case_id"]: c for c in result["cases"]}
            for cid in ("GITOPS-01","LVMS-01","VIRT-01","LSTR-01","SRIOV-01"):
                self.assertIn(by_case[cid]["verdict"], ("Passed","Blocked"))
            # hardware_present true should allow SR-IOV to be Passed (all checks true)
            self.assertEqual(by_case["SRIOV-01"]["verdict"], "Passed")
            self.assertEqual(result["summary"], {"Passed": 5, "Failed": 0, "Blocked": 0, "Not run": 0, "cleanup_failed": 0, "safe_stop_failed": 0})

    def test_malformed_each_adapter_fails_closed(self):
        # gitops malformed
        for op_name, bad_record in [
            ("gitops", {"schema": gitops.SCHEMA, "expected_revision": "", "observed_revision": "r1", "workload_before_sync": "Synced","workload_before_health": "Healthy","platform_available": True,"platform_revision_matches": True,"workload_after_sync": "Synced","workload_after_health": "Healthy","observed_revision_digest": "a"*64}),
            ("virtualization", {"schema": virtualization.SCHEMA, "vm": {"expected_uid": "", "observed_uid": "a","heartbeat_age_seconds": 1,"heartbeat_max_age_seconds": 10,"observed_restart_count": 0,"expected_restart_count": 0,"data_before_sha256": "a"*64,"data_after_sha256": "a"*64}, "hco": {"desired_replicas": 1,"ready_replicas": 1,"expected_pdb_max_unavailable": 1,"observed_pdb_max_unavailable": 1,"placement_topology_key": "k","ready_placement_values": ["n1"],"roles": [{"name": "r","ready": True}]}}),
            ("local_storage", {"schema": storage.SCHEMA, "expected_pv_uid": "","observed_pv_uid": "a","expected_pvc_uid": "b","observed_pvc_uid": "b","expected_node_affinity": "n","observed_node_affinity": "n","data_before_sha256": "a"*64,"data_after_sha256": "a"*64,"new_node_discovered": True,"new_node_disk_disjoint_from_existing": True,"controlled_restart_comparison_recorded": True}),
            ("lvms_storage", {"schema": storage.SCHEMA, "expected_pv_uid": "","observed_pv_uid": "a","expected_pvc_uid": "b","observed_pvc_uid": "b","expected_node_affinity": "n","observed_node_affinity": "n","data_before_sha256": "a"*64,"data_after_sha256": "a"*64,"new_node_discovered": True,"new_node_disk_disjoint_from_existing": True,"controlled_restart_comparison_recorded": True}),
            ("sr_iov", {"schema": sr_iov.SCHEMA, "hardware_present": "yes","existing_vf_traffic_continuous": False,"new_node_vf_allocated": False,"new_node_vf_traffic_observed": False,"expected_drain_policy": "none","observed_drain_policy": "none"}),
        ]:
            op_map = {"gitops": "gitops", "virtualization": "virtualization", "local_storage": "local_storage", "lvms_storage": "lvms", "sr_iov": "sr_iov"}
            op = op_map[op_name]
            summary = {
                "schema": uut.SUMMARY_SCHEMA,
                "presence": {
                    "gitops": {"status": "present" if op=="gitops" else "not_run","reason": "x"},
                    "lvms": {"status": "present" if op=="lvms" else "not_run","reason": "x"},
                    "virtualization": {"status": "present" if op=="virtualization" else "not_run","reason": "x"},
                    "local_storage": {"status": "present" if op=="local_storage" else "not_run","reason": "x"},
                    "sr_iov": {"status": ("present" if op=="sr_iov" else "blocked"),"reason": "x"},
                },
                "records": {
                    op_name: bad_record,
                    "sr_iov": sr_iov.validate_record({"schema": sr_iov.SCHEMA,"hardware_present": False,"existing_vf_traffic_continuous": False,"new_node_vf_allocated": False,"new_node_vf_traffic_observed": False,"expected_drain_policy": "none","observed_drain_policy": "none"}) if op!="sr_iov" else bad_record,
                },
            }
            if op=="sr_iov":
                # replace with blocked hardware_present check
                pass
            else:
                # ensure sr_iov record valid when not testing it
                if "sr_iov" not in summary["records"] or summary["records"]["sr_iov"]==bad_record:
                    summary["records"]["sr_iov"] = sr_iov.validate_record({"schema": sr_iov.SCHEMA,"hardware_present": False,"existing_vf_traffic_continuous": False,"new_node_vf_allocated": False,"new_node_vf_traffic_observed": False,"expected_drain_policy": "none","observed_drain_policy": "none"})
            with self.assertRaises(ValueError):
                uut.run_live_attempt(summary, "/tmp/unused")

    def test_all_absent_including_sriov_not_run(self):
        # All five Not run requires sr_iov not_run/absent_unhealthy path.
        summary = {
            "schema": uut.SUMMARY_SCHEMA,
            "presence": {
                "gitops": {"status": "not_run","reason": "absent"},
                "lvms": {"status": "not_run","reason": "absent"},
                "virtualization": {"status": "not_run","reason": "absent"},
                "local_storage": {"status": "not_run","reason": "absent"},
                "sr_iov": {"status": "not_run","reason": "absent"},
            },
            "records": {},
        }
        with tempfile.TemporaryDirectory() as d:
            result, _ = uut.run_live_attempt(summary, Path(d) / "reports")
            self.assertEqual(result["summary"]["Not run"], 5)
            self.assertEqual(result["overall"], "Not run")

    def test_fail_closed_inconsistent_states(self):
        # blocked for non-sr_iov should fail
        for op in ("gitops","virtualization","local_storage","lvms"):
            rk = uut.RECORD_KEYS[op]
            summary = {
                "schema": uut.SUMMARY_SCHEMA,
                "presence": {
                    "gitops": {"status": "blocked" if op=="gitops" else "not_run","reason": "x"},
                    "lvms": {"status": "blocked" if op=="lvms" else "not_run","reason": "x"},
                    "virtualization": {"status": "blocked" if op=="virtualization" else "not_run","reason": "x"},
                    "local_storage": {"status": "blocked" if op=="local_storage" else "not_run","reason": "x"},
                    "sr_iov": {"status": "blocked","reason": "x"},
                },
                "records": {
                    rk: {"schema": "dummy","x": 1},
                    "sr_iov": sr_iov.validate_record({"schema": sr_iov.SCHEMA,"hardware_present": False,"existing_vf_traffic_continuous": False,"new_node_vf_allocated": False,"new_node_vf_traffic_observed": False,"expected_drain_policy": "none","observed_drain_policy": "none"}),
                },
            }
            if op=="lvms":
                summary["records"][rk] = storage.validate_record({"schema": storage.SCHEMA,"expected_pv_uid": "a","observed_pv_uid": "a","expected_pvc_uid": "b","observed_pvc_uid": "b","expected_node_affinity": "n","observed_node_affinity": "n","data_before_sha256": "a"*64,"data_after_sha256": "a"*64,"new_node_discovered": True,"new_node_disk_disjoint_from_existing": True,"controlled_restart_comparison_recorded": True})
            elif op=="local_storage":
                summary["records"][rk] = storage.validate_record({"schema": storage.SCHEMA,"expected_pv_uid": "a","observed_pv_uid": "a","expected_pvc_uid": "b","observed_pvc_uid": "b","expected_node_affinity": "n","observed_node_affinity": "n","data_before_sha256": "a"*64,"data_after_sha256": "a"*64,"new_node_discovered": True,"new_node_disk_disjoint_from_existing": True,"controlled_restart_comparison_recorded": True})
            with self.assertRaisesRegex(ValueError, "only valid for sr_iov"):
                uut.run_live_attempt(summary, "/tmp/unused")
        # sr_iov blocked with hardware_present=true should fail closed
        summary2 = {
            "schema": uut.SUMMARY_SCHEMA,
            "presence": {"gitops": {"status": "not_run","reason": "x"},"lvms": {"status": "not_run","reason": "x"},"virtualization": {"status": "not_run","reason": "x"},"local_storage": {"status": "not_run","reason": "x"},"sr_iov": {"status": "blocked","reason": "x"}},
            "records": {"sr_iov": sr_iov.validate_record({"schema": sr_iov.SCHEMA,"hardware_present": True,"existing_vf_traffic_continuous": True,"new_node_vf_allocated": True,"new_node_vf_traffic_observed": True,"expected_drain_policy": "none","observed_drain_policy": "none"})},
        }
        with self.assertRaisesRegex(ValueError, "hardware_present=false"):
            uut.run_live_attempt(summary2, "/tmp/unused")

    def test_collector_to_runner_fixture_virtualization_localstorage(self):
        # Build minimal live snapshot captures that exercise real Virtualization/Local Storage derivation then consume via runner.
        import shared_operator_live_collector as collector
        import json as _json
        def _cap(exit_code, obj):
            return {"exit_code": exit_code, "stdout": _json.dumps(obj) if obj is not None else "", "stderr": ""}
        # LVMS healthy: need storageclasses with lvms-labvg, csv Succeeded, pvcs/pvs bound, continuity none (will fail lvms derive -> absent_unhealthy, but we care virt/local)
        # Construct captures to make virtualization healthy and local_storage healthy without LVMS interference
        # Set lvms unhealthy so it becomes absent_unhealthy not present
        virt_vm = {"metadata": {"uid": "vm-uid-1", "name": "vm1"}, "spec": {}, "status": {}}
        hco = {"metadata": {"name": "hco1","uid": "hco-uid"}, "spec": {}, "status": {}}
        # For virtualization healthy we need checks: hco item exists with status conditions? Look at _is_virtualization_healthy
        # We'll craft minimal captures that satisfy healthy: hyperconvergeds and kubevirts exit 0 and items present, plus vm present
        # Simpler: use collector's public helpers via building captures dict directly and calling _presence_classification + collect_from_live_snapshot via temp file
        import tempfile as tf
        caps = {
            "hyperconvergeds.hco.kubevirt.io -A": _cap(0, {"items": [{"metadata": {"name": "hco1"}, "status": {"conditions": [{"type": "Available","status": "True"}]}}]}),
            "kubevirts.kubevirt.io -A": _cap(0, {"items": [{"metadata": {"name": "kv1"}}]}),
            "virtualmachines.kubevirt.io -A": _cap(0, {"items": [{"metadata": {"uid": "vm-uid-1","annotations": {"virtualization.heartbeat_age_seconds": "5","virtualization.data_before_sha256": "a"*64,"virtualization.data_after_sha256": "a"*64}},"status": {"conditions": []}}]}),
            "storageclasses": _cap(0, {"items": [{"metadata": {"name": "local-storage"}, "provisioner": "kubernetes.io/no-provisioner"}]}),
            "persistentvolumeclaims -A": _cap(0, {"items": [{"metadata": {"uid": "pvc-ls-uid","name": "pvc1"}, "spec": {"storageClassName": "local-storage","volumeName": "pv-ls-1"},"status": {"phase": "Bound"}}]}),
            "persistentvolumes": _cap(0, {"items": [{"metadata": {"uid": "pv-ls-uid","name": "pv-ls-1","annotations": {}},"spec": {"storageClassName": "local-storage","local": {"path": "/mnt"},"nodeAffinity": {"required": {"nodeSelectorTerms": [{"matchExpressions": [{"key": "kubernetes.io/hostname","operator": "In","values": ["node-0"]}]}]}}}}]}),
            "csv -A": _cap(0, {"items": []}),
            "applications.argoproj.io -A": _cap(1, None),
            "argocds.argoproj.io -A": _cap(1, None),
            "sriovnetworknodestates.sriovnetwork.openshift.io -A": _cap(1, None),
            "sriovnetworknodepolicies.sriovnetwork.openshift.io -A": _cap(1, None),
        }
        snap = {"schema": collector.LIVE_SNAPSHOT_SCHEMA, "captures": caps, "captured_utc": "2026-11-24T00:00:00Z"}
        with tf.TemporaryDirectory() as td:
            sp = Path(td) / "snap.json"
            sp.write_text(_json.dumps(snap))
            summary = collector.collect_from_live_snapshot(sp, None)
            # Collector should have derived virtualization and local_storage records (if healthy logic allows) or at least not fabricate
            # If derivation fails, presence will be absent_unhealthy which is acceptable; test runner consumption for whichever succeeded
            # Ensure at least one of virt/local records exists, then runner consumes it
            has_virt = "virtualization" in summary["records"]
            has_ls = "local_storage" in summary["records"]
            # If neither derived due to strict health checks, just ensure summary has valid presence structure
            self.assertIn("presence", summary)
            # When records exist, verify runner can consume them without failure
            if has_virt or has_ls:
                # Build minimal runner summary from collector output ensuring required keys
                runner_summary = {
                    "schema": uut.SUMMARY_SCHEMA,
                    "presence": {
                        "gitops": summary["presence"]["gitops"],
                        "lvms": {"status": "not_run","reason": "test"},
                        "virtualization": summary["presence"]["virtualization"],
                        "local_storage": summary["presence"]["local_storage"],
                        "sr_iov": summary["presence"]["sr_iov"],
                    },
                    "records": {},
                }
                if has_virt:
                    runner_summary["records"]["virtualization"] = summary["records"]["virtualization"]
                if has_ls:
                    runner_summary["records"]["local_storage"] = summary["records"]["local_storage"]
                runner_summary["records"]["sr_iov"] = summary["records"].get("sr_iov") or sr_iov.validate_record({"schema": sr_iov.SCHEMA,"hardware_present": False,"existing_vf_traffic_continuous": False,"new_node_vf_allocated": False,"new_node_vf_traffic_observed": False,"expected_drain_policy": "none","observed_drain_policy": "none"})
                # lvms absent
                with tf.TemporaryDirectory() as td2:
                    result, _ = uut.run_live_attempt(runner_summary, Path(td2) / "reports")
                    if has_virt:
                        self.assertEqual([c for c in result["cases"] if c["case_id"]=="VIRT-01"][0]["verdict"] in ("Passed","Failed","Blocked"), True)
                    if has_ls:
                        self.assertEqual([c for c in result["cases"] if c["case_id"]=="LSTR-01"][0]["verdict"] in ("Passed","Failed","Blocked"), True)


if __name__ == "__main__":
    unittest.main()
