#!/usr/bin/env python3
"""Build a reviewable Local Storage live-candidate packet.

This module is offline-only. It turns a retained-lab discovery report,
operator fixture evidence, exact host pins, and exact phase-program bytes into
a deterministic packet that names the single Local Storage case and its
approval message. It never queries a cluster, starts a host, signs an approval,
or authorizes a transition.
"""
from __future__ import annotations

from dataclasses import asdict
import argparse
import json
import os
from pathlib import Path
import re
import sys
from typing import Mapping

import shared_operator_approval as approval
import shared_operator_host_guard as host_guard
import shared_operator_lab_transport as transport
import shared_operator_phases as phases
import shared_operator_release_readiness as readiness

SCHEMA = "ocpedge-local-storage-candidate-packet-v1"
ISSUE = "OCPEDGE-3187"
OPERATOR = "Local Storage"
CASE_ID = "LSTR-01"
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
_PRINCIPAL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,127}\Z")
_PHASES = transport.PHASES


class CandidateError(ValueError):
    """The candidate inputs did not match the exact Local Storage contract."""


def _fail(message: str) -> None:
    raise CandidateError(message)


def _unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            _fail(f"duplicate JSON key: {key}")
        value[key] = item
    return value


def _load(path: Path, label: str) -> dict:
    if not path.is_file() or path.is_symlink():
        _fail(f"{label} must be a regular file")
    raw = path.read_bytes()
    if not raw or len(raw) > 1024 * 1024:
        _fail(f"{label} must be bounded and nonempty")
    value = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(value, dict):
        _fail(f"{label} must be a JSON object")
    return value


