#!/usr/bin/env python3
import copy, json, unittest
import storage_readonly_adapter as storage
import sr_iov_readonly_adapter as sr_iov

def storage_record():
    return {
        "schema": storage.SCHEMA, "expected_pv_uid": "pv-1", "observed_pv_uid": "pv-1",
        "expected_pvc_uid": "pvc-1", "observed_pvc_uid": "pvc-1",
        "expected_node_affinity": "master-0", "observed_node_affinity": "master-0",
        "data_before_sha256": "a"*64, "data_after_sha256": "a"*64,
        "new_node_discovered": True, "new_node_disk_disjoint_from_existing": True,
        "controlled_restart_comparison_recorded": True,
    }

def sr_iov_record():
    return {
        "schema": sr_iov.SCHEMA, "hardware_present": False,
        "existing_vf_traffic_continuous": False, "new_node_vf_allocated": False,
        "new_node_vf_traffic_observed": False,
        "expected_drain_policy": "none", "observed_drain_policy": "none",
    }

def sr_iov_present_record():
    """Passing SR-IOV record with hardware present; all checks true."""
    record = sr_iov_record()
    record["hardware_present"] = True
    record["existing_vf_traffic_continuous"] = True
    record["new_node_vf_allocated"] = True
    record["new_node_vf_traffic_observed"] = True
    # drain policy already matches (none == none)
    return record

class StorageAdapterTests(unittest.TestCase):
    def test_valid_storage_record(self):
        result = storage.observation(storage_record())
        self.assertTrue(all(x["outcome"] == "Passed" for x in result["assertions"]))
        self.assertEqual(len(result["assertions"]), 6)
    def test_storage_failures(self):
        record = storage_record(); record["observed_pv_uid"] = "new"; record["data_after_sha256"] = "b"*64
        record["new_node_disk_disjoint_from_existing"] = False
        by_id = {x["id"]: x for x in storage.observation(record)["assertions"]}
        for key in ("volume_identity", "volume_data_integrity", "disk_ownership_disjoint"):
            self.assertEqual(by_id[key]["outcome"], "Failed")
    def test_storage_adapter_reads_bound_input(self):
        operator = {"inputs": [{"path": "storage.json"}]}
        snapshot = {"storage.json": json.dumps(storage_record()).encode()}
        hooks = storage.adapter()
        self.assertTrue(all(x["outcome"] == "Passed" for x in hooks["observe"](None, operator, snapshot)["assertions"]))

class SrIovAdapterTests(unittest.TestCase):
    def test_missing_hardware_is_blocked_not_passed(self):
        result = sr_iov.observation(sr_iov_record())
        # Adapter returns Unknown for each assertion; contract maps this to Blocked verdict.
        self.assertTrue(all(x["outcome"] == "Unknown" for x in result["assertions"]))
        # Must not be Passed when hardware is absent.
        self.assertFalse(any(x["outcome"] == "Passed" for x in result["assertions"]))
    def test_present_hardware_evaluation(self):
        record = sr_iov_present_record()
        result = sr_iov.observation(record)
        self.assertTrue(all(x["outcome"] == "Passed" for x in result["assertions"]))
        self.assertEqual(len(result["assertions"]), 5)
    def test_present_hardware_failure(self):
        record = sr_iov_present_record(); record["new_node_vf_traffic_observed"] = False
        by_id = {x["id"]: x for x in sr_iov.observation(record)["assertions"]}
        self.assertEqual(by_id["new_node_vf_traffic"]["outcome"], "Failed")
        # hardware availability itself remains Passed while dependent check fails
        self.assertEqual(by_id["hardware_availability"]["outcome"], "Passed")
    def test_adapter_reads_bound_input(self):
        operator = {"inputs": [{"path": "sr-iov.json"}]}
        snapshot = {"sr-iov.json": json.dumps(sr_iov_record()).encode()}
        hooks = sr_iov.adapter()
        self.assertTrue(all(x["outcome"] == "Unknown" for x in hooks["observe"](None, operator, snapshot)["assertions"]))

if __name__ == "__main__": unittest.main()
