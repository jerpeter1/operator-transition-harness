"""Evaluate phase-bound operator evidence; no platform I/O or mutation.

The caller must obtain independent samples through an authorized transport.
This module consumes receipts; it does not authenticate the capture mechanism.
"""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

import sr_iov_readonly_adapter as sr_iov_adapter
import storage_readonly_adapter as storage
import virtualization_readonly_adapter as virt

_SHA = re.compile(r"[0-9a-f]{64}\Z")


class EvidenceUnavailable(ValueError):
    """Missing or unverifiable evidence: never a workload pass."""


def _need(ok: bool, reason: str) -> None:
    if not ok:
        raise EvidenceUnavailable(reason)


def _fields(obj: Any, *fields: str) -> dict:
    _need(isinstance(obj, dict) and set(fields) <= set(obj), "required evidence fields missing")
    return obj


def _id(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _hash(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA.fullmatch(value))


def _uint(value: Any) -> bool:
    return type(value) is int and value >= 0


class CaseEvidence:
    """Bind setup, probe start, checkpoint, and post-check to one execution plan."""

    def __init__(self, case_id: str, attempt_id: str, target: str):
        self.case_id, self.attempt_id, self.target = case_id, attempt_id, target
        self.phases: dict[str, dict] = {}

    def add(self, phase: str, receipt: dict) -> None:
        parts = ("setup", "start_probes", "checkpoint", "assert_after")
        if self.case_id == "LSTR-01":
            parts += ("restart_compare",)
        _need(len(self.phases) < len(parts) and phase == parts[len(self.phases)], "case receipt out of order")
        _fields(receipt, "case_id", "attempt_id", "target", "phase", "sample_tick", "body")
        _need((receipt["case_id"], receipt["attempt_id"], receipt["target"], receipt["phase"])
              == (self.case_id, self.attempt_id, self.target, phase), "case receipt scope mismatch")
        tick = receipt["sample_tick"]
        _need(_uint(tick) and (not self.phases or tick > list(self.phases.values())[-1]["sample_tick"]),
              "case sample ticks do not increase")
        _need(isinstance(receipt["body"], dict), "case receipt body must be an object")
        self.phases[phase] = deepcopy(receipt)

    def body(self, phase: str) -> dict:
        _need(phase in self.phases, "case phase receipt missing")
        return self.phases[phase]["body"]

    def continuity(self) -> tuple[str, str]:
        setup = _fields(self.body("setup"), "workload_uid")
        start = _fields(self.body("start_probes"), "probe_uid", "workload_uid", "first_sequence")
        _need(_id(setup["workload_uid"]) and start["workload_uid"] == setup["workload_uid"]
              and _id(start["probe_uid"]) and _uint(start["first_sequence"]), "probe was not bound to workload")
        before, after = (_fields(self.body(p), "probe")["probe"] for p in ("checkpoint", "assert_after"))
        for sample in (before, after):
            _fields(sample, "probe_uid", "first_sequence", "last_sequence", "missing", "prefix_end", "prefix_sha256")
            _need(sample["probe_uid"] == start["probe_uid"] and _uint(sample["first_sequence"])
                  and sample["first_sequence"] == start["first_sequence"]
                  and all(_uint(sample[k]) for k in ("last_sequence", "prefix_end", "missing"))
                  and sample["last_sequence"] >= sample["prefix_end"] >= start["first_sequence"]
                  and _hash(sample["prefix_sha256"]), "probe sample identity or digest invalid")
            _need(sample["missing"] == 0, "probe has missing samples; availability unknown")
        _need(before["prefix_end"] == before["last_sequence"] == after["prefix_end"]
              and after["last_sequence"] > before["last_sequence"], "checkpoint prefix or post progress missing")
        return before["prefix_sha256"], after["prefix_sha256"]


def virtualization(case: CaseEvidence) -> dict:
    before_digest, after_digest = case.continuity()
    setup = _fields(case.body("setup"), "workload_uid", "expected_restarts", "heartbeat_limit", "required_roles",
                    "expected_replicas", "expected_pdb", "topology_key")
    before = _fields(case.body("checkpoint"), "vm_uid", "restart_count", "boot_id")
    after = _fields(case.body("assert_after"), "vm_uid", "restart_count", "boot_id", "heartbeat_age", "hco")
    hco = _fields(after["hco"], "ready_replicas", "observed_pdb", "ready_placements", "roles")
    _need(before["vm_uid"] == setup["workload_uid"] and _id(after["vm_uid"]), "VM checkpoint identity missing or changed")
    _need(all(_uint(v) for v in (setup["expected_restarts"], before["restart_count"], after["restart_count"]))
          and after["restart_count"] >= before["restart_count"] and _id(before["boot_id"]) and _id(after["boot_id"]),
          "guest restart counter or boot identity unavailable")
    restarts = after["restart_count"] - before["restart_count"]
    _need((restarts == 0) == (before["boot_id"] == after["boot_id"]), "counter and guest boot evidence disagree")
    required = setup["required_roles"]
    observed = hco["roles"]
    _need(isinstance(required, list) and required and all(_id(v) for v in required)
          and len(required) == len(set(required)) and isinstance(observed, dict)
          and set(required) <= set(observed) and all(type(observed[k]) is bool for k in required),
          "required HCO role observations missing")
    return virt.validate_record({
        "schema": virt.SCHEMA,
        "vm": {"expected_uid": before["vm_uid"], "observed_uid": after["vm_uid"],
               "heartbeat_age_seconds": after["heartbeat_age"], "heartbeat_max_age_seconds": setup["heartbeat_limit"],
               "observed_restart_count": restarts, "expected_restart_count": setup["expected_restarts"],
               "data_before_sha256": before_digest, "data_after_sha256": after_digest},
        "hco": {"desired_replicas": setup["expected_replicas"], "ready_replicas": hco["ready_replicas"],
                "expected_pdb_max_unavailable": setup["expected_pdb"], "observed_pdb_max_unavailable": hco["observed_pdb"],
                "placement_topology_key": setup["topology_key"], "ready_placement_values": hco["ready_placements"],
                "roles": [{"name": role, "ready": observed[role]} for role in required]},
    })


def local_disk_policy(setup: dict) -> tuple[dict, set[str], dict[str, str]]:
    """Check exact added-node allocation against the baseline and owned/denied devices."""
    _fields(setup, "new_nodes", "allocated_disks", "allocated_paths", "lvms_disks", "excluded_disks",
            "lvms_inventory_complete", "excluded_inventory_complete", "existing_disk_id", "existing_node")
    _need(_id(setup["existing_disk_id"]) and _id(setup["existing_node"]), "original disk/node not pinned")
    nodes, allocations, paths = setup["new_nodes"], setup["allocated_disks"], setup["allocated_paths"]
    _need(isinstance(nodes, list) and nodes and all(_id(n) for n in nodes) and len(nodes) == len(set(nodes))
          and setup["existing_node"] not in nodes and isinstance(allocations, dict) and set(allocations) == set(nodes)
          and all(_id(v) for v in allocations.values()) and len(set(allocations.values())) == len(nodes)
          and isinstance(paths, dict) and set(paths) == set(nodes) and all(_id(v) for v in paths.values())
          and len(set(paths.values())) == len(nodes),
          "added-node disk or path allowlist invalid")
    for field, complete in (("lvms_disks", "lvms_inventory_complete"),
                            ("excluded_disks", "excluded_inventory_complete")):
        _need(isinstance(setup[field], list) and all(_id(v) for v in setup[field])
              and type(setup[complete]) is bool, "disk ownership inventory malformed")
        if setup[complete] is not True:
            raise EvidenceUnavailable(f"{field[:-6]} ownership inventory is incomplete")
    denied = set(setup["lvms_disks"] + setup["excluded_disks"])
    _need(not (denied | {setup["existing_disk_id"]}) & set(allocations.values()), "allowlisted disk overlaps existing or denied ownership")
    return allocations, denied, paths


def local_storage(case: CaseEvidence) -> dict:
    before_digest, after_digest = case.continuity()
    setup = _fields(case.body("setup"), "workload_uid")
    allocations, denied, allocated_paths = local_disk_policy(setup)
    before, after = (_fields(case.body(p), "pv_uid", "pvc_uid", "node", "path", "disk_id")
                     for p in ("checkpoint", "assert_after"))
    _need(before["pvc_uid"] == setup["workload_uid"] and all(_id(row[k]) for row in (before, after)
          for k in ("pv_uid", "pvc_uid", "node", "path", "disk_id")), "local PV/PVC, path or disk identity missing")
    _need((before["node"], before["disk_id"]) == (setup["existing_node"], setup["existing_disk_id"]),
          "checkpoint does not match pinned original disk and node")
    discovered = after.get("discovered")
    _need(isinstance(discovered, dict), "per-node discovery evidence unavailable")
    checkpoint_tick = case.phases["checkpoint"]["sample_tick"]
    post_tick = case.phases["assert_after"]["sample_tick"]
    bound: list[dict] = []
    writes_complete = True
    for node, sample in discovered.items():
        _fields(sample, "disk_id", "pv_uid", "pvc_uid", "path", "write_receipt")
        write = _fields(sample["write_receipt"], "sample_tick", "data_sha256", "node", "path", "disk_id")
        _need(all(_id(sample[k]) for k in ("disk_id", "pv_uid", "pvc_uid", "path"))
              and node in allocations and sample["disk_id"] == allocations[node]
              and sample["path"] == allocated_paths[node], "new volume is not bound to its allocated node, path or disk")
        _need(all(_id(write[k]) for k in ("node", "path", "disk_id")) and _hash(write["data_sha256"])
              and (write["node"], write["path"], write["disk_id"]) == (node, sample["path"], sample["disk_id"]),
              "new-volume write receipt is not bound to the discovered volume")
        _need(_uint(write["sample_tick"]) and checkpoint_tick < write["sample_tick"] <= post_tick,
              "new-volume write receipt is outside the post-transition window")
        writes_complete = writes_complete and True
        bound.append(sample)
    disjoint = (all(allocations.get(node) == sample["disk_id"] and sample["disk_id"] not in denied
                    for node, sample in discovered.items())
                and all(len({before[key], *(x[key] for x in bound)}) == len(bound) + 1
                        for key in ("disk_id", "pv_uid", "pvc_uid", "path")))
    # A restart is a distinct intervention after the baseline's post-check.
    restart = _fields(case.body("restart_compare"), "baseline_tick", "intervention_tick", "recovery_tick",
                      "baseline_lease", "recovered_lease", "provisioning_verified")
    post_tick = case.phases["assert_after"]["sample_tick"]
    _need(all(_uint(restart[k]) for k in ("baseline_tick", "intervention_tick", "recovery_tick"))
          and restart["baseline_tick"] == post_tick < restart["intervention_tick"] < restart["recovery_tick"]
          <= case.phases["restart_compare"]["sample_tick"]
          and _id(restart["baseline_lease"]) and _id(restart["recovered_lease"])
          and type(restart["provisioning_verified"]) is bool, "separate restart comparison unavailable")
    # Preserve the observed locality even if the replacement stayed on the same node.
    locality = lambda row: f'{row["node"]}:{row["path"]}:{row["disk_id"]}'
    return storage.validate_record({
        "schema": storage.SCHEMA, "expected_pv_uid": before["pv_uid"], "observed_pv_uid": after["pv_uid"],
        "expected_pvc_uid": before["pvc_uid"], "observed_pvc_uid": after["pvc_uid"],
        "expected_node_affinity": locality(before), "observed_node_affinity": locality(after),
        "data_before_sha256": before_digest, "data_after_sha256": after_digest,
        "new_node_discovered": set(discovered) == set(allocations) and writes_complete,
        "new_node_disk_disjoint_from_existing": disjoint,
        "controlled_restart_comparison_recorded": restart["provisioning_verified"],
    })


def sr_iov(case: CaseEvidence) -> dict:
    """Evaluate witnessed SR-IOV traffic, new-node VF, and drain-policy evidence."""
    before_digest, after_digest = case.continuity()
    setup = _fields(case.body("setup"), "workload_uid", "expected_drain_policy", "pf",
                    "vf_resource", "peer_fixture", "peer_probe_sha256", "new_node")
    start = _fields(case.body("start_probes"), "probe_uid", "workload_uid", "first_sequence",
                    "vf_pci", "peer_node", "peer_interface")
    before = _fields(case.body("checkpoint"), "node", "vf_pci")
    after = _fields(case.body("assert_after"), "node", "vf_pci", "new_node_vf_pci",
                    "new_node_vf_allocated", "new_node_vf_traffic_observed", "observed_drain_policy")
    _need(start["workload_uid"] == setup["workload_uid"]
          and all(_id(start[k]) for k in ("probe_uid", "vf_pci", "peer_node", "peer_interface"))
          and all(_id(setup[k]) for k in ("pf", "vf_resource", "peer_fixture", "new_node"))
          and _hash(setup["peer_probe_sha256"]),
          "SR-IOV traffic probe or peer fixture is not bound")
    _need(before["vf_pci"] == start["vf_pci"] == after["vf_pci"]
          and all(_id(row[k]) for row in (before, after) for k in ("node", "vf_pci"))
          and _id(after["new_node_vf_pci"]),
          "SR-IOV VF identity or node evidence is missing")
    _need(type(after["new_node_vf_allocated"]) is bool
          and type(after["new_node_vf_traffic_observed"]) is bool
          and _id(setup["expected_drain_policy"]) and _id(after["observed_drain_policy"]),
          "SR-IOV new-node or drain-policy evidence is invalid")
    return sr_iov_adapter.validate_record({
        "schema": sr_iov_adapter.SCHEMA,
        "hardware_present": True,
        "existing_vf_traffic_continuous": True,
        "new_node_vf_allocated": after["new_node_vf_allocated"],
        "new_node_vf_traffic_observed": after["new_node_vf_traffic_observed"],
        "expected_drain_policy": setup["expected_drain_policy"],
        "observed_drain_policy": after["observed_drain_policy"],
    })


def sr_iov_preflight(receipt: Any, *, attempt_id: str, target: str) -> None:
    """Installed operator or PF inventory alone cannot qualify a VF traffic run."""
    _fields(receipt, "attempt_id", "target", "pf", "vf_resource", "vf_available", "peer_fixture", "peer_probe_sha256")
    _need((receipt["attempt_id"], receipt["target"]) == (attempt_id, target)
          and all(_id(receipt[k]) for k in ("pf", "vf_resource", "peer_fixture"))
          and _uint(receipt["vf_available"]) and receipt["vf_available"] > 0
          and _hash(receipt["peer_probe_sha256"]), "bound usable VF or traffic peer evidence unavailable")
