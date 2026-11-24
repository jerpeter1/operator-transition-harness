#!/usr/bin/env python3
"""Single-snapshot inventory must not become paired workload evidence."""

import json
import tempfile
import unittest
from pathlib import Path

import shared_operator_live_collector as collector
import shared_operator_live_attempt as attempt

# Compact fixture constants
VIRT_VM_UID = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
VIRT_VM_UID2 = "b2c3d4e5-f6a7-8901-bcde-f12345678901"
VIRT_HCO_UID = "hco-uid-virt-001"
LOCAL_PVC_UID = "local-pvc-uid-001"
LOCAL_PV_UID = "local-pv-uid-001"
LOCAL_NODE = "master-0"
LOCAL_NODE2 = "master-1"

def _cap(items, exit_code=0, stderr=""):
    if exit_code == 0:
        return {"exit_code": 0, "stdout": json.dumps({"items": items}), "stderr": ""}
    return {"exit_code": exit_code, "stdout": "", "stderr": stderr}

def _base_captures():
    # Minimal base without virt/local-storage
    return {
        "storageclasses": _cap([{"metadata": {"name": "lvms-labvg"}}]),
        "csv -A": _cap([{"metadata": {"name": "lvms-operator.v5.0.0"}, "status": {"phase": "Succeeded"}}]),
        "lvmclusters.lvm.topolvm.io -A": _cap([{"metadata": {"name": "operator-lab", "uid": "61321bd3-0fb3-430b-acb6-f814f5be8189"}, "status": {"state": "Ready", "conditions": [{"type": "ResourcesAvailable", "status": "True"}]}}]),
        "persistentvolumeclaims -A": _cap([]),
        "persistentvolumes": _cap([]),
        "pods -A": _cap([]),
        "hyperconvergeds.hco.kubevirt.io -A": _cap([], exit_code=1, stderr='error: no resource type "hyperconvergeds"'),
        "kubevirts.kubevirt.io -A": _cap([], exit_code=1, stderr='error: no resource type "kubevirts"'),
        "virtualmachines.kubevirt.io -A": _cap([], exit_code=1, stderr='error: no resource type "virtualmachines"'),
        "sriovnetworknodestates.sriovnetwork.openshift.io -A": _cap([], exit_code=1, stderr='error: no resource'),
        "sriovnetworknodepolicies.sriovnetwork.openshift.io -A": _cap([], exit_code=1, stderr='error: no resource'),
        "applications.argoproj.io -A": _cap([], exit_code=1, stderr='error: no resource'),
        "argocds.argoproj.io -A": _cap([], exit_code=1, stderr='error: no resource'),
        "localvolumes.local.storage.openshift.io -A": _cap([], exit_code=1, stderr='error: no resource'),
        "localvolumesets.local.storage.openshift.io -A": _cap([], exit_code=1, stderr='error: no resource'),
    }

