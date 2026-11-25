#!/usr/bin/env python3
"""Presence-driven live attempt builder for the five-operator harness.

The input is a read-only ``shared_operator_live_collector`` summary.  This
module builds one immutable offline attempt from that already-captured live
evidence, selects adapters from the presence map, and reports absent operators
as **Not run** rather than fabricating observations.
"""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any, Mapping

import gitops_readonly_adapter as gitops
import shared_operator_contract as contract
import shared_operator_reporting as reporting
import sr_iov_readonly_adapter as sr_iov
import storage_readonly_adapter as storage
import virtualization_readonly_adapter as virtualization

LAB = Path(__file__).resolve().parent
RUN_ID = "shared-live-20261119"
ATTEMPT_ID = f"{RUN_ID}-attempt-001"
SUMMARY_SCHEMA = "shared-operator-live-collection-v1"
OPERATORS = ("gitops", "lvms", "virtualization", "local_storage", "sr_iov")
ABSENCE_SCHEMA = "operator-absence-v1"


def _fail(message: str) -> None:
    raise ValueError(message)


def _write(root: Path, name: str, raw: bytes) -> dict[str, str]:
    path = root / name
    path.write_bytes(raw)
    return {"path": name, "sha256": contract.sha256(raw)}


def _canonical(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, indent=2, sort_keys=True).encode("utf-8") + b"\n"


def _assertion_rows(assertions: tuple[tuple[str, str], ...]) -> list[dict[str, str]]:
    return [
        {"id": assertion_id, "scope": scope, "outcome": "Passed"}
        for assertion_id, scope in assertions
    ]


RECORD_KEYS = {
    "gitops": "gitops",
    "lvms": "lvms_storage",
    "virtualization": "virtualization",
    "local_storage": "local_storage",
    "sr_iov": "sr_iov",
}


def _validate_summary(summary: Mapping[str, Any]) -> None:
    if not isinstance(summary, dict) or summary.get("schema") != SUMMARY_SCHEMA:
        _fail("live attempt requires a shared-operator-live-collection-v1 summary")
    presence = summary.get("presence")
    if not isinstance(presence, dict) or set(presence) != set(OPERATORS):
        _fail("live summary must classify exactly the five supported operators")
    records = summary.get("records")
    if not isinstance(records, dict):
        _fail("live summary records must be an object")
    for name in OPERATORS:
        state = presence[name].get("status") if isinstance(presence[name], dict) else None
        if state not in {"present", "not_run", "blocked", "absent_unhealthy"}:
            _fail(f"invalid presence status for {name}: {state}")
    # Fail closed when present but corresponding record absent
    for op in OPERATORS:
        if presence[op].get("status") == "present" and RECORD_KEYS[op] not in records:
            _fail(f"present {op} operator has no {RECORD_KEYS[op]} record")
    if presence["sr_iov"].get("status") == "blocked" and "sr_iov" not in records:
        _fail("blocked SR-IOV operator has no missing-hardware record")


def _operator_entry(
    *,
    case_id: str,
    operator: str,
    source: dict[str, str],
    input_ref: dict[str, str],
    assertions: list[dict[str, str]],
) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "operator": operator,
        "source": source,
        "hooks": {
            "observe": f"{operator}_observe",
            "diagnose": f"{operator}_diagnose",
            "safe_stop": f"{operator}_safe_stop",
            "cleanup": f"{operator}_cleanup",
        },
        "inputs": [input_ref],
        "assertions": assertions,
    }


