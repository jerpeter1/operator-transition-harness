"""Pure validation helpers for predeclared GitOps HTTP observation runs.

The manifest is deliberately small and immutable by convention.  Its canonical
SHA-256 is computed over sorted, compact JSON and is carried by the launch
receipt; the digest is not embedded in the manifest itself.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


_KEYS = {
    "schema_version", "run", "remote_root", "storage_root",
    "duration_seconds", "interval_seconds", "timeout_seconds",
    "max_in_flight", "baseline_seconds", "node_admission_reserve_seconds",
    "topology_pipeline_reserve_seconds", "topology_confirmation_reserve_seconds",
    "convergence_seconds", "post_observation_reserve_seconds",
}
_RUN_RE = re.compile(r"gitops-full-[0-9]{8}(?:-[a-z0-9]+)?\Z")
_HISTORICAL_RUN = "gitops-full-20261112"
_HISTORICAL_REMOTE = "/home/ec2-user/gitops-full-gobase-20261112"
_FIXED = {
    "schema_version": 1,
    "interval_seconds": 1,
    "timeout_seconds": 5,
    "max_in_flight": 6,
    "baseline_seconds": 600,
    "node_admission_reserve_seconds": 3600,
    "topology_pipeline_reserve_seconds": 2400,
    "topology_confirmation_reserve_seconds": 1900,
    "convergence_seconds": 1800,
    "post_observation_reserve_seconds": 1200,
}


def _fail(message: str) -> None:
    raise ValueError(message)


def _paths(run: str) -> tuple[str, str]:
    remote = _HISTORICAL_REMOTE if run == _HISTORICAL_RUN else "/home/ec2-user/" + run
    storage = "/var/lib/libvirt/images/" + run
    return remote, storage


def make_protocol(run: str, duration_seconds: int) -> dict[str, Any]:
    """Create a supported protocol declaration for a new, isolated run."""
    if not isinstance(run, str) or not _RUN_RE.fullmatch(run):
        _fail("run must match gitops-full-YYYYMMDD with an optional lowercase suffix")
    if type(duration_seconds) is not int or duration_seconds not in (7200, 10800):
        _fail("duration_seconds must be exactly 7200 or 10800")
    if run == _HISTORICAL_RUN and duration_seconds != 7200:
        _fail("the historical run identity is reserved for its original 7200-second protocol")
    remote_root, storage_root = _paths(run)
    return {
        "schema_version": 1,
        "run": run,
        "remote_root": remote_root,
        "storage_root": storage_root,
        "duration_seconds": duration_seconds,
        "interval_seconds": 1,
        "timeout_seconds": 5,
        "max_in_flight": 6,
        "baseline_seconds": 600,
        "node_admission_reserve_seconds": 3600,
        "topology_pipeline_reserve_seconds": 2400,
        "topology_confirmation_reserve_seconds": 1900,
        "convergence_seconds": 1800,
        "post_observation_reserve_seconds": 1200,
    }


def validate_protocol(protocol: dict[str, Any]) -> dict[str, Any]:
    """Validate exact schema and run/path binding, returning a detached copy."""
    if not isinstance(protocol, dict):
        _fail("protocol must be a JSON object")
    if set(protocol) != _KEYS:
        missing, extra = sorted(_KEYS - set(protocol)), sorted(set(protocol) - _KEYS)
        _fail(f"protocol keys mismatch (missing={missing}, extra={extra})")
    for key in set(_FIXED) | {"duration_seconds"}:
        if type(protocol[key]) is not int:
            _fail(f"{key} must be an integer, not a boolean or other numeric type")
    if protocol["duration_seconds"] not in (7200, 10800):
        _fail("duration_seconds must be exactly 7200 or 10800")
    for key, expected in _FIXED.items():
        if protocol[key] != expected:
            _fail(f"{key} must equal {expected}")
    run = protocol["run"]
    if not isinstance(run, str) or not _RUN_RE.fullmatch(run):
        _fail("run does not match the supported run identity format")
    if run == _HISTORICAL_RUN and protocol["duration_seconds"] != 7200:
        _fail("the historical run identity cannot be reused for a 10800-second protocol")
    expected_remote, expected_storage = _paths(run)
    if protocol["remote_root"] != expected_remote:
        _fail("remote_root does not match the declared run identity")
    if protocol["storage_root"] != expected_storage:
        _fail("storage_root does not match the declared run identity")
    if not isinstance(protocol["remote_root"], str) or not isinstance(protocol["storage_root"], str):
        _fail("run paths must be strings")
    return dict(protocol)


def protocol_sha256(protocol: dict[str, Any]) -> str:
    """Return the canonical digest for a validated declaration."""
    validated = validate_protocol(protocol)
    encoded = json.dumps(validated, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            _fail(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def load_protocol(path: os.PathLike[str] | str) -> dict[str, Any]:
    """Read and validate one regular, non-symlink, mode-0600 JSON manifest."""
    manifest_path = Path(path)
    try:
        metadata = manifest_path.lstat()
    except OSError as exc:
        _fail(f"cannot stat protocol file: {exc}")
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        _fail("protocol path must be a regular, non-symlink file")
    if stat.S_IMODE(metadata.st_mode) != 0o600:
        _fail("protocol file mode must be 0600")
    try:
        with manifest_path.open("r", encoding="utf-8") as stream:
            value = json.load(stream, object_pairs_hook=_unique_object)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        _fail(f"cannot read protocol JSON: {exc}")
    return validate_protocol(value)


def _aware_datetime(value: datetime | str, label: str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        except ValueError as exc:
            _fail(f"{label} must be an ISO-8601 aware timestamp: {exc}")
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        _fail(f"{label} must be timezone-aware")
    return value.astimezone(timezone.utc)


def natural_end(protocol: dict[str, Any], started_utc: datetime | str) -> datetime:
    """Return the protocol's exact natural end as a UTC-aware datetime."""
    validated = validate_protocol(protocol)
    start = _aware_datetime(started_utc, "started_utc")
    return start + timedelta(seconds=validated["duration_seconds"])