def _write_exclusive(path: Path, raw: bytes) -> None:
    if path.exists():
        _fail(f"output already exists: {path}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def _lab_binding(host: Mapping[str, object]) -> transport.LabBinding:
    required = {"instance_id", "region", "instance_type", "guest_uuids", "retained_volumes", "timer_sha256"}
    allowed = required | {"may_run", "inactive_pins"}
    if not isinstance(host, dict) or not required <= set(host) or set(host) - allowed:
        _fail("host binding keys mismatch")
    try:
        return transport.LabBinding(
            instance_id=host["instance_id"],
            region=host["region"],
            instance_type=host["instance_type"],
            guest_uuids=tuple(host["guest_uuids"]),
            retained_volumes=tuple(host["retained_volumes"]),
            timer_sha256=host["timer_sha256"],
        )
    except (TypeError, ValueError) as exc:
        _fail(f"host binding is invalid: {exc}")


def _host_policy(host: Mapping[str, object], lab: transport.LabBinding) -> host_guard.HostGuardPolicy:
    required = {"may_run", "inactive_pins"}
    if not isinstance(host, dict) or not required <= set(host):
        _fail("host policy keys mismatch")
    may_run = host.get("may_run")
    pins = host.get("inactive_pins")
    if not isinstance(may_run, list) or not isinstance(pins, dict):
        _fail("host policy may_run/inactive_pins must be a list/object")
    try:
        return host_guard.HostGuardPolicy(lab, tuple(may_run), pins)
    except (TypeError, ValueError) as exc:
        _fail(f"host policy is invalid: {exc}")


def _programs(directory: Path) -> dict[str, bytes]:
    if not directory.is_dir() or directory.is_symlink():
        _fail("phase-program directory must be a real directory")
    programs: dict[str, bytes] = {}
    for phase in _PHASES:
        path = directory / f"{phase}.py"
        if not path.is_file() or path.is_symlink():
            _fail(f"phase program is missing: {phase}")
        raw = path.read_bytes()
        if not raw or len(raw) > transport.MAX_PROGRAM:
            _fail(f"phase program is empty or oversized: {phase}")
        programs[phase] = raw
    if set(programs) != set(_PHASES):
        _fail("phase-program set is incomplete")
    return programs


def build(
    report: Mapping[str, object],
    fixture: Mapping[str, object],
    host: Mapping[str, object],
    programs: Mapping[str, bytes],
    *,
    attempt_id: str,
    principal: str,
    not_before: int,
    expires_at: int,
    window_seconds: int,
    operation_seconds: int,
    safety_reserve_seconds: int,
    disposition: str = "stop",
) -> dict:
    """Return a deterministic Local Storage candidate packet; no runtime action."""
    if not isinstance(attempt_id, str) or not _NAME.fullmatch(attempt_id):
        _fail("attempt_id is invalid")
    if not isinstance(principal, str) or not _PRINCIPAL.fullmatch(principal):
        _fail("approval principal is invalid")
    if disposition not in {"stop", "park"}:
        _fail("disposition must be stop or park")
    if not all(isinstance(value, int) and value > 0 for value in (not_before, expires_at, window_seconds, operation_seconds, safety_reserve_seconds)):
        _fail("approval and timing values must be positive integers")
    if not window_seconds <= expires_at - not_before <= 86_400:
        _fail("approval validity does not cover the requested window")

    lab = _lab_binding(host)
    policy = _host_policy(host, lab)
    program_bytes = dict(programs)
    if set(program_bytes) != set(_PHASES):
        _fail("phase-program set is incomplete")
    for phase, raw in program_bytes.items():
        if not isinstance(raw, bytes) or not raw or len(raw) > transport.MAX_PROGRAM:
            _fail(f"phase program is empty or oversized: {phase}")

    inputs_sha256 = transport.inputs_digest(lab, program_bytes)
    backend_sha256 = transport.backend_source_digest()
    plan = phases.Plan(
        mode="live",
        attempt_id=attempt_id,
        target=lab.instance_id,
        backend_sha256=backend_sha256,
        inputs_sha256=inputs_sha256,
        cases=(CASE_ID,),
        disposition=disposition,
        window_seconds=window_seconds,
        operation_seconds=operation_seconds,
        safety_reserve_seconds=safety_reserve_seconds,
    )
    plan.validate()

    readiness_result = readiness.evaluate(report, {OPERATOR: fixture})
    operator_row = readiness_result["operators"][OPERATOR]
    approval_message = approval.approval_bytes(
        plan,
        principal=principal,
        not_before=not_before,
        expires_at=expires_at,
    )
    approval_object = json.loads(approval_message)

    return {
        "schema": SCHEMA,
        "issue": ISSUE,
        "operator": OPERATOR,
        "case_id": CASE_ID,
        "attempt_id": attempt_id,
        "target": lab.instance_id,
        "payload_version": readiness_result["payload_version"],
        "payload_digest": readiness_result["payload_digest"],
        "status": operator_row["status"],
        "reasons": list(operator_row["reasons"]),
        "next_actions": list(operator_row["next_actions"]),
        "host_policy": policy.payload(),
        "phase_program_sha256": {phase: transport._sha(raw) for phase, raw in program_bytes.items()},
        "execution_plan": asdict(plan),
        "plan_sha256": plan.digest,
        "inputs_sha256": inputs_sha256,
        "backend_sha256": backend_sha256,
        "approval_principal": principal,
        "approval_message": approval_object,
        "approval_message_sha256": transport._sha(approval_message),
        "runtime_mutation_authorized": False,
        "assessment": "Local Storage candidate packet only; no transition was executed or qualified",
    }


def main() -> int:
    """Offline CLI; never queries a cluster or authorizes a transition."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True, help="private discovery-report JSON")
    parser.add_argument("--fixture", type=Path, required=True, help="private Local Storage fixture JSON")
    parser.add_argument("--host", type=Path, required=True, help="private host-binding JSON")
    parser.add_argument("--programs-dir", type=Path, required=True, help="directory containing one program per phase")
    parser.add_argument("--attempt-id", required=True)
    parser.add_argument("--principal", required=True)
    parser.add_argument("--not-before", type=int, required=True)
    parser.add_argument("--expires-at", type=int, required=True)
    parser.add_argument("--window-seconds", type=int, required=True)
    parser.add_argument("--operation-seconds", type=int, required=True)
    parser.add_argument("--safety-reserve-seconds", type=int, required=True)
    parser.add_argument("--disposition", choices=("stop", "park"), default="stop")
    parser.add_argument("--output", type=Path, required=True, help="new owner-only packet JSON")
    args = parser.parse_args()
    try:
        report = _load(args.report, "discovery report")
        fixture = _load(args.fixture, "Local Storage fixture")
        host = _load(args.host, "host binding")
        programs = _programs(args.programs_dir)
        packet = build(
            report,
            fixture,
            host,
            programs,
            attempt_id=args.attempt_id,
            principal=args.principal,
            not_before=args.not_before,
            expires_at=args.expires_at,
            window_seconds=args.window_seconds,
            operation_seconds=args.operation_seconds,
            safety_reserve_seconds=args.safety_reserve_seconds,
            disposition=args.disposition,
        )
        raw = (json.dumps(packet, indent=2, sort_keys=True) + "\n").encode()
        _write_exclusive(args.output, raw)
    except (CandidateError, readiness.ReadinessError, OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Local Storage candidate stopped: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
