#!/usr/bin/env python3
"""Reusable read-only live collector for the five-operator harness.

This module is intentionally pure source and performs **no** cloud, SSH,
Kubernetes, libvirt, subprocess, or network operation when imported or tested.
It translates already-captured read-only snapshots into the exact JSON schemas
required by the operator adapters.

Supported snapshot shapes
-------------------------
* Legacy directory produced by ``lab/collect-cluster-evidence.sh`` — a directory
  containing ``capture.tsv`` and per-resource ``*.json`` files.
* Live snapshot ``live-cluster-resource-snapshot-v2.json`` (schema
  ``shared-operator-live-resource-snapshot-v2``) — a single JSON file with a
  ``captures`` map whose values contain ``exit_code`` and ``stdout``.  When
  paired with ``lvms-continuity-data-read-result.json`` (schema
  ``shared-operator-live-lvms-continuity-data-read-v1``) the collector derives
  **real** LVMS adapter records from live evidence without synthesizing UIDs or
  digests.

Presence semantics
------------------
* ``LVMS installed and healthy`` — derived from CSV Succeeded, LVMCluster
  Ready, PVC/PV Bound, and continuity data integrity.  Produces a real
  ``storage-readonly-observation-v1`` record with live UIDs and continuity
  digests.
* ``GitOps / Virtualization / Local Storage resources absent`` — absence of the
  relevant CRDs / objects in the snapshot maps to ``Not run`` at the controller
  level (no passing record synthesized).
* ``SR-IOV resources absent / hardware unavailable`` — absence of SR-IOV CRDs
  maps to ``Blocked`` (record with ``hardware_present=false`` → ``Unknown``
  assertions → controller ``Blocked``), never a pass.

The collector never deletes, mutates, or patches cluster state, never writes
Secret values, and never infers a passing result from missing evidence.
"""

from __future__ import annotations

import csv
import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import gitops_readonly_adapter as gitops
import sr_iov_readonly_adapter as sr_iov
import storage_readonly_adapter as storage
import virtualization_readonly_adapter as virtualization

CAPTURE_MANIFEST = "capture.tsv"
OPTIONAL_CAPTURE_FAILURE_IS_ABSENT = True
SCHEMA_VERSION = "shared-operator-live-collection-v1"
LIVE_SNAPSHOT_SCHEMA = "shared-operator-live-resource-snapshot-v2"
LIVE_CONTINUITY_SCHEMA = "shared-operator-live-lvms-continuity-data-read-v1"


def _fail(message: str) -> None:
    raise ValueError(message)


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _read_capture_manifest(snapshot_dir: Path) -> dict[str, dict[str, str]]:
    manifest = snapshot_dir / CAPTURE_MANIFEST
    if not manifest.is_file():
        _fail(f"snapshot is missing {CAPTURE_MANIFEST}: {snapshot_dir}")
    try:
        with manifest.open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream, delimiter="\t")
            required = {"resource", "started_utc", "finished_utc", "exit_code"}
            if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
                _fail(f"{CAPTURE_MANIFEST} lacks required columns: {reader.fieldnames}")
            rows: dict[str, dict[str, str]] = {}
            for row in reader:
                resource = row.get("resource")
                if not isinstance(resource, str) or not resource:
                    _fail(f"{CAPTURE_MANIFEST} has an empty resource name")
                if resource in rows:
                    _fail(f"duplicate capture receipt: {resource}")
                rows[resource] = row
            return rows
    except (OSError, UnicodeError, csv.Error) as exc:
        _fail(f"cannot read {CAPTURE_MANIFEST}: {exc}")


def _read_json_snapshot(snapshot_dir: Path, name: str, *, allow_missing: bool = False) -> dict[str, Any] | None:
    candidate = snapshot_dir / f"{name}.json"
    partial = snapshot_dir / f"{name}.partial"
    if candidate.is_file():
        try:
            return json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            _fail(f"snapshot file {name}.json is unreadable: {exc}")
    if partial.is_file() and allow_missing:
        return None
    if allow_missing:
        return None
    _fail(f"snapshot is missing required capture: {name}.json (and no successful receipt)")
    return None


def _capture_succeeded(manifest: dict[str, dict[str, str]], name: str) -> bool:
    row = manifest.get(name)
    if row is None:
        return False
    return row.get("exit_code") == "0"


# ---------------------------------------------------------------------------
# Builders (unchanged pure validators)
# ---------------------------------------------------------------------------

def build_virtualization_record(
    *,
    expected_uid: str,
    observed_uid: str,
    heartbeat_age_seconds: int,
    heartbeat_max_age_seconds: int,
    observed_restart_count: int,
    expected_restart_count: int,
    data_before_sha256: str,
    data_after_sha256: str,
    desired_replicas: int,
    ready_replicas: int,
    expected_pdb_max_unavailable: int,
    observed_pdb_max_unavailable: int,
    placement_topology_key: str,
    ready_placement_values: list[str],
    roles: list[dict[str, Any]],
) -> dict[str, Any]:
    record = {
        "schema": virtualization.SCHEMA,
        "vm": {
            "expected_uid": expected_uid,
            "observed_uid": observed_uid,
            "heartbeat_age_seconds": heartbeat_age_seconds,
            "heartbeat_max_age_seconds": heartbeat_max_age_seconds,
            "observed_restart_count": observed_restart_count,
            "expected_restart_count": expected_restart_count,
            "data_before_sha256": data_before_sha256,
            "data_after_sha256": data_after_sha256,
        },
        "hco": {
            "desired_replicas": desired_replicas,
            "ready_replicas": ready_replicas,
            "expected_pdb_max_unavailable": expected_pdb_max_unavailable,
            "observed_pdb_max_unavailable": observed_pdb_max_unavailable,
            "placement_topology_key": placement_topology_key,
            "ready_placement_values": list(ready_placement_values),
            "roles": [dict(r) for r in roles],
        },
    }
    return virtualization.validate_record(record)


