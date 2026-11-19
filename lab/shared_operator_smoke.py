#!/usr/bin/env python3
"""Run a deterministic offline shared-controller smoke demonstration.

The run uses one real read-only Virtualization adapter and one clearly labeled
synthetic GitOps failure adapter.  It performs no cloud, SSH, Kubernetes,
libvirt, subprocess, or cluster operation and does not authorize live runtime.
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


def _build_attempt(root: Path) -> tuple[bytes, bytes, bytes, bytes, bytes, bytes]:
    controller_raw = (LAB / "shared_operator_contract.py").read_bytes()
    virtualization_adapter_raw = (LAB / "virtualization_readonly_adapter.py").read_bytes()
    gitops_adapter_raw = (LAB / "gitops_offline_smoke_adapter.py").read_bytes()
    virtualization_raw = (FIXTURES / "virtualization.json").read_bytes()
    gitops_raw = (FIXTURES / "gitops-failure.json").read_bytes()
    source = _write(root, "controller.py", controller_raw)
    virtualization_adapter = _write(
        root, "virtualization_adapter.py", virtualization_adapter_raw
    )
    gitops_adapter = _write(root, "gitops_smoke_adapter.py", gitops_adapter_raw)
    virtualization_input = _write(root, "virtualization.json", virtualization_raw)
    gitops_input = _write(root, "gitops-failure.json", gitops_raw)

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
        gitops_adapter_raw, virtualization_raw, gitops_raw,
    )


def run_smoke(output_dir: Path | str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build, execute, and report the offline smoke attempt."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (
            manifest_raw, _controller_raw, virtualization_adapter_raw,
            gitops_adapter_raw, virtualization_raw, gitops_raw,
        ) = _build_attempt(root)
        config = contract.load_attempt_config(root / "attempt.json")
        hooks = {
            "virtualization": virtualization.adapter(),
            "gitops": gitops_smoke.adapter(),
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
                "virtualization_adapter_source": {
                    "path": "virtualization_adapter.py",
                    "bytes": virtualization_adapter_raw,
                },
                "gitops_smoke_adapter_source": {
                    "path": "gitops_smoke_adapter.py",
                    "bytes": gitops_adapter_raw,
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
