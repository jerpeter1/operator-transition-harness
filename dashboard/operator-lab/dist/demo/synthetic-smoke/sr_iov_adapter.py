#!/usr/bin/env python3
"""Read-only SR-IOV adapter; missing hardware is Blocked, never Passed."""
from __future__ import annotations

import json
from typing import Any, Mapping

SCHEMA = "sr-iov-readonly-observation-v1"
ASSERTIONS = (
    ("hardware_availability", "platform"),
    ("existing_vf_traffic_continuity", "workload"),
    ("new_node_vf_allocation", "workload"),
    ("new_node_vf_traffic", "workload"),
    ("drain_policy_change", "platform"),
)
_KEYS = {
    "schema", "hardware_present", "existing_vf_traffic_continuous",
    "new_node_vf_allocated", "new_node_vf_traffic_observed",
    "expected_drain_policy", "observed_drain_policy",
}


def _fail(message: str) -> None:
    raise ValueError(message)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _fail(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def validate_record(record: Any) -> dict[str, Any]:
    if not isinstance(record, dict) or set(record) != _KEYS:
        _fail("SR-IOV observation keys mismatch")
    if record["schema"] != SCHEMA:
        _fail("unexpected SR-IOV observation schema")
    for key in (
        "hardware_present", "existing_vf_traffic_continuous",
        "new_node_vf_allocated", "new_node_vf_traffic_observed",
    ):
        if type(record[key]) is not bool:
            _fail(f"{key} must be boolean")
    for key in ("expected_drain_policy", "observed_drain_policy"):
        if not isinstance(record[key], str) or not record[key]:
            _fail(f"{key} must be a nonempty string")
    return record


def load_record(operator: Mapping[str, Any], snapshot: Mapping[str, bytes]):
    matches = []
    for ref in operator["inputs"]:
        raw = snapshot.get(ref["path"])
        if raw is None:
            _fail(f"SR-IOV input is missing: {ref['path']}")
        try:
            record = json.loads(raw, object_pairs_hook=_unique_object)
        except (UnicodeError, json.JSONDecodeError) as exc:
            _fail(f"SR-IOV input is invalid JSON ({ref['path']}): {exc}")
        if isinstance(record, dict) and record.get("schema") == SCHEMA:
            matches.append(record)
    if len(operator["inputs"]) != 1:
        _fail(f"{operator.get('case_id', 'operator')} must bind exactly one input")
    if len(matches) != 1:
        _fail(f"SR-IOV operator must bind exactly one {SCHEMA} input")
    return validate_record(matches[0])


def observation(record):
    value = validate_record(record)
    if not value["hardware_present"]:
        return {"assertions": [
            {"id": key, "scope": scope, "outcome": "Unknown"}
            for key, scope in ASSERTIONS
        ]}
    checks = {
        "hardware_availability": True,
        "existing_vf_traffic_continuity": value["existing_vf_traffic_continuous"],
        "new_node_vf_allocation": value["new_node_vf_allocated"],
        "new_node_vf_traffic": value["new_node_vf_traffic_observed"],
        "drain_policy_change": value["expected_drain_policy"] == value["observed_drain_policy"],
    }
    return {"assertions": [
        {"id": key, "scope": scope, "outcome": "Passed" if checks[key] else "Failed"}
        for key, scope in ASSERTIONS
    ]}


def diagnostic_summary(record):
    value = validate_record(record)
    return {
        "schema": "sr-iov-readonly-diagnostics-v1",
        "hardware_present": value["hardware_present"],
        "existing_vf_traffic_continuous": value["existing_vf_traffic_continuous"],
        "new_node_vf_allocated": value["new_node_vf_allocated"],
        "new_node_vf_traffic_observed": value["new_node_vf_traffic_observed"],
        "drain_policy_matches": value["expected_drain_policy"] == value["observed_drain_policy"],
    }


def adapter():
    def observe(config, operator, snapshot):
        return observation(load_record(operator, snapshot))
    def diagnose(config, operator, snapshot):
        diagnostic_summary(load_record(operator, snapshot))
        return "Passed"
    def safe_stop(config, operator, snapshot):
        load_record(operator, snapshot)
        return "Not required"
    def cleanup(config, operator, snapshot):
        load_record(operator, snapshot)
        return "Not required"
    return {"observe": observe, "diagnose": diagnose, "safe_stop": safe_stop, "cleanup": cleanup}
