#!/usr/bin/env python3
"""Focused offline tests for the live collector with real-evidence semantics.

The collector must:
* derive LVMS records from real PV/PVC UIDs and continuity digests,
* map GitOps/Virtualization/Local Storage absence to Not run,
* map SR-IOV absence/hardware unavailability to Blocked,
* never synthesize passing UIDs or digests.
"""

from __future__ import annotations

import csv
import json
import hashlib
import tempfile
import unittest
from pathlib import Path

import shared_operator_live_collector as collector
import gitops_readonly_adapter as gitops
import storage_readonly_adapter as storage
import virtualization_readonly_adapter as virtualization
import sr_iov_readonly_adapter as sr_iov

# Compact fixture helpers ----------------------------------------------------

LIVE_PVC_UID = "6cf220a7-ba44-49c8-948d-3e9da1617294"
LIVE_PV_UID = "4471742d-c7b8-4cfa-85c1-01a7efdd6f49"
LIVE_NODE = "master-0"
CONTINUITY_BEFORE = "fd00ebe1b0ab846b7492550c3290b50caaf77bd336681f02286637a4e858a8f3"
CONTINUITY_AFTER = "fd00ebe1b0ab846b7492550c3290b50caaf77bd336681f02286637a4e858a8f3"
CONTINUITY_BEFORE_DIFF = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

