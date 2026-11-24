#!/usr/bin/env python3
"""Synthetic GitOps failure adapter used only by the offline shared smoke run."""

from __future__ import annotations

import json
from typing import Any, Mapping

SCHEMA = "gitops-offline-smoke-failure-v1"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def failure_record(
    operator: Mapping[str, Any], snapshot: Mapping[str, bytes]
) -> dict[str, str]:
    matches: list[dict[str, str]] = []
    for reference in operator["inputs"]:
        raw = snapshot.get(reference["path"])
        if raw is None:
            raise ValueError(f"GitOps smoke input is missing: {reference['path']}")
        try:
            record = json.loads(raw, object_pairs_hook=_unique_object)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"GitOps smoke input is not valid JSON ({reference['path']}): {exc}")
        if record.get("schema") == SCHEMA:
            matches.append(record)
    if len(operator["inputs"]) != 1:
        raise ValueError("GitOps smoke operator must bind exactly one input")
    if len(matches) != 1:
        raise ValueError("GitOps smoke operator must bind exactly one failure fixture")
    record = matches[0]
    expected = {"schema", "workload_before", "platform_condition", "workload_after"}
    if set(record) != expected:
        raise ValueError("GitOps smoke failure fixture has an invalid schema")
    for key in expected - {"schema"}:
        if record[key] not in {"Passed", "Failed", "Unknown"}:
            raise ValueError(f"GitOps smoke assertion {key} is invalid")
    return record


def adapter() -> dict[str, Any]:
    """Return the intentionally synthetic four-hook failure adapter."""
    def observe(config: Any, operator: Mapping[str, Any], snapshot: Mapping[str, bytes]):
        record = failure_record(operator, snapshot)
        return {"assertions": [
            {"id": "workload_before", "scope": "workload", "outcome": record["workload_before"]},
            {"id": "platform_condition", "scope": "platform", "outcome": record["platform_condition"]},
            {"id": "workload_after", "scope": "workload", "outcome": record["workload_after"]},
        ]}

    def diagnose(config: Any, operator: Mapping[str, Any], snapshot: Mapping[str, bytes]):
        failure_record(operator, snapshot)
        return "Passed"

    def safe_stop(config: Any, operator: Mapping[str, Any], snapshot: Mapping[str, bytes]):
        failure_record(operator, snapshot)
        return "Not required"

    def cleanup(config: Any, operator: Mapping[str, Any], snapshot: Mapping[str, bytes]):
        failure_record(operator, snapshot)
        return "Not required"

    return {
        "observe": observe,
        "diagnose": diagnose,
        "safe_stop": safe_stop,
        "cleanup": cleanup,
    }
