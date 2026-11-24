#!/usr/bin/env python3
"""Run the offline-only OCPEDGE-3252 lifecycle over committed synthetic inputs.

No credentials, live backend, or arbitrary hooks are accepted by the CLI.
Synthetic phase receipts demonstrate ordering and unwind, not runtime actions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import shared_operator_live_attempt as observation
import shared_operator_phases as phases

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
SCENARIOS = ("all-present", "mixed", "transition-fails", "stop-fails", "park")


def _write_json(path: Path, payload: dict) -> str:
    raw = (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode()
    with path.open("xb") as stream:
        stream.write(raw)
    return hashlib.sha256(raw).hexdigest()


class SyntheticTransition:
    """A local fixture backend; never invokes a platform transport."""

    mode = "offline"

    def __init__(self, scenario: str, output: Path, summary: dict, run_id: str, source: str, input_hashes: dict):
        self.scenario, self.output, self.summary, self.run_id = scenario, output, summary, run_id
        self.source_sha256, self.input_hashes = source, input_hashes
        self.observations_exported = False
        self.observations_attempted = False

    def execute(self, phase: str, context: phases.Context) -> str | phases.Evidence | phases.SafetyReceipt:
        plan = context.plan
        if (phase, self.scenario) in {("transition", "transition-fails"), ("safe_stop", "stop-fails")}:
            return "Failed"
        if phase == "assert_after":
            self.observations_attempted = True
            result, _ = observation.run_live_attempt(
                self.summary, self.output / "observations", run_id=self.run_id, attempt_id=plan.attempt_id,
                export_attempt_inputs=True,
            )
            self.observations_exported = True
            return result["overall"]
        if phase == "export_evidence":
            artifacts = _seal(self.output)
            if (self.observations_attempted and not self.observations_exported
                    or any(artifacts.get(path) != digest for path, digest in self.input_hashes.items())):
                return "Failed"
            digest = _write_json(self.output / "pre-stop-evidence.json", {
                "attempt_id": plan.attempt_id, "kind": "Synthetic only", "artifacts": artifacts,
            })
            return phases.Evidence(digest)
        if phase == "safe_stop":
            body = {"attempt_id": plan.attempt_id, "target": plan.target, "disposition": plan.disposition}
            digest = _write_json(self.output / "safety-receipt.json", {**body, "kind": "Synthetic only"})
            return phases.SafetyReceipt(**body, receipt_sha256=digest)
        return "Passed"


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
    (inputs / "phases.py").write_bytes(Path(phases.__file__).read_bytes())
    for filename in SOURCES.values():
        (inputs / filename).write_bytes((FIXTURES / filename).read_bytes())
    if scenario == "mixed":
        missing = LAB.parent / "fixtures/shared-operator-smoke/sr-iov-missing.json"
        (inputs / missing.name).write_bytes(missing.read_bytes())
    sealed = _seal(output)
    summary = _summary(scenario, inputs)
    run_id = f"synthetic-3187-lifecycle-{scenario}"
    attempt_id = f"{run_id}-attempt-001"
    plan = phases.Plan(
        mode="offline", attempt_id=attempt_id, target="synthetic-fixtures",
        backend_sha256=sealed["inputs/lifecycle.py"],
        inputs_sha256=hashlib.sha256(json.dumps(sealed, sort_keys=True).encode()).hexdigest(),
        cases=("GITOPS-01", "LVMS-01", "VIRT-01", "LSTR-01", "SRIOV-01"),
        disposition="park" if scenario == "park" else "stop",
        window_seconds=120, operation_seconds=15, safety_reserve_seconds=30,
    )
    _write_json(output / "execution-plan.json", asdict(plan))
    backend = SyntheticTransition(scenario, output, summary, run_id, plan.backend_sha256, sealed)
    report = phases.execute(plan, backend)
    report.update({
        "schema": SCHEMA, "evidence_kind": "Synthetic only", "scenario": scenario,
        "runtime_allowed": False,
        "observation_export": "Exported" if backend.observations_exported else (
            "Partial or unavailable" if backend.observations_attempted else "Not run"
        ),
        "artifacts": _seal(output),
    })
    _write_json(output / "lifecycle-manifest.json", report)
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
