#!/usr/bin/env python3
"""Read-only Virtualization adapter for the shared transition controller.

The adapter evaluates a recorded observation snapshot.  It performs no cloud,
SSH, Kubernetes, libvirt, subprocess, or cluster operation.  A passing offline
evaluation is not a live Virtualization qualification.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

SCHEMA = "virtualization-readonly-observation-v1"
_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
_ROLE_RE = re.compile(r"[a-z][a-z0-9_-]*\Z")

_TOP_KEYS = {"schema", "vm", "hco"}
_VM_KEYS = {
    "expected_uid", "observed_uid", "heartbeat_age_seconds",
    "heartbeat_max_age_seconds", "observed_restart_count",
    "expected_restart_count", "data_before_sha256", "data_after_sha256",
}
_HCO_KEYS = {
    "desired_replicas", "ready_replicas", "expected_pdb_max_unavailable",
    "observed_pdb_max_unavailable", "placement_topology_key",
    "ready_placement_values", "roles",
}
_ROLE_KEYS = {"name", "ready"}

ASSERTIONS = (
    ("vm_identity", "workload"),
    ("vm_heartbeat", "workload"),
    ("vm_restart_accounting", "workload"),
    ("vm_data_integrity", "workload"),
    ("hco_ha_detection", "platform"),
    ("hco_replica_readiness", "platform"),
    ("hco_pdb_budget", "platform"),
    ("hco_placement", "platform"),
    ("hco_role_readiness", "workload"),
)


def _fail(message: str) -> None:
    raise ValueError(message)


def _object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(f"{label} must be an object")
    return value


def _exact_keys(value: dict[str, Any], expected: set[str], label: str) -> None:
    if set(value) != expected:
        missing = sorted(expected - set(value))
        extra = sorted(set(value) - expected)
        _fail(f"{label} keys mismatch (missing={missing}, extra={extra})")


def _nonnegative_int(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        _fail(f"{label} must be a nonnegative integer")
    return value


def _positive_int(value: Any, label: str) -> int:
    if type(value) is not int or value <= 0:
        _fail(f"{label} must be a positive integer")
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or _DIGEST_RE.fullmatch(value) is None:
        _fail(f"{label} must be a lowercase SHA-256 digest")
    return value


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            _fail(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def validate_record(record: Any) -> dict[str, Any]:
    """Validate the exact offline observation schema and value bounds."""
    value = _object(record, "Virtualization observation")
    _exact_keys(value, _TOP_KEYS, "Virtualization observation")

    vm = _object(value["vm"], "vm")
    _exact_keys(vm, _VM_KEYS, "vm")
    for key in ("expected_uid", "observed_uid"):
        if not isinstance(vm[key], str) or not vm[key]:
            _fail(f"vm.{key} must be a nonempty string")
    _nonnegative_int(vm["heartbeat_age_seconds"], "vm.heartbeat_age_seconds")
    _positive_int(vm["heartbeat_max_age_seconds"], "vm.heartbeat_max_age_seconds")
    _nonnegative_int(vm["observed_restart_count"], "vm.observed_restart_count")
    _nonnegative_int(vm["expected_restart_count"], "vm.expected_restart_count")
    _digest(vm["data_before_sha256"], "vm.data_before_sha256")
    _digest(vm["data_after_sha256"], "vm.data_after_sha256")

    hco = _object(value["hco"], "hco")
    _exact_keys(hco, _HCO_KEYS, "hco")
    _positive_int(hco["desired_replicas"], "hco.desired_replicas")
    _nonnegative_int(hco["ready_replicas"], "hco.ready_replicas")
    _nonnegative_int(hco["expected_pdb_max_unavailable"], "hco.expected_pdb_max_unavailable")
    _nonnegative_int(hco["observed_pdb_max_unavailable"], "hco.observed_pdb_max_unavailable")
    if not isinstance(hco["placement_topology_key"], str) or not hco["placement_topology_key"]:
        _fail("hco.placement_topology_key must be a nonempty string")
    placement = hco["ready_placement_values"]
    if not isinstance(placement, list) or not placement:
        _fail("hco.ready_placement_values must be a nonempty array")
    if any(not isinstance(item, str) or not item for item in placement):
        _fail("hco.ready_placement_values entries must be nonempty strings")

    roles = hco["roles"]
    if not isinstance(roles, list) or not roles:
        _fail("hco.roles must be a nonempty array")
    names: set[str] = set()
    for index, item in enumerate(roles):
        role = _object(item, f"hco.roles[{index}]")
        _exact_keys(role, _ROLE_KEYS, f"hco.roles[{index}]")
        name = role["name"]
        if not isinstance(name, str) or _ROLE_RE.fullmatch(name) is None:
            _fail(f"hco.roles[{index}].name is invalid")
        if name in names:
            _fail(f"duplicate HCO role name: {name}")
        names.add(name)
        if type(role["ready"]) is not bool:
            _fail(f"hco.roles[{index}].ready must be boolean")
    return value


def load_record(operator: Mapping[str, Any], snapshot: Mapping[str, bytes]) -> dict[str, Any]:
    """Load and validate the one Virtualization input bound to this operator."""
    matches: list[dict[str, Any]] = []
    for reference in operator["inputs"]:
        path = reference["path"]
        raw = snapshot.get(path)
        if raw is None:
            _fail(f"Virtualization input is missing from the snapshot: {path}")
        try:
            record = json.loads(raw, object_pairs_hook=_unique_object)
        except (UnicodeError, json.JSONDecodeError) as exc:
            _fail(f"Virtualization input is not valid JSON ({path}): {exc}")
        if isinstance(record, dict) and record.get("schema") == SCHEMA:
            matches.append(record)
    if len(operator["inputs"]) != 1:
        _fail(f"{operator.get('case_id', 'operator')} must bind exactly one input")
    if len(matches) != 1:
        _fail(f"Virtualization operator must bind exactly one {SCHEMA} input")
    return validate_record(matches[0])


def _outcome(condition: bool) -> str:
    return "Passed" if condition else "Failed"


def observation(record: dict[str, Any]) -> dict[str, Any]:
    """Map a validated record to the shared-controller assertion envelope."""
    validated = validate_record(record)
    vm = validated["vm"]
    hco = validated["hco"]
    outcomes = {
        "vm_identity": vm["expected_uid"] == vm["observed_uid"],
        "vm_heartbeat": vm["heartbeat_age_seconds"] <= vm["heartbeat_max_age_seconds"],
        "vm_restart_accounting": vm["observed_restart_count"] == vm["expected_restart_count"],
        "vm_data_integrity": vm["data_before_sha256"] == vm["data_after_sha256"],
        "hco_ha_detection": hco["ready_replicas"] >= hco["desired_replicas"],
        "hco_replica_readiness": hco["ready_replicas"] == hco["desired_replicas"],
        "hco_pdb_budget": hco["observed_pdb_max_unavailable"] == hco["expected_pdb_max_unavailable"],
        "hco_placement": (
            len(set(hco["ready_placement_values"])) >= hco["desired_replicas"]
            and len(hco["ready_placement_values"]) == hco["ready_replicas"]
        ),
        "hco_role_readiness": all(role["ready"] for role in hco["roles"]),
    }
    return {
        "assertions": [
            {"id": assertion_id, "scope": scope, "outcome": _outcome(outcomes[assertion_id])}
            for assertion_id, scope in ASSERTIONS
        ]
    }


def diagnostic_summary(record: dict[str, Any]) -> dict[str, Any]:
    """Return a deterministic, allowlisted diagnostic summary."""
    validated = validate_record(record)
    vm = validated["vm"]
    hco = validated["hco"]
    return {
        "schema": "virtualization-readonly-diagnostics-v1",
        "vm": {
            "identity_matches": vm["expected_uid"] == vm["observed_uid"],
            "heartbeat_age_seconds": vm["heartbeat_age_seconds"],
            "heartbeat_max_age_seconds": vm["heartbeat_max_age_seconds"],
            "restart_count_matches": vm["observed_restart_count"] == vm["expected_restart_count"],
            "data_digest_matches": vm["data_before_sha256"] == vm["data_after_sha256"],
        },
        "hco": {
            "desired_replicas": hco["desired_replicas"],
            "ready_replicas": hco["ready_replicas"],
            "pdb_budget_matches": hco["observed_pdb_max_unavailable"] == hco["expected_pdb_max_unavailable"],
            "distinct_ready_placement_values": len(set(hco["ready_placement_values"])),
            "ready_roles": sum(1 for role in hco["roles"] if role["ready"]),
            "total_roles": len(hco["roles"]),
        },
    }


def adapter() -> dict[str, Any]:
    """Return the four read-only hooks required by the shared controller."""
    def observe(config: Any, operator: Mapping[str, Any], snapshot: Mapping[str, bytes]):
        return observation(load_record(operator, snapshot))

    def diagnose(config: Any, operator: Mapping[str, Any], snapshot: Mapping[str, bytes]):
        diagnostic_summary(load_record(operator, snapshot))
        return "Passed"

    def safe_stop(config: Any, operator: Mapping[str, Any], snapshot: Mapping[str, bytes]):
        load_record(operator, snapshot)
        return "Not required"

    def cleanup(config: Any, operator: Mapping[str, Any], snapshot: Mapping[str, bytes]):
        load_record(operator, snapshot)
        return "Not required"

    return {
        "observe": observe,
        "diagnose": diagnose,
        "safe_stop": safe_stop,
        "cleanup": cleanup,
    }
