#!/usr/bin/env python3
"""Deterministic JUnit and run-manifest reporting for shared operator attempts."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any, Mapping
import xml.etree.ElementTree as ET

RESULT_SCHEMA = "operator-transition-result-v1"
MANIFEST_SCHEMA = "operator-transition-run-manifest-v1"
_RESULT_KEYS = {
    "schema", "attempt_id", "controller_revision", "attempt_digest",
    "cases", "overall", "summary",
}
_CASE_KEYS = {
    "case_id", "operator", "verdict", "platform_condition",
    "evidence_completeness", "diagnostics_outcome", "safe_stop_outcome",
    "cleanup_outcome", "assertions",
}
_VERDICTS = {"Passed", "Failed", "Blocked", "Not run"}
_PLATFORM = {"Passed", "Failed", "Not checked"}
_EVIDENCE = {"Complete", "Unknown", "Incomplete"}
_HOOK_OUTCOMES = {"Passed", "Failed", "Not required", "Not attempted"}
_ASSERTION_OUTCOMES = {"Passed", "Failed", "Blocked", "Unknown"}
_ATTEMPT_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*-attempt-[0-9]{3,}\Z")
_CASE_RE = re.compile(r"[A-Z][A-Z0-9]*-[0-9]{2}\Z")
_OPERATOR_RE = re.compile(r"[a-z][a-z0-9_]*\Z")
_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
_PATH_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*\Z")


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


def _string(value: Any, label: str, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(value, str) or not value:
        _fail(f"{label} must be a nonempty string")
    if pattern is not None and pattern.fullmatch(value) is None:
        _fail(f"{label} does not match the required format")
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or _DIGEST_RE.fullmatch(value) is None:
        _fail(f"{label} must be a lowercase SHA-256 digest")
    return value


def _artifact(value: Any, label: str) -> dict[str, str]:
    artifact = _object(value, label)
    _exact_keys(artifact, {"path", "sha256"}, label)
    path = _string(artifact["path"], f"{label} path", _PATH_RE)
    pure = PurePosixPath(path)
    if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        _fail(f"{label} path escapes the report directory")
    _digest(artifact["sha256"], f"{label} SHA-256")
    return artifact


def validate_result(result: Any) -> dict[str, Any]:
    """Validate the exact shared-controller result envelope."""
    value = _object(result, "result")
    _exact_keys(value, _RESULT_KEYS, "result")
    if value["schema"] != RESULT_SCHEMA:
        _fail("unexpected result schema")
    _string(value["attempt_id"], "attempt_id", _ATTEMPT_RE)
    _digest(value["controller_revision"], "controller_revision")
    _digest(value["attempt_digest"], "attempt_digest")
    cases = value["cases"]
    if not isinstance(cases, list) or not cases:
        _fail("result cases must be a nonempty array")
    counts = {outcome: 0 for outcome in _VERDICTS}
    cleanup_failed = 0
    case_ids: set[str] = set()
    for index, item in enumerate(cases):
        label = f"case[{index}]"
        case = _object(item, label)
        expected = _CASE_KEYS | ({"reason"} if "reason" in case else set())
        _exact_keys(case, expected, label)
        case_id = _string(case["case_id"], f"{label} case_id", _CASE_RE)
        if case_id in case_ids:
            _fail(f"duplicate case_id: {case_id}")
        case_ids.add(case_id)
        _string(case["operator"], f"{label} operator", _OPERATOR_RE)
        if case["verdict"] not in _VERDICTS:
            _fail(f"{label} verdict is invalid")
        if case["platform_condition"] not in _PLATFORM:
            _fail(f"{label} platform_condition is invalid")
        if case["evidence_completeness"] not in _EVIDENCE:
            _fail(f"{label} evidence_completeness is invalid")
        for key in ("diagnostics_outcome", "safe_stop_outcome", "cleanup_outcome"):
            if case[key] not in _HOOK_OUTCOMES:
                _fail(f"{label} {key} is invalid")
        if "reason" in case and not isinstance(case["reason"], str):
            _fail(f"{label} reason must be a string")
        assertions = case["assertions"]
        if not isinstance(assertions, list):
            _fail(f"{label} assertions must be an array")
        assertion_ids: set[str] = set()
        for assertion_index, assertion_item in enumerate(assertions):
            assertion_label = f"{label} assertion[{assertion_index}]"
            assertion = _object(assertion_item, assertion_label)
            _exact_keys(assertion, {"id", "scope", "outcome"}, assertion_label)
            assertion_id = _string(assertion["id"], f"{assertion_label} id")
            if assertion_id in assertion_ids:
                _fail(f"{label} has duplicate assertion id: {assertion_id}")
            assertion_ids.add(assertion_id)
            if assertion["scope"] not in {"workload", "platform"}:
                _fail(f"{assertion_label} scope is invalid")
            if assertion["outcome"] not in _ASSERTION_OUTCOMES:
                _fail(f"{assertion_label} outcome is invalid")
        counts[case["verdict"]] += 1
        if case["cleanup_outcome"] == "Failed":
            cleanup_failed += 1

    summary = _object(value["summary"], "summary")
    # Accept both legacy (cleanup_failed only) and hardened (with safe_stop_failed) manifests.
    allowed_keys = {*counts, "cleanup_failed", "safe_stop_failed"}
    if set(summary) not in ({*counts, "cleanup_failed"}, allowed_keys):
        _exact_keys(summary, {*counts, "cleanup_failed"}, "summary")
    for outcome, count in counts.items():
        if type(summary[outcome]) is not int or summary[outcome] != count:
            _fail(f"summary {outcome} does not match the cases")
    if type(summary["cleanup_failed"]) is not int or summary["cleanup_failed"] != cleanup_failed:
        _fail("summary cleanup_failed does not match the cases")
    # safe_stop_failed is optional for backward compat but must match if present
    if "safe_stop_failed" in summary:
        safe_stop_failed = sum(1 for case in cases if case["safe_stop_outcome"] == "Failed")
        if type(summary["safe_stop_failed"]) is not int or summary["safe_stop_failed"] != safe_stop_failed:
            _fail("summary safe_stop_failed does not match the cases")
        # overall must also reflect safe_stop failures
        if safe_stop_failed and value["overall"] != "Failed":
            _fail("overall verdict does not match the cases")

    safe_stop_failed = sum(1 for case in cases if case["safe_stop_outcome"] == "Failed")
    if cleanup_failed or safe_stop_failed or counts["Failed"]:
        expected_overall = "Failed"
    elif counts["Blocked"]:
        expected_overall = "Blocked"
    elif counts["Not run"]:
        expected_overall = "Not run"
    else:
        expected_overall = "Passed"
    if value["overall"] != expected_overall:
        _fail("overall verdict does not match the cases")
    return value


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def result_sha256(result: Mapping[str, Any]) -> str:
    validated = validate_result(dict(result))
    return hashlib.sha256(canonical_bytes(validated)).hexdigest()


def _failure_text(case: Mapping[str, Any]) -> str:
    failed = [item["id"] for item in case["assertions"] if item["outcome"] == "Failed"]
    parts = [f"failed_assertions={failed}"]
    if case.get("safe_stop_outcome") == "Failed":
        parts.append("safe_stop_failed=True")
    if case.get("cleanup_outcome") == "Failed":
        parts.append("cleanup_failed=True")
    if "reason" in case:
        parts.append(f"reason={case['reason']}")
    return "\n".join(parts)


def junit_xml(result: Mapping[str, Any]) -> bytes:
    """Render one deterministic JUnit testsuite with one testcase per case."""
    validated = validate_result(dict(result))
    cases = validated["cases"]
    failures = sum(case["verdict"] == "Failed" for case in cases)
    skipped = sum(case["verdict"] in {"Blocked", "Not run"} for case in cases)
    suite = ET.Element(
        "testsuite",
        {
            "name": f"operator-transition-{validated['attempt_id']}",
            "tests": str(len(cases)),
            "failures": str(failures),
            "skipped": str(skipped),
            "errors": "0",
        },
    )
    for case in cases:
        testcase = ET.SubElement(
            suite,
            "testcase",
            {
                "classname": f"operator.{case['operator']}",
                "name": case["case_id"],
            },
        )
        properties = ET.SubElement(testcase, "properties")
        for name in (
            "verdict", "platform_condition", "evidence_completeness",
            "diagnostics_outcome", "safe_stop_outcome", "cleanup_outcome",
        ):
            ET.SubElement(properties, "property", {"name": name, "value": case[name]})
        for assertion in case["assertions"]:
            ET.SubElement(
                properties,
                "property",
                {"name": f"assertion.{assertion['id']}", "value": assertion["outcome"]},
            )
        if case["verdict"] == "Failed":
            ET.SubElement(
                testcase,
                "failure",
                {"message": "workload assertion failed", "type": "AssertionFailure"},
            ).text = _failure_text(case)
        elif case["verdict"] in {"Blocked", "Not run"}:
            ET.SubElement(
                testcase,
                "skipped",
                {"message": case["verdict"], "type": case["verdict"].replace(" ", "")},
            ).text = case.get("reason", "")
    ET.indent(suite, space="  ")
    return ET.tostring(suite, encoding="utf-8", xml_declaration=True)


def run_manifest(
    result: Mapping[str, Any],
    artifacts: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Build a deterministic manifest binding the result and report artifacts."""
    validated = validate_result(dict(result))
    if not isinstance(artifacts, dict) or not artifacts:
        _fail("artifacts must be a nonempty object")
    bound: dict[str, dict[str, str]] = {}
    for role, artifact in artifacts.items():
        if not isinstance(role, str) or not role:
            _fail("artifact role must be a nonempty string")
        if role in bound:
            _fail(f"duplicate artifact role: {role}")
        bound[role] = _artifact(artifact, f"artifact {role}")
    if not {"result", "junit"} <= set(bound):
        _fail("artifacts must include result and junit")
    return {
        "schema": MANIFEST_SCHEMA,
        "attempt_id": validated["attempt_id"],
        "controller_revision": validated["controller_revision"],
        "attempt_digest": validated["attempt_digest"],
        "result_sha256": result_sha256(validated),
        "overall": validated["overall"],
        "summary": validated["summary"],
        "cases": [
            {
                "case_id": case["case_id"],
                "operator": case["operator"],
                "verdict": case["verdict"],
                "platform_condition": case["platform_condition"],
                "evidence_completeness": case["evidence_completeness"],
                "diagnostics_outcome": case["diagnostics_outcome"],
                "safe_stop_outcome": case["safe_stop_outcome"],
                "cleanup_outcome": case["cleanup_outcome"],
            }
            for case in validated["cases"]
        ],
        "artifacts": bound,
    }