def _virt_captures(*, with_vm=True, heartbeat_age=42, heartbeat_max=600, restart=1, placement_vals=None, roles=None, hco_ready=3):
    caps = _base_captures()
    placement_vals = placement_vals or ["master-0","master-1","master-2"]
    roles = roles or [{"name": "api", "ready": True}, {"name": "controller", "ready": True}, {"name": "web", "ready": True}]
    hco_item = {
        "apiVersion": "hco.kubevirt.io/v1beta1", "kind": "HyperConverged",
        "metadata": {"name": "hco-kubevirt-hyperconverged", "namespace": "openshift-cnv", "uid": VIRT_HCO_UID},
        "spec": {
            "desiredReplicas": 3,
            "expectedPdbMaxUnavailable": 1,
            "placementTopologyKey": "kubernetes.io/hostname",
            "readyPlacementValues": placement_vals,
            "roles": roles,
        },
        "status": {
            "readyReplicas": hco_ready,
            "observedPdbMaxUnavailable": 1,
            "readyPlacementValues": placement_vals,
            "conditions": [{"type": "Available", "status": "True"}],
        }
    }
    kv_item = {
        "apiVersion": "kubevirt.io/v1", "kind": "KubeVirt",
        "metadata": {"name": "kubevirt-kubevirt-hyperconverged", "namespace": "openshift-cnv", "uid": "kv-uid-1"},
        "spec": {}, "status": {"phase": "Deployed"}
    }
    caps["hyperconvergeds.hco.kubevirt.io -A"] = _cap([hco_item])
    caps["kubevirts.kubevirt.io -A"] = _cap([kv_item])
    if with_vm:
        vm_item = {
            "apiVersion": "kubevirt.io/v1", "kind": "VirtualMachine",
            "metadata": {"name": "test-vm", "namespace": "openshift-cnv", "uid": VIRT_VM_UID, "annotations": {}},
            "spec": {
                "running": True,
                "template": {"spec": {"domain": {"resources": {"requests": {"memory": "2Gi"}}}}},
                "expectedRestartCount": restart,
            },
            "status": {
                "heartbeatAgeSeconds": heartbeat_age,
                "heartbeatMaxAgeSeconds": heartbeat_max,
                "restartCount": restart,
            }
        }
        caps["virtualmachines.kubevirt.io -A"] = _cap([vm_item])
    else:
        caps["virtualmachines.kubevirt.io -A"] = _cap([], exit_code=0, stderr="")
        # Empty items but exit 0 => will be considered not healthy
        caps["virtualmachines.kubevirt.io -A"]["stdout"] = json.dumps({"items": []})
    return caps

def _local_storage_captures(*, with_lv=True, with_second_pv=True, digest_mismatch=False):
    caps = _base_captures()
    # StorageClass local-storage
    caps["storageclasses"] = _cap([
        {"metadata": {"name": "lvms-labvg"}},
        {"metadata": {"name": "local-storage"}, "provisioner": "kubernetes.io/no-provisioner", "volumeBindingMode": "WaitForFirstConsumer"}
    ])
    caps["csv -A"] = _cap([
        {"metadata": {"name": "lvms-operator.v5.0.0"}, "status": {"phase": "Succeeded"}},
        {"metadata": {"name": "local-storage-operator.v4.14.0"}, "status": {"phase": "Succeeded"}},
    ])
    if with_lv:
        lv_item = {
            "apiVersion": "local.storage.openshift.io/v1", "kind": "LocalVolume",
            "metadata": {"name": "local-disks", "namespace": "openshift-local-storage", "uid": "lv-uid-1"},
            "spec": {"storageClassDevices": [{"storageClassName": "local-storage", "volumeMode": "Filesystem", "devicePaths": ["/dev/vdb"]}]},
            "status": {"nodeStatus": [{"node": LOCAL_NODE}, {"node": LOCAL_NODE2}, {"node": "master-2"}]}
        }
        caps["localvolumes.local.storage.openshift.io -A"] = _cap([lv_item])
        caps["localvolumesets.local.storage.openshift.io -A"] = _cap([], exit_code=1, stderr="no lvs")
    # PVCs/PVs
    pvc_items = [
        {
            "apiVersion": "v1", "kind": "PersistentVolumeClaim",
            "metadata": {"name": "local-pvc-1", "namespace": "openshift-local-storage", "uid": LOCAL_PVC_UID},
            "spec": {"storageClassName": "local-storage", "volumeName": "pvc-local-1", "accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": "10Gi"}}},
            "status": {"phase": "Bound"}
        }
    ]
    pv_items = [
        {
            "apiVersion": "v1", "kind": "PersistentVolume",
            "metadata": {"name": "pvc-local-1", "uid": LOCAL_PV_UID, "annotations": {}},
            "spec": {
                "storageClassName": "local-storage",
                "capacity": {"storage": "10Gi"},
                "accessModes": ["ReadWriteOnce"],
                "nodeAffinity": {"required": {"nodeSelectorTerms": [{"matchExpressions": [{"key": "kubernetes.io/hostname", "operator": "In", "values": [LOCAL_NODE]}]}]}},
                "local": {"path": "/mnt/local-storage/disk1"},
                "persistentVolumeReclaimPolicy": "Delete",
            },
            "status": {"phase": "Bound"}
        }
    ]
    if with_second_pv:
        pv_items.append({
            "apiVersion": "v1", "kind": "PersistentVolume",
            "metadata": {"name": "pvc-local-2", "uid": "local-pv-uid-002", "annotations": {}},
            "spec": {
                "storageClassName": "local-storage",
                "capacity": {"storage": "10Gi"},
                "nodeAffinity": {"required": {"nodeSelectorTerms": [{"matchExpressions": [{"key": "kubernetes.io/hostname", "operator": "In", "values": [LOCAL_NODE2]}]}]}},
                "local": {"path": "/mnt/local-storage/disk2"},
            },
            "status": {"phase": "Bound"}
        })
        pvc_items.append({
            "apiVersion": "v1", "kind": "PersistentVolumeClaim",
            "metadata": {"name": "local-pvc-2", "namespace": "openshift-local-storage", "uid": "local-pvc-uid-002"},
            "spec": {"storageClassName": "local-storage", "volumeName": "pvc-local-2"},
            "status": {"phase": "Bound"}
        })
    # For digest mismatch test, set annotations
    if digest_mismatch:
        pv_items[0]["metadata"]["annotations"]["local-storage.data_before_sha256"] = "a"*64
        pv_items[0]["metadata"]["annotations"]["local-storage.data_after_sha256"] = "b"*64

    caps["persistentvolumeclaims -A"] = _cap(pvc_items)
    caps["persistentvolumes"] = _cap(pv_items)
    return caps

