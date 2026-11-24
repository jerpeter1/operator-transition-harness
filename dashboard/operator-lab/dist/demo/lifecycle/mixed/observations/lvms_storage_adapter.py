#!/usr/bin/env python3
"""Read-only storage adapter for LVMS and Local Storage observations."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

SCHEMA = "storage-readonly-observation-v1"
_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
ASSERTIONS = (
    ("volume_identity", "workload"),
    ("volume_data_integrity", "workload"),
    ("volume_node_affinity", "workload"),
    ("new_node_discovery", "platform"),
    ("disk_ownership_disjoint", "platform"),
    ("controlled_restart_comparison", "workload"),
)
_KEYS = {
    "schema", "expected_pv_uid", "observed_pv_uid", "expected_pvc_uid",
    "observed_pvc_uid", "expected_node_affinity", "observed_node_affinity",
    "data_before_sha256", "data_after_sha256", "new_node_discovered",
    "new_node_disk_disjoint_from_existing", "controlled_restart_comparison_recorded",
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
        _fail("storage observation keys mismatch")
    if record["schema"] != SCHEMA:
        _fail("unexpected storage observation schema")
    for key in (
        "expected_pv_uid", "observed_pv_uid", "expected_pvc_uid",
        "observed_pvc_uid", "expected_node_affinity", "observed_node_affinity",
    ):
        if not isinstance(record[key], str) or not record[key]:
            _fail(f"{key} must be a nonempty string")
    for key in ("data_before_sha256", "data_after_sha256"):
        if not isinstance(record[key], str) or not _DIGEST_RE.fullmatch(record[key]):
            _fail(f"{key} must be a lowercase SHA-256 digest")
    for key in (
        "new_node_discovered", "new_node_disk_disjoint_from_existing",
        "controlled_restart_comparison_recorded",
    ):
        if type(record[key]) is not bool:
            _fail(f"{key} must be boolean")
    return record


def load_record(operator: Mapping[str, Any], snapshot: Mapping[str, bytes]):
    matches = []
    for ref in operator["inputs"]:
        raw = snapshot.get(ref["path"])
        if raw is None:
            _fail(f"storage input is missing: {ref['path']}")
        try:
            record = json.loads(raw, object_pairs_hook=_unique_object)
        except (UnicodeError, json.JSONDecodeError) as exc:
            _fail(f"storage input is invalid JSON ({ref['path']}): {exc}")
        if isinstance(record, dict) and record.get("schema") == SCHEMA:
            matches.append(record)
    if len(operator["inputs"]) != 1:
        _fail(f"{operator.get('case_id', 'operator')} must bind exactly one input")
    if len(matches) != 1:
        _fail(f"storage operator must bind exactly one {SCHEMA} input")
    return validate_record(matches[0])


def observation(record):
    value = validate_record(record)
    checks = {
        "volume_identity": value["expected_pv_uid"] == value["observed_pv_uid"]
        and value["expected_pvc_uid"] == value["observed_pvc_uid"],
        "volume_data_integrity": value["data_before_sha256"] == value["data_after_sha256"],
        "volume_node_affinity": value["expected_node_affinity"] == value["observed_node_affinity"],
        "new_node_discovery": value["new_node_discovered"],
        "disk_ownership_disjoint": value["new_node_disk_disjoint_from_existing"],
        "controlled_restart_comparison": value["controlled_restart_comparison_recorded"],
    }
    return {"assertions": [
        {"id": key, "scope": scope, "outcome": "Passed" if checks[key] else "Failed"}
        for key, scope in ASSERTIONS
    ]}


def diagnostic_summary(record):
    value = validate_record(record)
    return {
        "schema": "storage-readonly-diagnostics-v1",
        "pv_identity_matches": value["expected_pv_uid"] == value["observed_pv_uid"],
        "pvc_identity_matches": value["expected_pvc_uid"] == value["observed_pvc_uid"],
        "node_affinity_matches": value["expected_node_affinity"] == value["observed_node_affinity"],
        "data_digest_matches": value["data_before_sha256"] == value["data_after_sha256"],
        "new_node_discovered": value["new_node_discovered"],
        "disk_ownership_disjoint": value["new_node_disk_disjoint_from_existing"],
        "controlled_restart_comparison_recorded": value["controlled_restart_comparison_recorded"],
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