def _lvms_captures(*, lvms_healthy: bool = True, with_local_storage: bool = False, with_sriov: bool = False,
                   with_virt: bool = False, with_gitops: bool = False) -> dict[str, dict]:
    """Return a minimal captures dict for compact tests."""
    pvcs = [
        {
            "apiVersion": "v1", "kind": "PersistentVolumeClaim",
            "metadata": {"name": "continuity", "namespace": "operator-lab-lvms", "uid": LIVE_PVC_UID},
            "spec": {"storageClassName": "lvms-labvg", "volumeName": "pvc-6cf220a7-ba44-49c8-948d-3e9da1617294"},
            "status": {"phase": "Bound"},
        },
    ]
    pvs = [
        {
            "apiVersion": "v1", "kind": "PersistentVolume",
            "metadata": {"name": "pvc-6cf220a7-ba44-49c8-948d-3e9da1617294", "uid": LIVE_PV_UID},
            "spec": {
                "storageClassName": "lvms-labvg",
                "claimRef": {"name": "continuity", "namespace": "operator-lab-lvms"},
                "nodeAffinity": {"required": {"nodeSelectorTerms": [{"matchExpressions": [{"key": "topology.topolvm.io/node", "operator": "In", "values": [LIVE_NODE]}]}]}},
                "csi": {"driver": "topolvm.io", "volumeHandle": "50d3fcb8-8ad8-4356-942c-0e5995f8f290"},
            },
            "status": {"phase": "Bound"},
        },
    ]
    # Add extra PVs for new_node_discovered
    if lvms_healthy:
        pvs.append({
            "apiVersion": "v1", "kind": "PersistentVolume",
            "metadata": {"name": "pvc-extra", "uid": "extra-pv-uid-1234"},
            "spec": {
                "storageClassName": "lvms-labvg",
                "claimRef": {"name": "extra", "namespace": "operator-lab-lvms"},
                "nodeAffinity": {"required": {"nodeSelectorTerms": [{"matchExpressions": [{"key": "topology.topolvm.io/node", "operator": "In", "values": ["master-1"]}]}]}},
                "csi": {"driver": "topolvm.io", "volumeHandle": "extra-handle"},
            },
            "status": {"phase": "Bound"},
        })

    def _cap(items: list, exit_code: int = 0, stderr: str = "") -> dict:
        if exit_code == 0:
            return {"exit_code": 0, "stdout": json.dumps({"items": items}), "stderr": ""}
        return {"exit_code": exit_code, "stdout": "", "stderr": stderr}

    captures: dict[str, dict] = {
        "storageclasses": _cap([{"metadata": {"name": "lvms-labvg"}}]),
        "csv -A": _cap([{"metadata": {"name": "lvms-operator.v5.0.0"}, "status": {"phase": "Succeeded"}}]),
"lvmclusters.lvm.topolvm.io -A": _cap([{"metadata": {"name": "operator-lab", "uid": "61321bd3-0fb3-430b-acb6-f814f5be8189"}, "status": {"state": "Ready", "ready": True, "conditions": [{"type": "ResourcesAvailable", "status": "True"}, {"type": "VolumeGroupsReady", "status": "True"}], "deviceClassStatuses": [{"name": "labvg", "nodeStatus": [{"node": "master-0"}, {"node": "master-1"}]}]}}]),
        "persistentvolumeclaims -A": _cap(pvcs),
        "persistentvolumes": _cap(pvs),
        "pods -A": _cap([]),
        "nodes": _cap([]),
        "clusteroperators": _cap([]),
        "clusterversion": _cap([]),
        "infrastructure": _cap([]),
        "subscriptions.operators.coreos.com -A": _cap([]),
    }
    # Optional operators
    if with_local_storage:
        captures["storageclasses"] = _cap([{"metadata": {"name": "lvms-labvg"}}, {"metadata": {"name": "local-storage"}}])
        captures["csv -A"] = _cap([{"metadata": {"name": "lvms-operator.v5.0.0"}, "status": {"phase": "Succeeded"}},
                                   {"metadata": {"name": "local-storage-operator.v5.0.0"}, "status": {"phase": "Succeeded"}}])
    # Default absent for virt/gitops/sriov
    captures["hyperconvergeds.hco.kubevirt.io -A"] = _cap([], exit_code=1, stderr='error: the server doesn\'t have a resource type "hyperconvergeds" in group "hco.kubevirt.io"')
    captures["kubevirts.kubevirt.io -A"] = _cap([], exit_code=1, stderr='error: the server doesn\'t have a resource type "kubevirts" in group "kubevirt.io"')
    captures["applications.argoproj.io -A"] = _cap([], exit_code=1, stderr='error: the server doesn\'t have a resource type "applications" in group "argoproj.io"')
    captures["argocds.argoproj.io -A"] = _cap([], exit_code=1, stderr='error: the server doesn\'t have a resource type "argocds" in group "argoproj.io"')
    captures["sriovnetworknodestates.sriovnetwork.openshift.io -A"] = _cap([], exit_code=1, stderr='error: the server doesn\'t have a resource type "sriovnetworknodestates" in group "sriovnetwork.openshift.io"')
    captures["sriovnetworknodepolicies.sriovnetwork.openshift.io -A"] = _cap([], exit_code=1, stderr='error: the server doesn\'t have a resource type "sriovnetworknodepolicies" in group "sriovnetwork.openshift.io"')

    if with_virt:
        captures["hyperconvergeds.hco.kubevirt.io -A"] = _cap([{"metadata": {"name": "hco"}}])
        captures["kubevirts.kubevirt.io -A"] = _cap([{"metadata": {"name": "kv"}}])
    if with_gitops:
        captures["applications.argoproj.io -A"] = _cap([{"metadata": {"name": "app"}}])
        captures["argocds.argoproj.io -A"] = _cap([{"metadata": {"name": "argocd"}}])
    if with_sriov:
        captures["sriovnetworknodestates.sriovnetwork.openshift.io -A"] = _cap([{"metadata": {"name": "sriov-state"}}])
        captures["sriovnetworknodepolicies.sriovnetwork.openshift.io -A"] = _cap([{"metadata": {"name": "sriov-policy"}}])

    # Simulate unhealthy LVMS by breaking CSV
    if not lvms_healthy:
        captures["csv -A"] = _cap([{"metadata": {"name": "lvms-operator.v5.0.0"}, "status": {"phase": "Failed"}}])

    return captures


