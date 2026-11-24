#!/usr/bin/env python3
"""Run the offline-only OCPEDGE-3252 lifecycle over committed synthetic inputs.

No credentials, live backend, or arbitrary hooks are accepted by the CLI.
Synthetic phase receipts demonstrate ordering and unwind, not runtime actions.
"""
from __future__ import annotations

import argparse
import os
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import shared_operator_live_attempt as observation
import shared_operator_phases as phases
import operator_lifecycle_evidence as evidence
import operator_probe_capture as capture
import lvms_data_probe as data_probe

LAB = Path(__file__).resolve().parent
FIXTURES = LAB / "team_review_fixtures"
SOURCES = {
    "gitops": "gitops_pass.json",
    "lvms_storage": "lvms_pass.json",
    "sr_iov": "sr_iov_pass.json",
}
SCHEMA = "synthetic-shared-operator-lifecycle-v1"
SCENARIOS = ("all-present", "mixed", "transition-fails", "stop-fails", "park", "missing-probe", "witnessed-local")
EVIDENCE_FIXTURES = LAB.parent / "fixtures/shared-operator-lifecycle"
CASE_IDS = {"virtualization": "VIRT-01", "local_storage": "LSTR-01"}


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
        self.case_evidence: dict[str, evidence.CaseEvidence] = {}
        self.missing_case_evidence = False

    def _local_durable_probe(self, case: evidence.CaseEvidence, phase: str, tick: int, metadata: dict) -> dict:
        """Fixture only: fsync local data before a separate witness; never launch a guest."""
        name = case.case_id.lower()
        data_path = self.output / f"{name}-workload.jsonl"
        witness_path = self.output / f"{name}-witness.jsonl"
        setup = case.body("setup")
        start = case.body("start_probes")
        binding = capture.Binding(case.attempt_id, case.target, case.case_id, setup["workload_uid"], start["probe_uid"])
        first, stop = (1, 4) if phase == "checkpoint" else (4, 7)
        mode = "xb" if phase == "checkpoint" else "ab"
        with data_path.open(mode) as data, witness_path.open(mode) as witness:
            for seq in range(first, stop):
                record = data_probe.record_for(binding.run_id, seq)
                record["written_at"] = f"2026-11-24T12:00:{seq:02d}+00:00"
                data.write(data_probe.canonical(record) + b"\n")
                data.flush()
                os.fsync(data.fileno())
                ack = {"schema": data_probe.ACK_SCHEMA, "run_id": binding.run_id, "sequence": seq,
                       "checksum_sha256": record["checksum_sha256"], "acknowledged_at": record["written_at"],
                       "restart_id": "local-writer-synthetic"}
                witness.write(data_probe.canonical(ack) + b"\n")
                witness.flush()
                os.fsync(witness.fileno())
        data_probe.fsync_directory(self.output)
        data_snapshot = self.output / f"{name}-{phase}-data.jsonl"
        ack_snapshot = self.output / f"{name}-{phase}-witness.jsonl"
        for original, snapshot in ((data_path, data_snapshot), (witness_path, ack_snapshot)):
            with snapshot.open("xb") as stream:
                stream.write(original.read_bytes())
                stream.flush()
                os.fsync(stream.fileno())
        metadata = {key: value for key, value in metadata.items() if key != "probe"}
        return capture.add_phase(case, phase, metadata, tick, data_snapshot, ack_snapshot, boundary=stop-1)

    def _capture_cases(self, phase: str, plan: phases.Plan, tick: int) -> None:
        for name, case_id in CASE_IDS.items():
            if phase == "restart_compare" and name != "local_storage":
                continue
            if phase == "setup":
                self.case_evidence[name] = evidence.CaseEvidence(case_id, plan.attempt_id, plan.target)
            fixture = json.loads((self.output / "inputs" / f"{name}-phases.json").read_bytes())
            body = fixture[phase]
            if phase == "setup" and name == "local_storage":
                evidence.local_disk_policy(body)
            if phase == "assert_after" and name == "virtualization":
                if self.scenario == "mixed":
                    body["restart_count"] += 1
                    body["boot_id"] = "fixture-boot-2"
                if self.scenario == "missing-probe":
                    body["probe"]["missing"] = 1
            receipt = {"case_id": case_id, "attempt_id": plan.attempt_id, "target": plan.target,
                       "phase": phase, "sample_tick": tick, "body": body}
            if self.scenario == "witnessed-local" and phase in {"checkpoint", "assert_after"}:
                receipt = self._local_durable_probe(self.case_evidence[name], phase, tick, body)
            else:
                self.case_evidence[name].add(phase, receipt)
            _write_json(self.output / f"{name}-{phase}.json", receipt)

    def _prepare_observations(self, plan: phases.Plan) -> None:
        self._capture_cases("assert_after", plan, 40)
        self._capture_cases("restart_compare", plan, 50)
        for name, evaluate in (("virtualization", evidence.virtualization), ("local_storage", evidence.local_storage)):
            try:
                self.summary["records"][name] = evaluate(self.case_evidence[name])
            except evidence.EvidenceUnavailable as exc:
                self.missing_case_evidence = True
                self.summary["presence"][name] = {"status": "absent_unhealthy", "reason": str(exc)}
    def _qualify_traffic(self, plan: phases.Plan) -> None:
        if self.summary["presence"]["sr_iov"]["status"] == "present":
            prereq = json.loads((self.output / "inputs/sr-iov-preflight.json").read_bytes())
            prereq.update(attempt_id=plan.attempt_id, target=plan.target)
            evidence.sr_iov_preflight(prereq, attempt_id=plan.attempt_id, target=plan.target)
            _write_json(self.output / "sr-iov-preflight.json", prereq)


    def execute(self, phase: str, context: phases.Context) -> str | phases.Evidence | phases.SafetyReceipt:
        plan = context.plan
        if (phase, self.scenario) in {("transition", "transition-fails"), ("safe_stop", "stop-fails")}:
            return "Failed"
        if phase == "setup":
            self._qualify_traffic(plan)
        if phase in {"setup", "start_probes", "checkpoint"}:
            self._capture_cases(phase, plan, {"setup": 10, "start_probes": 20, "checkpoint": 30}[phase])
        if phase == "assert_after":
            self.observations_attempted = True
            self._prepare_observations(plan)
            result, _ = observation.run_live_attempt(
                self.summary, self.output / "observations", run_id=self.run_id, attempt_id=plan.attempt_id,
                export_attempt_inputs=True,
            )
            self.observations_exported = True
            return "Blocked" if self.missing_case_evidence and result["overall"] != "Failed" else result["overall"]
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
    (inputs / "operator_lifecycle_evidence.py").write_bytes(Path(evidence.__file__).read_bytes())
    if scenario == "witnessed-local":
        for module in (capture, data_probe):
            source = Path(module.__file__)
            (inputs / source.name).write_bytes(source.read_bytes())
    for filename in ("virtualization-phases.json", "local_storage-phases.json", "sr-iov-preflight.json"):
        (inputs / filename).write_bytes((EVIDENCE_FIXTURES / filename).read_bytes())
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
