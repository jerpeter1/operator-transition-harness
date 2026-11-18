#!/usr/bin/env python3
"""Offline tests for the LVMS evidence-chain validator."""
from __future__ import annotations

import hashlib
import io
import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path

import lvms_evidence_chain as chain
import lvms_evidence_mirror as mirror


def write(root: Path, rel: str, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data, indent=2).encode())


def make_source_stage(root: Path, window: int, review: bool = True):
    stage = f"window{window:02d}-source-stage"
    hashes = {}
    for role in ("cleanup-source-v1", "ha-source-v1"):
        body = b"print('ok')\n"
        name = f"{role}.py"
        write(root, f"{stage}/{role}/{name}", body)
        hashes[role] = hashlib.sha256(body).hexdigest()
        manifest = {
            "schema": "lvms-source-manifest-v1",
            "files_sha256": {name: hashes[role]},
        }
        write(root, f"{stage}/{role}/source-manifest.json", manifest)
    if review:
        manifest_hashes = {
            role: hashlib.sha256(
                (root / stage / role / "source-manifest.json").read_bytes()
            ).hexdigest()
            for role in ("cleanup-source-v1", "ha-source-v1")
        }
        write(
            root,
            f"{stage}/tests/test_window.py",
            b"def test_ok():\n    assert True\n",
        )
        write(
            root,
            f"{stage}/source-review.json",
            {
                "review_complete": True,
                "offline_tests_pass": True,
                "cleanup_source_manifest_sha256": manifest_hashes["cleanup-source-v1"],
                "ha_source_manifest_sha256": manifest_hashes["ha-source-v1"],
                "offline_tests": ["test_window.py"],
            },
        )


def make_archive(root: Path, name: str, files: dict[str, bytes]):
    archive_path = root / name
    manifest = {
        "schema": "lvms-private-case-copy-v1",
        "files_sha256": {
            rel: hashlib.sha256(data).hexdigest() for rel, data in files.items()
        },
    }
    manifest_raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    with tarfile.open(archive_path, "w:gz") as tar:
        info = tarfile.TarInfo("evidence-manifest.json")
        info.size = len(manifest_raw)
        tar.addfile(info, io.BytesIO(manifest_raw))
        for rel, data in files.items():
            info = tarfile.TarInfo(rel)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    receipt = {
        "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
        "file_count": len(files),
        "uncompressed_bytes": sum(len(data) for data in files.values()),
        "manifest_sha256": hashlib.sha256(manifest_raw).hexdigest(),
        "locally_reverified_files": len(files),
    }
    write(root, name[:-len(".tar.gz")] + ".tar.receipt.json", receipt)