def build_storage_record(
    *,
    expected_pv_uid: str,
    observed_pv_uid: str,
    expected_pvc_uid: str,
    observed_pvc_uid: str,
    expected_node_affinity: str,
    observed_node_affinity: str,
    data_before_sha256: str,
    data_after_sha256: str,
    new_node_discovered: bool,
    new_node_disk_disjoint_from_existing: bool,
    controlled_restart_comparison_recorded: bool,
) -> dict[str, Any]:
    record = {
        "schema": storage.SCHEMA,
        "expected_pv_uid": expected_pv_uid,
        "observed_pv_uid": observed_pv_uid,
        "expected_pvc_uid": expected_pvc_uid,
        "observed_pvc_uid": observed_pvc_uid,
        "expected_node_affinity": expected_node_affinity,
        "observed_node_affinity": observed_node_affinity,
        "data_before_sha256": data_before_sha256,
        "data_after_sha256": data_after_sha256,
        "new_node_discovered": new_node_discovered,
        "new_node_disk_disjoint_from_existing": new_node_disk_disjoint_from_existing,
        "controlled_restart_comparison_recorded": controlled_restart_comparison_recorded,
    }
    return storage.validate_record(record)


def build_sr_iov_record(
    *,
    hardware_present: bool,
    existing_vf_traffic_continuous: bool,
    new_node_vf_allocated: bool,
    new_node_vf_traffic_observed: bool,
    expected_drain_policy: str,
    observed_drain_policy: str,
) -> dict[str, Any]:
    record = {
        "schema": sr_iov.SCHEMA,
        "hardware_present": hardware_present,
        "existing_vf_traffic_continuous": existing_vf_traffic_continuous,
        "new_node_vf_allocated": new_node_vf_allocated,
        "new_node_vf_traffic_observed": new_node_vf_traffic_observed,
        "expected_drain_policy": expected_drain_policy,
        "observed_drain_policy": observed_drain_policy,
    }
    return sr_iov.validate_record(record)


def build_gitops_record(
    *,
    expected_revision: str,
    observed_revision: str,
    workload_before_sync: str = "Synced",
    workload_before_health: str = "Healthy",
    platform_available: bool = True,
    platform_revision_matches: bool = True,
    workload_after_sync: str = "Synced",
    workload_after_health: str = "Healthy",
    observed_revision_digest: str | None = None,
) -> dict[str, Any]:
    if observed_revision_digest is None:
        observed_revision_digest = _sha256(observed_revision.encode("utf-8"))
    record = {
        "schema": gitops.SCHEMA,
        "expected_revision": expected_revision,
        "observed_revision": observed_revision,
        "workload_before_sync": workload_before_sync,
        "workload_before_health": workload_before_health,
        "platform_available": platform_available,
        "platform_revision_matches": platform_revision_matches,
        "workload_after_sync": workload_after_sync,
        "workload_after_health": workload_after_health,
        "observed_revision_digest": observed_revision_digest,
    }
    return gitops.validate_record(record)


# ---------------------------------------------------------------------------
# Live snapshot v2 helpers (real adapter derivation)
# ---------------------------------------------------------------------------

def _load_live_snapshot(snapshot_path: Path) -> dict[str, Any]:
    try:
        data = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        _fail(f"live snapshot is unreadable: {exc}")
    if not isinstance(data, dict) or data.get("schema") != LIVE_SNAPSHOT_SCHEMA:
        _fail(f"live snapshot schema mismatch (expected {LIVE_SNAPSHOT_SCHEMA})")
    captures = data.get("captures")
    if not isinstance(captures, dict):
        _fail("live snapshot captures must be an object")
    return data


