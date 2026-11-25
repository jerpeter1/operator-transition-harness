#!/usr/bin/env python3
"""Common, offline-first contract for the five-operator transition harness.

The module intentionally has no cloud, SSH, cluster, subprocess, or network side
effects.  It validates an immutable attempt configuration, snapshots referenced
inputs, and drives operator hooks through one shared controller.  A completed
contract run is not authorization for a live run.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import stat
from collections.abc import Mapping as ABCMapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any, Callable, Iterable, Mapping

SCHEMA = "operator-transition-attempt-v1"
RESULT_SCHEMA = "operator-transition-result-v1"
HARNESS = "shared-five-operator-transition"
CONTROLLER_NAME = "shared-operator-controller-v1"
MODES = {"offline", "live"}
OPERATORS = {"gitops", "lvms", "virtualization", "local_storage", "sr_iov"}
HOOK_NAMES = {"observe", "diagnose", "safe_stop", "cleanup"}
ASSERTION_SCOPES = {"workload", "platform"}
ASSERTION_OUTCOMES = {"Passed", "Failed", "Unknown"}
HOOK_OUTCOMES = {"Passed", "Failed", "Not required"}

_RUN_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_ATTEMPT_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*-attempt-[0-9]{3,}\Z")
_CASE_RE = re.compile(r"[A-Z][A-Z0-9]*-[0-9]{2}\Z")
_HOOK_RE = re.compile(r"[a-z][a-z0-9_]*\Z")
_ASSERTION_RE = re.compile(r"[a-z][a-z0-9_]*\Z")
_DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")
_RELATIVE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*\Z")

_TOP_KEYS = {"schema", "mode", "identity", "controller", "operators", "limits", "authorization"}
_IDENTITY_KEYS = {"harness", "run_id", "attempt_id", "controller_revision"}
_CONTROLLER_KEYS = {"name", "source"}
_OPERATOR_KEYS = {"case_id", "operator", "hooks", "source", "inputs", "assertions"}
_HOOK_KEYS = HOOK_NAMES
_LIMIT_KEYS = {
    "deadline_seconds", "operation_timeout_seconds", "safe_stop_reserve_seconds",
    "diagnostic_timeout_seconds",
}
_AUTH_KEYS = {"receipts", "runtime_allowed"}
_REFERENCE_KEYS = {"path", "sha256"}
_OBSERVATION_KEYS = {"assertions"}
_ASSERTION_KEYS = {"id", "scope", "outcome"}

Hook = Callable[[Any, Any, Mapping[str, bytes]], Any]
EvidenceSink = Callable[[dict[str, Any]], None]


def _fail(message: str) -> None:
    raise ValueError(message)


def _require_object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(f"{label} must be an object")
    return value


def _exact_keys(value: dict[str, Any], expected: set[str], label: str) -> None:
    actual = set(value)
    if actual != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        _fail(f"{label} keys mismatch (missing={missing}, extra={extra})")


def _nonempty_string(value: Any, label: str, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(value, str) or not value:
        _fail(f"{label} must be a nonempty string")
    if pattern is not None and pattern.fullmatch(value) is None:
        _fail(f"{label} does not match the required format")
    return value


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or _DIGEST_RE.fullmatch(value) is None:
        _fail(f"{label} must be a lowercase SHA-256 digest")
    return value


def _positive_int(value: Any, label: str) -> int:
    if type(value) is not int or value <= 0:
        _fail(f"{label} must be a positive integer")
    return value


class FrozenMapping(ABCMapping):
    """A recursively immutable JSON object."""

    __slots__ = ("_data", "_hash")

    def __init__(self, value: dict[str, Any]):
        self._data = {key: deepfreeze(item) for key, item in value.items()}
        try:
            self._hash = hash(frozenset(self._data.items()))
        except TypeError as exc:
            raise ValueError("attempt configuration contains unhashable JSON") from exc

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __iter__(self):
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __hash__(self) -> int:
        return self._hash


def deepfreeze(value: Any) -> Any:
    if isinstance(value, dict):
        return FrozenMapping(value)
    if isinstance(value, (list, tuple)):
        return tuple(deepfreeze(item) for item in value)
    if isinstance(value, float) and not math.isfinite(value):
        _fail("attempt configuration contains a non-finite number")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError("attempt configuration contains a non-JSON value")


def unfreeze(value: Any) -> Any:
    if isinstance(value, FrozenMapping):
        return {key: unfreeze(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [unfreeze(item) for item in value]
    return value


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        unfreeze(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _validate_reference(value: Any, label: str) -> tuple[str, str]:
    ref = _require_object(value, label)
    _exact_keys(ref, _REFERENCE_KEYS, label)
    path = _nonempty_string(ref["path"], f"{label} path")
    pure = PurePosixPath(path)
    if pure.is_absolute() or any(part in {"", ".", ".."} for part in pure.parts):
        _fail(f"{label} path escapes the attempt root")
    if _RELATIVE_RE.fullmatch(path) is None:
        _fail(f"{label} path does not match the required format")
    digest = _digest(ref["sha256"], f"{label} SHA-256")
    return path, digest


def _validate_raw(config: Any) -> tuple[tuple[tuple[str, str], ...], dict[str, Any]]:
    raw = _require_object(config, "attempt configuration")
    _exact_keys(raw, _TOP_KEYS, "attempt configuration")
    if raw["schema"] != SCHEMA:
        _fail("unexpected attempt schema")
    if raw["mode"] not in MODES:
        _fail("mode must be offline or live")

    identity = _require_object(raw["identity"], "identity")
    _exact_keys(identity, _IDENTITY_KEYS, "identity")
    if identity["harness"] != HARNESS:
        _fail("identity harness does not match the shared five-operator harness")
    _nonempty_string(identity["run_id"], "run_id", _RUN_RE)
    _nonempty_string(identity["attempt_id"], "attempt_id", _ATTEMPT_RE)
    revision = _digest(identity["controller_revision"], "controller_revision")

    controller = _require_object(raw["controller"], "controller")
    _exact_keys(controller, _CONTROLLER_KEYS, "controller")
    if controller["name"] != CONTROLLER_NAME:
        _fail("controller name does not match the shared controller")
    source_path, source_digest = _validate_reference(controller["source"], "controller source")

    operators = raw["operators"]
    if not isinstance(operators, list) or not operators:
        _fail("operators must be a nonempty array")
    refs: list[tuple[str, str]] = [(source_path, source_digest)]
    case_ids: set[str] = set()
    for index, item in enumerate(operators):
        label = f"operator[{index}]"
        operator = _require_object(item, label)
        _exact_keys(operator, _OPERATOR_KEYS, label)
        case_id = _nonempty_string(operator["case_id"], f"{label} case_id", _CASE_RE)
        if case_id in case_ids:
            _fail(f"duplicate case_id: {case_id}")
        case_ids.add(case_id)
        if operator["operator"] not in OPERATORS:
            _fail(f"{label} operator is not one of the five supported operators")
        adapter_path, adapter_digest = _validate_reference(
            operator["source"], f"{label} adapter source"
        )
        refs.append((adapter_path, adapter_digest))

        hooks = _require_object(operator["hooks"], f"{label} hooks")
        _exact_keys(hooks, _HOOK_KEYS, f"{label} hooks")
        for hook_name, hook in hooks.items():
            _nonempty_string(hook, f"{label} {hook_name} hook", _HOOK_RE)

        inputs = operator["inputs"]
        if not isinstance(inputs, list) or not inputs:
            _fail(f"{label} must bind at least one immutable input")
        for input_index, input_ref in enumerate(inputs):
            path, digest = _validate_reference(
                input_ref, f"{label} input[{input_index}]"
            )
            refs.append((path, digest))

        assertions = operator["assertions"]
        if not isinstance(assertions, list) or not assertions:
            _fail(f"{label} must declare at least one assertion")
        assertion_ids: set[str] = set()
        for assertion_index, assertion_value in enumerate(assertions):
            assertion_label = f"{label} assertion[{assertion_index}]"
            assertion = _require_object(assertion_value, assertion_label)
            _exact_keys(assertion, _ASSERTION_KEYS, assertion_label)
            assertion_id = _nonempty_string(
                assertion["id"], f"{assertion_label} id", _ASSERTION_RE
            )
            if assertion_id in assertion_ids:
                _fail(f"{label} has duplicate assertion id: {assertion_id}")
            assertion_ids.add(assertion_id)
            if assertion["scope"] not in ASSERTION_SCOPES:
                _fail(f"{assertion_label} scope must be workload or platform")
            if assertion["outcome"] not in ASSERTION_OUTCOMES:
                _fail(f"{assertion_label} outcome is invalid")

    limits = _require_object(raw["limits"], "limits")
    _exact_keys(limits, _LIMIT_KEYS, "limits")
    deadline = _positive_int(limits["deadline_seconds"], "deadline_seconds")
    operation_timeout = _positive_int(
        limits["operation_timeout_seconds"], "operation_timeout_seconds"
    )
    safe_stop = _positive_int(
        limits["safe_stop_reserve_seconds"], "safe_stop_reserve_seconds"
    )
    diagnostic_timeout = _positive_int(
        limits["diagnostic_timeout_seconds"], "diagnostic_timeout_seconds"
    )
    if deadline <= operation_timeout + safe_stop + diagnostic_timeout:
        _fail("deadline must exceed operation, safe-stop, and diagnostic reserves")

    authorization = _require_object(raw["authorization"], "authorization")
    _exact_keys(authorization, _AUTH_KEYS, "authorization")
    if type(authorization["runtime_allowed"]) is not bool:
        _fail("runtime_allowed must be boolean")
    receipts = authorization["receipts"]
    if not isinstance(receipts, list):
        _fail("authorization receipts must be an array")
    for receipt_index, receipt in enumerate(receipts):
        path, digest = _validate_reference(
            receipt, f"authorization receipt[{receipt_index}]"
        )
        refs.append((path, digest))
    if raw["mode"] == "live":
        if not authorization["runtime_allowed"] or not receipts:
            _fail("live mode requires explicit authorization receipts and runtime_allowed")
    elif authorization["runtime_allowed"]:
        _fail("offline mode cannot declare runtime_allowed")

    seen: dict[str, str] = {}
    for path, digest in refs:
        previous = seen.get(path)
        if previous is not None and previous != digest:
            _fail(f"the same input path has conflicting digests: {path}")
        seen[path] = digest
    return tuple(refs), raw


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            _fail(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _read_regular_file(path: Path, label: str) -> bytes:
    try:
        metadata = path.lstat()
    except OSError as exc:
        _fail(f"cannot stat {label}: {exc}")
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        _fail(f"{label} must be a regular, non-symlink file")
    try:
        return path.read_bytes()
    except OSError as exc:
        _fail(f"cannot read {label}: {exc}")


@dataclass(frozen=True)
class AttemptConfig:
    """A validated, deeply immutable attempt and its in-memory input snapshot."""

    raw: FrozenMapping
    mode: str
    identity: FrozenMapping
    controller: FrozenMapping
    operators: tuple[FrozenMapping, ...]
    limits: FrozenMapping
    authorization: FrozenMapping
    references: tuple[tuple[str, str], ...]
    snapshot: Mapping[str, bytes]
    digest: str

    @property
    def attempt_id(self) -> str:
        return self.identity["attempt_id"]

    @property
    def controller_revision(self) -> str:
        return self.identity["controller_revision"]

    def validate_snapshot(self) -> None:
        for path, expected in self.references:
            raw = self.snapshot.get(path)
            if raw is None:
                _fail(f"snapshot is missing referenced input: {path}")
            if sha256(raw) != expected:
                _fail(f"snapshot hash mismatch: {path}")
        if set(self.snapshot) != {path for path, _ in self.references}:
            _fail("snapshot contains unreferenced or conflicting inputs")

    def next_attempt(self, attempt_id: str) -> "AttemptConfig":
        _nonempty_string(attempt_id, "next attempt_id", _ATTEMPT_RE)
        if attempt_id == self.attempt_id:
            _fail("a retry must use a new attempt identity")
        raw = unfreeze(self.raw)
        raw["identity"]["attempt_id"] = attempt_id
        references, _ = _validate_raw(raw)
        return AttemptConfig(
            raw=deepfreeze(raw),
            mode=raw["mode"],
            identity=deepfreeze(raw["identity"]),
            controller=deepfreeze(raw["controller"]),
            operators=tuple(deepfreeze(item) for item in raw["operators"]),
            limits=deepfreeze(raw["limits"]),
            authorization=deepfreeze(raw["authorization"]),
            references=references,
            snapshot=self.snapshot,
            digest=sha256(canonical_bytes(raw)),
        )


def load_attempt_config(path: Path | str) -> AttemptConfig:
    """Read one manifest, validate it, and snapshot every referenced input."""
    manifest_path = Path(path)
    manifest_raw = _read_regular_file(manifest_path, "attempt manifest")
    try:
        config = json.loads(manifest_raw, object_pairs_hook=_unique_object)
    except (UnicodeError, json.JSONDecodeError) as exc:
        _fail(f"attempt manifest is not valid JSON: {exc}")
    references, raw = _validate_raw(config)
    root = manifest_path.parent
    snapshot: dict[str, bytes] = {}
    for relative, expected in references:
        candidate = root / relative
        raw_bytes = _read_regular_file(candidate, f"referenced input {relative}")
        if sha256(raw_bytes) != expected:
            _fail(f"referenced input hash mismatch: {relative}")
        snapshot[relative] = raw_bytes
    if raw["identity"]["controller_revision"] != dict(raw["controller"])["source"]["sha256"]:
        _fail("controller_revision does not bind the controller source")
    return AttemptConfig(
        raw=deepfreeze(raw),
        mode=raw["mode"],
        identity=deepfreeze(raw["identity"]),
        controller=deepfreeze(raw["controller"]),
        operators=tuple(deepfreeze(item) for item in raw["operators"]),
        limits=deepfreeze(raw["limits"]),
        authorization=deepfreeze(raw["authorization"]),
        references=references,
        snapshot=MappingProxyType(snapshot),
        digest=sha256(canonical_bytes(raw)),
    )


def _validate_observation(value: Any) -> dict[str, Any]:
    observation = _require_object(value, "observation")
    _exact_keys(observation, _OBSERVATION_KEYS, "observation")
    assertions = observation["assertions"]
    if not isinstance(assertions, list) or not assertions:
        _fail("observation must contain at least one assertion")
    for index, item in enumerate(assertions):
        label = f"observation assertion[{index}]"
        assertion = _require_object(item, label)
        _exact_keys(assertion, _ASSERTION_KEYS, label)
        _nonempty_string(assertion["id"], f"{label} id", _ASSERTION_RE)
        if assertion["scope"] not in ASSERTION_SCOPES:
            _fail(f"{label} scope must be workload or platform")
        if assertion["outcome"] not in ASSERTION_OUTCOMES:
            _fail(f"{label} outcome is invalid")
    return observation


def _hook_outcome(value: Any, label: str) -> str:
    if value not in HOOK_OUTCOMES:
        _fail(f"{label} returned an invalid outcome")
    return value


def _run_one_case(
    config: AttemptConfig,
    operator: FrozenMapping,
    hooks: Mapping[str, Hook],
    evidence_sink: EvidenceSink | None,
) -> dict[str, Any]:
    case_id = operator["case_id"]
    operator_name = operator["operator"]
    evidence_sink and evidence_sink({
        "event": "case_started", "attempt_id": config.attempt_id, "case_id": case_id
    })
    observation_error: str | None = None
    observation: dict[str, Any] | None = None
    try:
        observation = _validate_observation(
            hooks["observe"](config, operator, config.snapshot)
        )
        declared = [
            (item["id"], item["scope"]) for item in operator["assertions"]
        ]
        observed = [
            (item["id"], item["scope"]) for item in observation["assertions"]
        ]
        if observed != declared:
            missing = [item for item in declared if item not in observed]
            extra = [item for item in observed if item not in declared]
            raise ValueError(
                f"observation assertion bindings mismatch (missing={missing}, extra={extra})"
            )
    except Exception as exc:
        observation = None
        observation_error = f"observation failed: {exc}"

    platform_failed = observation is None
    workload_failed = False
    unknown_evidence = observation is None
    platform_seen = observation is None
    platform_all_passed = observation is not None
    final_assertions: list[dict[str, str]] = []
    if observation is not None:
        for assertion in observation["assertions"]:
            outcome = assertion["outcome"]
            if assertion["scope"] == "platform":
                platform_seen = True
                if outcome != "Passed":
                    platform_all_passed = False
                if outcome == "Failed":
                    platform_failed = True
            elif outcome == "Failed":
                workload_failed = True
            if platform_failed and outcome != "Failed":
                outcome = "Blocked"
            if outcome == "Unknown":
                unknown_evidence = True
            final_assertions.append({
                "id": assertion["id"], "scope": assertion["scope"], "outcome": outcome
            })

    if workload_failed:
        verdict = "Failed"
    elif platform_failed or unknown_evidence:
        verdict = "Blocked"
    else:
        verdict = "Passed"
    platform_condition = (
        "Failed" if platform_failed
        else "Passed" if platform_seen and platform_all_passed
        else "Not checked"
    )

    diagnostics_outcome = "Not required"
    if verdict != "Passed":
        try:
            diagnostics_outcome = _hook_outcome(
                hooks["diagnose"](config, operator, config.snapshot),
                "diagnostics hook",
            )
        except Exception:
            diagnostics_outcome = "Failed"

    try:
        safe_stop_outcome = _hook_outcome(
            hooks["safe_stop"](config, operator, config.snapshot), "safe-stop hook"
        )
    except Exception:
        safe_stop_outcome = "Failed"

    cleanup_outcome = "Not attempted"
    if safe_stop_outcome in {"Passed", "Not required"}:
        try:
            cleanup_outcome = _hook_outcome(
                hooks["cleanup"](config, operator, config.snapshot), "cleanup hook"
            )
        except Exception:
            cleanup_outcome = "Failed"

    # Safe-stop or cleanup failure is never a silent pass: a case that
    # otherwise looked Passed/Blocked but failed to stop or clean up must
    # be reported as Failed so overall and evidence cannot hide it.
    if verdict in {"Passed", "Blocked"} and (safe_stop_outcome == "Failed" or cleanup_outcome == "Failed"):
        verdict = "Failed"
        workload_failed = True

    evidence_completeness = (
        "Unknown" if unknown_evidence or diagnostics_outcome == "Failed" else "Complete"
    )
    result = {
        "case_id": case_id,
        "operator": operator_name,
        "verdict": verdict,
        "platform_condition": platform_condition,
        "evidence_completeness": evidence_completeness,
        "diagnostics_outcome": diagnostics_outcome,
        "safe_stop_outcome": safe_stop_outcome,
        "cleanup_outcome": cleanup_outcome,
        "assertions": final_assertions,
    }
    if observation_error is not None:
        result["reason"] = observation_error
    evidence_sink and evidence_sink({
        "event": "case_finished", "attempt_id": config.attempt_id,
        "case_id": case_id, "verdict": verdict,
    })
    return result


def run_attempt(
    config: AttemptConfig,
    hook_sets: Mapping[str, Mapping[str, Hook]],
    evidence_sink: EvidenceSink | None = None,
) -> dict[str, Any]:
    """Drive one shared controller over the selected operator hooks.

    An operator without a complete four-hook adapter is reported as Not run;
    it is never silently omitted.  Existing workload failures remain Failed
    even when a later platform failure blocks subsequent assertions.
    """
    if not isinstance(hook_sets, dict):
        _fail("hook_sets must be an object")
    config.validate_snapshot()
    evidence_sink and evidence_sink({
        "event": "attempt_started", "attempt_id": config.attempt_id,
        "controller_revision": config.controller_revision,
    })
    cases: list[dict[str, Any]] = []
    for operator in config.operators:
        name = operator["operator"]
        hooks = hook_sets.get(name, {})
        complete = isinstance(hooks, dict) and set(hooks) == HOOK_NAMES
        if not complete:
            cases.append({
                "case_id": operator["case_id"],
                "operator": name,
                "verdict": "Not run",
                "platform_condition": "Not checked",
                "evidence_completeness": "Unknown",
                "diagnostics_outcome": "Not attempted",
                "safe_stop_outcome": "Not attempted",
                "cleanup_outcome": "Not attempted",
                "assertions": [],
                "reason": "operator adapter is incomplete",
            })
            continue
        cases.append(_run_one_case(config, operator, hooks, evidence_sink))

    counts = {outcome: 0 for outcome in ("Passed", "Failed", "Blocked", "Not run")}
    cleanup_failed = 0
    safe_stop_failed = 0
    for case in cases:
        counts[case["verdict"]] += 1
        if case["cleanup_outcome"] == "Failed":
            cleanup_failed += 1
        if case["safe_stop_outcome"] == "Failed":
            safe_stop_failed += 1
    if counts["Failed"] or cleanup_failed or safe_stop_failed:
        overall = "Failed"
    elif counts["Blocked"]:
        overall = "Blocked"
    elif counts["Not run"]:
        overall = "Not run"
    elif counts["Passed"]:
        overall = "Passed"
    else:
        overall = "Not run"
    result = {
        "schema": RESULT_SCHEMA,
        "attempt_id": config.attempt_id,
        "controller_revision": config.controller_revision,
        "attempt_digest": config.digest,
        "cases": cases,
        "overall": overall,
        "summary": {**counts, "cleanup_failed": cleanup_failed, "safe_stop_failed": safe_stop_failed},
    }
    evidence_sink and evidence_sink({
        "event": "attempt_finished", "attempt_id": config.attempt_id,
        "overall": overall,
    })
    return result
