import copy
import json
import tempfile
import unittest
from pathlib import Path

import check_lvms_new_node_provisioning as evaluator
import lvms_data_probe as data_probe


class NewNodeProvisioningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.evidence = {
            "schema": evaluator.INPUT_SCHEMA,
            "baseline": {"pv_uid": "baseline-pv-uid", "volume_handle": "baseline-handle",
                         "storage_class_uid": "sc-uid-lvms"},
            "expected_image": "registry.example/lvms-probe@sha256:" + "a" * 64,
            "nodes": {node: self.node_entry(node, index)
                      for index, node in enumerate(evaluator.NODE_NAMES, 1)},
        }

    def tearDown(self):
        self.temp.cleanup()

    def write_jsonl(self, path, items):
        path.write_bytes(b"".join(data_probe.canonical(item) + b"\n" for item in items))

    def node_entry(self, node, index):
        run_id = f"lvms02-{node}-unique"
        data_path = self.root / f"{node}-data.jsonl"
        witness_path = self.root / f"{node}-witness.jsonl"
        record = dict(data_probe.record_for(run_id, 1), written_at="2026-11-16T15:00:00+00:00")
        ack = {"schema": data_probe.ACK_SCHEMA, "run_id": run_id, "sequence": 1,
               "checksum_sha256": record["checksum_sha256"],
               "acknowledged_at": "2026-11-16T15:00:01+00:00", "restart_id": f"writer-{node}"}
        self.write_jsonl(data_path, [record])
        self.write_jsonl(witness_path, [ack])
        claim_name = f"pvc-{node}"
        pv_name = f"pv-{node}"
        handle = f"csi-handle-{node}"
        volume_mount = {"name": "data", "mountPath": "/data"}
        command = ["python3", "-u", "/probe/lvms_data_probe.py", "write",
                   "--data", f"/data/{run_id}.jsonl", "--run-id", run_id,
                   "--duration", "10", "--interval", "1"]
        writer = {"name": "writer",
                  "image": "registry.example/lvms-probe@sha256:" + "a" * 64,
                  "command": command, "volumeMounts": [volume_mount]}
        spec = {"restartPolicy": "Never",
                "nodeSelector": {"kubernetes.io/hostname": node},
                "volumes": [{"name": "data", "persistentVolumeClaim": {"claimName": claim_name}}],
                "containers": [writer]}
        desired_spec = copy.deepcopy(spec)
        actual_spec = copy.deepcopy(spec,)
        actual_spec["nodeName"] = node
        contract = {"schema": "lvms-volume-identity-contract-v1",
                    "pvc_namespace": "operator-lab-lvms", "pvc_name": claim_name,
                    "pv_name": pv_name, "storage_class_name": "lvms-labvg",
                    "initial_node": node}
        capture = {"schema": "lvms-volume-identity-capture-v1",
                   "captured_at": "2026-11-16T15:01:00+00:00",
                   "pvc": {"metadata": {"namespace": contract["pvc_namespace"],
                                         "name": claim_name, "uid": f"pvc-uid-{node}"},
                           "status": {"phase": "Bound"},
                           "spec": {"volumeName": pv_name, "storageClassName": "lvms-labvg",
                                    "accessModes": ["ReadWriteOnce"], "volumeMode": "Filesystem"}},
                   "pv": {"metadata": {"name": pv_name, "uid": f"pv-uid-{node}"},
                          "status": {"phase": "Bound"},
                          "spec": {"storageClassName": "lvms-labvg", "volumeMode": "Filesystem",
                                   "accessModes": ["ReadWriteOnce"],
                                   "claimRef": {"namespace": contract["pvc_namespace"],
                                                "name": claim_name, "uid": f"pvc-uid-{node}"},
                                   "csi": {"driver": "topolvm.io", "volumeHandle": handle},
                                   "nodeAffinity": {"required": {"nodeSelectorTerms": [
                                       {"matchExpressions": [{"key": "topology.topolvm.io/node",
                                                              "operator": "In", "values": [node]}]}]}}}},
                   "storage_class": {"metadata": {"name": "lvms-labvg", "uid": "sc-uid-lvms"},
                                     "spec": {"provisioner": "topolvm.io"},
                                     "volumeBindingMode": "WaitForFirstConsumer"},
                   "pod": {"metadata": {"namespace": contract["pvc_namespace"],
                                         "name": f"writer-{node}", "uid": f"pod-uid-{node}"},
                           "status": {"phase": "Running", "conditions": [
                               {"type": "Ready", "status": "True"}]},
                           "spec": actual_spec}}
        return {"contract": contract, "capture": capture,
                "desired_pod_spec": desired_spec, "run_id": run_id,
                "data_path": str(data_path), "witness_path": str(witness_path),
                "high_water": 1}

    def test_both_added_nodes_are_independently_observed(self):
        result = evaluator.evaluate(self.evidence)
        self.assertEqual(result["assessment"], "Observed")
        for node in evaluator.NODE_NAMES:
            self.assertEqual(result["nodes"][node]["assessment"], "Observed")
            self.assertEqual(result["nodes"][node]["data_verification"]["assessment"], "Passed")
            self.assertEqual(result["nodes"][node]["data_verification"]["acknowledged_records"], 1)

    def test_missing_second_node_blocks_complete_case_evidence(self):
        evidence = copy.deepcopy(self.evidence)
        del evidence["nodes"]["master-2"]
        result = evaluator.evaluate(evidence)
        self.assertEqual(result["assessment"], "Blocked")
        self.assertEqual(result["nodes"]["master-1"]["assessment"], "Observed")
        self.assertEqual(result["nodes"]["master-2"]["assessment"], "Blocked")

    def test_wrong_actual_placement_fails(self):
        evidence = copy.deepcopy(self.evidence)
        evidence["nodes"]["master-1"]["capture"]["pod"]["spec"]["nodeName"] = "master-2"
        result = evaluator.evaluate(evidence)
        self.assertEqual(result["assessment"], "Failed")
        self.assertEqual(result["nodes"]["master-1"]["assessment"], "Failed")

    def test_new_nodes_cannot_reuse_pv_or_handle(self):
        evidence = copy.deepcopy(self.evidence)
        first = evidence["nodes"]["master-1"]["capture"]["pv"]
        second = evidence["nodes"]["master-2"]["capture"]["pv"]
        second["metadata"]["uid"] = first["metadata"]["uid"]
        second["spec"]["csi"]["volumeHandle"] = first["spec"]["csi"]["volumeHandle"]
        result = evaluator.evaluate(evidence)
        self.assertEqual(result["assessment"], "Failed")
        self.assertTrue(any("reuse a PV UID" in item["problem"] for item in result["problems"]))
        self.assertTrue(any("reuse a CSI volumeHandle" in item["problem"] for item in result["problems"]))

    def test_acknowledged_data_failure_survives_missing_other_node(self):
        evidence = copy.deepcopy(self.evidence)
        first = evidence["nodes"]["master-1"]
        rows = data_probe.read_jsonl(first["data_path"], "data")
        rows[0]["payload"] = "0" * 64
        self.write_jsonl(Path(first["data_path"]), rows)
        del evidence["nodes"]["master-2"]
        result = evaluator.evaluate(evidence)
        self.assertEqual(result["assessment"], "Failed")
        self.assertEqual(result["nodes"]["master-1"]["data_verification"]["assessment"], "Failed")
        self.assertEqual(result["nodes"]["master-2"]["assessment"], "Blocked")

    def test_wffc_bypass_and_authored_node_name_fail(self):
        for mutate in ("volume_binding_mode", "node_name"):
            evidence = copy.deepcopy(self.evidence)
            if mutate == "volume_binding_mode":
                evidence["nodes"]["master-1"]["capture"]["storage_class"][
                    "volumeBindingMode"] = "Immediate"
            else:
                evidence["nodes"]["master-1"]["desired_pod_spec"]["nodeName"] = "master-1"
            with self.subTest(mutate=mutate):
                result = evaluator.evaluate(evidence)
                self.assertEqual(result["assessment"], "Failed")

    def test_precomputed_green_boolean_cannot_replace_missing_files(self):
        evidence = copy.deepcopy(self.evidence)
        node = evidence["nodes"]["master-1"]
        node["verification"] = {"assessment": "Passed", "witness_complete": True}
        node["data_path"] = str(self.root / "missing-data.jsonl")
        result = evaluator.evaluate(evidence)
        self.assertEqual(result["assessment"], "Blocked")
        self.assertEqual(result["nodes"]["master-1"]["data_verification"], None)

    def test_baseline_identity_is_required_and_cannot_be_reused(self):
        evidence = copy.deepcopy(self.evidence)
        evidence["baseline"].pop("pv_uid")
        result = evaluator.evaluate(evidence)
        self.assertEqual(result["assessment"], "Blocked")
        reused = copy.deepcopy(self.evidence)
        reused["nodes"]["master-1"]["capture"]["pv"]["metadata"]["uid"] = "baseline-pv-uid"
        result = evaluator.evaluate(reused)
        self.assertEqual(result["assessment"], "Failed")

    def test_writer_image_must_match_explicit_expected_digest(self):
        evidence = copy.deepcopy(self.evidence)
        evidence["expected_image"] = "registry.example/other@sha256:" + "b" * 64
        result = evaluator.evaluate(evidence)
        self.assertEqual(result["assessment"], "Failed")
        self.assertTrue(any("differs from expected_image" in item["problem"]
                            for item in result["problems"]))

    def test_writer_data_path_must_be_below_mount_not_equal_to_it(self):
        evidence = copy.deepcopy(self.evidence)
        node = evidence["nodes"]["master-1"]
        for spec in (node["desired_pod_spec"], node["capture"]["pod"]["spec"]):
            spec["containers"][0]["command"][spec["containers"][0]["command"].index("--data") + 1] = "/data"
        result = evaluator.evaluate(evidence)
        self.assertEqual(result["assessment"], "Failed")
        self.assertTrue(any("strictly below a PVC mount" in item["problem"]
                            for item in result["problems"]))

    def test_new_nodes_must_keep_baseline_storage_class_uid(self):
        evidence = copy.deepcopy(self.evidence)
        evidence["baseline"]["storage_class_uid"] = "sc-replaced"
        result = evaluator.evaluate(evidence)
        self.assertEqual(result["assessment"], "Failed")
        self.assertTrue(any("StorageClass UID differs" in item["problem"]
                            for item in result["problems"]))


if __name__ == "__main__":
    unittest.main()
