"""Turn a retained-lab discovery report into an explicit go/no-go decision.

This evaluator is deliberately offline. It never queries a cluster, starts a
host, or authorizes a transition. A positive decision only means that the
report and supplied fixture evidence are sufficient to request a separately
authorized transition; it is never a transition result.
"""
from __future__ import annotations

from dataclasses import dataclass
import argparse
import json
import os
from pathlib import Path
import re
import sys
from typing import Mapping, Optional

SCHEMA = "ocpedge-retained-release-discovery-v1"
ISSUE = "OCPEDGE-3187"
OPERATORS = ("Virtualization", "Local Storage", "SR-IOV")
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_DIGEST = re.compile(r"sha256:[a-f0-9]{64}\Z")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
_PATH = re.compile(r"/[A-Za-z0-9._/-]+")
_PCI = re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-9a-f]\Z")
_PINNED_IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9./:_-]{0,1023}@sha256:[a-f0-9]{64}\Z")

FIXTURE_FIELDS = {
    "Virtualization": ("node", "guest_name", "guest_uuid", "device_path", "evidence_sha256"),
    "Local Storage": ("node", "disk_path", "disk_serial", "pv_name", "pvc_name", "evidence_sha256"),
    "SR-IOV": ("node", "pf_pci", "vf_pci", "peer_node", "peer_interface", "evidence_sha256"),
}


class ReadinessError(ValueError):
    """The discovery report or fixture evidence did not match the contract."""


def _fail(message: str) -> None:
    raise ReadinessError(message)


def _exact(value: object, expected: set[str], label: str) -> dict:
    if not isinstance(value, dict) or set(value) != expected:
        _fail(f"{label} keys mismatch")
    return value  # type: ignore[return-value]


def _text(value: object, label: str, pattern: Optional[re.Pattern[str]] = None) -> str:
    if not isinstance(value, str) or not value:
        _fail(f"{label} must be nonempty text")
    if pattern is not None and pattern.fullmatch(value) is None:
        _fail(f"{label} is invalid")
    return value


def _digest(value: object, label: str) -> str:
    return _text(value, label, _SHA)


def _candidate_verified(candidate: object) -> bool:
    if not isinstance(candidate, dict):
        return False
    if candidate.get("assessment") == "Unverified":
        return False
    images = candidate.get("related_digest_images")
    unresolved = candidate.get("unresolved_image_reference_count")
    return (
        isinstance(images, list)
        and bool(images)
        and all(isinstance(item, str) and _PINNED_IMAGE.fullmatch(item) for item in images)
        and isinstance(unresolved, int)
        and unresolved == 0
    )


def _installed_observed(installed: object) -> bool:
    if not isinstance(installed, dict):
        return False
    images = installed.get("related_digest_images")
    return (
        installed.get("succeeded") is True
        and isinstance(images, list)
        and bool(images)
        and all(isinstance(item, str) and _PINNED_IMAGE.fullmatch(item) for item in images)
    )