def _build_attempt(root: Path, summary: Mapping[str, Any], *, run_id: str = RUN_ID, attempt_id: str = ATTEMPT_ID) -> dict[str, Any]:
    _validate_summary(summary)
    presence = summary["presence"]
    records = summary["records"]

    controller_raw = (LAB / "shared_operator_contract.py").read_bytes()
    gitops_adapter_raw = (LAB / "gitops_readonly_adapter.py").read_bytes()
    storage_adapter_raw = (LAB / "storage_readonly_adapter.py").read_bytes()
    virtualization_adapter_raw = (LAB / "virtualization_readonly_adapter.py").read_bytes()
    sr_iov_adapter_raw = (LAB / "sr_iov_readonly_adapter.py").read_bytes()
    absent_source_raw = (LAB / "absent_operator_source.py").read_bytes()
    summary_raw = _canonical(summary)

    controller = _write(root, "controller.py", controller_raw)
    gitops_adapter = _write(root, "gitops_adapter.py", gitops_adapter_raw)
    storage_adapter = _write(root, "lvms_storage_adapter.py", storage_adapter_raw)
    virtualization_adapter = _write(root, "virtualization_adapter.py", virtualization_adapter_raw)
    sr_iov_adapter = _write(root, "sr_iov_adapter.py", sr_iov_adapter_raw)

    artifacts: dict[str, dict[str, str]] = {}
    operators: list[dict[str, Any]] = []

    def absence_input(name: str) -> dict[str, str]:
        record = {
            "schema": ABSENCE_SCHEMA,
            "operator": name,
            "status": presence[name]["status"],
            "reason": presence[name]["reason"],
        }
        raw = _canonical(record)
        ref = _write(root, f"{name}-absence.json", raw)
        artifacts[f"{name}_absence_input"] = {"path": f"{name}-absence.json", "bytes": raw}
        return ref

    def absent_source(name: str) -> dict[str, str]:
        return _write(root, f"{name}_absent_source.py", absent_source_raw)

    # Table-driven present route; absent remains Not run, hardware unavailable Blocked.
    OPERATOR_DEFS = {
        "gitops": {"record_key": "gitops", "adapter": gitops, "case_id": "GITOPS-01", "filename": "gitops.json", "artifact_key": "gitops_input"},
        "lvms": {"record_key": "lvms_storage", "adapter": storage, "case_id": "LVMS-01", "filename": "lvms-storage.json", "artifact_key": "lvms_storage_input"},
        "virtualization": {"record_key": "virtualization", "adapter": virtualization, "case_id": "VIRT-01", "filename": "virtualization.json", "artifact_key": "virtualization_input"},
        "local_storage": {"record_key": "local_storage", "adapter": storage, "case_id": "LSTR-01", "filename": "local-storage.json", "artifact_key": "local_storage_input"},
        "sr_iov": {"record_key": "sr_iov", "adapter": sr_iov, "case_id": "SRIOV-01", "filename": "sr-iov.json", "artifact_key": "sr_iov_input"},
    }

    for op in OPERATORS:
        status = presence[op]["status"]
        cfg = OPERATOR_DEFS[op]
        # Only sr_iov has legitimate blocked path (hardware unavailable) which must run real adapter and never Pass.
        if status == "present" or (op == "sr_iov" and status == "blocked"):
            record_key = cfg["record_key"]
            if record_key not in records:
                _fail(f"present {op} operator has no {record_key} record")
            validated = cfg["adapter"].validate_record(records[record_key])
            # For sr_iov blocked, enforce hardware_present==False so it cannot Pass.
            if op == "sr_iov" and status == "blocked" and validated.get("hardware_present") is not False:
                _fail("blocked SR-IOV record must have hardware_present=false")
            raw = _canonical(validated)
            ref = _write(root, cfg["filename"], raw)
            artifacts[cfg["artifact_key"]] = {"path": cfg["filename"], "bytes": raw}
            operators.append(_operator_entry(
                case_id=cfg["case_id"], operator=op, source={"gitops": gitops_adapter, "lvms": storage_adapter, "virtualization": virtualization_adapter, "local_storage": storage_adapter, "sr_iov": sr_iov_adapter}[op],
                input_ref=ref, assertions=_assertion_rows(cfg["adapter"].ASSERTIONS),
            ))
        elif status in ("not_run", "absent_unhealthy"):
            ref = absence_input(op)
            operators.append(_operator_entry(
                case_id=cfg["case_id"], operator=op, source=absent_source(op),
                input_ref=ref,
                assertions=[{"id": "operator_resources_present", "scope": "workload", "outcome": "Passed"}],
            ))
        elif status == "blocked":
            # Non-SR-IOV blocked is inconsistent; fail closed rather than silently Not run or Pass.
            _fail(f"blocked status is only valid for sr_iov, got blocked for {op}")
        else:
            _fail(f"invalid presence status for {op}: {status}")

    config = {
        "schema": contract.SCHEMA,
        "mode": "offline",
        "identity": {
            "harness": contract.HARNESS,
            "run_id": run_id,
            "attempt_id": attempt_id,
            "controller_revision": controller["sha256"],
        },
        "controller": {"name": contract.CONTROLLER_NAME, "source": controller},
        "operators": operators,
        "limits": {
            "deadline_seconds": 600,
            "operation_timeout_seconds": 30,
            "safe_stop_reserve_seconds": 60,
            "diagnostic_timeout_seconds": 30,
        },
        "authorization": {"receipts": [], "runtime_allowed": False},
    }
    manifest_raw = _canonical(config)
    (root / "attempt.json").write_bytes(manifest_raw)
    artifacts.update({
        "collected_summary": {"path": "live-collected-summary.json", "bytes": summary_raw},
        "gitops_adapter_source": {"path": "gitops_adapter.py", "bytes": gitops_adapter_raw},
        "lvms_storage_adapter_source": {"path": "lvms_storage_adapter.py", "bytes": storage_adapter_raw},
        "virtualization_adapter_source": {"path": "virtualization_adapter.py", "bytes": virtualization_adapter_raw},
        "sr_iov_adapter_source": {"path": "sr_iov_adapter.py", "bytes": sr_iov_adapter_raw},
        "absent_operator_source": {"path": "gitops_absent_source.py", "bytes": absent_source_raw},
    })
    return {
        "manifest_raw": manifest_raw,
        "config": config,
        "artifacts": artifacts,
    }