def validate_header(protocol: dict[str, Any], header: dict[str, Any], *, declared_sha256: str) -> None:
    """Require the fixed-cadence probe start row to match the declaration."""
    validated = validate_protocol(protocol)
    if not isinstance(header, dict):
        _fail("probe header must be an object")
    if header.get("type") != "start" or header.get("model") != "fixed-cadence-bounded":
        _fail("probe header must declare a fixed-cadence-bounded start")
    for key in ("duration_seconds", "interval_seconds", "timeout_seconds"):
        value = header.get(key)
        if (type(value) not in (int, float) or not math.isfinite(value)
                or value != validated[key]):
            _fail(f"probe header {key} does not match the protocol")
    value = header.get("max_in_flight")
    if type(value) is not int or value != validated["max_in_flight"]:
        _fail("probe header max_in_flight does not match the protocol")
    _aware_datetime(header.get("started_utc"), "header started_utc")
    expected = protocol_sha256(validated)
    if not isinstance(declared_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", declared_sha256):
        _fail("declared_sha256 must be a lowercase SHA-256 digest")
    if declared_sha256 != expected:
        _fail("declared_sha256 does not match the protocol")


def validate_process_argv(protocol: dict[str, Any], argv: list[str] | tuple[str, ...]) -> None:
    """Require exactly one correctly valued instance of each probe budget flag."""
    validated = validate_protocol(protocol)
    if not isinstance(argv, (list, tuple)) or any(not isinstance(arg, str) for arg in argv):
        _fail("argv must be a sequence of strings")
    expected = {
        "--duration": validated["duration_seconds"],
        "--interval": validated["interval_seconds"],
        "--timeout": validated["timeout_seconds"],
        "--max-in-flight": validated["max_in_flight"],
    }
    found: dict[str, list[str]] = {key: [] for key in expected}
    i = 0
    while i < len(argv):
        token = argv[i]
        matched = next((flag for flag in expected if token == flag or token.startswith(flag + "=")), None)
        if matched is not None:
            if token == matched:
                if i + 1 >= len(argv):
                    _fail(f"{matched} is missing its value")
                found[matched].append(argv[i + 1])
                i += 2
                continue
            found[matched].append(token[len(matched) + 1:])
        i += 1
    for flag, expected_value in expected.items():
        if len(found[flag]) != 1:
            _fail(f"argv must contain exactly one {flag}")
        value = found[flag][0]
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            _fail(f"argv {flag} value is invalid")
        if not math.isfinite(numeric) or numeric != expected_value:
            _fail(f"argv {flag} does not match the protocol")


def validate_launch_budget(
    protocol: dict[str, Any], *, proposed_start_utc: datetime | str,
    parking_start_utc: datetime | str,
) -> None:
    """Require natural observation end plus its reserve to fit before parking."""
    validated = validate_protocol(protocol)
    end = natural_end(validated, proposed_start_utc)
    parking = _aware_datetime(parking_start_utc, "parking_start_utc")
    required_end = end + timedelta(seconds=validated["post_observation_reserve_seconds"])
    if required_end > parking:
        _fail("natural observation end plus post-observation reserve exceeds parking start")


def validate_first_mutation_budget(
    protocol: dict[str, Any], *, original_start_utc: datetime | str,
    baseline_start_utc: datetime | str, parking_start_utc: datetime | str,
    now_utc: datetime | str,
) -> dict[str, Any]:
    """Use the running observation's original clock, preserving serial cutoffs.

    Mutation does not launch another observation. The first node must still
    qualify before the existing end-minus-node-reserve-minus-120s health cutoff.
    """
    validated = validate_protocol(protocol)
    started = _aware_datetime(original_start_utc, "original HTTP start")
    baseline = _aware_datetime(baseline_start_utc, "first-600 HTTP start")
    parking = _aware_datetime(parking_start_utc, "parking start")
    now = _aware_datetime(now_utc, "first mutation budget check")
    if started != baseline:
        _fail("original header and accepted first-600 start differ")
    validate_launch_budget(validated, proposed_start_utc=started, parking_start_utc=parking)
    end = natural_end(validated, started)
    health_cutoff = end - timedelta(seconds=validated["node_admission_reserve_seconds"] + 120)
    if not started <= now < health_cutoff:
        _fail("original first-node health admission cutoff is exhausted or not started")
    return {
        "basis": "original-declared-http-header", "original_http_started_utc": started.isoformat(),
        "observation_end_utc": end.isoformat(),
        "post_reserve_end_utc": (end + timedelta(seconds=validated["post_observation_reserve_seconds"])).isoformat(),
        "parking_start_utc": parking.isoformat(), "first_node_health_cutoff_utc": health_cutoff.isoformat(),
        "checked_utc": now.isoformat(),
        "legacy_duration_from_mutation_gate_would_refuse":
            (parking - now).total_seconds() <= validated["duration_seconds"],
    }