def _validate_fixture(operator: str, evidence: object) -> dict:
    fields = FIXTURE_FIELDS[operator]
    row = _exact(evidence, set(fields), f"{operator} fixture evidence")
    for name in fields:
        if name == "evidence_sha256":
            _digest(row[name], f"{operator} fixture evidence_sha256")
        elif name in {"device_path", "disk_path"}:
            _text(row[name], f"{operator} {name}", _PATH)
        elif name in {"pf_pci", "vf_pci"}:
            _text(row[name], f"{operator} {name}", _PCI)
        elif name == "guest_uuid":
            _text(row[name], f"{operator} guest_uuid", re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\Z"))
        else:
            _text(row[name], f"{operator} {name}", _NAME)
    return row


@dataclass(frozen=True)
class Decision:
    operator: str
    status: str
    reasons: tuple[str, ...]
    next_actions: tuple[str, ...]


def evaluate(report: Mapping[str, object], fixture_evidence: Optional[Mapping[str, Mapping[str, object]]] = None) -> dict:
    """Return a fail-closed go/no-go packet from an immutable discovery report."""
    value = _exact(report, {
        "schema", "issue", "attempt_id", "payload_version", "payload_digest",
        "nodes", "catalog_source", "operators", "issues", "raw_receipt_sha256",
        "runtime_mutation_authorized", "assessment",
    }, "discovery report")
    if value["schema"] != SCHEMA or value["issue"] != ISSUE:
        _fail("discovery report scope mismatch")
    if value["runtime_mutation_authorized"] is not False:
        _fail("discovery report must not authorize runtime mutation")
    _text(value["attempt_id"], "attempt_id", _NAME)
    _text(value["payload_version"], "payload_version")
    _text(value["payload_digest"], "payload_digest", _DIGEST)

    nodes = _exact(value["nodes"], {"nodes_observed", "kvm_advertising_nodes", "assessment"}, "nodes")
    if type(nodes["nodes_observed"]) is not int or nodes["nodes_observed"] <= 0:
        _fail("nodes_observed must be a positive integer")
    if type(nodes["kvm_advertising_nodes"]) is not int or nodes["kvm_advertising_nodes"] < 0:
        _fail("kvm_advertising_nodes must be a nonnegative integer")

    catalog = _exact(value["catalog_source"], {"image_digest", "connection_ready", "assessment"}, "catalog_source")
    if catalog["connection_ready"] is not True:
        _fail("catalog connection was not ready")

    operators = _exact(value["operators"], set(OPERATORS), "operators")
    evidence = fixture_evidence or {}
    if set(evidence) - set(OPERATORS):
        _fail("fixture evidence contains an unsupported operator")

    decisions: list[Decision] = []
    for operator in OPERATORS:
        row = _exact(operators[operator], {"candidate", "installed", "transition_qualification"}, operator)
        if row["transition_qualification"] != "Not run":
            _fail(f"{operator} transition_qualification must be Not run")
        reasons: list[str] = []
        actions: list[str] = []
        if not _candidate_verified(row["candidate"]):
            reasons.append("catalog candidate is unverified")
            actions.append("capture an unambiguous, fully digest-pinned catalog candidate")
        if not _installed_observed(row["installed"]):
            reasons.append("installed CSV and operand images are not observed")
            actions.append("observe the expected subscription, successful CSV, and digest-pinned operand images")
        if operator == "Virtualization" and nodes["kvm_advertising_nodes"] == 0:
            reasons.append("zero nodes advertise devices.kubevirt.io/kvm")
            actions.append("qualify an accelerated guest fixture on a KVM-advertising node")
        if operator not in evidence:
            reasons.append(f"{operator} fixture evidence is missing")
            actions.append("bind and independently verify the operator-specific fixture evidence")
        else:
            try:
                _validate_fixture(operator, evidence[operator])
            except ReadinessError as exc:
                reasons.append(f"fixture evidence is invalid: {exc}")
                actions.append("repair the operator-specific fixture evidence binding")

        if reasons:
            decision = Decision(operator, "Blocked", tuple(reasons), tuple(actions))
        else:
            decision = Decision(operator, "Ready for separate authorization", (), ())
        decisions.append(decision)

    blocked = [decision for decision in decisions if decision.status == "Blocked"]
    return {
        "schema": "ocpedge-release-readiness-decision-v1",
        "issue": ISSUE,
        "attempt_id": value["attempt_id"],
        "payload_version": value["payload_version"],
        "payload_digest": value["payload_digest"],
        "overall": "Blocked" if blocked else "Ready for separate authorization",
        "operators": {
            decision.operator: {
                "status": decision.status,
                "reasons": list(decision.reasons),
                "next_actions": list(decision.next_actions),
            }
            for decision in decisions
        },
        "runtime_mutation_authorized": False,
        "assessment": "Decision packet only; no transition was executed or qualified",
    }



def _unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ReadinessError(f"duplicate JSON key: {key}")
        value[key] = item
    return value


def _load(path: Path, label: str) -> dict:
    if not path.is_file() or path.is_symlink():
        raise ReadinessError(f"{label} must be a regular file")
    raw = path.read_bytes()
    if not raw or len(raw) > 1024 * 1024:
        raise ReadinessError(f"{label} must be bounded and nonempty")
    value = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise ReadinessError(f"{label} must be a JSON object")
    return value


def _write_exclusive(path: Path, raw: bytes) -> None:
    if path.exists():
        raise ReadinessError(f"output already exists: {path}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def main() -> int:
    """Offline CLI; never queries a cluster or authorizes a transition."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True,
                        help="private discovery-report JSON file")
    parser.add_argument("--fixtures", type=Path,
                        help="optional operator fixture-evidence JSON file")
    parser.add_argument("--output", type=Path,
                        help="new owner-only decision JSON file; omit to print to stdout")
    args = parser.parse_args()
    try:
        report = _load(args.report, "discovery report")
        fixtures = _load(args.fixtures, "fixture evidence") if args.fixtures is not None else None
        decision = evaluate(report, fixtures)
        raw = (json.dumps(decision, indent=2, sort_keys=True) + "\n").encode()
        if args.output is not None:
            _write_exclusive(args.output, raw)
        else:
            sys.stdout.write(raw.decode("utf-8"))
    except (ReadinessError, OSError, json.JSONDecodeError) as exc:
        print(f"Readiness stopped: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
