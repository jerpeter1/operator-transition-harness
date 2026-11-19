#!/usr/bin/env python3
"""Compact-fixture tests for Virtualization and Local Storage live collector.

The collector must derive real records from captured JSON when resources are
present and preserve Not-run semantics when absent, never synthesizing UIDs
or digests.
"""

import json
import tempfile
import unittest
from pathlib import Path

import shared_operator_live_collector as collector
import storage_readonly_adapter as storage
import virtualization_readonly_adapter as virt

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
    def test_virtualization_present_derives_real_uid_and_passes(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            _write_snapshot(snap, _virt_captures())
            summary = collector.collect_from_live_snapshot(snap)
            self.assertEqual(summary["presence"]["virtualization"]["status"], "present")
            rec = summary["records"]["virtualization"]
            self.assertEqual(rec["vm"]["expected_uid"], VIRT_VM_UID)
            self.assertEqual(rec["vm"]["observed_uid"], VIRT_VM_UID)
            self.assertEqual(rec["vm"]["heartbeat_age_seconds"], 42)
            self.assertEqual(rec["hco"]["desired_replicas"], 3)
            # Must be real digest (sha256 of spec, 64 hex)
            self.assertRegex(rec["vm"]["data_before_sha256"], r"[0-9a-f]{64}")
            self.assertEqual(rec["vm"]["data_before_sha256"], rec["vm"]["data_after_sha256"])
            self.assertTrue(all(a["outcome"]=="Passed" for a in virt.observation(rec)["assertions"]))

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

    def test_virtualization_digest_mismatch_fails_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            caps = _virt_captures()
            # Inject mismatch via annotations
            vm = json.loads(caps["virtualmachines.kubevirt.io -A"]["stdout"])["items"][0]
            vm["metadata"]["annotations"]["virtualization.data_before_sha256"] = "a"*64
            vm["metadata"]["annotations"]["virtualization.data_after_sha256"] = "b"*64
            caps["virtualmachines.kubevirt.io -A"] = _cap([vm])
            _write_snapshot(snap, caps)
            summary = collector.collect_from_live_snapshot(snap)
            rec = summary["records"]["virtualization"]
            self.assertNotEqual(rec["vm"]["data_before_sha256"], rec["vm"]["data_after_sha256"])
            by_id = {a["id"]: a for a in virt.observation(rec)["assertions"]}
            self.assertEqual(by_id["vm_data_integrity"]["outcome"], "Failed")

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

    def test_local_storage_present_derives_real_uids_and_passes(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            _write_snapshot(snap, _local_storage_captures())
            summary = collector.collect_from_live_snapshot(snap)
            self.assertEqual(summary["presence"]["local_storage"]["status"], "present")
            rec = summary["records"]["local_storage"]
            self.assertEqual(rec["expected_pvc_uid"], LOCAL_PVC_UID)
            self.assertEqual(rec["expected_pv_uid"], LOCAL_PV_UID)
            self.assertEqual(rec["expected_node_affinity"], LOCAL_NODE)
            self.assertRegex(rec["data_before_sha256"], r"[0-9a-f]{64}")
            self.assertEqual(rec["data_before_sha256"], rec["data_after_sha256"])
            self.assertTrue(all(a["outcome"]=="Passed" for a in storage.observation(rec)["assertions"]))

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

    def test_local_storage_digest_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            _write_snapshot(snap, _local_storage_captures(digest_mismatch=True))
            summary = collector.collect_from_live_snapshot(snap)
            rec = summary["records"]["local_storage"]
            self.assertNotEqual(rec["data_before_sha256"], rec["data_after_sha256"])
            by_id = {a["id"]: a for a in storage.observation(rec)["assertions"]}
            self.assertEqual(by_id["volume_data_integrity"]["outcome"], "Failed")

    def test_both_virt_and_local_present_together(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            virt_caps = _virt_captures()
            local_caps = _local_storage_captures()
            # Merge: local overrides storageclasses/pvc/pv, virt overrides hco/kv/vm
            merged = _base_captures()
            merged.update(virt_caps)
            # Preserve local storageclasses and csv merging
            merged["storageclasses"] = local_caps["storageclasses"]
            merged["csv -A"] = local_caps["csv -A"]
            merged["localvolumes.local.storage.openshift.io -A"] = local_caps["localvolumes.local.storage.openshift.io -A"]
            merged["localvolumesets.local.storage.openshift.io -A"] = local_caps["localvolumesets.local.storage.openshift.io -A"]
            # Merge PVCs/PVs: need both sets; for test use local PVCs plus virt irrelevant
            # Use local PVCs (they contain Bound local-storage)
            merged["persistentvolumeclaims -A"] = local_caps["persistentvolumeclaims -A"]
            merged["persistentvolumes"] = local_caps["persistentvolumes"]
            _write_snapshot(snap, merged)
            summary = collector.collect_from_live_snapshot(snap)
            self.assertEqual(summary["presence"]["virtualization"]["status"], "present")
            self.assertEqual(summary["presence"]["local_storage"]["status"], "present")
            self.assertIn("virtualization", summary["records"])
            self.assertIn("local_storage", summary["records"])

    def test_write_all_fixtures_includes_virt_and_local(self):
        with tempfile.TemporaryDirectory() as d:
            snap = Path(d)/"snap.json"
            caps = _virt_captures()
            local = _local_storage_captures()
            caps["storageclasses"] = local["storageclasses"]
            caps["csv -A"] = local["csv -A"]
            caps["localvolumes.local.storage.openshift.io -A"] = local["localvolumes.local.storage.openshift.io -A"]
            caps["persistentvolumeclaims -A"] = local["persistentvolumeclaims -A"]
            caps["persistentvolumes"] = local["persistentvolumes"]
            _write_snapshot(snap, caps)
            summary = collector.collect_from_live_snapshot(snap)
            out = Path(d)/"out"
            digests = collector.write_all_fixtures(summary, out)
            self.assertIn("virtualization", digests)
            self.assertIn("local_storage", digests)
            self.assertTrue((out/"virtualization.json").is_file())
            self.assertTrue((out/"local-storage.json").is_file())

if __name__ == "__main__":
    unittest.main()