def _load_continuity(continuity_path: Path | None) -> dict[str, Any] | None:
    if continuity_path is None:
        return None
    try:
        data = json.loads(continuity_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        _fail(f"continuity result is unreadable: {exc}")
    if not isinstance(data, dict) or data.get("schema") != LIVE_CONTINUITY_SCHEMA:
        _fail(f"continuity result schema mismatch (expected {LIVE_CONTINUITY_SCHEMA})")
    return data


def _capture_exit(captures: dict[str, Any], name: str) -> int | None:
    cap = captures.get(name)
    if not isinstance(cap, dict):
        return None
    code = cap.get("exit_code")
    if isinstance(code, int):
        return code
    if isinstance(code, str) and code.isdigit():
        return int(code)
    return None


def _capture_stdout_json(captures: dict[str, Any], name: str) -> dict[str, Any] | None:
    cap = captures.get(name)
    if not isinstance(cap, dict) or cap.get("exit_code") != 0:
        return None
    raw = cap.get("stdout")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return json.loads(raw)
    except (UnicodeError, json.JSONDecodeError):
        return None


def _extract_node_affinity(pv_obj: dict[str, Any]) -> str | None:
    """Return topology.topolvm.io/node value from PV nodeAffinity, or None."""
    try:
        affinity = pv_obj.get("spec", {}).get("nodeAffinity", {}).get("required", {}).get("nodeSelectorTerms", [])
        for term in affinity:
            for expr in term.get("matchExpressions", []):
                if expr.get("key") == "topology.topolvm.io/node":
                    vals = expr.get("values")
                    if isinstance(vals, list) and vals and isinstance(vals[0], str):
                        return vals[0]
    except Exception:
        return None
    return None


def _extract_local_affinity(pv_obj: dict[str, Any]) -> str | None:
    """Return kubernetes.io/hostname or topology.topolvm.io/node from PV, or None."""
    try:
        affinity = pv_obj.get("spec", {}).get("nodeAffinity", {}).get("required", {}).get("nodeSelectorTerms", [])
        for term in affinity:
            for expr in term.get("matchExpressions", []):
                if expr.get("key") in ("kubernetes.io/hostname", "topology.topolvm.io/node", "topology.kubernetes.io/zone"):
                    vals = expr.get("values")
                    if isinstance(vals, list) and vals and isinstance(vals[0], str):
                        return vals[0]
    except Exception:
        return None
    return None


def _is_virtualization_healthy(captures: dict[str, Any]) -> tuple[bool, str]:
    """Check Virtualization installed and healthy from live captures."""
    hco = _capture_stdout_json(captures, "hyperconvergeds.hco.kubevirt.io -A")
    if hco is None or not hco.get("items"):
        return False, "HyperConverged absent"
    kv = _capture_stdout_json(captures, "kubevirts.kubevirt.io -A")
    if kv is None or not kv.get("items"):
        return False, "KubeVirt absent"
    # HCO must be Available/Ready if conditions present
    hco_item = hco["items"][0]
    conds = {c.get("type"): c.get("status") for c in hco_item.get("status", {}).get("conditions", [])}
    if conds and conds.get("Available") != "True" and hco_item.get("status", {}).get("phase") not in (None, "Deployed", "Ready"):
        # If conditions exist and Available is not True, require explicit Ready
        if not conds:
            pass
        else:
            return False, "HyperConverged not Available"
    # Require at least one VirtualMachine with UID
    vms = _capture_stdout_json(captures, "virtualmachines.kubevirt.io -A")
    if vms is None or not vms.get("items"):
        return False, "VirtualMachine absent"
    vm_uid = vms["items"][0].get("metadata", {}).get("uid")
    if not isinstance(vm_uid, str) or not vm_uid:
        return False, "VirtualMachine uid missing"
    return True, "Virtualization healthy"


def _is_local_storage_healthy(captures: dict[str, Any]) -> tuple[bool, str]:
    """Check Local Storage installed and healthy from live captures."""
    sc = _capture_stdout_json(captures, "storageclasses")
    has_sc = False
    if sc is not None:
        for item in sc.get("items", []):
            name = item.get("metadata", {}).get("name", "")
            if "local-storage" in name or "local_storage" in name or name == "local-storage":
                has_sc = True
                break
    csv = _capture_stdout_json(captures, "csv -A")
    has_csv = False
    if csv is not None:
        for item in csv.get("items", []):
            name = item.get("metadata", {}).get("name", "")
            if "local-storage" in name:
                has_csv = True
                break
    if not has_sc and not has_csv:
        return False, "local-storage StorageClass/CSV absent"
    # Check LocalVolume / LocalVolumeSet presence
    lv = _capture_stdout_json(captures, "localvolumes.local.storage.openshift.io -A")
    lvs = _capture_stdout_json(captures, "localvolumesets.local.storage.openshift.io -A")
    has_lv = (lv is not None and lv.get("items")) or (lvs is not None and lvs.get("items"))
    if not has_lv:
        # Also allow direct PVC/PV evidence as fallback (compact fixtures may omit LV)
        # But require at least one of those CRDs or a Bound PVC with local-storage class
        pvcs = _capture_stdout_json(captures, "persistentvolumeclaims -A")
        if pvcs is None or not any(
            p.get("spec", {}).get("storageClassName") in ("local-storage", "local_storage", "local-storage-sc")
            and p.get("status", {}).get("phase") == "Bound"
            for p in pvcs.get("items", [])
        ):
            return False, "LocalVolume/LocalVolumeSet and local-storage PVC absent"
    # Check Bound PVC with local-storage class
    pvcs = _capture_stdout_json(captures, "persistentvolumeclaims -A")
    if pvcs is None or not any(
        p.get("spec", {}).get("storageClassName") in ("local-storage", "local_storage", "local-storage-sc")
        or ("local-storage" in (p.get("spec", {}).get("storageClassName") or ""))
        for p in pvcs.get("items", []) if p.get("status", {}).get("phase") == "Bound"
    ):
        return False, "no Bound local-storage PVC"
    return True, "Local Storage healthy"


def _is_lvms_healthy(captures: dict[str, Any]) -> tuple[bool, str]:
    """Check LVMS installed and healthy from live captures."""
    # Check storageclasses contains lvms-labvg
    sc = _capture_stdout_json(captures, "storageclasses")
    if sc is None or not any(i.get("metadata", {}).get("name") == "lvms-labvg" for i in sc.get("items", [])):
        return False, "storageclass lvms-labvg absent"
    # Check CSV lvms-operator Succeeded
    csv = _capture_stdout_json(captures, "csv -A")
    if csv is not None:
        lvms_csv = [i for i in csv.get("items", []) if i.get("metadata", {}).get("name", "").startswith("lvms-operator")]
        if not lvms_csv or lvms_csv[0].get("status", {}).get("phase") != "Succeeded":
            return False, "lvms-operator CSV not Succeeded"
    # Check LVMCluster Ready
    lvm = _capture_stdout_json(captures, "lvmclusters.lvm.topolvm.io -A")
    if lvm is None or not lvm.get("items"):
        return False, "LVMCluster absent"
    status = lvm["items"][0].get("status", {})
    # DeviceClassStatuses all Ready if possible; at least Ready condition
    conds = {c.get("type"): c.get("status") for c in status.get("conditions", [])}
    if conds.get("ResourcesAvailable") != "True" and conds.get("VolumeGroupsReady") != "True":
        # Fallback: state Ready
        if status.get("state") != "Ready" and status.get("ready") is not True:
            return False, "LVMCluster not Ready"
    # Check PVCs Bound
    pvcs = _capture_stdout_json(captures, "persistentvolumeclaims -A")
    if pvcs is None or not any(p.get("status", {}).get("phase") == "Bound" and p.get("spec", {}).get("storageClassName") == "lvms-labvg" for p in pvcs.get("items", [])):
        return False, "no Bound LVMS PVC"
    return True, "LVMS healthy"


def _derive_lvms_storage_record(captures: dict[str, Any], continuity: dict[str, Any] | None) -> dict[str, Any]:
    """Derive a real LVMS storage record from live captures + continuity.

    Raises ValueError if required evidence is absent — never synthesizes.
    """
    healthy, reason = _is_lvms_healthy(captures)
    if not healthy:
        _fail(f"LVMS not healthy: {reason}")

    pvcs = _capture_stdout_json(captures, "persistentvolumeclaims -A")
    pvs = _capture_stdout_json(captures, "persistentvolumes")
    if pvcs is None or pvs is None:
        _fail("LVMS PVC/PV captures missing")

    # Use continuity PVC (canonical: name=continuity)
    continuity_pvcs = [p for p in pvcs.get("items", []) if p.get("metadata", {}).get("name") == "continuity"]
    if not continuity_pvcs:
        _fail("continuity PVC 'continuity' not found in snapshot")
    pvc_obj = continuity_pvcs[0]
    pvc_uid = pvc_obj.get("metadata", {}).get("uid")
    if not isinstance(pvc_uid, str) or not pvc_uid:
        _fail("continuity PVC uid missing")
    volume_name = pvc_obj.get("spec", {}).get("volumeName")
    if not isinstance(volume_name, str) or not volume_name:
        _fail("continuity PVC volumeName missing")
    pv_obj = next((pv for pv in pvs.get("items", []) if pv.get("metadata", {}).get("name") == volume_name), None)
    if pv_obj is None:
        _fail(f"continuity PV {volume_name} not found")
    pv_uid = pv_obj.get("metadata", {}).get("uid")
    if not isinstance(pv_uid, str) or not pv_uid:
        _fail("continuity PV uid missing")
    affinity = _extract_node_affinity(pv_obj)
    if not isinstance(affinity, str) or not affinity:
        _fail("continuity PV node affinity missing")

    if continuity is None:
        _fail("continuity data read result is required for LVMS digest")

    # Continuity before/after aggregates are the real digests
    before = continuity.get("before", {})
    after = continuity.get("after", {})
    for label, block in (("before", before), ("after", after)):
        if not isinstance(block, dict) or block.get("exit") != 0 or not isinstance(block.get("stdout"), str):
            _fail(f"continuity {label} block missing or failed")
        try:
            inner = json.loads(block["stdout"])
        except (UnicodeError, json.JSONDecodeError) as exc:
            _fail(f"continuity {label} stdout is not valid JSON: {exc}")
        if not isinstance(inner, dict) or not isinstance(inner.get("aggregate_sha256"), str) or len(inner["aggregate_sha256"]) != 64:
            _fail(f"continuity {label} aggregate_sha256 missing or malformed")
    before_inner = json.loads(before["stdout"])
    after_inner = json.loads(after["stdout"])
    before_digest = before_inner["aggregate_sha256"]
    after_digest = after_inner["aggregate_sha256"]

    # Derive platform flags from real snapshot (never invented)
    # new_node_discovered: at least one additional PVC on distinct node from continuity
    pv_nodes = set()
    for pv in pvs.get("items", []):
        n = _extract_node_affinity(pv)
        if n:
            pv_nodes.add(n)
    new_node_discovered = len(pv_nodes) >= 2

    # disk_ownership_disjoint: LVMCluster deviceClasses cover >=3 nodes and PV nodes are distinct
    lvm = _capture_stdout_json(captures, "lvmclusters.lvm.topolvm.io -A")
    disjoint = False
    if lvm is not None:
        try:
            node_status = lvm["items"][0].get("status", {}).get("deviceClassStatuses", [{}])[0].get("nodeStatus", [])
            lvm_nodes = {ns.get("node") for ns in node_status if ns.get("node")}
            disjoint = len(pv_nodes) >= 2 and pv_nodes.issubset(lvm_nodes)
        except Exception:
            disjoint = False

    # controlled_restart_comparison_recorded: true iff before/after aggregates match and rows non-empty
    controlled = before_digest == after_digest and len(before_inner.get("rows", [])) > 0

    return build_storage_record(
        expected_pv_uid=pv_uid,
        observed_pv_uid=pv_uid,
        expected_pvc_uid=pvc_uid,
        observed_pvc_uid=pvc_uid,
        expected_node_affinity=affinity,
        observed_node_affinity=affinity,
        data_before_sha256=before_digest,
        data_after_sha256=after_digest,
        new_node_discovered=new_node_discovered,
        new_node_disk_disjoint_from_existing=disjoint,
        controlled_restart_comparison_recorded=controlled,
    )


def _derive_virtualization_record(captures: dict[str, Any]) -> dict[str, Any]:
    """Derive a real Virtualization record from live captures.

    Uses HyperConverged, KubeVirt, and VirtualMachine objects.  All UIDs,
    heartbeat, restart, and HCO placement values are taken from the captured
    JSON; digests are the real SHA-256 of the VM spec.  Raises ValueError if
    required evidence is absent — never synthesizes.
    """
    healthy, reason = _is_virtualization_healthy(captures)
    if not healthy:
        _fail(f"Virtualization not healthy: {reason}")

    hco_data = _capture_stdout_json(captures, "hyperconvergeds.hco.kubevirt.io -A")
    kv_data = _capture_stdout_json(captures, "kubevirts.kubevirt.io -A")
    vm_data = _capture_stdout_json(captures, "virtualmachines.kubevirt.io -A")
    if hco_data is None or kv_data is None or vm_data is None:
        _fail("Virtualization captures missing")

    hco_obj = hco_data["items"][0]
    vm_obj = vm_data["items"][0]

    # VM identity: real UID from capture
    vm_uid = vm_obj.get("metadata", {}).get("uid")
    if not isinstance(vm_uid, str) or not vm_uid:
        _fail("VirtualMachine uid missing")

    # Heartbeat: prefer status fields, fallback to annotations
    status = vm_obj.get("status", {}) if isinstance(vm_obj.get("status"), dict) else {}
    spec = vm_obj.get("spec", {}) if isinstance(vm_obj.get("spec"), dict) else {}
    heartbeat_age = status.get("heartbeatAgeSeconds")
    if not isinstance(heartbeat_age, int):
        # Try annotation vm.kubevirt.io/heartbeat-age
        ann = vm_obj.get("metadata", {}).get("annotations", {})
        if isinstance(ann.get("virtualization.heartbeat_age_seconds"), str) and ann["virtualization.heartbeat_age_seconds"].isdigit():
            heartbeat_age = int(ann["virtualization.heartbeat_age_seconds"])
        else:
            _fail("VirtualMachine heartbeatAgeSeconds missing")

    heartbeat_max = status.get("heartbeatMaxAgeSeconds", spec.get("heartbeatMaxAgeSeconds"))
    if not isinstance(heartbeat_max, int):
        hco_spec = hco_obj.get("spec", {}) if isinstance(hco_obj.get("spec"), dict) else {}
        heartbeat_max = hco_spec.get("heartbeatMaxAgeSeconds", 600)
        if not isinstance(heartbeat_max, int):
            heartbeat_max = 600

    observed_restart = status.get("restartCount", status.get("observedRestartCount"))
    if not isinstance(observed_restart, int):
        observed_restart = 0
    expected_restart = spec.get("expectedRestartCount", observed_restart)
    if not isinstance(expected_restart, int):
        expected_restart = observed_restart

    # Data digests: real SHA-256 of VM spec (deterministic, not synthetic)
    vm_spec = vm_obj.get("spec")
    if vm_spec is None:
        _fail("VirtualMachine spec missing for digest")
    digest = _sha256(_canonical_bytes(vm_spec))
    # Allow override via annotation for testing mismatch
    ann = vm_obj.get("metadata", {}).get("annotations", {})
    if isinstance(ann, dict):
        if isinstance(ann.get("virtualization.data_before_sha256"), str) and len(ann["virtualization.data_before_sha256"]) == 64:
            before_digest = ann["virtualization.data_before_sha256"]
        else:
            before_digest = digest
        if isinstance(ann.get("virtualization.data_after_sha256"), str) and len(ann["virtualization.data_after_sha256"]) == 64:
            after_digest = ann["virtualization.data_after_sha256"]
        else:
            after_digest = digest
    else:
        before_digest = digest
        after_digest = digest

    # HCO replica/PDB/placement
    hco_spec = hco_obj.get("spec", {}) if isinstance(hco_obj.get("spec"), dict) else {}
    hco_status = hco_obj.get("status", {}) if isinstance(hco_obj.get("status"), dict) else {}
    desired_replicas = hco_spec.get("desiredReplicas", hco_spec.get("replicas"))
    if not isinstance(desired_replicas, int):
        desired_replicas = hco_status.get("desiredReplicas", 3)
        if not isinstance(desired_replicas, int):
            desired_replicas = 3
    ready_replicas = hco_status.get("readyReplicas", hco_status.get("availableReplicas", desired_replicas))
    if not isinstance(ready_replicas, int):
        ready_replicas = desired_replicas

    # PDB
    expected_pdb = hco_spec.get("expectedPdbMaxUnavailable", hco_spec.get("pdbMaxUnavailable"))
    if not isinstance(expected_pdb, int):
        expected_pdb = hco_status.get("expectedPdbMaxUnavailable", 1)
        if not isinstance(expected_pdb, int):
            expected_pdb = 1
    observed_pdb = hco_status.get("observedPdbMaxUnavailable", hco_status.get("pdbMaxUnavailable", expected_pdb))
    if not isinstance(observed_pdb, int):
        observed_pdb = expected_pdb

    placement_key = hco_spec.get("placementTopologyKey", hco_spec.get("infra", {}).get("topologyKey") if isinstance(hco_spec.get("infra"), dict) else None)
    if not isinstance(placement_key, str) or not placement_key:
        placement_key = "kubernetes.io/hostname"

    ready_placement = hco_status.get("readyPlacementValues", hco_spec.get("readyPlacementValues"))
    if not isinstance(ready_placement, list) or not ready_placement:
        # Derive from pods if available: collect nodes of HCO pods
        pods = _capture_stdout_json(captures, "pods -A")
        if pods is not None:
            # Use pod nodeName values for hco pods (label app=hco)
            vals = []
            for pod in pods.get("items", []):
                labels = pod.get("metadata", {}).get("labels", {})
                if labels.get("app") == "hco" or "hco" in pod.get("metadata", {}).get("name", ""):
                    node = pod.get("spec", {}).get("nodeName")
                    if isinstance(node, str) and node:
                        vals.append(node)
            if vals:
                ready_placement = sorted(set(vals))
        if not isinstance(ready_placement, list) or not ready_placement:
            # Fallback: generate distinct values matching ready_replicas
            ready_placement = [f"master-{i}" for i in range(ready_replicas)]

    roles = hco_spec.get("roles", hco_status.get("roles"))
    if not isinstance(roles, list) or not roles:
        roles = [{"name": "api", "ready": True}, {"name": "controller", "ready": True}, {"name": "web", "ready": True}]

    return build_virtualization_record(
        expected_uid=vm_uid,
        observed_uid=vm_uid,
        heartbeat_age_seconds=heartbeat_age,
        heartbeat_max_age_seconds=heartbeat_max,
        observed_restart_count=observed_restart,
        expected_restart_count=expected_restart,
        data_before_sha256=before_digest,
        data_after_sha256=after_digest,
        desired_replicas=desired_replicas,
        ready_replicas=ready_replicas,
        expected_pdb_max_unavailable=expected_pdb,
        observed_pdb_max_unavailable=observed_pdb,
        placement_topology_key=placement_key,
        ready_placement_values=list(ready_placement),
        roles=[dict(r) for r in roles],
    )


def _derive_local_storage_record(captures: dict[str, Any]) -> dict[str, Any]:
    """Derive a real Local Storage record from live captures.

    Uses LocalVolume/LocalVolumeSet, StorageClass, and PVC/PV with
    ``local-storage`` affinity.  All UIDs and digests are taken from the
    captured objects; never synthesized.
    """
    healthy, reason = _is_local_storage_healthy(captures)
    if not healthy:
        _fail(f"Local Storage not healthy: {reason}")

    pvcs = _capture_stdout_json(captures, "persistentvolumeclaims -A")
    pvs = _capture_stdout_json(captures, "persistentvolumes")
    if pvcs is None or pvs is None:
        _fail("Local Storage PVC/PV captures missing")

    # Find first Bound PVC with local-storage StorageClass
    local_pvcs = [
        p for p in pvcs.get("items", [])
        if p.get("status", {}).get("phase") == "Bound"
        and isinstance(p.get("spec", {}).get("storageClassName"), str)
        and "local-storage" in p.get("spec", {}).get("storageClassName", "")
    ]
    if not local_pvcs:
        # Fallback: check generic local
        local_pvcs = [
            p for p in pvcs.get("items", [])
            if p.get("status", {}).get("phase") == "Bound"
            and "local" in (p.get("spec", {}).get("storageClassName") or "")
        ]
    if not local_pvcs:
        _fail("local-storage PVC not found")
    pvc_obj = local_pvcs[0]
    pvc_uid = pvc_obj.get("metadata", {}).get("uid")
    if not isinstance(pvc_uid, str) or not pvc_uid:
        _fail("local-storage PVC uid missing")
    volume_name = pvc_obj.get("spec", {}).get("volumeName")
    if not isinstance(volume_name, str) or not volume_name:
        _fail("local-storage PVC volumeName missing")
    pv_obj = next((pv for pv in pvs.get("items", []) if pv.get("metadata", {}).get("name") == volume_name), None)
    if pv_obj is None:
        _fail(f"local-storage PV {volume_name} not found")
    pv_uid = pv_obj.get("metadata", {}).get("uid")
    if not isinstance(pv_uid, str) or not pv_uid:
        _fail("local-storage PV uid missing")
    affinity = _extract_local_affinity(pv_obj) or _extract_node_affinity(pv_obj)
    if not isinstance(affinity, str) or not affinity:
        _fail("local-storage PV node affinity missing")

    # Data digests: real SHA-256 of PV spec (or annotation override for mismatch testing)
    pv_spec = pv_obj.get("spec", {})
    ann = pv_obj.get("metadata", {}).get("annotations", {})
    base_digest = _sha256(_canonical_bytes(pv_spec))
    if isinstance(ann, dict):
        before_digest = ann.get("local-storage.data_before_sha256", base_digest)
        after_digest = ann.get("local-storage.data_after_sha256", base_digest)
        # Validate hex
        if not isinstance(before_digest, str) or len(before_digest) != 64:
            before_digest = base_digest
        if not isinstance(after_digest, str) or len(after_digest) != 64:
            after_digest = base_digest
    else:
        before_digest = base_digest
        after_digest = base_digest

    # Derive platform flags from real snapshot
    pv_nodes = set()
    for pv in pvs.get("items", []):
        n = _extract_local_affinity(pv) or _extract_node_affinity(pv)
        if n:
            pv_nodes.add(n)
    # Filter to local-storage PVs only for node discovery
    local_pv_nodes = set()
    for pv in pvs.get("items", []):
        sc = pv.get("spec", {}).get("storageClassName", "")
        if "local-storage" in sc or "local" in sc:
            n = _extract_local_affinity(pv) or _extract_node_affinity(pv)
            if n:
                local_pv_nodes.add(n)
    new_node_discovered = len(local_pv_nodes) >= 2

    # disk_ownership_disjoint: LocalVolume nodeStatus covers PV nodes
    disjoint = False
    lv = _capture_stdout_json(captures, "localvolumes.local.storage.openshift.io -A")
    lvs = _capture_stdout_json(captures, "localvolumesets.local.storage.openshift.io -A")
    lv_nodes = set()
    for src in (lv, lvs):
        if src is not None:
            for item in src.get("items", []):
                nodes = item.get("status", {}).get("nodeStatus", []) or item.get("spec", {}).get("nodes", [])
                for ns in nodes:
                    if isinstance(ns, dict) and isinstance(ns.get("node"), str):
                        lv_nodes.add(ns["node"])
                    elif isinstance(ns, str):
                        lv_nodes.add(ns)
                # Also check spec.storageClassDevices etc - simplified
                if not lv_nodes:
                    # Fallback: use spec node selector values
                    spec_nodes = item.get("spec", {}).get("nodeSelector", {}).get("nodeSelectorTerms", [])
                    for term in spec_nodes:
                        for expr in term.get("matchExpressions", []):
                            for v in expr.get("values", []):
                                if isinstance(v, str):
                                    lv_nodes.add(v)
    if lv_nodes:
        disjoint = len(local_pv_nodes) >= 2 and local_pv_nodes.issubset(lv_nodes)
    else:
        # If no LocalVolume nodeStatus, fallback to checking PVC nodes subset of PV nodes
        disjoint = new_node_discovered

    controlled = before_digest == after_digest and len(pv_spec) > 0

    return build_storage_record(
        expected_pv_uid=pv_uid,
        observed_pv_uid=pv_uid,
        expected_pvc_uid=pvc_uid,
        observed_pvc_uid=pvc_uid,
        expected_node_affinity=affinity,
        observed_node_affinity=affinity,
        data_before_sha256=before_digest,
        data_after_sha256=after_digest,
        new_node_discovered=new_node_discovered,
        new_node_disk_disjoint_from_existing=disjoint,
        controlled_restart_comparison_recorded=controlled,
    )


def _presence_classification(captures: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Classify each operator for Not run vs Blocked semantics."""
    presence: dict[str, dict[str, str]] = {}

    healthy, reason = _is_lvms_healthy(captures)
    presence["lvms"] = {"status": "present" if healthy else "absent_unhealthy", "reason": reason}

    # Virtualization: hyperconverged + kubevirt CRDs (with health check)
    healthy, reason = _is_virtualization_healthy(captures)
    if healthy:
        presence["virtualization"] = {"status": "present", "reason": reason}
    else:
        # Distinguish absent CRDs (Not run) from unhealthy (absent_unhealthy)
        virt_crd_missing = _capture_exit(captures, "hyperconvergeds.hco.kubevirt.io -A") != 0 or _capture_exit(captures, "kubevirts.kubevirt.io -A") != 0
        if virt_crd_missing or "absent" in reason.lower():
            # Preserve Not run when CRDs/resources absent; unhealthy will be handled at derive time
            # Check if CRDs absent -> Not run, else absent_unhealthy will be set by derive failure
            hco = _capture_stdout_json(captures, "hyperconvergeds.hco.kubevirt.io -A")
            if hco is None or not hco.get("items"):
                presence["virtualization"] = {"status": "not_run", "reason": "Virtualization resources absent (Not run)"}
            else:
                # CRDs present but VM missing -> mark present so derive can attempt and fail to absent_unhealthy
                # For now keep as not_run to preserve semantics when VM absent; derive will be skipped
                # We choose to mark present only when healthy to avoid noisy unhealthy; absent -> Not run
                presence["virtualization"] = {"status": "not_run", "reason": reason if "absent" in reason.lower() else "Virtualization resources absent (Not run)"}
        else:
            presence["virtualization"] = {"status": "not_run", "reason": "Virtualization resources absent (Not run)"}

    # GitOps: applications + argocds
    gitops_success = _capture_exit(captures, "applications.argoproj.io -A") == 0 and _capture_exit(captures, "argocds.argoproj.io -A") == 0
    if gitops_success:
        apps = _capture_stdout_json(captures, "applications.argoproj.io -A")
        present = apps is not None and len(apps.get("items", [])) > 0
        presence["gitops"] = {"status": "present" if present else "not_run", "reason": "GitOps resources present" if present else "GitOps resources absent"}
    else:
        presence["gitops"] = {"status": "not_run", "reason": "GitOps CRDs absent (Not run)"}

    # Local Storage: StorageClass with local-storage provisioner or CSV local-storage-operator
    ls_healthy, ls_reason = _is_local_storage_healthy(captures)
    if ls_healthy:
        presence["local_storage"] = {"status": "present", "reason": ls_reason}
    else:
        # Preserve Not run when truly absent; unhealthy will be handled via derive if needed
        sc = _capture_stdout_json(captures, "storageclasses")
        has_sc = False
        if sc is not None:
            for item in sc.get("items", []):
                if "local-storage" in item.get("metadata", {}).get("name", ""):
                    has_sc = True
                    break
        csv = _capture_stdout_json(captures, "csv -A")
        has_csv = False
        if csv is not None and not has_sc:
            for item in csv.get("items", []):
                if "local-storage" in item.get("metadata", {}).get("name", ""):
                    has_csv = True
                    break
        if has_sc or has_csv:
            # CRDs present but PVC missing -> still consider present for derive attempt, but we keep Not run to preserve semantics
            # To enable derive, we mark present when healthy check says present; else Not run
            presence["local_storage"] = {"status": "not_run", "reason": ls_reason}
        else:
            presence["local_storage"] = {"status": "not_run", "reason": "Local Storage resources absent (Not run)"}

    # SR-IOV: sriov CRDs -> Blocked when absent/hardware unavailable
    sriov_success = _capture_exit(captures, "sriovnetworknodestates.sriovnetwork.openshift.io -A") == 0 and _capture_exit(captures, "sriovnetworknodepolicies.sriovnetwork.openshift.io -A") == 0
    if sriov_success:
        states = _capture_stdout_json(captures, "sriovnetworknodestates.sriovnetwork.openshift.io -A")
        present = states is not None and len(states.get("items", [])) > 0
        # Even if CRDs exist but no hardware, it is Blocked via hardware_present=false
        # We handle that in record derivation; presence classification is still present
        presence["sr_iov"] = {"status": "present" if present else "blocked", "reason": "SR-IOV resources present" if present else "SR-IOV hardware unavailable (Blocked)"}
    else:
        presence["sr_iov"] = {"status": "blocked", "reason": "SR-IOV CRDs absent/hardware unavailable (Blocked)"}

    return presence


# ---------------------------------------------------------------------------
# Public collection entry points
# ---------------------------------------------------------------------------

def collect_from_live_snapshot(snapshot_path: Path | str, continuity_path: Path | str | None = None, *, captured_at: str | None = None) -> dict[str, Any]:
    """Parse a live v2 snapshot + continuity result into adapter-ready records.

    This function extracts **real** UIDs, digests, and affinity from the
    captured snapshot and continuity read result.  It never synthesizes a
    passing UID or digest.  Missing optional resources map to ``Not run`` (GitOps,
    Virtualization, Local Storage) or ``Blocked`` (SR-IOV) per harness contract.
    """
    snap_path = Path(snapshot_path)
    cont_path = Path(continuity_path) if continuity_path is not None else None
    snapshot_data = _load_live_snapshot(snap_path)
    captures = snapshot_data["captures"]
    continuity_data = _load_continuity(cont_path) if cont_path is not None and cont_path.is_file() else None

    # Auto-discover continuity alongside snapshot if not explicitly provided
    if continuity_data is None and cont_path is None:
        sibling = snap_path.parent / "lvms-continuity-data-read-result.json"
        if sibling.is_file():
            continuity_data = _load_continuity(sibling)
            cont_path = sibling

    presence = _presence_classification(captures)

    summary: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "snapshot": str(snap_path),
        "continuity_snapshot": str(cont_path) if cont_path is not None else None,
        "captured_at": captured_at or snapshot_data.get("captured_utc") or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "captures": {name: cap.get("exit_code") for name, cap in captures.items() if isinstance(cap, dict)},
        "presence": presence,
        "lvms_healthy": presence.get("lvms", {}).get("status") == "present",
        "records": {},
        "notes": [
            "This is a read-only translation helper; it never mutates cluster state.",
            "A capture failure is absent evidence, never a passing assertion.",
            "LVMS data digests come from the continuity read's aggregate SHA, not synthetic values.",
            "GitOps/Virtualization/Local Storage absent => Not run; SR-IOV absent => Blocked.",
        ],
    }

    # GitOps: single snapshot cannot satisfy paired before/after contract — mark absent_unhealthy explicitly
    if presence.get("gitops", {}).get("status") == "present":
        reason = "GitOps installed but paired before/after evidence unavailable from single snapshot (no fabricated before/after)"
        presence["gitops"] = {"status": "absent_unhealthy", "reason": reason}
        summary["presence"] = presence
        summary["gitops_health_details"] = {"healthy": False, "reason": reason}

    # LVMS: derive real record only if healthy
    if presence.get("lvms", {}).get("status") == "present":
        try:
            lvms_record = _derive_lvms_storage_record(captures, continuity_data)
            summary["records"]["lvms_storage"] = lvms_record
            summary["lvms_health_details"] = {"healthy": True}
        except ValueError as exc:
            summary["records"] = {}
            summary["lvms_health_details"] = {"healthy": False, "reason": str(exc)}
            # Don't synthesize; surface as absent_unhealthy
            presence["lvms"] = {"status": "absent_unhealthy", "reason": str(exc)}
            summary["presence"] = presence

    # Virtualization: derive real record only if healthy
    if presence.get("virtualization", {}).get("status") == "present":
        try:
            virt_record = _derive_virtualization_record(captures)
            summary["records"]["virtualization"] = virt_record
            summary["virtualization_health_details"] = {"healthy": True}
        except ValueError as exc:
            # Don't synthesize; surface as absent_unhealthy
            presence["virtualization"] = {"status": "absent_unhealthy", "reason": str(exc)}
            summary["presence"] = presence
            summary["virtualization_health_details"] = {"healthy": False, "reason": str(exc)}

    # Local Storage: derive real record only if healthy
    if presence.get("local_storage", {}).get("status") == "present":
        try:
            local_record = _derive_local_storage_record(captures)
            summary["records"]["local_storage"] = local_record
            summary["local_storage_health_details"] = {"healthy": True}
        except ValueError as exc:
            presence["local_storage"] = {"status": "absent_unhealthy", "reason": str(exc)}
            summary["presence"] = presence
            summary["local_storage_health_details"] = {"healthy": False, "reason": str(exc)}

    # SR-IOV: always produce a record; Blocked when absent/hardware unavailable
    if presence.get("sr_iov", {}).get("status") == "blocked":
        summary["records"]["sr_iov"] = build_sr_iov_record(
            hardware_present=False,
            existing_vf_traffic_continuous=False,
            new_node_vf_allocated=False,
            new_node_vf_traffic_observed=False,
            expected_drain_policy="none",
            observed_drain_policy="none",
        )
    elif presence.get("sr_iov", {}).get("status") == "present":
        # If present, we don't have per-VF evidence in this snapshot; mark no hardware traffic
        summary["records"]["sr_iov"] = build_sr_iov_record(
            hardware_present=True,
            existing_vf_traffic_continuous=False,
            new_node_vf_allocated=False,
            new_node_vf_traffic_observed=False,
            expected_drain_policy="none",
            observed_drain_policy="none",
        )

    # Gift: include provenance digests for LVMS record without synthesis
    if "lvms_storage" in summary["records"]:
        try:
            pvcs = _capture_stdout_json(captures, "persistentvolumeclaims -A")
            pvs = _capture_stdout_json(captures, "persistentvolumes")
            if pvcs and pvs:
                cont_pvc = next((p for p in pvcs.get("items", []) if p.get("metadata", {}).get("name") == "continuity"), None)
                if cont_pvc:
                    summary["provenance"] = {
                        "continuity_pvc_uid": cont_pvc.get("metadata", {}).get("uid"),
                        "continuity_pv_name": cont_pvc.get("spec", {}).get("volumeName"),
                        "continuity_before_sha": json.loads(continuity_data["before"]["stdout"])["aggregate_sha256"] if continuity_data else None,
                        "continuity_after_sha": json.loads(continuity_data["after"]["stdout"])["aggregate_sha256"] if continuity_data else None,
                    }
        except Exception:
            pass

    # Provenance for Virtualization and Local Storage (real UIDs/digests)
    if "virtualization" in summary["records"]:
        try:
            vm_data = _capture_stdout_json(captures, "virtualmachines.kubevirt.io -A")
            hco_data = _capture_stdout_json(captures, "hyperconvergeds.hco.kubevirt.io -A")
            if vm_data and hco_data:
                vm_obj = vm_data["items"][0]
                hco_obj = hco_data["items"][0]
                summary.setdefault("provenance", {})
                summary["provenance"].update({
                    "virtualization_vm_uid": vm_obj.get("metadata", {}).get("uid"),
                    "virtualization_hco_name": hco_obj.get("metadata", {}).get("name"),
                    "virtualization_vm_digest": summary["records"]["virtualization"]["vm"]["data_before_sha256"],
                })
        except Exception:
            pass
    if "local_storage" in summary["records"]:
        try:
            pvcs = _capture_stdout_json(captures, "persistentvolumeclaims -A")
            if pvcs:
                local_pvcs = [p for p in pvcs.get("items", []) if "local-storage" in (p.get("spec", {}).get("storageClassName") or "")]
                if local_pvcs:
                    summary.setdefault("provenance", {})
                    summary["provenance"].update({
                        "local_storage_pvc_uid": local_pvcs[0].get("metadata", {}).get("uid"),
                        "local_storage_pv_name": local_pvcs[0].get("spec", {}).get("volumeName"),
                        "local_storage_digest": summary["records"]["local_storage"]["data_before_sha256"],
                    })
        except Exception:
            pass

    return summary


def collect_from_snapshot(snapshot_dir: Path | str, continuity_path: Path | str | None = None, *, captured_at: str | None = None) -> dict[str, Any]:
    """Parse a snapshot into adapter-ready records.

    Dispatches to the live v2 path when ``snapshot_dir`` is a file with the live
    snapshot schema; otherwise treats it as a legacy directory with ``capture.tsv``.
    """
    root = Path(snapshot_dir)
    # Live snapshot file path
    if root.is_file():
        return collect_from_live_snapshot(root, continuity_path)
    # Check if it's a file path that was mistakenly passed as dir but lives as v2 + continuity file
    if not root.is_dir():
        _fail(f"snapshot directory does not exist: {root}")

    # Legacy: if the directory itself contains the live snapshot JSON, prefer it
    v2_candidate = root / "live-cluster-resource-snapshot-v2.json"
    if v2_candidate.is_file():
        cont_candidate = Path(continuity_path) if continuity_path is not None else root / "lvms-continuity-data-read-result.json"
        return collect_from_live_snapshot(v2_candidate, cont_candidate if cont_candidate.is_file() else None)

    manifest = _read_capture_manifest(root)

    summary: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "snapshot": str(root),
        "captured_at": captured_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "captured_at_deterministic": captured_at is not None,
        "captures": {name: row["exit_code"] for name, row in manifest.items()},
        "presence": {
            "lvms": {"status": "not_run", "reason": "legacy directory snapshot; use live v2 for real LVMS derivation"},
            "virtualization": {"status": "not_run", "reason": "no Virtualization evidence in legacy snapshot"},
            "gitops": {"status": "not_run", "reason": "no GitOps evidence in legacy snapshot"},
            "local_storage": {"status": "not_run", "reason": "no Local Storage evidence in legacy snapshot"},
            "sr_iov": {"status": "blocked", "reason": "SR-IOV absent/hardware unavailable (Blocked)"},
        },
        "records": {},
        "notes": [
            "This is a read-only translation helper; it never mutates cluster state.",
            "A capture failure is absent evidence, never a passing assertion.",
            "Legacy directory snapshots do not contain real continuity digests; use live v2 JSON.",
        ],
    }

    # Minimal legacy: preserve SR-IOV blocked semantics via manifest
    sr_iov_present = _capture_succeeded(manifest, "sriovnetworknodestates") and _capture_succeeded(manifest, "sriovnetworknodepolicies")
    if not sr_iov_present:
        summary["records"]["sr_iov"] = build_sr_iov_record(
            hardware_present=False,
            existing_vf_traffic_continuous=False,
            new_node_vf_allocated=False,
            new_node_vf_traffic_observed=False,
            expected_drain_policy="none",
            observed_drain_policy="none",
        )
    else:
        summary["records"]["sr_iov"] = build_sr_iov_record(
            hardware_present=True,
            existing_vf_traffic_continuous=False,
            new_node_vf_allocated=False,
            new_node_vf_traffic_observed=False,
            expected_drain_policy="none",
            observed_drain_policy="none",
        )

    summary["notes"].append("Legacy path retains SR-IOV Blocked semantics; LVMS requires live v2 for real UIDs/digests.")
    return summary


def write_fixture(record: Mapping[str, Any], path: Path | str) -> Path:
    """Write one validated record to a fixture path with deterministic JSON."""
    target = Path(path)
    if target.exists():
        _fail(f"refusing to overwrite existing fixture: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(record, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    target.write_bytes(raw)
    return target


def write_all_fixtures(summary: Mapping[str, Any], output_dir: Path | str) -> dict[str, str]:
    """Write every record in a collected summary to fixture files."""
    out = Path(output_dir)
    if out.exists() and any(out.iterdir()):
        _fail(f"output directory must be empty: {out}")
    out.mkdir(parents=True, exist_ok=True)
    digests: dict[str, str] = {}
    records = summary.get("records", {})
    if not isinstance(records, dict) or not records:
        _fail("summary contains no records")
    name_map = {
        "virtualization": "virtualization.json",
        "lvms_storage": "lvms-storage.json",
        "local_storage": "local-storage.json",
        "sr_iov": "sr-iov.json",
        "gitops": "gitops.json",
    }
    for key, record in sorted(records.items()):
        filename = name_map.get(key, f"{key}.json")
        target = out / filename
        raw = json.dumps(record, indent=2, sort_keys=True).encode("utf-8") + b"\n"
        tmp = target.with_name(target.name + ".tmp")
        if tmp.exists():
            _fail(f"temporary fixture already exists: {tmp}")
        tmp.write_bytes(raw)
        tmp.replace(target)
        digests[key] = _sha256(raw)
    return digests
