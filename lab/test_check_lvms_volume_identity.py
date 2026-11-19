import copy
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from check_lvms_volume_identity import CONTRACT_SCHEMA, CAPTURE_SCHEMA, evaluate, main


class VolumeIdentityTests(unittest.TestCase):
    def setUp(self):
        self.contract = {"schema": CONTRACT_SCHEMA, "pvc_namespace": "storage",
                         "pvc_name": "data", "pv_name": "pv-data",
                         "storage_class_name": "lvms-local", "initial_node": "sno-0"}
        self.capture = {"schema": CAPTURE_SCHEMA,
                        "captured_at": "2026-11-16T12:00:00+00:00",
                        "pvc": {"metadata": {"namespace": "storage", "name": "data", "uid": "pvc-uid-1"},
                                "status": {"phase": "Bound"},
                                "spec": {"volumeName": "pv-data", "storageClassName": "lvms-local",
                                         "accessModes": ["ReadWriteOnce"], "volumeMode": "Filesystem"}},
                        "pv": {"metadata": {"name": "pv-data", "uid": "pv-uid-1"},
                               "status": {"phase": "Bound"},
                               "spec": {"storageClassName": "lvms-local",
                                        "accessModes": ["ReadWriteOnce"], "volumeMode": "Filesystem",
                                        "claimRef": {"namespace": "storage", "name": "data", "uid": "pvc-uid-1"},
                                        "csi": {"driver": "topolvm.io", "volumeHandle": "handle-abc"},
                                        "nodeAffinity": {"required": {"nodeSelectorTerms": [
                                            {"matchExpressions": [{"key": "topology.topolvm.io/node",
                                                                   "operator": "In", "values": ["sno-0"]}]}]}}}},
                        "storage_class": {"metadata": {"name": "lvms-local", "uid": "sc-uid-1"},
                                          "spec": {"provisioner": "topolvm.io"}},
                        "pod": {"metadata": {"namespace": "storage", "name": "consumer", "uid": "pod-uid-1"},
                                "status": {"phase": "Running", "conditions": [
                                    {"type": "Ready", "status": "True"}]},
                                "spec": {"nodeName": "sno-0", "volumes": [{"name": "store",
                                    "persistentVolumeClaim": {"claimName": "data"}}],
                                    "containers": [{"name": "reader", "volumeMounts": [
                                        {"name": "store", "mountPath": "/mnt/storage"}]}]}}}

    def result(self, before=None, after=None, contract=None):
        return evaluate(contract or self.contract,
                        copy.deepcopy(self.capture if before is None else before),
                        copy.deepcopy(self.capture if after is None else after))

    def test_pinned_volume_identity_and_placement_are_observed(self):
        result = self.result()
        self.assertEqual(result["verdict"], "Observed")
        self.assertEqual(result["before"]["mount_paths"], ["/mnt/storage"])
        self.assertFalse(result["pod_uid_changed"])
        self.assertEqual(result["differences"], [])

    def test_another_csi_driver_or_generic_hostname_affinity_is_not_lvms_evidence(self):
        wrong_driver = copy.deepcopy(self.capture)
        wrong_driver['pv']['spec']['csi']['driver'] = 'other.io'
        wrong_driver['storage_class']['spec']['provisioner'] = 'other.io'
        self.assertEqual(self.result(before=wrong_driver, after=wrong_driver)['verdict'], 'Failed')
        wrong_affinity = copy.deepcopy(self.capture)
        wrong_affinity['pv']['spec']['nodeAffinity']['required']['nodeSelectorTerms'][0][
            'matchExpressions'][0]['key'] = 'kubernetes.io/hostname'
        self.assertEqual(self.result(before=wrong_affinity, after=wrong_affinity)['verdict'], 'Failed')

    def test_reciprocal_binding_corruption_fails(self):
        bad = copy.deepcopy(self.capture)
        bad["pv"]["spec"]["claimRef"]["uid"] = "another-pvc-uid"
        result = self.result(after=bad)
        self.assertEqual(result["verdict"], "Failed")
        self.assertTrue(any("claimRef PVC UID" in item["problem"] for item in result["problems"]))

    def test_unbound_pv_fails(self):
        bad = copy.deepcopy(self.capture)
        bad["pv"]["status"]["phase"] = "Released"
        result = self.result(after=bad)
        self.assertEqual(result["verdict"], "Failed")
        self.assertTrue(any("PV phase" in item["problem"] for item in result["problems"]))

    def test_pvc_pv_uid_and_csi_handle_changes_fail(self):
        mutations = [
            (("pvc", "metadata", "uid"), "pvc-replaced"),
            (("pv", "metadata", "uid"), "pv-replaced"),
            (("pv", "spec", "csi", "volumeHandle"), "handle-replaced"),
        ]
        for path, value in mutations:
            bad = copy.deepcopy(self.capture)
            target = bad
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path):
                self.assertEqual(self.result(after=bad)["verdict"], "Failed")

    def test_node_affinity_change_and_migration_fail(self):
        bad = copy.deepcopy(self.capture)
        bad["pv"]["spec"]["nodeAffinity"]["required"]["nodeSelectorTerms"][0][
            "matchExpressions"][0]["values"] = ["sno-1"]
        result = self.result(after=bad)
        self.assertEqual(result["verdict"], "Failed")
        self.assertTrue(any("nodeAffinity" in item["problem"] for item in result["problems"]))

    def test_pod_scheduled_on_wrong_node_fails(self):
        bad = copy.deepcopy(self.capture)
        bad["pod"]["spec"]["nodeName"] = "sno-1"
        result = self.result(after=bad)
        self.assertEqual(result["verdict"], "Failed")
        self.assertTrue(any("scheduled hostname" in item["problem"] for item in result["problems"]))

    def test_missing_capture_is_blocked(self):
        result = evaluate(self.contract, self.capture, None)
        self.assertEqual(result["verdict"], "Blocked")
        self.assertTrue(any("capture missing" in item["problem"] for item in result["problems"]))

    def test_cli_serializes_missing_partial_fields_and_returns_blocked(self):
        partial = copy.deepcopy(self.capture)
        partial["pv"]["metadata"].pop("uid")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            contract_path, before_path, after_path = (root / name for name in
                                                       ("contract.json", "before.json", "after.json"))
            contract_path.write_text(json.dumps(self.contract))
            before_path.write_text(json.dumps(self.capture))
            after_path.write_text(json.dumps(partial))
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = main([str(contract_path), str(before_path), str(after_path)])
        output = json.loads(stdout.getvalue())
        self.assertEqual(code, 2)
        self.assertEqual(output["verdict"], "Blocked")
        self.assertIsNone(output["after"]["pv_uid"])
        self.assertTrue(any("PV UID: missing evidence" in item["problem"] for item in output["problems"]))

    def test_malformed_hostname_values_block_without_crashing(self):
        bad = copy.deepcopy(self.capture)
        bad["pv"]["spec"]["nodeAffinity"]["required"]["nodeSelectorTerms"][0][
            "matchExpressions"][0]["values"] = [{}]
        result = self.result(after=bad)
        self.assertEqual(result["verdict"], "Blocked")
        self.assertTrue(any("malformed hostname constraint" in item["problem"] for item in result["problems"]))

    def test_new_ready_consumer_pod_uid_is_recorded_but_allowed(self):
        after = copy.deepcopy(self.capture)
        after["pod"]["metadata"]["uid"] = "pod-restarted"
        result = self.result(after=after)
        self.assertEqual(result["verdict"], "Observed")
        self.assertTrue(result["pod_uid_changed"])
        self.assertEqual(result["differences"][0], {"field": "pod_uid", "before": "pod-uid-1",
                                                     "after": "pod-restarted", "allowed_replacement": True})

    def test_unexpected_but_mutually_consistent_claim_is_not_inferred(self):
        before = copy.deepcopy(self.capture)
        after = copy.deepcopy(self.capture)
        for capture in (before, after):
            capture["pvc"]["metadata"]["name"] = "surprise"
            capture["pvc"]["spec"]["volumeName"] = "other-pv"
            capture["pv"]["metadata"]["name"] = "other-pv"
            capture["pv"]["spec"]["claimRef"]["name"] = "surprise"
        result = self.result(before=before, after=after)
        self.assertEqual(result["verdict"], "Failed")
        self.assertTrue(any("PVC name" in item["problem"] for item in result["problems"]))


if __name__ == "__main__":
    unittest.main()
