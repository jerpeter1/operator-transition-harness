#!/usr/bin/env python3
"""Run a deterministic offline five-operator harness smoke.

The run uses four real read-only operator adapters (Virtualization, LVMS
storage, Local Storage, SR-IOV) plus one clearly labeled synthetic GitOps
failure adapter.  It performs no cloud, SSH, Kubernetes, libvirt, subprocess,
or cluster operation and does not authorize live runtime.  Expected overall is
Failed (GitOps synthetic failure) with 3 Passed, 1 Failed, 1 Blocked.
"""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any, Mapping

import shared_operator_contract as contract
import gitops_offline_smoke_adapter as gitops_smoke
import shared_operator_reporting as reporting
import sr_iov_readonly_adapter as sr_iov
import storage_readonly_adapter as storage
import virtualization_readonly_adapter as virtualization

LAB = Path(__file__).resolve().parent
FIXTURES = LAB.parent / "fixtures" / "shared-operator-smoke"
RUN_ID = "shared-offline-smoke-20261119"
ATTEMPT_ID = f"{RUN_ID}-attempt-001"


def _write(root: Path, name: str, raw: bytes) -> dict[str, str]:
    path = root / name
    path.write_bytes(raw)
    return {"path": name, "sha256": contract.sha256(raw)}


def _assertion_rows(assertions) -> list[dict[str, str]]:
    return [
        {"id": assertion_id, "scope": scope, "outcome": "Passed"}
        for assertion_id, scope in assertions
    ]


