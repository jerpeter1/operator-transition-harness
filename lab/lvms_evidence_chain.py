#!/usr/bin/env python3
"""Offline LVMS evidence-chain validator.

This module never contacts a cloud, SSH host, cluster, or libvirt instance.
It validates the local evidence mirror, source-stage closures, preserved
archives, and explicitly accounted Window15-Window18 preservation gaps.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import tarfile
from pathlib import Path
from typing import Any

import lvms_evidence_mirror as mirror

SOURCE_WINDOWS = tuple(range(5, 19))
REVIEW_REQUIRED_WINDOWS = frozenset(range(14, 19))

# Window08 reconciliation: original stage is preserved as historical drift;
# the reconciled stage is authoritative and binds the post-manifest update.
RECONCILED_STAGES = {8: "window08-source-stage-reconciled-v1"}
WINDOW08_RECONCILIATION = {
    "original_stage": "window08-source-stage",
    "reconciled_stage": "window08-source-stage-reconciled-v1",
    "affected_rel": "ha-source-v1/park-final-ha-window08-v3.py",
    "old_sha256": "aa9fe7e317ef5e098c43fd198b566bc8509a5e8af297b0477d43fa0f9dce9aed",
    "new_sha256": "efc2795f43f6ad339879f96334e4e2ca88c02bf56124212b2af834f5847ea981",
    "receipt_rel": "window08-source-stage-reconciled-v1/source-change-receipt.json",
    "receipt_schema": "lvms-window08-source-change-receipt-v1",
    "transport_log_rel": "transport-logs/ssh-20261117T220028-ee089848b53749d8b639106a7372e4ff.json",
    "transport_log_sha256": "bdbd39cbefd8145a72c165dcdf61d0e278b9382ec6fcf45a07546e727ae7a8a6",
}

EXPECTED_GAPS = {
    "case-window-15": {
        "kind": "directory",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "case-window-16": {
        "kind": "directory",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "case-window-17": {
        "kind": "directory",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "case-window-18": {
        "kind": "directory",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "lvms-window15-authorization.sha256": {
        "kind": "file",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "lvms-window16-authorization.sha256": {
        "kind": "file",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "lvms-window17-authorization.sha256": {
        "kind": "file",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "lvms-window18-authorization.sha256": {
        "kind": "file",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "lvms03-window15-outcome.json": {
        "kind": "file",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "lvms03-window16-outcome.json": {
        "kind": "file",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "lvms03-window17-outcome.json": {
        "kind": "file",
        "reason": "not_retrieved",
        "disposition": "pending",
    },
    "lvms03-window18-outcome.json": {
        "kind": "file",
        "reason": "not_retrieved",
        "claimed_sha256": "8d83e5a894d3666377299f030e792b02e9d80f4010f09db6f8f7b22c421153ee",
        "claim_source": "transport-logs/ssh-20261118T052639-3ca5030535b841ff9b5ba11f5f11b200.json",
        "disposition": "pending",
    },
    "case-window-18/lvms-final-ha-stop-window18-v3-result.json": {
        "kind": "file",
        "reason": "not_retrieved",
        "claimed_sha256": "8c3890ae06ce2674a523aabaf8df265e9202b3909fcd6d3ffe67b55beec89607",
        "claim_source": "transport-logs/ssh-20261118T053836-2926b795e64b4be58e4f5a50bd634699.json",
        "disposition": "pending",
    },
}

for window in range(9, 19):
    EXPECTED_GAPS[f"case-window{window:02d}-evidence-*.tar.gz"] = {
        "kind": "pattern",
        "reason": "never_produced",
        "disposition": "recorded",
    }


def sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def _safe_member(name: str) -> bool:
    if not name or name.startswith("/") or "\\" in name:
        return False
    parts = name.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def _validate_source_manifest(root: Path, manifest_rel: str) -> dict[str, Any]:
    manifest_path = root / manifest_rel
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise ValueError(f"{manifest_rel}: source manifest is missing or unsafe")
    value = read_json(manifest_path)
    schema = value.get("schema")
    files = value.get("files_sha256")
    if not isinstance(schema, str) or not schema.endswith("source-manifest-v1"):
        raise ValueError(f"{manifest_rel}: unexpected source-manifest schema")
    if not isinstance(files, dict) or not files:
        raise ValueError(f"{manifest_rel}: files_sha256 must be a nonempty object")

    source_dir = manifest_path.parent
    mismatches: list[str] = []
    unsafe: list[str] = []
    for name, expected in files.items():
        if not isinstance(name, str) or not mirror._is_safe_rel_posix(name):
            unsafe.append(name)
            continue
        if not isinstance(expected, str) or len(expected) != 64:
            unsafe.append(name)
            continue
        path = source_dir / name
        if path.is_symlink() or not path.is_file():
            mismatches.append(name)
            continue
        if sha_file(path) != expected:
            mismatches.append(name)

    actual_py = {
        path.name
        for path in source_dir.iterdir()
        if path.is_file() and not path.is_symlink() and path.suffix == ".py"
    }
    expected_names = set(files)
    extra_py = sorted(actual_py - expected_names)
    missing_py = sorted(expected_names - actual_py)
    if unsafe or mismatches or extra_py or missing_py:
        raise ValueError(
            f"{manifest_rel}: source closure failed "
            f"(unsafe={unsafe}, mismatch={mismatches}, extra={extra_py}, missing={missing_py})"
        )
    return {
        "manifest": manifest_rel,
        "schema": schema,
        "file_count": len(files),
        "manifest_sha256": sha_file(manifest_path),
    }


def _validate_source_review(root: Path, window: int, cleanup: dict, ha: dict) -> dict[str, Any]:
    review_rel = f"window{window:02d}-source-stage/source-review.json"
    review_path = root / review_rel
    if window not in REVIEW_REQUIRED_WINDOWS:
        return {"review": review_rel, "required": False, "status": "not_required"}
    if not review_path.is_file() or review_path.is_symlink():
        raise ValueError(f"{review_rel}: required source review is missing or unsafe")
    review = read_json(review_path)
    if review.get("review_complete") is not True or review.get("offline_tests_pass") is not True:
        raise ValueError(f"{review_rel}: source review is incomplete")
    if review.get("cleanup_source_manifest_sha256") != cleanup["manifest_sha256"]:
        raise ValueError(f"{review_rel}: cleanup manifest hash does not bind")
    if review.get("ha_source_manifest_sha256") != ha["manifest_sha256"]:
        raise ValueError(f"{review_rel}: HA manifest hash does not bind")

    tests = review.get("offline_tests")
    if not isinstance(tests, list) or not tests:
        raise ValueError(f"{review_rel}: offline_tests must be a nonempty list")
    test_dir = review_path.parent / "tests"
    for name in tests:
        if not isinstance(name, str) or not mirror._is_safe_rel_posix(name):
            raise ValueError(f"{review_rel}: unsafe offline test path")
        path = test_dir / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{review_rel}: offline test is missing or unsafe: {name}")
    return {
        "review": review_rel,
        "required": True,
        "status": "pass",
        "review_sha256": sha_file(review_path),
        "offline_test_count": len(tests),
    }


def _validate_window08_reconciliation(root: Path) -> dict[str, Any]:
    cfg = WINDOW08_RECONCILIATION
    receipt_path = root / cfg["receipt_rel"]
    if not receipt_path.is_file() or receipt_path.is_symlink():
        raise ValueError(f"{cfg['receipt_rel']}: reconciled source-change receipt is missing or unsafe")
    receipt = read_json(receipt_path)
    if receipt.get("schema") != cfg["receipt_schema"]:
        raise ValueError(f"{cfg['receipt_rel']}: unexpected receipt schema")
    if receipt.get("old_sha256") != cfg["old_sha256"]:
        raise ValueError(f"{cfg['receipt_rel']}: old hash does not match expected drift")
    if receipt.get("new_sha256") != cfg["new_sha256"]:
        raise ValueError(f"{cfg['receipt_rel']}: new hash does not match preserved file")
    if receipt.get("transport_log") != cfg["transport_log_rel"]:
        raise ValueError(f"{cfg['receipt_rel']}: transport log binding mismatch")
    if receipt.get("transport_log_sha256") != cfg["transport_log_sha256"]:
        raise ValueError(f"{cfg['receipt_rel']}: transport log hash mismatch")
    if receipt.get("window") != 8 or receipt.get("review_status") != "reviewed":
        raise ValueError(f"{cfg['receipt_rel']}: receipt is not a reviewed Window08 change")
    if receipt.get("original_stage") != cfg["original_stage"] or receipt.get("reconciled_stage") != cfg["reconciled_stage"]:
        raise ValueError(f"{cfg['receipt_rel']}: source-stage binding mismatch")
    if receipt.get("affected_rel") != cfg["affected_rel"]:
        raise ValueError(f"{cfg['receipt_rel']}: affected file binding mismatch")
    transport_path = root / cfg["transport_log_rel"]
    if not transport_path.is_file() or transport_path.is_symlink():
        raise ValueError(f"{cfg['transport_log_rel']}: transport log is missing or unsafe")
    if sha_file(transport_path) != cfg["transport_log_sha256"]:
        raise ValueError(f"{cfg['transport_log_rel']}: transport log hash does not match receipt")
    reconciled_ha_manifest = root / cfg["reconciled_stage"] / "ha-source-v1" / "source-manifest.json"
    if not reconciled_ha_manifest.is_file() or reconciled_ha_manifest.is_symlink():
        raise ValueError(f"{cfg['reconciled_stage']}/ha-source-v1/source-manifest.json: reconciled manifest is missing or unsafe")
    rdata = read_json(reconciled_ha_manifest)
    if rdata.get("files_sha256", {}).get("park-final-ha-window08-v3.py") != cfg["new_sha256"]:
        raise ValueError(f"{cfg['reconciled_stage']}/ha-source-v1/source-manifest.json: reconciled hash not applied")
    original_ha_manifest = root / cfg["original_stage"] / "ha-source-v1" / "source-manifest.json"
    if not original_ha_manifest.is_file() or original_ha_manifest.is_symlink():
        raise ValueError(f"{cfg['original_stage']}/ha-source-v1/source-manifest.json: original manifest is missing or unsafe")
    odata = read_json(original_ha_manifest)
    if odata.get("files_sha256", {}).get("park-final-ha-window08-v3.py") != cfg["old_sha256"]:
        raise ValueError(f"{cfg['original_stage']}/ha-source-v1/source-manifest.json: original manifest should retain stale hash")
    return {
        "receipt": cfg["receipt_rel"],
        "receipt_sha256": sha_file(receipt_path),
        "old_sha256": cfg["old_sha256"],
        "new_sha256": cfg["new_sha256"],
        "transport_log": cfg["transport_log_rel"],
        "transport_log_sha256": cfg["transport_log_sha256"],
        "status": "pass",
    }


def _validate_historical_window08_drift(root: Path) -> dict[str, Any]:
    cfg = WINDOW08_RECONCILIATION
    stage = cfg["original_stage"]
    try:
        _validate_source_manifest(root, f"{stage}/ha-source-v1/source-manifest.json")
        return {"stage": stage, "status": "unexpected_pass", "note": "original stage unexpectedly validates; drift not preserved"}
    except Exception as exc:
        msg = str(exc)
        if "park-final-ha-window08-v3.py" in msg and "mismatch" in msg:
            return {"stage": stage, "status": "recorded_drift", "error": f"{type(exc).__name__}: {exc}"}
        return {"stage": stage, "status": "fail", "error": f"{type(exc).__name__}: {exc}"}


def validate_source_closures(root: Path, windows=SOURCE_WINDOWS) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for window in windows:
        original_stage = f"window{window:02d}-source-stage"
        authoritative_stage = RECONCILED_STAGES.get(window, original_stage)
        # Use reconciled stage as authoritative if its directory exists
        stage = authoritative_stage if (root / authoritative_stage).is_dir() else original_stage
        try:
            cleanup = _validate_source_manifest(
                root, f"{stage}/cleanup-source-v1/source-manifest.json"
            )
            ha = _validate_source_manifest(
                root, f"{stage}/ha-source-v1/source-manifest.json"
            )
            review = _validate_source_review(root, window, cleanup, ha)
            entry: dict[str, Any] = {
                "window": window,
                "stage": stage,
                "status": "pass",
                "cleanup": cleanup,
                "ha": ha,
                "review": review,
            }
            if window == 8 and (root / WINDOW08_RECONCILIATION["reconciled_stage"]).is_dir():
                entry["authoritative_stage"] = stage
                entry["original_stage"] = WINDOW08_RECONCILIATION["original_stage"]
                entry["reconciled_stage"] = WINDOW08_RECONCILIATION["reconciled_stage"]
                entry["reconciliation"] = _validate_window08_reconciliation(root)
                entry["historical_drift"] = _validate_historical_window08_drift(root)
            results.append(entry)
        except Exception as exc:
            err_entry: dict[str, Any] = {
                "window": window,
                "stage": stage,
                "status": "fail",
                "error": f"{type(exc).__name__}: {exc}",
            }
            if window == 8 and (root / WINDOW08_RECONCILIATION["reconciled_stage"]).is_dir():
                err_entry["authoritative_stage"] = stage
                err_entry["original_stage"] = WINDOW08_RECONCILIATION["original_stage"]
                err_entry["reconciled_stage"] = WINDOW08_RECONCILIATION["reconciled_stage"]
            results.append(err_entry)
    return results


def _receipt_name(archive: Path) -> str:
    if archive.name.endswith(".tar.gz"):
        return archive.name[:-len(".tar.gz")] + ".tar.receipt.json"
    return archive.name + ".receipt.json"


def validate_archive(root: Path, archive_rel: str) -> dict[str, Any]:
    archive_path = root / archive_rel
    receipt_path = root / _receipt_name(archive_path)
    if not archive_path.is_file() or archive_path.is_symlink():
        raise ValueError(f"{archive_rel}: archive is missing or unsafe")
    if not receipt_path.is_file() or receipt_path.is_symlink():
        raise ValueError(f"{archive_rel}: receipt is missing or unsafe")

    receipt = read_json(receipt_path)
    archive_sha = sha_file(archive_path)
    if receipt.get("archive_sha256") != archive_sha:
        raise ValueError(f"{archive_rel}: archive hash mismatch")

    member_hashes: dict[str, str] = {}
    member_sizes: dict[str, int] = {}
    unsafe_members: list[str] = []
    with tarfile.open(archive_path, "r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                if member.issym() or member.islnk():
                    unsafe_members.append(member.name)
                continue
            if not _safe_member(member.name):
                unsafe_members.append(member.name)
                continue
            stream = tar.extractfile(member)
            if stream is None:
                unsafe_members.append(member.name)
                continue
            digest = hashlib.sha256()
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
            member_hashes[member.name] = digest.hexdigest()
            member_sizes[member.name] = member.size

        manifest_member = tar.extractfile("evidence-manifest.json")
        if manifest_member is None:
            raise ValueError(f"{archive_rel}: evidence-manifest.json is missing")
        manifest_raw = manifest_member.read()
        manifest_sha = hashlib.sha256(manifest_raw).hexdigest()
        if receipt.get("manifest_sha256") != manifest_sha:
            raise ValueError(f"{archive_rel}: embedded manifest hash mismatch")
        embedded = json.loads(manifest_raw)
        files = embedded.get("files_sha256")
        if not isinstance(files, dict):
            raise ValueError(f"{archive_rel}: embedded files_sha256 is invalid")
        expected_members = set(files) | {"evidence-manifest.json"}
        if set(member_hashes) != expected_members:
            raise ValueError(f"{archive_rel}: archive member set differs from embedded manifest")
        mismatches = sorted(
            name for name, expected in files.items() if member_hashes.get(name) != expected
        )
        if mismatches:
            raise ValueError(f"{archive_rel}: member hash mismatches: {mismatches}")
        if unsafe_members:
            raise ValueError(f"{archive_rel}: unsafe archive members: {unsafe_members}")

    file_count = len(files)
    uncompressed = sum(member_sizes[name] for name in files)
    if receipt.get("file_count") != file_count:
        raise ValueError(f"{archive_rel}: receipt file_count mismatch")
    if receipt.get("uncompressed_bytes") != uncompressed:
        raise ValueError(f"{archive_rel}: receipt uncompressed_bytes mismatch")
    if receipt.get("locally_reverified_files") != file_count:
        raise ValueError(f"{archive_rel}: receipt locally_reverified_files mismatch")

    return {
        "archive": archive_rel,
        "receipt": _receipt_name(archive_path),
        "status": "pass",
        "file_count": file_count,
        "uncompressed_bytes": uncompressed,
        "archive_sha256": archive_sha,
        "manifest_sha256": manifest_sha,
    }


def validate_archives(root: Path) -> list[dict[str, Any]]:
    archives = sorted(
        path.relative_to(root).as_posix()
        for path in root.glob("*.tar.gz")
        if path.is_file() and not path.is_symlink()
    )
    results: list[dict[str, Any]] = []
    for rel in archives:
        try:
            results.append(validate_archive(root, rel))
        except Exception as exc:
            results.append(
                {
                    "archive": rel,
                    "status": "fail",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
    return results


def validate_expected_gaps(root: Path) -> dict[str, Any]:
    accounted: list[dict[str, Any]] = []
    unexpected_present: list[str] = []
    for rel, metadata in sorted(EXPECTED_GAPS.items()):
        if metadata["kind"] == "pattern":
            matches = sorted(path.relative_to(root).as_posix() for path in root.glob(rel))
            if matches:
                unexpected_present.extend(matches)
            else:
                accounted.append({"path": rel, **metadata, "status": "accounted_absent"})
            continue
        path = root / rel
        present = path.exists() or path.is_symlink()
        if present:
            unexpected_present.append(rel)
        else:
            accounted.append({"path": rel, **metadata, "status": "accounted_missing"})
    return {
        "status": "pass" if not unexpected_present else "fail",
        "accounted": accounted,
        "unexpected_present": unexpected_present,
        "completeness": "INCOMPLETE",
        "qualification_reproducibility": "UNVERIFIABLE",
    }


def validate(root: Path, windows=SOURCE_WINDOWS, provided_manifest: Path | None = None) -> dict[str, Any]:
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"evidence root is not a directory: {root}")

    if provided_manifest is not None:
        manifest = mirror.load_manifest(provided_manifest)
        manifest_source = "provided"
    else:
        manifest = mirror.build_manifest(root)
        manifest_source = "generated"
    mirror_result = mirror.validate(
        root, manifest, allow_missing=mirror.default_window_gap_allowlist()
    )
    source_closures = validate_source_closures(root, windows=windows)
    archives = validate_archives(root)
    gaps = validate_expected_gaps(root)

    integrity = (
        mirror_result["ok"]
        and all(item["status"] == "pass" for item in source_closures)
        and all(item["status"] == "pass" for item in archives)
    )
    return {
        "schema": "lvms-offline-evidence-chain-v1",
        "mode": "offline_only",
        "scope": "local_preservation_and_recorded_evidence",
        "run": root.name,
        "root": str(root),
        "validator": {
            "path": str(Path(__file__).resolve()),
            "sha256": sha_file(Path(__file__)),
        },
        "mirror_validator": {
            "path": str(mirror.__file__),
            "sha256": sha_file(Path(mirror.__file__)),
        },
        "result": {
            "integrity": "PASS" if integrity else "FAIL",
            "completeness": gaps["completeness"],
            "qualification_reproducibility": gaps["qualification_reproducibility"],
            "gap_accounting": "PASS" if gaps["status"] == "pass" else "FAIL",
            "live_state": "NOT_CHECKED",
            "runtime_authorized": False,
        },
        "manifest": {
            "source": manifest_source,
            "schema": manifest["schema"],
            "file_count": manifest["file_count"],
            "total_bytes": manifest["total_bytes"],
            "manifest_sha256": manifest["manifest_sha256"],
        },
        "mirror": {
            "ok": mirror_result["ok"],
            "missing": mirror_result["missing"],
            "extra": mirror_result["extra"],
            "changed": mirror_result["changed"],
            "symlink_violations": mirror_result["symlink_violations"],
            "path_escape_violations": mirror_result["path_escape_violations"],
        },
        "source_closures": source_closures,
        "archives": archives,
        "gaps": gaps,
    }


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, help="Validate against an existing mirror manifest")
    parser.add_argument("--manifest-out", type=Path)
    parser.add_argument("--report-out", type=Path)
    args = parser.parse_args(argv)

    report = validate(args.root, provided_manifest=args.manifest)
    if args.manifest_out:
        manifest = mirror.build_manifest(args.root)
        mirror.save_manifest(manifest, args.manifest_out)
    if args.report_out:
        _write_json(args.report_out, report)
    print(json.dumps(report["result"], sort_keys=True))
    return 0 if report["result"]["integrity"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