def _write_snapshot(path, captures, continuity=None):
    snap = {
        "schema": "shared-operator-live-resource-snapshot-v2",
        "captured_utc": "2026-11-19T18:07:25.864140+00:00",
        "scope": "compact test",
        "captures": captures,
    }
    Path(path).write_text(json.dumps(snap), encoding="utf-8")
    if continuity:
        Path(continuity).write_text(json.dumps(continuity), encoding="utf-8")

class VirtLocalStorageTests(unittest.TestCase):
    def test_virtualization_present_inventory_cannot_prove_workload_continuity(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            _write_snapshot(snap, _virt_captures())
            summary = collector.collect_from_live_snapshot(snap)
            self.assertEqual(summary["presence"]["virtualization"]["status"], "absent_unhealthy")
            self.assertTrue(summary["virtualization_health_details"]["inventory_present"])
            self.assertIn("paired", summary["presence"]["virtualization"]["reason"])
            self.assertNotIn("virtualization", summary["records"])

    def test_virtualization_absent_preserves_not_run(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            _write_snapshot(snap, _base_captures())
            summary = collector.collect_from_live_snapshot(snap)
            self.assertEqual(summary["presence"]["virtualization"]["status"], "not_run")
            self.assertNotIn("virtualization", summary["records"])

    def test_virtualization_does_not_synthesize_when_vm_missing(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            _write_snapshot(snap, _virt_captures(with_vm=False))
            summary = collector.collect_from_live_snapshot(snap)
            # With VM absent, healthy check fails -> Not run, no synthetic record
            self.assertEqual(summary["presence"]["virtualization"]["status"], "not_run")
            self.assertNotIn("virtualization", summary["records"])
            # Ensure we didn't synthesize a fake UID
            self.assertNotIn("virt-vm-uid", json.dumps(summary))

    def test_virtualization_snapshot_annotations_do_not_substitute_for_guest_probes(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            caps = _virt_captures()
            vm = json.loads(caps["virtualmachines.kubevirt.io -A"]["stdout"])["items"][0]
            vm["metadata"]["annotations"].update({"virtualization.data_before_sha256":"a"*64,
                                                   "virtualization.data_after_sha256":"a"*64})
            caps["virtualmachines.kubevirt.io -A"] = _cap([vm])
            _write_snapshot(snap, caps)
            summary = collector.collect_from_live_snapshot(snap)
            self.assertNotIn("virtualization", summary["records"])

    def test_virtualization_synthetic_digest_rejected(self):
        with self.assertRaises(ValueError):
            collector.build_virtualization_record(
                expected_uid="u1", observed_uid="u1",
                heartbeat_age_seconds=10, heartbeat_max_age_seconds=600,
                observed_restart_count=0, expected_restart_count=0,
                data_before_sha256="not-a-digest", data_after_sha256="not-a-digest",
                desired_replicas=3, ready_replicas=3,
                expected_pdb_max_unavailable=1, observed_pdb_max_unavailable=1,
                placement_topology_key="k", ready_placement_values=["a","b","c"],
                roles=[{"name":"api","ready":True}]
            )

    def test_local_storage_inventory_cannot_prove_disks_or_restart(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            _write_snapshot(snap, _local_storage_captures())
            summary = collector.collect_from_live_snapshot(snap)
            self.assertEqual(summary["presence"]["local_storage"]["status"], "absent_unhealthy")
            self.assertTrue(summary["local_storage_health_details"]["inventory_present"])
            self.assertIn("restart evidence", summary["presence"]["local_storage"]["reason"])
            self.assertNotIn("local_storage", summary["records"])

    def test_local_storage_absent_preserves_not_run(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            _write_snapshot(snap, _base_captures())
            summary = collector.collect_from_live_snapshot(snap)
            self.assertEqual(summary["presence"]["local_storage"]["status"], "not_run")
            self.assertNotIn("local_storage", summary["records"])

    def test_local_storage_does_not_synthesize_when_pvc_missing(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            caps = _local_storage_captures()
            # Remove PVCs
            caps["persistentvolumeclaims -A"] = _cap([])
            caps["persistentvolumes"] = _cap([])
            _write_snapshot(snap, caps)
            summary = collector.collect_from_live_snapshot(snap)
            # Healthy check fails because no Bound PVC, so Not run, no synthetic
            self.assertEqual(summary["presence"]["local_storage"]["status"], "not_run")
            self.assertNotIn("local_storage", summary["records"])

    def test_local_storage_snapshot_annotations_do_not_substitute_for_reads(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            _write_snapshot(snap, _local_storage_captures(digest_mismatch=True))
            summary = collector.collect_from_live_snapshot(snap)
            self.assertNotIn("local_storage", summary["records"])

    def test_snapshot_to_attempt_cannot_pass_unmeasured_cases(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            caps = _local_storage_captures()
            caps.update({k:v for k,v in _virt_captures().items()
                         if k.startswith(("hyperconvergeds", "kubevirts", "virtualmachines"))})
            caps["sriovnetworknodestates.sriovnetwork.openshift.io -A"] = _cap([{"metadata": {"name": "node"}}])
            caps["sriovnetworknodepolicies.sriovnetwork.openshift.io -A"] = _cap([{"metadata": {"name": "policy"}}])
            _write_snapshot(snap, caps)
            summary = collector.collect_from_live_snapshot(snap)
            self.assertIn("peer unverified", summary["presence"]["sr_iov"]["reason"])
            result, _ = attempt.run_live_attempt(summary, Path(d)/"report")
            by_operator = {case["operator"]: case["verdict"] for case in result["cases"]}
            self.assertEqual((by_operator["virtualization"], by_operator["local_storage"], by_operator["sr_iov"]),
                             ("Not run", "Not run", "Blocked"))
            self.assertEqual(result["overall"], "Blocked")

if __name__ == "__main__":
    unittest.main()
