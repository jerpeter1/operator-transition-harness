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


if __name__ == "__main__":
    unittest.main()
