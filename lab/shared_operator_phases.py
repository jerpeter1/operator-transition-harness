"""Backend-neutral transition sequencing. No runtime transport is provided here."""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import asdict, dataclass
from typing import Callable, Optional, Protocol


_SHA = re.compile(r"[0-9a-f]{64}\Z")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
_CASE = re.compile(r"[A-Z][A-Z0-9]*-[0-9]{2}\Z")
VERDICTS = {"Passed", "Failed", "Blocked", "Not run"}
WORK = ("setup", "start_probes", "checkpoint", "transition", "assert_after")


def _matches(pattern: re.Pattern, value: object) -> bool:
    return isinstance(value, str) and bool(pattern.fullmatch(value))


@dataclass(frozen=True)
class Plan:
    mode: str
    attempt_id: str
    target: str
    backend_sha256: str
    inputs_sha256: str
    cases: tuple[str, ...]
    disposition: str
    window_seconds: int
    operation_seconds: int
    safety_reserve_seconds: int

    def validate(self) -> None:
        if self.mode not in ("offline", "live") or self.disposition not in ("stop", "park"):
            raise ValueError("invalid lifecycle mode or disposition")
        if not all(_matches(_ID, value) for value in (self.attempt_id, self.target)):
            raise ValueError("invalid attempt or target identity")
        if not all(_matches(_SHA, value) for value in (self.backend_sha256, self.inputs_sha256)):
            raise ValueError("backend and input digests required")
        if (not isinstance(self.cases, tuple) or not self.cases
                or not all(_matches(_CASE, case) for case in self.cases)
                or len(set(self.cases)) != len(self.cases)):
            raise ValueError("ordered unique case IDs are required")
        values = (self.window_seconds, self.operation_seconds, self.safety_reserve_seconds)
        if (any(type(v) is not int or not 0 < v <= 86_400 for v in values)
                or not self.operation_seconds <= self.safety_reserve_seconds
                or not self.safety_reserve_seconds < self.window_seconds):
            raise ValueError("invalid lifecycle deadline or safety reserve")

    @property
    def digest(self) -> str:
        payload = {"schema": "shared-operator-execution-plan-v1", **asdict(self)}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Approval:
    plan_sha256: str
    attempt_id: str
    expires_at: float


@dataclass(frozen=True)
class Context:
    plan: Plan
    deadline: float                # Absolute monotonic cutoff for this phase
    timeout_seconds: float         # Maximum phase time at dispatch


@dataclass(frozen=True)
class Evidence:
    manifest_sha256: str


@dataclass(frozen=True)
class SafetyReceipt:
    attempt_id: str
    target: str
    disposition: str
    receipt_sha256: str


class Backend(Protocol):
    mode: str
    source_sha256: str

    def execute(self, phase: str, context: Context) -> str | Evidence | SafetyReceipt:
        """Trusted adapter. Must honor the timeout and must not outlive the callback."""


# The trusted wiring must atomically verify and consume the grant in an external
# registry; a caller-supplied receipt/flag is not a live admission mechanism.
ConsumeApproval = Callable[[Plan, float], Optional[Approval]]