def _write_new(path: Path, raw: bytes) -> None:
    if path.exists():
        _fail(f"report output already exists: {path.name}")
    temporary = path.with_name(path.name + ".tmp")
    if temporary.exists():
        _fail(f"temporary report output already exists: {temporary.name}")
    temporary.write_bytes(raw)
    temporary.replace(path)


def write_reports(
    result: Mapping[str, Any],
    output_dir: Path | str,
    *,
    attempt_manifest: bytes | None = None,
    extra_artifacts: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Write reports and bind optional attempt/input artifacts to the manifest."""
    validated = validate_result(dict(result))
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        _fail("report output directory must be empty")

    result_raw = json.dumps(validated, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    junit_raw = junit_xml(validated)
    artifacts = {
        "result": {"path": "result.json", "sha256": hashlib.sha256(result_raw).hexdigest()},
        "junit": {"path": "junit.xml", "sha256": hashlib.sha256(junit_raw).hexdigest()},
    }
    _write_new(directory / "result.json", result_raw)
    _write_new(directory / "junit.xml", junit_raw)
    if attempt_manifest is not None:
        _write_new(directory / "attempt.json", attempt_manifest)
        artifacts["attempt"] = {
            "path": "attempt.json",
            "sha256": hashlib.sha256(attempt_manifest).hexdigest(),
        }
    paths = {"result.json", "junit.xml"}
    for role, artifact in sorted((extra_artifacts or {}).items()):
        if not isinstance(role, str) or not role:
            _fail("extra artifact role must be a nonempty string")
        value = _object(artifact, f"extra artifact {role}")
        _exact_keys(value, {"path", "bytes"}, f"extra artifact {role}")
        path = _string(value["path"], f"extra artifact {role} path", _PATH_RE)
        pure = PurePosixPath(path)
        if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
            _fail(f"extra artifact {role} path escapes the report directory")
        if path in paths:
            _fail(f"duplicate report artifact path: {path}")
        if not isinstance(value["bytes"], bytes):
            _fail(f"extra artifact {role} bytes must be bytes")
        paths.add(path)
        _write_new(directory / path, value["bytes"])
        artifacts[role] = {
            "path": path,
            "sha256": hashlib.sha256(value["bytes"]).hexdigest(),
        }
    manifest = run_manifest(validated, artifacts)
    manifest_raw = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    _write_new(directory / "run-manifest.json", manifest_raw)
    return manifest
