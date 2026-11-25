#!/usr/bin/env python3
"""Read-only GitOps adapter for the shared transition controller.

Evaluates recorded ArgoCD/Application observation snapshots.  It performs no
cloud, SSH, Kubernetes, libvirt, subprocess, or cluster operation.  A passing
offline evaluation is not a live GitOps qualification and never implies that
the cluster is healthy.

The adapter covers three assertions that mirror the existing offline smoke
contract but are derived from real cluster state: workload_before (app
synced/healthy before transition), platform_condition (ArgoCD available and at
pinned revision), and workload_after (app remains synced/healthy after
transition).  Missing or Unknown fields never become Passed.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

SCHEMA = "gitops-readonly-observation-v1"
_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
_REVISION_RE = re.compile(r"[A-Za-z0-9._/-]+\Z")

ASSERTIONS = (
    ("workload_before", "workload"),
    ("platform_condition", "platform"),
    ("workload_after", "workload"),
)

_KEYS = {
    "schema", "expected_revision", "observed_revision",
    "workload_before_sync", "workload_before_health",
    "platform_available", "platform_revision_matches",
    "workload_after_sync", "workload_after_health",
    "observed_revision_digest",
}

_SYNC_VALUES = {"Synced", "OutOfSync", "Unknown"}
_HEALTH_VALUES = {"Healthy", "Degraded", "Progressing", "Suspended", "Missing", "Unknown"}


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
        _fail(f"GitOps observation keys mismatch (expected={sorted(_KEYS)}, got={sorted(record.keys()) if isinstance(record, dict) else 'non-object'})")
    if record["schema"] != SCHEMA:
        _fail("unexpected GitOps observation schema")
    for key in ("expected_revision", "observed_revision"):
        if not isinstance(record[key], str) or not record[key] or _REVISION_RE.fullmatch(record[key]) is None:
            _fail(f"{key} must be a nonempty revision string")
    for key in ("workload_before_sync", "workload_after_sync"):
        if record[key] not in _SYNC_VALUES:
            _fail(f"{key} must be one of {sorted(_SYNC_VALUES)}")
    for key in ("workload_before_health", "workload_after_health"):
        if record[key] not in _HEALTH_VALUES:
            _fail(f"{key} must be one of {sorted(_HEALTH_VALUES)}")
    for key in ("platform_available", "platform_revision_matches"):
        if type(record[key]) is not bool:
            _fail(f"{key} must be boolean")
    _digest = record["observed_revision_digest"]
    if not isinstance(_digest, str) or _DIGEST_RE.fullmatch(_digest) is None:
        _fail("observed_revision_digest must be a lowercase SHA-256 digest")
    return record


def load_record(operator: Mapping[str, Any], snapshot: Mapping[str, bytes]) -> dict[str, Any]:
    matches = []
    for ref in operator["inputs"]:
        raw = snapshot.get(ref["path"])
        if raw is None:
            _fail(f"GitOps input is missing from the snapshot: {ref['path']}")
        try:
            record = json.loads(raw, object_pairs_hook=_unique_object)
        except (UnicodeError, json.JSONDecodeError) as exc:
            _fail(f"GitOps input is not valid JSON ({ref['path']}): {exc}")
        if isinstance(record, dict) and record.get("schema") == SCHEMA:
            matches.append(record)
    if len(operator["inputs"]) != 1:
        _fail(f"{operator.get('case_id', 'operator')} must bind exactly one input")
    if len(matches) != 1:
        _fail(f"GitOps operator must bind exactly one {SCHEMA} input")
    return validate_record(matches[0])


def observation(record: dict[str, Any]) -> dict[str, Any]:
    value = validate_record(record)
    checks = {
        "workload_before": value["workload_before_sync"] == "Synced" and value["workload_before_health"] == "Healthy",
        "platform_condition": value["platform_available"] and value["platform_revision_matches"] and value["expected_revision"] == value["observed_revision"],
        "workload_after": value["workload_after_sync"] == "Synced" and value["workload_after_health"] == "Healthy",
    }
    return {
        "assertions": [
            {"id": key, "scope": scope, "outcome": "Passed" if checks[key] else "Failed"}
            for key, scope in ASSERTIONS
        ]
    }


def diagnostic_summary(record: dict[str, Any]) -> dict[str, Any]:
    value = validate_record(record)
    return {
        "schema": "gitops-readonly-diagnostics-v1",
        "expected_revision": value["expected_revision"],
        "observed_revision": value["observed_revision"],
        "revision_matches": value["expected_revision"] == value["observed_revision"],
        "workload_before": {"sync": value["workload_before_sync"], "health": value["workload_before_health"]},
        "platform": {"available": value["platform_available"], "revision_matches": value["platform_revision_matches"]},
        "workload_after": {"sync": value["workload_after_sync"], "health": value["workload_after_health"]},
    }


def adapter() -> dict[str, Any]:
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

    return {"observe": observe, "diagnose": diagnose, "safe_stop": safe_stop, "cleanup": cleanup}