def execute(
    plan: Plan, backend: Backend, *, consume_approval: ConsumeApproval | None = None,
    clock: Callable[[], float] = time.monotonic, wall_clock: Callable[[], float] = time.time,
) -> dict:
    """Run one admitted attempt; no phase dispatch on authorization failure.

    Timing is cooperative: late returns are rejected, but Python cannot preempt a
    misbehaving backend. Live wiring must enforce finite I/O/cancellation and
    retain an independently armed auto-stop timer. This module supplies neither.
    """
    plan.validate()
    if backend.mode != plan.mode or backend.source_sha256 != plan.backend_sha256:
        raise ValueError("backend mode or source does not match the execution plan")
    started = clock()
    deadline = started + plan.window_seconds
    normal_cutoff = deadline - plan.safety_reserve_seconds
    if plan.mode == "live":
        if consume_approval is None:
            raise ValueError("live attempt requires a trusted approval consumer")
        wall_now = wall_clock()
        grant = consume_approval(plan, wall_now)
        if (not isinstance(grant, Approval) or grant.plan_sha256 != plan.digest
                or grant.attempt_id != plan.attempt_id
                or type(grant.expires_at) not in (int, float) or not math.isfinite(grant.expires_at)
                or grant.expires_at < wall_now + plan.window_seconds):
            raise ValueError("live approval does not bind the exact attempt and window")
    elif consume_approval is not None:
        raise ValueError("offline attempts may not consume live approval")

    events = [{"phase": f"authorize_{plan.mode}", "outcome": "Passed"}]
    errors: dict[str, str] = {}
    dispatched: set[str] = set()
    evidence: Evidence | None = None
    safety: SafetyReceipt | None = None

    def dispatch(phase: str, cutoff: float) -> str:
        nonlocal evidence, safety
        now = clock()
        phase_deadline = min(now + plan.operation_seconds, cutoff)
        try:
            if now >= phase_deadline:
                verdict = "Not run"
                errors[phase] = "Deadline reserve"
            else:
                dispatched.add(phase)
                result = backend.execute(phase, Context(plan, phase_deadline, phase_deadline - now))
                if clock() > phase_deadline:
                    raise TimeoutError("phase exceeded deadline")
                if phase == "export_evidence" and isinstance(result, Evidence):
                    if not _matches(_SHA, result.manifest_sha256):
                        raise ValueError("invalid evidence digest")
                    evidence, verdict = result, "Passed"
                elif phase == "safe_stop" and isinstance(result, SafetyReceipt):
                    if ((result.attempt_id, result.target, result.disposition)
                            != (plan.attempt_id, plan.target, plan.disposition)
                            or not _matches(_SHA, result.receipt_sha256)):
                        raise ValueError("invalid safety receipt binding")
                    safety, verdict = result, "Passed"
                elif isinstance(result, str) and result in VERDICTS:
                    if phase in ("export_evidence", "safe_stop") and result == "Passed":
                        raise ValueError("success requires a bound receipt")
                    verdict = result
                else:
                    raise ValueError("unexpected phase response")
        except Exception as exc:
            verdict = "Failed"
            errors[phase] = type(exc).__name__
        events.append({"phase": phase, "outcome": verdict})
        return verdict

    operation = "Not run"
    observed = "Not run"
    export = stop = cleanup = "Not run"
    try:
        for phase in WORK:
            operation = dispatch(phase, normal_cutoff)
            if phase == "assert_after":
                observed = operation
            if operation != "Passed":
                break
    finally:
        if "setup" in dispatched:
            # Diagnostic/export failure cannot suppress shutdown even on an interrupt.
            try:
                try:
                    if operation != "Passed":
                        dispatch("diagnose", normal_cutoff)
                finally:
                    export = dispatch("export_evidence", normal_cutoff)
            finally:
                stop = dispatch("safe_stop", deadline)
                if stop == "Passed" and plan.disposition == "stop":
                    cleanup = dispatch("cleanup", deadline)
                else:
                    events.append({"phase": "cleanup", "outcome": "Not run"})

    overall = operation
    if "setup" in dispatched:
        # A blocked setup means the transition was not admitted; its missing
        # safety/cleanup phases must not be rewritten into a transition failure.
        # Once setup passed, any unmet safety/cleanup obligation remains Failed.
        blocked_before_admission = operation in {"Blocked", "Not run"} and stop == "Not run" and cleanup == "Not run"
        failed_closure = stop == "Failed" or (plan.disposition == "stop" and cleanup == "Failed")
        if not blocked_before_admission and (failed_closure or stop != "Passed"
                                             or (plan.disposition == "stop" and cleanup != "Passed")):
            overall = "Failed"
        elif operation == "Passed" and export != "Passed":
            overall = "Blocked"
        elif operation == "Not run":
            # Setup was admitted, but the normal deadline reserve stopped the
            # remaining transition work before completion.
            overall = "Blocked"
    return {
        "attempt_id": plan.attempt_id, "plan_sha256": plan.digest,
        "overall": overall, "operation_verdict": operation, "observation_verdict": observed,
        "evidence_outcome": export, "evidence": asdict(evidence) if evidence else None,
        "safety_outcome": stop, "safety": asdict(safety) if safety else None,
        "cleanup_outcome": cleanup, "errors": errors, "events": events,
    }