def _write_live_snapshot(path: Path, captures: dict, continuity_path: Path | None = None):
    snap = {
        "schema": "shared-operator-live-resource-snapshot-v2",
        "captured_utc": "2026-11-19T18:07:25.864140+00:00",
        "scope": "compact test snapshot",
        "captures": captures,
    }
    path.write_text(json.dumps(snap), encoding="utf-8")
    if continuity_path is not None:
        cont = {
            "schema": "shared-operator-live-lvms-continuity-data-read-v1",
            "captured_utc": "2026-11-19T18:13:11.277106+00:00",
            "scope": "compact continuity",
            "listing": {"command": "find /data", "exit": 0, "stdout": "/data/record-1.json"},
            "before": {"command": "hash before", "exit": 0, "stdout": json.dumps({"rows": [{"path": "/data/record-1.json", "size": 246, "sha256": "fa7bfec8768960ad5750be3b6a8ed414c3cb7a7342a8761634fc6e397f705c87"}], "aggregate_sha256": CONTINUITY_BEFORE})},
            "after": {"command": "hash after", "exit": 0, "stdout": json.dumps({"rows": [{"path": "/data/record-1.json", "size": 246, "sha256": "fa7bfec8768960ad5750be3b6a8ed414c3cb7a7342a8761634fc6e397f705c87"}], "aggregate_sha256": CONTINUITY_AFTER})},
        }
        continuity_path.write_text(json.dumps(cont), encoding="utf-8")


def _write_legacy_dir(root: Path, *, with_sriov: bool = False):
    captures = ["hyperconvergeds", "kubevirts", "nodes", "applications", "argocds", "persistentvolumes", "persistentvolumeclaims", "storageclasses"]
    if with_sriov:
        captures += ["sriovnetworknodestates", "sriovnetworknodepolicies"]
    manifest = root / "capture.tsv"
    with manifest.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["resource", "started_utc", "finished_utc", "exit_code"])
        for name in captures:
            w.writerow([name, "2026-11-19T00:00:00Z", "2026-11-19T00:00:01Z", "0"])
            (root / f"{name}.json").write_text(json.dumps({"items": []}), encoding="utf-8")
    if not with_sriov:
        with manifest.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f, delimiter="\t")
            w.writerow(["sriovnetworknodestates", "2026-11-19T00:00:00Z", "2026-11-19T00:00:01Z", "1"])
            w.writerow(["sriovnetworknodepolicies", "2026-11-19T00:00:00Z", "2026-11-19T00:00:01Z", "1"])
        (root / "sriovnetworknodestates.partial").write_text("{}", encoding="utf-8")


class LiveCollectorBuildersTests(unittest.TestCase):
    def test_builders_validate(self):
        v = collector.build_virtualization_record(
            expected_uid="u1", observed_uid="u1",
            heartbeat_age_seconds=10, heartbeat_max_age_seconds=600,
            observed_restart_count=0, expected_restart_count=0,
            data_before_sha256="a"*64, data_after_sha256="a"*64,
            desired_replicas=3, ready_replicas=3,
            expected_pdb_max_unavailable=1, observed_pdb_max_unavailable=1,
            placement_topology_key="kubernetes.io/hostname",
            ready_placement_values=["master-0","master-1","master-2"],
            roles=[{"name": "api", "ready": True}, {"name": "controller", "ready": True}],
        )
        self.assertEqual(v["schema"], virtualization.SCHEMA)
        s = collector.build_storage_record(
            expected_pv_uid="pv-1", observed_pv_uid="pv-1",
            expected_pvc_uid="pvc-1", observed_pvc_uid="pvc-1",
            expected_node_affinity="master-0", observed_node_affinity="master-0",
            data_before_sha256="a"*64, data_after_sha256="a"*64,
            new_node_discovered=True, new_node_disk_disjoint_from_existing=True,
            controlled_restart_comparison_recorded=True,
        )
        self.assertEqual(s["schema"], storage.SCHEMA)
        g = collector.build_gitops_record(expected_revision="main", observed_revision="main")
        self.assertEqual(g["schema"], gitops.SCHEMA)
        r = collector.build_sr_iov_record(hardware_present=False, existing_vf_traffic_continuous=False, new_node_vf_allocated=False, new_node_vf_traffic_observed=False, expected_drain_policy="none", observed_drain_policy="none")
        self.assertEqual(r["schema"], sr_iov.SCHEMA)