class EvidenceChainTests(unittest.TestCase):
    def test_source_closure_and_review(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_source_stage(root, 18)
            result = chain._validate_source_manifest(
                root, "window18-source-stage/cleanup-source-v1/source-manifest.json"
            )
            self.assertEqual(result["file_count"], 1)
            closures = chain.validate_source_closures(root, windows=[18])
            self.assertEqual(len(closures), 1)
            self.assertEqual(closures[0]["review"]["status"], "pass")

    def test_source_closure_rejects_changed_file(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_source_stage(root, 18)
            path = root / "window18-source-stage/cleanup-source-v1/cleanup-source-v1.py"
            path.write_bytes(b"changed\n")
            with self.assertRaisesRegex(ValueError, "source closure failed"):
                chain._validate_source_manifest(
                    root, "window18-source-stage/cleanup-source-v1/source-manifest.json"
                )

    def test_archive_validation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_archive(root, "case-test.tar.gz", {"a.json": b"{}", "dir/b.json": b"[]"})
            result = chain.validate_archive(root, "case-test.tar.gz")
            self.assertEqual(result["status"], "pass")
            self.assertEqual(result["file_count"], 2)

    def test_archive_rejects_member_hash_drift(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_archive(root, "case-test.tar.gz", {"a.json": b"{}"})
            # Corrupt receipt rather than rereading archive to force mismatch path.
            receipt_path = root / "case-test.tar.receipt.json"
            receipt = json.loads(receipt_path.read_text())
            receipt["archive_sha256"] = "0" * 64
            receipt_path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, "archive hash mismatch"):
                chain.validate_archive(root, "case-test.tar.gz")

    def test_expected_gap_accounting(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            result = chain.validate_expected_gaps(root)
            self.assertEqual(result["status"], "pass")
            self.assertEqual(result["completeness"], "INCOMPLETE")
            self.assertEqual(result["qualification_reproducibility"], "UNVERIFIABLE")
            write(root, "lvms03-window18-outcome.json", b"unexpected")
            result = chain.validate_expected_gaps(root)
            self.assertEqual(result["status"], "fail")
            self.assertIn("lvms03-window18-outcome.json", result["unexpected_present"])

    def test_full_validator_reports_incomplete_not_runtime_authorized(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_source_stage(root, 18)
            make_archive(root, "case-test.tar.gz", {"a.json": b"{}"})
            report = chain.validate(root, windows=[18])
            self.assertEqual(report["result"]["integrity"], "PASS")
            self.assertEqual(report["result"]["completeness"], "INCOMPLETE")
            self.assertEqual(report["result"]["qualification_reproducibility"], "UNVERIFIABLE")
            self.assertFalse(report["result"]["runtime_authorized"])



    def test_window08_reconciled_stage_authoritative_and_original_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Create original Window08 stage with stale manifest entry
            orig = "window08-source-stage"
            drift_file = "park-final-ha-window08-v3.py"
            old_body = b"stale\n"
            new_body = b"updated\n"
            old_hash = hashlib.sha256(old_body).hexdigest()
            new_hash = hashlib.sha256(new_body).hexdigest()
            # point validator config to temp values by monkeypatching
            orig_cfg = dict(chain.WINDOW08_RECONCILIATION)
            chain.WINDOW08_RECONCILIATION["old_sha256"] = old_hash
            chain.WINDOW08_RECONCILIATION["new_sha256"] = new_hash
            try:
                # Original stage: file is updated but manifest still has old hash (drift)
                for role in ("cleanup-source-v1", "ha-source-v1"):
                    body = b"print('ok')\n" if role == "cleanup-source-v1" else new_body
                    # For ha we want new_body file but old_hash in manifest to simulate drift
                    if role == "ha-source-v1":
                        write(root, f"{orig}/{role}/{drift_file}", new_body)
                        # also add other files to pass extra check? need to avoid extra_py
                        manifest = {"schema": "lvms-source-manifest-v1", "files_sha256": {drift_file: old_hash}}
                        write(root, f"{orig}/{role}/source-manifest.json", manifest)
                    else:
                        name = f"{role}.py"
                        write(root, f"{orig}/{role}/{name}", body)
                        manifest = {"schema": "lvms-source-manifest-v1", "files_sha256": {name: hashlib.sha256(body).hexdigest()}}
                        write(root, f"{orig}/{role}/source-manifest.json", manifest)

                # Reconciled stage: manifest updated to new_hash
                reconciled = chain.WINDOW08_RECONCILIATION["reconciled_stage"]
                for role in ("cleanup-source-v1", "ha-source-v1"):
                    if role == "ha-source-v1":
                        write(root, f"{reconciled}/{role}/{drift_file}", new_body)
                        manifest = {"schema": "lvms-source-manifest-v1", "files_sha256": {drift_file: new_hash}}
                        write(root, f"{reconciled}/{role}/source-manifest.json", manifest)
                    else:
                        name = f"{role}.py"
                        body = b"print('ok')\n"
                        write(root, f"{reconciled}/{role}/{name}", body)
                        manifest = {"schema": "lvms-source-manifest-v1", "files_sha256": {name: hashlib.sha256(body).hexdigest()}}
                        write(root, f"{reconciled}/{role}/source-manifest.json", manifest)

                # Transport log
                transport_rel = chain.WINDOW08_RECONCILIATION["transport_log_rel"]
                transport_body = b'{"updated": "park-final-ha-window08-v3.py"}'
                write(root, transport_rel, transport_body)
                chain.WINDOW08_RECONCILIATION["transport_log_sha256"] = hashlib.sha256(transport_body).hexdigest()

                # Receipt
                receipt_rel = chain.WINDOW08_RECONCILIATION["receipt_rel"]
                write(root, receipt_rel, {
                    "schema": chain.WINDOW08_RECONCILIATION["receipt_schema"],
                    "old_sha256": old_hash,
                    "new_sha256": new_hash,
                    "transport_log": transport_rel,
                    "transport_log_sha256": hashlib.sha256(transport_body).hexdigest(),
                    "window": 8,
                    "review_status": "reviewed",
                    "original_stage": orig,
                    "reconciled_stage": reconciled,
                    "affected_rel": chain.WINDOW08_RECONCILIATION["affected_rel"],
                })

                closures = chain.validate_source_closures(root, windows=[8])
                self.assertEqual(closures[0]["status"], "pass")
                self.assertEqual(closures[0]["stage"], reconciled)
                self.assertIn("reconciliation", closures[0])
                self.assertEqual(closures[0]["reconciliation"]["status"], "pass")
                self.assertEqual(closures[0]["historical_drift"]["status"], "recorded_drift")

                # Original stage should remain historical drift (not pass)
                with self.assertRaisesRegex(ValueError, "source closure failed"):
                    chain._validate_source_manifest(root, f"{orig}/ha-source-v1/source-manifest.json")
            finally:
                chain.WINDOW08_RECONCILIATION.update(orig_cfg)

    def test_window08_reconciliation_fails_without_receipt(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_source_stage(root, 8)
            reconciled = chain.WINDOW08_RECONCILIATION["reconciled_stage"]
            # Create reconciled dir but no receipt
            (root / reconciled / "ha-source-v1").mkdir(parents=True, exist_ok=True)
            (root / reconciled / "cleanup-source-v1").mkdir(parents=True, exist_ok=True)
            closures = chain.validate_source_closures(root, windows=[8])
            # Should fail because reconciliation receipt missing
            self.assertEqual(closures[0]["status"], "fail")


    # --- Formal unavailable-evidence disposition tests ---
    def _make_unavailable_record(self, root: Path, missing_paths=None, user_decision="move_on_without_retrieval"):
        import lvms_evidence_chain as chain
        if missing_paths is None:
            missing_paths = sorted(chain.REQUIRED_UNAVAILABLE_PATHS)
        reasons = {k: chain.EXPECTED_GAPS[k]["reason"] for k in missing_paths}
        record = {
            "schema": chain.UNAVAILABLE_EVIDENCE_SCHEMA,
            "run": "synthetic-test",
            "subject_windows": [15, 16, 17, 18],
            "missing_paths": missing_paths,
            "reasons": reasons,
            "search_evidence": {
                "searched_locations": ["lab/private/lvms-full-20261116-policy1", "Git history", "checkpoints"],
                "transport_logs_claiming_hashes": ["transport-logs/ssh-20261118T052639-3ca5030535b841ff9b5ba11f5f11b200.json"],
                "time_machine_snapshots": "denied by macOS privacy",
                "result": "no_copies_found",
                "search_utc": "2026-11-18T17:51:00Z",
                "search_method": "bounded_local_search_no_cloud_no_ssh",
            },
            "user_decision": user_decision,
            "user_decision_time": "2026-11-18T18:00:00Z",
            "effective_time": "2026-11-18T18:00:00Z",
            "record_created_utc": "2026-11-18T18:00:00Z",
            "created_by": "test",
            "notes": "synthetic unavailable disposition",
        }
        write(root, chain.UNAVAILABLE_EVIDENCE_REL, record)
        return record

    def test_unavailable_record_yields_complete_with_unavailable_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_source_stage(root, 18)
            self._make_unavailable_record(root)
            gaps = chain.validate_expected_gaps(root)
            self.assertEqual(gaps["completeness"], "COMPLETE_WITH_UNAVAILABLE_EVIDENCE")
            self.assertEqual(gaps["gap_accounting"], "PASS")
            self.assertEqual(gaps["qualification_reproducibility"], "UNVERIFIABLE")
            self.assertEqual(gaps["unavailable_evidence"]["status"], "pass")
            # Full validator should reflect same qualification invariant
            report = chain.validate(root, windows=[18])
            self.assertEqual(report["result"]["completeness"], "COMPLETE_WITH_UNAVAILABLE_EVIDENCE")
            self.assertEqual(report["result"]["gap_accounting"], "PASS")
            self.assertEqual(report["result"]["qualification_reproducibility"], "UNVERIFIABLE")
            self.assertFalse(report["result"]["runtime_authorized"])

    def test_unavailable_record_fails_when_gap_missing_from_record(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_source_stage(root, 18)
            # Omit one required path
            incomplete = sorted(chain.REQUIRED_UNAVAILABLE_PATHS)[:-1]
            self._make_unavailable_record(root, missing_paths=incomplete)
            gaps = chain.validate_expected_gaps(root)
            self.assertEqual(gaps["status"], "fail")
            self.assertEqual(gaps["gap_accounting"], "FAIL")
            self.assertEqual(gaps["completeness"], "INCOMPLETE")
            self.assertEqual(gaps["unavailable_evidence"]["status"], "fail")

    def test_unavailable_record_fails_when_unexpected_file_present(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_source_stage(root, 18)
            self._make_unavailable_record(root)
            # Create an unexpected file that the record claims is unavailable
            write(root, "lvms03-window18-outcome.json", b"unexpected present")
            gaps = chain.validate_expected_gaps(root)
            self.assertEqual(gaps["status"], "fail")
            self.assertEqual(gaps["gap_accounting"], "FAIL")
            self.assertIn("lvms03-window18-outcome.json", gaps["unexpected_present"])
            self.assertEqual(gaps["unavailable_evidence"]["status"], "fail")

    def test_qualification_remains_unverifiable_even_with_valid_record(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_source_stage(root, 18)
            make_archive(root, "case-test.tar.gz", {"a.json": b"{}"})
            self._make_unavailable_record(root)
            report = chain.validate(root, windows=[18])
            self.assertEqual(report["result"]["integrity"], "PASS")
            self.assertNotEqual(report["result"]["qualification_reproducibility"], "PASS")
            self.assertEqual(report["result"]["qualification_reproducibility"], "UNVERIFIABLE")

    def test_gap_accounting_fails_without_covering_all_expected_gaps(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            make_source_stage(root, 18)
            # No record at all - completeness stays INCOMPLETE but gap_accounting passes provisionally
            gaps = chain.validate_expected_gaps(root)
            self.assertEqual(gaps["completeness"], "INCOMPLETE")
            # With record that has wrong user_decision, should fail
            self._make_unavailable_record(root, user_decision="approved")
            gaps2 = chain.validate_expected_gaps(root)
            self.assertEqual(gaps2["unavailable_evidence"]["status"], "fail")
            self.assertEqual(gaps2["gap_accounting"], "FAIL")

if __name__ == "__main__":
    unittest.main()