def _build_attempt(root: Path) -> tuple[bytes, bytes, bytes, bytes, bytes, bytes, bytes, bytes, bytes, bytes]:
    controller_raw = (LAB / "shared_operator_contract.py").read_bytes()
    virtualization_adapter_raw = (LAB / "virtualization_readonly_adapter.py").read_bytes()
    gitops_adapter_raw = (LAB / "gitops_offline_smoke_adapter.py").read_bytes()
    storage_adapter_raw = (LAB / "storage_readonly_adapter.py").read_bytes()
    sr_iov_adapter_raw = (LAB / "sr_iov_readonly_adapter.py").read_bytes()
    virtualization_raw = (FIXTURES / "virtualization.json").read_bytes()
    gitops_raw = (FIXTURES / "gitops-failure.json").read_bytes()
    lvms_storage_raw = (FIXTURES / "lvms-storage.json").read_bytes()
    local_storage_raw = (FIXTURES / "local-storage.json").read_bytes()
    sr_iov_raw = (FIXTURES / "sr-iov-missing.json").read_bytes()

    source = _write(root, "controller.py", controller_raw)
    virtualization_adapter = _write(
        root, "virtualization_adapter.py", virtualization_adapter_raw
    )
    gitops_adapter = _write(root, "gitops_smoke_adapter.py", gitops_adapter_raw)
    # Storage adapter is shared by LVMS and Local Storage but bound via distinct
    # file paths so each operator's source digest is explicit and auditable.
    lvms_storage_adapter = _write(
        root, "lvms_storage_adapter.py", storage_adapter_raw
    )
    local_storage_adapter = _write(
        root, "local_storage_adapter.py", storage_adapter_raw
    )
    sr_iov_adapter = _write(root, "sr_iov_adapter.py", sr_iov_adapter_raw)

    virtualization_input = _write(root, "virtualization.json", virtualization_raw)
    gitops_input = _write(root, "gitops-failure.json", gitops_raw)
    lvms_storage_input = _write(root, "lvms-storage.json", lvms_storage_raw)
    local_storage_input = _write(root, "local-storage.json", local_storage_raw)
    sr_iov_input = _write(root, "sr-iov-missing.json", sr_iov_raw)

    config = {
        "schema": contract.SCHEMA,
        "mode": "offline",
        "identity": {
            "harness": contract.HARNESS,
            "run_id": RUN_ID,
            "attempt_id": ATTEMPT_ID,
            "controller_revision": source["sha256"],
        },
        "controller": {"name": contract.CONTROLLER_NAME, "source": source},
        "operators": [
            {
                "case_id": "GITOPS-01",
                "operator": "gitops",
                "source": gitops_adapter,
                "hooks": {
                    "observe": "gitops_smoke_observe",
                    "diagnose": "gitops_smoke_diagnose",
                    "safe_stop": "gitops_smoke_safe_stop",
                    "cleanup": "gitops_smoke_cleanup",
                },
                "inputs": [gitops_input],
                "assertions": [
                    {"id": "workload_before", "scope": "workload", "outcome": "Passed"},
                    {"id": "platform_condition", "scope": "platform", "outcome": "Passed"},
                    {"id": "workload_after", "scope": "workload", "outcome": "Passed"},
                ],
            },
            {
                "case_id": "VIRT-01",
                "operator": "virtualization",
                "source": virtualization_adapter,
                "hooks": {
                    "observe": "virtualization_observe",
                    "diagnose": "virtualization_diagnose",
                    "safe_stop": "virtualization_safe_stop",
                    "cleanup": "virtualization_cleanup",
                },
                "inputs": [virtualization_input],
                "assertions": _assertion_rows(virtualization.ASSERTIONS),
            },
            {
                "case_id": "LVMS-01",
                "operator": "lvms",
                "source": lvms_storage_adapter,
                "hooks": {
                    "observe": "storage_observe",
                    "diagnose": "storage_diagnose",
                    "safe_stop": "storage_safe_stop",
                    "cleanup": "storage_cleanup",
                },
                "inputs": [lvms_storage_input],
                "assertions": _assertion_rows(storage.ASSERTIONS),
            },
            {
                "case_id": "LSTR-01",
                "operator": "local_storage",
                "source": local_storage_adapter,
                "hooks": {
                    "observe": "storage_observe",
                    "diagnose": "storage_diagnose",
                    "safe_stop": "storage_safe_stop",
                    "cleanup": "storage_cleanup",
                },
                "inputs": [local_storage_input],
                "assertions": _assertion_rows(storage.ASSERTIONS),
            },
            {
                "case_id": "SRIOV-01",
                "operator": "sr_iov",
                "source": sr_iov_adapter,
                "hooks": {
                    "observe": "sr_iov_observe",
                    "diagnose": "sr_iov_diagnose",
                    "safe_stop": "sr_iov_safe_stop",
                    "cleanup": "sr_iov_cleanup",
                },
                "inputs": [sr_iov_input],
                "assertions": _assertion_rows(sr_iov.ASSERTIONS),
            },
        ],
        "limits": {
            "deadline_seconds": 600,
            "operation_timeout_seconds": 30,
            "safe_stop_reserve_seconds": 60,
            "diagnostic_timeout_seconds": 30,
        },
        "authorization": {"receipts": [], "runtime_allowed": False},
    }
    manifest_raw = json.dumps(config, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    (root / "attempt.json").write_bytes(manifest_raw)
    return (
        manifest_raw, controller_raw, virtualization_adapter_raw,
        gitops_adapter_raw, storage_adapter_raw, sr_iov_adapter_raw,
        virtualization_raw, gitops_raw, lvms_storage_raw, local_storage_raw,
        sr_iov_raw,
    )


def run_smoke(output_dir: Path | str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build, execute, and report the offline smoke attempt."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (
            manifest_raw, _controller_raw, virtualization_adapter_raw,
            gitops_adapter_raw, storage_adapter_raw, sr_iov_adapter_raw,
            virtualization_raw, gitops_raw, lvms_storage_raw, local_storage_raw,
            sr_iov_raw,
        ) = _build_attempt(root)
        config = contract.load_attempt_config(root / "attempt.json")
        hooks = {
            "virtualization": virtualization.adapter(),
            "gitops": gitops_smoke.adapter(),
            "lvms": storage.adapter(),
            "local_storage": storage.adapter(),
            "sr_iov": sr_iov.adapter(),
        }
        result = contract.run_attempt(config, hooks)
        manifest = reporting.write_reports(
            result,
            output_dir,
            attempt_manifest=manifest_raw,
            extra_artifacts={
                "virtualization_input": {
                    "path": "virtualization.json", "bytes": virtualization_raw
                },
                "gitops_failure_input": {
                    "path": "gitops-failure.json", "bytes": gitops_raw
                },
                "lvms_storage_input": {
                    "path": "lvms-storage.json", "bytes": lvms_storage_raw
                },
                "local_storage_input": {
                    "path": "local-storage.json", "bytes": local_storage_raw
                },
                "sr_iov_missing_input": {
                    "path": "sr-iov-missing.json", "bytes": sr_iov_raw
                },
                "virtualization_adapter_source": {
                    "path": "virtualization_adapter.py",
                    "bytes": virtualization_adapter_raw,
                },
                "gitops_smoke_adapter_source": {
                    "path": "gitops_smoke_adapter.py",
                    "bytes": gitops_adapter_raw,
                },
                "lvms_storage_adapter_source": {
                    "path": "lvms_storage_adapter.py",
                    "bytes": storage_adapter_raw,
                },
                "local_storage_adapter_source": {
                    "path": "local_storage_adapter.py",
                    "bytes": storage_adapter_raw,
                },
                "sr_iov_adapter_source": {
                    "path": "sr_iov_adapter.py",
                    "bytes": sr_iov_adapter_raw,
                },
            },
        )
        return result, manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result, manifest = run_smoke(args.output)
    print(json.dumps({
        "output": str(args.output.resolve()),
        "overall": result["overall"],
        "summary": result["summary"],
        "result_sha256": manifest["result_sha256"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