class LiveCollectorRealEvidenceTests(unittest.TestCase):
    def test_lvms_healthy_derives_real_uids_and_digests(self):
        with tempfile.TemporaryDirectory() as d:
            snap_path = Path(d) / "snap.json"
            cont_path = Path(d) / "cont.json"
            _write_live_snapshot(snap_path, _lvms_captures(lvms_healthy=True), continuity_path=cont_path)
            summary = collector.collect_from_live_snapshot(snap_path, cont_path)
            self.assertEqual(summary["presence"]["lvms"]["status"], "present")
            self.assertTrue(summary["lvms_healthy"])
            rec = summary["records"]["lvms_storage"]
            # Real UIDs from compact fixture, not synthetic
            self.assertEqual(rec["expected_pv_uid"], LIVE_PV_UID)
            self.assertEqual(rec["expected_pvc_uid"], LIVE_PVC_UID)
            self.assertEqual(rec["expected_node_affinity"], LIVE_NODE)
            self.assertEqual(rec["data_before_sha256"], CONTINUITY_BEFORE)
            self.assertEqual(rec["data_after_sha256"], CONTINUITY_AFTER)
            # Observation must be all Passed for healthy LVMS
            self.assertTrue(all(a["outcome"] == "Passed" for a in storage.observation(rec)["assertions"]))

    def test_gitops_virtualization_local_storage_absent_maps_to_not_run(self):
        with tempfile.TemporaryDirectory() as d:
            snap_path = Path(d) / "snap.json"
            cont_path = Path(d) / "cont.json"
            _write_live_snapshot(snap_path, _lvms_captures(), continuity_path=cont_path)
            summary = collector.collect_from_live_snapshot(snap_path, cont_path)
            self.assertEqual(summary["presence"]["gitops"]["status"], "not_run")
            self.assertEqual(summary["presence"]["virtualization"]["status"], "not_run")
            self.assertEqual(summary["presence"]["local_storage"]["status"], "not_run")
            self.assertNotIn("gitops", summary["records"])
            self.assertNotIn("virtualization", summary["records"])
            self.assertNotIn("local_storage", summary["records"])

    def test_gitops_installed_single_snapshot_stays_absent_unhealthy(self):
        # Installed GitOps (CRDs + Applications present) with only single snapshot
        # must stay absent_unhealthy — no fabricated before/after or digest.
        with tempfile.TemporaryDirectory() as d:
            snap_path = Path(d) / "snap.json"
            cont_path = Path(d) / "cont.json"
            caps = _lvms_captures()
            # Inject installed GitOps: CRDs succeed and one Application present
            caps["applications.argoproj.io -A"] = {"exit_code": 0, "stdout": __import__("json").dumps({"items": [{"metadata": {"name": "app1"}, "spec": {"source": {"targetRevision": "main"}}, "status": {"sync": {"status": "Synced", "revision": "abc"}, "health": {"status": "Healthy"}}}]}), "stderr": ""}
            caps["argocds.argoproj.io -A"] = {"exit_code": 0, "stdout": __import__("json").dumps({"items": [{"metadata": {"name": "argocd1"}}]}), "stderr": ""}
            _write_live_snapshot(snap_path, caps, continuity_path=cont_path)
            summary = collector.collect_from_live_snapshot(snap_path, cont_path)
            self.assertEqual(summary["presence"]["gitops"]["status"], "absent_unhealthy")
            self.assertNotIn("gitops", summary["records"])
            self.assertIn("paired before/after", summary["presence"]["gitops"]["reason"])

    def test_sriov_absent_maps_to_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            snap_path = Path(d) / "snap.json"
            cont_path = Path(d) / "cont.json"
            _write_live_snapshot(snap_path, _lvms_captures(with_sriov=False), continuity_path=cont_path)
            summary = collector.collect_from_live_snapshot(snap_path, cont_path)
            self.assertEqual(summary["presence"]["sr_iov"]["status"], "blocked")
            rec = summary["records"]["sr_iov"]
            self.assertFalse(rec["hardware_present"])
            obs = sr_iov.observation(rec)
            self.assertTrue(all(a["outcome"] == "Unknown" for a in obs["assertions"]))

    def test_does_not_synthesize_passing_uids_when_evidence_missing(self):
        with tempfile.TemporaryDirectory() as d:
            snap_path = Path(d) / "snap.json"
            cont_path = Path(d) / "cont.json"
            # Break LVMS by removing continuity aggregates -> should not synthesize
            caps = _lvms_captures(lvms_healthy=True)
            snap = {
                "schema": "shared-operator-live-resource-snapshot-v2",
                "captured_utc": "2026-11-19T18:07:25.864140+00:00",
                "scope": "test",
                "captures": caps,
            }
            snap_path.write_text(json.dumps(snap), encoding="utf-8")
            bad_cont = {
                "schema": "shared-operator-live-lvms-continuity-data-read-v1",
                "captured_utc": "2026-11-19T18:13:11.277106+00:00",
                "scope": "test",
                "listing": {"command": "find", "exit": 0, "stdout": ""},
                "before": {"command": "hash", "exit": 0, "stdout": "not-json"},
                "after": {"command": "hash", "exit": 0, "stdout": "not-json"},
            }
            cont_path.write_text(json.dumps(bad_cont), encoding="utf-8")
            summary = collector.collect_from_live_snapshot(snap_path, cont_path)
            # Should surface unhealthy, not a passing synthetic record
            self.assertNotIn("lvms_storage", summary["records"])
            self.assertEqual(summary["presence"]["lvms"]["status"], "absent_unhealthy")

    def test_synthetic_digest_is_rejected(self):
        # build_storage_record requires exact 64 hex digest; synthetic short values must fail
        with self.assertRaises(ValueError):
            collector.build_storage_record(
                expected_pv_uid="a", observed_pv_uid="a",
                expected_pvc_uid="a", observed_pvc_uid="a",
                expected_node_affinity="master-0", observed_node_affinity="master-0",
                data_before_sha256="not-a-digest", data_after_sha256="not-a-digest",
                new_node_discovered=True, new_node_disk_disjoint_from_existing=True,
                controlled_restart_comparison_recorded=True,
            )

    def test_continuity_digest_mismatch_maps_to_failed_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            snap_path = Path(d) / "snap.json"
            cont_path = Path(d) / "cont.json"
            _write_live_snapshot(snap_path, _lvms_captures(lvms_healthy=True), continuity_path=cont_path)
            # Override continuity to mismatch
            cont = json.loads(cont_path.read_text())
            before = json.loads(cont["before"]["stdout"])
            before["aggregate_sha256"] = CONTINUITY_BEFORE_DIFF
            cont["before"]["stdout"] = json.dumps(before)
            cont_path.write_text(json.dumps(cont), encoding="utf-8")
            summary = collector.collect_from_live_snapshot(snap_path, cont_path)
            rec = summary["records"]["lvms_storage"]
            self.assertNotEqual(rec["data_before_sha256"], rec["data_after_sha256"])
            obs = storage.observation(rec)
            self.assertEqual(next(a for a in obs["assertions"] if a["id"] == "volume_data_integrity")["outcome"], "Failed")

    def test_live_file_integration_when_available(self):
        # Preserved live evidence is gitignored and may live either beside the
        # checkout or at the project root above it.  Absent evidence skips.
        checkout_root = Path(__file__).resolve().parents[1]
        candidates = (
            checkout_root / "lab" / "private" / "shared-operator-live-20261119",
            checkout_root.parent / "lab" / "private" / "shared-operator-live-20261119",
            checkout_root.parent.parent / "lab" / "private" / "shared-operator-live-20261119",
        )
        live_dir = next((c for c in candidates if c.is_dir()), candidates[0])
        live_snap = live_dir / "live-cluster-resource-snapshot-v2.json"
        live_cont = live_dir / "lvms-continuity-data-read-result.json"
        if not live_snap.is_file() or not live_cont.is_file():
            self.skipTest("live snapshot not present on this host")
        summary = collector.collect_from_live_snapshot(live_snap, live_cont)
        self.assertTrue(summary["lvms_healthy"])
        self.assertEqual(summary["presence"]["lvms"]["status"], "present")
        self.assertEqual(summary["presence"]["gitops"]["status"], "not_run")
        self.assertEqual(summary["presence"]["virtualization"]["status"], "not_run")
        self.assertEqual(summary["presence"]["local_storage"]["status"], "not_run")
        self.assertEqual(summary["presence"]["sr_iov"]["status"], "blocked")
        rec = summary["records"]["lvms_storage"]
        # Verify not synthetic: compare to known live UIDs/digests
        live_pvc_uid = "6cf220a7-ba44-49c8-948d-3e9da1617294"
        live_pv_uid = "4471742d-c7b8-4cfa-85c1-01a7efdd6f49"
        live_digest = "fd00ebe1b0ab846b7492550c3290b50caaf77bd336681f02286637a4e858a8f3"
        self.assertEqual(rec["expected_pvc_uid"], live_pvc_uid)
        self.assertEqual(rec["expected_pv_uid"], live_pv_uid)
        self.assertEqual(rec["data_before_sha256"], live_digest)
        self.assertNotEqual(rec["expected_pvc_uid"], "live-collector-virt-uid")
        self.assertNotEqual(rec["data_before_sha256"], "a" * 64)