def run_live_attempt(
    summary: Mapping[str, Any], output_dir: Path | str, *, run_id: str = RUN_ID,
    attempt_id: str = ATTEMPT_ID, export_attempt_inputs: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build and execute one presence-driven attempt from a live summary."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        built = _build_attempt(root, summary, run_id=run_id, attempt_id=attempt_id)
        config = contract.load_attempt_config(root / "attempt.json")
        # Hooks must match presence that wired real adapters; blocked only for sr_iov.
        hooks: dict[str, dict[str, Any]] = {}
        for op_name, mod in [("gitops", gitops), ("lvms", storage), ("virtualization", virtualization), ("local_storage", storage), ("sr_iov", sr_iov)]:
            st = summary["presence"].get(op_name, {}).get("status")
            rec_key = RECORD_KEYS.get(op_name, op_name)
            if st == "present" and rec_key in summary.get("records", {}):
                hooks[op_name] = mod.adapter()
            elif op_name == "sr_iov" and st == "blocked" and "sr_iov" in summary.get("records", {}):
                hooks[op_name] = sr_iov.adapter()
        result = contract.run_attempt(config, hooks)
        if export_attempt_inputs:
            exported = {artifact["path"] for artifact in built["artifacts"].values()}
            for index, (path, raw) in enumerate(sorted(config.snapshot.items())):
                if path not in exported:
                    built["artifacts"][f"snapshot_{index}"] = {"path": path, "bytes": raw}
        manifest = reporting.write_reports(
            result,
            output_dir,
            attempt_manifest=built["manifest_raw"],
            extra_artifacts=built["artifacts"],
        )
        return result, manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--run-id", default=RUN_ID)
    parser.add_argument("--attempt-id", default=ATTEMPT_ID)
    args = parser.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    result, manifest = run_live_attempt(summary, args.output, run_id=args.run_id, attempt_id=args.attempt_id)
    print(json.dumps({
        "output": str(args.output.resolve()),
        "overall": result["overall"],
        "summary": result["summary"],
        "result_sha256": manifest["result_sha256"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
