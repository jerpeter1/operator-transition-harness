#!/usr/bin/env python3
"""Offline tests for the read-only Virtualization adapter."""

from __future__ import annotations

import copy
import unittest

import virtualization_readonly_adapter as uut


def _record():
    return {
        "schema": uut.SCHEMA,
        "vm": {
            "expected_uid": "virt-uid-1",
            "observed_uid": "virt-uid-1",
            "heartbeat_age_seconds": 42,
            "heartbeat_max_age_seconds": 600,
            "observed_restart_count": 1,
            "expected_restart_count": 1,
            "data_before_sha256": "a" * 64,
            "data_after_sha256": "a" * 64,
        },
        "hco": {
            "desired_replicas": 3,
            "ready_replicas": 3,
            "expected_pdb_max_unavailable": 1,
            "observed_pdb_max_unavailable": 1,
            "placement_topology_key": "kubernetes.io/hostname",
            "ready_placement_values": ["master-0", "master-1", "master-2"],
            "roles": [
                {"name": "api", "ready": True},
                {"name": "controller", "ready": True},
                {"name": "web", "ready": True},
            ],
        },
    }


class VirtualizationReadonlyAdapterTests(unittest.TestCase):
    def test_valid_record_maps_all_assertions_to_passed(self):
        result = uut.observation(_record())
        self.assertEqual(len(result["assertions"]), len(uut.ASSERTIONS))
        self.assertTrue(all(item["outcome"] == "Passed" for item in result["assertions"]))
        self.assertEqual(
            [(item["id"], item["scope"]) for item in result["assertions"]],
            list(uut.ASSERTIONS),
        )

    def test_changed_vm_identity_fails(self):
        record = _record()
        record["vm"]["observed_uid"] = "replacement-uid"
        result = uut.observation(record)
        by_id = {item["id"]: item for item in result["assertions"]}
        self.assertEqual(by_id["vm_identity"]["outcome"], "Failed")

    def test_stale_heartbeat_fails(self):
        record = _record()
        record["vm"]["heartbeat_age_seconds"] = 601
        result = uut.observation(record)
        by_id = {item["id"]: item for item in result["assertions"]}
        self.assertEqual(by_id["vm_heartbeat"]["outcome"], "Failed")

    def test_restart_mismatch_and_data_corruption_fail(self):
        record = _record()
        record["vm"]["observed_restart_count"] = 2
        record["vm"]["data_after_sha256"] = "b" * 64
        result = uut.observation(record)
        by_id = {item["id"]: item for item in result["assertions"]}
        self.assertEqual(by_id["vm_restart_accounting"]["outcome"], "Failed")
        self.assertEqual(by_id["vm_data_integrity"]["outcome"], "Failed")

    def test_hco_replica_pdb_placement_and_role_failures(self):
        record = _record()
        record["hco"]["ready_replicas"] = 2
        record["hco"]["observed_pdb_max_unavailable"] = 2
        record["hco"]["ready_placement_values"] = ["master-0", "master-1", "master-1"]
        record["hco"]["roles"][2]["ready"] = False
        result = uut.observation(record)
        by_id = {item["id"]: item for item in result["assertions"]}
        for name in ("hco_ha_detection", "hco_replica_readiness", "hco_pdb_budget", "hco_placement", "hco_role_readiness"):
            self.assertEqual(by_id[name]["outcome"], "Failed", name)

    def test_placement_value_count_must_match_ready_replicas(self):
        record = _record()
        record["hco"]["ready_replicas"] = 2
        record["hco"]["ready_placement_values"] = ["master-0", "master-1", "master-2"]
        result = uut.observation(record)
        by_id = {item["id"]: item for item in result["assertions"]}
        self.assertEqual(by_id["hco_placement"]["outcome"], "Failed")

    def test_diagnostic_summary_is_allowlisted_and_deterministic(self):
        first = uut.diagnostic_summary(_record())
        second = uut.diagnostic_summary(copy.deepcopy(_record()))
        self.assertEqual(first, second)
        self.assertEqual(first["vm"]["heartbeat_age_seconds"], 42)
        self.assertEqual(first["hco"]["distinct_ready_placement_values"], 3)
        self.assertEqual(first["hco"]["ready_roles"], 3)

    def test_unknown_top_level_field_rejected(self):
        record = _record()
        record["surprise"] = True
        with self.assertRaisesRegex(ValueError, "extra=\\['surprise'\\]"):
            uut.validate_record(record)

    def test_malformed_digest_rejected(self):
        record = _record()
        record["vm"]["data_after_sha256"] = "not-a-digest"
        with self.assertRaisesRegex(ValueError, "data_after_sha256"):
            uut.validate_record(record)

    def test_duplicate_role_rejected(self):
        record = _record()
        record["hco"]["roles"][1]["name"] = record["hco"]["roles"][0]["name"]
        with self.assertRaisesRegex(ValueError, "duplicate HCO role"):
            uut.validate_record(record)

    def test_adapter_hooks_are_read_only_and_complete(self):
        record = _record()
        operator = {
            "inputs": [
                {"path": "virtualization.json", "sha256": "0" * 64}
            ]
        }
        snapshot = {"virtualization.json": __import__("json").dumps(record).encode()}
        hooks = uut.adapter()
        self.assertEqual(set(hooks), {"observe", "diagnose", "safe_stop", "cleanup"})
        observation = hooks["observe"](None, operator, snapshot)
        self.assertTrue(all(item["outcome"] == "Passed" for item in observation["assertions"]))
        self.assertEqual(hooks["diagnose"](None, operator, snapshot), "Passed")
        self.assertEqual(hooks["safe_stop"](None, operator, snapshot), "Not required")
        self.assertEqual(hooks["cleanup"](None, operator, snapshot), "Not required")

    def test_missing_virtualization_input_rejected(self):
        operator = {"inputs": [{"path": "virtualization.json", "sha256": "0" * 64}]}
        with self.assertRaisesRegex(ValueError, "missing from the snapshot"):
            uut.load_record(operator, {})


if __name__ == "__main__":
    unittest.main()