class LiveCollectorLegacyTests(unittest.TestCase):
    def test_collect_from_legacy_dir_preserves_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write_legacy_dir(root, with_sriov=False)
            summary = collector.collect_from_snapshot(root)
            self.assertIn("sr_iov", summary["records"])
            self.assertFalse(summary["records"]["sr_iov"]["hardware_present"])
            self.assertEqual(sr_iov.observation(summary["records"]["sr_iov"])["assertions"][0]["outcome"], "Unknown")

    def test_collect_from_snapshot_dispatches_to_live_file(self):
        with tempfile.TemporaryDirectory() as d:
            snap_path = Path(d) / "snap.json"
            cont_path = Path(d) / "cont.json"
            _write_live_snapshot(snap_path, _lvms_captures(), continuity_path=cont_path)
            summary = collector.collect_from_snapshot(snap_path, cont_path)
            self.assertIn("lvms_storage", summary["records"])

    def test_write_fixture_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            _write_legacy_dir(root, with_sriov=False)
            summary = collector.collect_from_snapshot(root)
            out = Path(d) / "out"
            digests = collector.write_all_fixtures(summary, out)
            self.assertEqual(len(digests), 1)  # only sr_iov in legacy
            self.assertTrue((out / "sr-iov.json").is_file())
            with self.assertRaisesRegex(ValueError, "must be empty"):
                collector.write_all_fixtures(summary, out)
            rec = collector.build_gitops_record(expected_revision="main", observed_revision="main")
            with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
                collector.write_fixture(rec, out / "sr-iov.json")

    def test_collect_requires_existing_path(self):
        with self.assertRaisesRegex(ValueError, "snapshot directory does not exist"):
            collector.collect_from_snapshot("/tmp/does-not-exist-xyz-live-collector")
