"""Translate remote VM/PVC phase receipts to independently verified case reports."""
from __future__ import annotations

import base64
from pathlib import Path
import tempfile
from typing import Callable

import operator_lifecycle_evidence as evidence
import operator_probe_capture as capture
import shared_operator_approval as approval_module
import shared_operator_lab_transport as transport
import shared_operator_phases as phases
import shared_operator_reporting as reporting
import sr_iov_readonly_adapter as sr_iov
import storage_readonly_adapter as storage
import virtualization_readonly_adapter as virt

CASES = {"VIRT-01": ("virtualization", evidence.virtualization, virt.observation),
         "LSTR-01": ("local_storage", evidence.local_storage, storage.observation),
         "SRIOV-01": ("sr_iov", evidence.sr_iov, sr_iov.observation)}


class LiveCaseObserver:
    """Case-level raw-body verifier. This port has no network or cluster access."""

    def __init__(self, plan: phases.Plan, export: Callable[[str, bytes], None]):
        plan.validate()
        if plan.mode != "live" or not set(plan.cases) <= set(CASES):
            raise ValueError("this backend requires explicitly supported VM/PVC cases")
        self.plan, self.export = plan, export
        self.cases = {case_id: evidence.CaseEvidence(case_id, plan.attempt_id, plan.target) for case_id in plan.cases}
        self.outcomes: dict[str, tuple[str, list[dict], str | None]] = {}
        self.finalized = False

    def _capture(self, case: evidence.CaseEvidence, phase: str, row: dict) -> None:
        stem = f"{case.case_id.lower()}-{phase}"
        def body(field: str) -> bytes:
            return base64.b64decode(row[field], validate=True)
        with tempfile.TemporaryDirectory(prefix="ocpedge-capture-") as work:
            files = []
            for role in ("data", "witness"):
                raw = body(f"{role}_b64")
                path = Path(work) / role
                path.write_bytes(raw)
                self.export(f"{stem}-{role}.jsonl", raw)
                files.append(path)
            receipt = capture.add_phase(case, phase, row["body"], row["sample_tick"],
                                        *files, boundary=row["boundary"])
            self.export(f"{stem}-verified.json", transport._json_bytes(receipt))

    def _case(self, case_id: str, phase: str, row: dict) -> None:
        case = self.cases[case_id]
        if not isinstance(row, dict):
            raise evidence.EvidenceUnavailable("phase did not return the case receipt")
        if tuple(row.get(key) for key in ("attempt_id", "target", "case_id", "phase")) != (
            self.plan.attempt_id, self.plan.target, case_id, phase
        ):
            raise evidence.EvidenceUnavailable("case receipt scope differs")
        if phase in {"checkpoint", "assert_after"}:
            self._capture(case, phase, row)
        else:
            case.add(phase, row)
        if phase == "setup" and case_id == "LSTR-01":
            evidence.local_disk_policy(case.body("setup"))
        if phase == "assert_after":
            if case_id == "LSTR-01":
                case.add("restart_compare", row.get("restart_compare"))
            _, evaluate, map_assertions = CASES[case_id]
            assertions = map_assertions(evaluate(case))["assertions"]
            platform_failed = False
            workload_failed = False
            for assertion in assertions:
                if assertion["scope"] == "platform" and assertion["outcome"] == "Failed":
                    platform_failed = True
                elif platform_failed:
                    assertion["outcome"] = "Blocked"
                elif assertion["outcome"] == "Failed":
                    workload_failed = True
            verdict = "Failed" if workload_failed else "Blocked" if platform_failed else "Passed"
            self.outcomes[case_id] = (verdict, assertions, None)

    def _result(self) -> dict:
        rows = []
        counts = {key: 0 for key in ("Passed", "Failed", "Blocked", "Not run")}
        for case_id in self.plan.cases:
            verdict, assertions, reason = self.outcomes.get(case_id, ("Not run", [], "No post-transition result"))
            counts[verdict] += 1
            failed_platform = any(a["scope"] == "platform" and a["outcome"] == "Failed" for a in assertions)
            row = {
                "case_id": case_id, "operator": CASES[case_id][0], "verdict": verdict,
                "platform_condition": "Failed" if failed_platform else "Passed" if verdict == "Passed" else "Not checked",
                "evidence_completeness": "Complete" if verdict in {"Passed", "Failed"} else "Unknown",
                "diagnostics_outcome": "Not attempted", "safe_stop_outcome": "Not attempted",
                "cleanup_outcome": "Not attempted", "assertions": assertions,
            }
            if reason:
                row["reason"] = reason
            rows.append(row)
        overall = next((key for key in ("Failed", "Blocked", "Not run") if counts[key]), "Passed")
        return {"schema": reporting.RESULT_SCHEMA, "attempt_id": self.plan.attempt_id,
                "controller_revision": self.plan.backend_sha256, "attempt_digest": self.plan.digest,
                "cases": rows, "overall": overall,
                "summary": {**counts, "cleanup_failed": 0, "safe_stop_failed": 0}}

    @staticmethod
    def _hook_outcome(value: object) -> str:
        # Reporting uses Not attempted for an unavailable hook. A Blocked hook is
        # also unavailable evidence, never a successful diagnostic or stop.
        if value == "Passed":
            return "Passed"
        if value == "Failed":
            return "Failed"
        return "Not attempted"

    def finalize(self, run: dict) -> dict:
        """Write the final per-case reports only after lifecycle safety is known."""
        if self.finalized:
            raise ValueError("case report finalization is single-use")
        if run.get("plan_sha256") != self.plan.digest:
            raise ValueError("lifecycle result belongs to a different plan")
        result = self._result()
        outcomes = {event.get("phase"): event.get("outcome") for event in run.get("events", [])}
        diagnostics = self._hook_outcome(outcomes.get("diagnose"))
        safety = self._hook_outcome(run.get("safety_outcome"))
        cleanup = self._hook_outcome(run.get("cleanup_outcome"))
        counts = {key: 0 for key in ("Passed", "Failed", "Blocked", "Not run")}
        safe_stop_failed = cleanup_failed = 0
        for row in result["cases"]:
            row["diagnostics_outcome"] = diagnostics
            row["safe_stop_outcome"] = safety
            row["cleanup_outcome"] = cleanup
            if row["verdict"] in {"Passed", "Blocked"} and (safety == "Failed" or cleanup == "Failed"):
                row["verdict"] = "Failed"
            counts[row["verdict"]] += 1
            safe_stop_failed += row["safe_stop_outcome"] == "Failed"
            cleanup_failed += row["cleanup_outcome"] == "Failed"
            if row["diagnostics_outcome"] == "Failed":
                row["evidence_completeness"] = "Unknown"
        result["overall"] = next((key for key in ("Failed", "Blocked", "Not run") if counts[key]), "Passed")
        result["summary"] = {**counts, "cleanup_failed": cleanup_failed, "safe_stop_failed": safe_stop_failed}
        reporting.validate_result(result)
        artifacts = {}
        for role, filename, raw in (("result", "case-result.json", transport._json_bytes(result)),
                                    ("junit", "case-junit.xml", reporting.junit_xml(result))):
            self.export(filename, raw)
            artifacts[role] = {"path": filename, "sha256": transport._sha(raw)}
        self.export("case-run-manifest.json", transport._json_bytes(reporting.run_manifest(result, artifacts)))
        self.finalized = True
        return result

    def __call__(self, phase: str, raw: bytes, ctx: phases.Context) -> str:
        if ctx.plan.digest != self.plan.digest:
            raise ValueError("case observer was bound to a different plan")
        response = transport._json(raw)
        if response.get("result") not in phases.VERDICTS:
            return "Failed"
        if phase == "export_evidence":
            # Raw case bodies are already durable. Final result/JUnit/manifest
            # are sealed after safe-stop/cleanup outcomes are known.
            self._result()
        if response["result"] != "Passed" or phase not in {"setup", "start_probes", "checkpoint", "assert_after"}:
            return response["result"]
        rows = response.get("case_receipts")
        if not isinstance(rows, dict) or set(rows) - set(self.cases):
            return "Failed"
        for case_id in self.cases:
            if case_id in self.outcomes:
                continue
            try:
                self._case(case_id, phase, rows.get(case_id))
            except capture.WorkloadIntegrityFailure:
                self.outcomes[case_id] = ("Failed", [{"id": "witnessed_data_integrity", "scope": "workload",
                                                     "outcome": "Failed"}], "Witnessed workload integrity failure")
            except (evidence.EvidenceUnavailable, ValueError, KeyError, TypeError, OSError):
                self.outcomes[case_id] = ("Blocked", [], "Required run-scoped case evidence unavailable")
        if phase == "assert_after" or set(self.outcomes) == set(self.cases):
            return self._result()["overall"]
        return "Passed"


def run_approved_vm_pvc(
    transport_port: transport.SealedTransport, cloud: transport.BoundEC2,
    approval: approval_module.SignedApproval, export: Callable[[str, bytes], None],
    *, sleep=transport.time.sleep,
) -> dict:
    """Trusted execution-service entrypoint; no CLI credentials or user config."""
    backend = transport.ApprovedLabBackend(transport_port, cloud, None, export, sleep=sleep)
    backend.observe_phase = LiveCaseObserver(transport_port.plan, backend._retain)
    return backend.run(approval.consume)
