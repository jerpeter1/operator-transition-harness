#!/usr/bin/env python3
"""Run the offline-only OCPEDGE-3252 lifecycle over committed synthetic inputs.

No credentials, live backend, or arbitrary hooks are accepted by the CLI.
Synthetic phase receipts demonstrate ordering and unwind, not runtime actions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import shared_operator_live_attempt as observation

LAB = Path(__file__).resolve().parent
FIXTURES = LAB / "team_review_fixtures"
SOURCES = {
    "gitops": "gitops_pass.json",
    "virtualization": "virtualization_pass.json",
    "lvms_storage": "lvms_pass.json",
    "local_storage": "local_storage_pass.json",
    "sr_iov": "sr_iov_pass.json",
}
SCHEMA = "synthetic-shared-operator-lifecycle-v1"
SCENARIOS = ("all-present", "mixed", "transition-fails", "stop-fails")


class SyntheticTransition:
    """Enforce phase prerequisites for the offline synthetic backend."""

    def __init__(self, scenario: str):
        self.scenario = scenario
        self.state = "new"
        self.events: list[dict[str, str]] = []

    def step(self, phase: str, before: set[str], after: str) -> bool:
        if self.state not in before:
            raise RuntimeError(f"{phase} cannot follow {self.state}")
        failed = (phase, self.scenario) in {
            ("transition", "transition-fails"), ("safe_stop", "stop-fails"),
        }
        self.events.append({"phase": phase, "outcome": "Failed" if failed else "Passed"})
        self.state = f"{phase}_failed" if failed else after
        return not failed


def _summary(scenario: str, inputs: Path) -> dict:
    records = {name: json.loads((inputs / file).read_bytes()) for name, file in SOURCES.items()}
    presence = {name: {"status": "present", "reason": "synthetic fixture"}
                for name in observation.OPERATORS}
    if scenario == "mixed":
        del records["gitops"]
        presence["gitops"] = {"status": "not_run", "reason": "synthetic operator absence"}
        records["virtualization"]["vm"]["observed_restart_count"] += 1
        records["sr_iov"] = json.loads((inputs / "sr-iov-missing.json").read_bytes())
        presence["sr_iov"] = {"status": "blocked", "reason": "synthetic VF prerequisite unavailable"}
    return {"schema": observation.SUMMARY_SCHEMA, "presence": presence, "records": records}


def _seal(output: Path) -> dict[str, str]:
    return {p.relative_to(output).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(output.rglob("*")) if p.is_file()}


def run_lifecycle(output: Path, scenario: str, *, runtime_allowed: bool = False) -> dict:
    # Check authorization before creating output, reading fixtures, or dispatching any phase.
    if runtime_allowed is not False:
        raise ValueError("synthetic lifecycle refuses runtime authorization")
    if scenario not in SCENARIOS:
        raise ValueError("unknown synthetic scenario")
    output.mkdir(exist_ok=False)
    inputs = output / "inputs"
    inputs.mkdir()
    (inputs / "lifecycle.py").write_bytes(Path(__file__).read_bytes())
    for filename in SOURCES.values():
        (inputs / filename).write_bytes((FIXTURES / filename).read_bytes())
    if scenario == "mixed":
        missing = LAB.parent / "fixtures/shared-operator-smoke/sr-iov-missing.json"
        (inputs / missing.name).write_bytes(missing.read_bytes())
    sealed = _seal(output)
    summary = _summary(scenario, inputs)
    run_id = f"synthetic-3187-lifecycle-{scenario}"
    attempt_id = f"{run_id}-attempt-001"
    backend = SyntheticTransition(scenario)
    backend.step("authorize_offline", {"new"}, "authorized")
    observation_verdict = "Not run"
    operation_verdict = "Not run"
    error_type = None
    diagnostic_required = True
    try:
        backend.step("setup", {"authorized"}, "setup")
        backend.step("start_probes", {"setup"}, "probing")
        backend.step("checkpoint", {"probing"}, "checkpointed")
        if backend.step("transition", {"checkpointed"}, "transitioned"):
            result, _ = observation.run_live_attempt(
                summary, output / "observations", run_id=run_id, attempt_id=attempt_id,
                export_attempt_inputs=True,
            )
            observation_verdict = result["overall"]
            backend.events.append({"phase": "assert_after", "outcome": observation_verdict})
            backend.state = "asserted"
            operation_verdict = observation_verdict
            diagnostic_required = observation_verdict != "Passed"
        else:
            operation_verdict = "Failed"
    except Exception as exc:
        # Do not emit exception messages or present a partial export as a complete bundle.
        error_type = type(exc).__name__
        operation_verdict = "Failed"
        backend.events.append({"phase": "operation_error", "outcome": "Failed"})
    finally:
        try:
            if diagnostic_required:
                backend.step("diagnose", {backend.state}, "diagnosed")
        finally:
            stopped = backend.step("safe_stop", {backend.state}, "stopped")
            if stopped:
                cleaned = backend.step("cleanup", {"stopped"}, "cleaned")
            else:
                cleaned = False
                backend.events.append({"phase": "cleanup", "outcome": "Not run"})

    artifacts = _seal(output)
    if any(artifacts.get(path) != digest for path, digest in sealed.items()):
        raise ValueError("synthetic input or source changed during the attempt")
    report = {
        "schema": SCHEMA, "evidence_kind": "Synthetic only", "scenario": scenario,
        "attempt_id": attempt_id, "runtime_allowed": False,
        "overall": operation_verdict if stopped and cleaned else "Failed",
        "observation_verdict": observation_verdict, "error_type": error_type,
        "observation_export": "Partial or unavailable" if error_type else (
            "Not run" if observation_verdict == "Not run" else "Exported"
        ),
        "events": backend.events, "artifacts": artifacts,
    }
    (output / "lifecycle-manifest.json").write_text(
        json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8",
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scenario", choices=SCENARIOS, required=True)
    args = parser.parse_args()
    report = run_lifecycle(args.output, args.scenario)
    print(json.dumps({key: report[key] for key in ("attempt_id", "overall", "evidence_kind")}, sort_keys=True))
    return 0 if report["overall"] == "Passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
