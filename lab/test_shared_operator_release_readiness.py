import contextlib
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import shared_operator_release_readiness as readiness


def report():
    return {
        "schema": readiness.SCHEMA,
        "issue": readiness.ISSUE,
        "attempt_id": "discovery-attempt-001",
        "payload_version": "5.1.0-fixture",
        "payload_digest": "sha256:" + "a" * 64,
        "nodes": {"nodes_observed": 3, "kvm_advertising_nodes": 0,
                  "assessment": "Inventory only"},
        "catalog_source": {"image_digest": None, "connection_ready": True,
                           "assessment": "Catalog inventory only"},
        "operators": {
            name: {
                "candidate": {"assessment": "Unverified"},
                "installed": {"assessment": "No matching subscription in the expected namespace"},
                "transition_qualification": "Not run",
            } for name in readiness.OPERATORS
        },
        "issues": {},
        "raw_receipt_sha256": {"platform": "b" * 64},
        "runtime_mutation_authorized": False,
        "assessment": "Discovery only",
    }


def verified_report():
    value = report()
    value["nodes"]["kvm_advertising_nodes"] = 1
    for name in readiness.OPERATORS:
        value["operators"][name] = {
            "candidate": {
                "assessment": "Catalog candidate only; not an installed or supported operator",
                "related_digest_images": ["registry.example.invalid/image@sha256:" + "c" * 64],
                "unresolved_image_reference_count": 0,
            },
            "installed": {
                "assessment": "Installed CSV observed; runtime operand identity not independently verified",
                "succeeded": True,
                "related_digest_images": ["registry.example.invalid/operand@sha256:" + "d" * 64],
            },
            "transition_qualification": "Not run",
        }
    return value


def fixtures():
    return {
        "Virtualization": {
            "node": "worker-0", "guest_name": "fixture-vm", "guest_uuid": "01234567-89ab-cdef-0123-456789abcdef",
            "device_path": "/dev/kvm", "evidence_sha256": "e" * 64,
        },
        "Local Storage": {
            "node": "worker-0", "disk_path": "/dev/disk/by-id/fixture-disk",
            "disk_serial": "SERIAL123", "pv_name": "pvc-fixture", "pvc_name": "fixture-pvc",
            "evidence_sha256": "f" * 64,
        },
        "SR-IOV": {
            "node": "worker-0", "pf_pci": "0000:01:00.0", "vf_pci": "0000:01:00.1",
            "peer_node": "worker-1", "peer_interface": "fixture-peer", "evidence_sha256": "1" * 64,
        },
    }


class ReleaseReadinessTests(unittest.TestCase):
    def test_current_discovery_shape_is_blocked_with_explicit_gaps(self):
        result = readiness.evaluate(report())
        self.assertEqual(result["overall"], "Blocked")
        by_operator = result["operators"]
        self.assertEqual(by_operator["Virtualization"]["status"], "Blocked")
        self.assertIn("zero nodes advertise devices.kubevirt.io/kvm", by_operator["Virtualization"]["reasons"])
        for name in readiness.OPERATORS:
            self.assertEqual(by_operator[name]["status"], "Blocked")
            self.assertIn("catalog candidate is unverified", by_operator[name]["reasons"])
            self.assertIn("installed CSV and operand images are not observed", by_operator[name]["reasons"])
            self.assertIn(f"{name} fixture evidence is missing", by_operator[name]["reasons"])
            self.assertTrue(by_operator[name]["next_actions"])

    def test_verified_report_and_fixtures_are_ready_only_for_separate_authorization(self):
        result = readiness.evaluate(verified_report(), fixtures())
        self.assertEqual(result["overall"], "Ready for separate authorization")
        self.assertTrue(all(row["status"] == "Ready for separate authorization" for row in result["operators"].values()))
        self.assertFalse(result["runtime_mutation_authorized"])
        self.assertIn("no transition was executed", result["assessment"])

    def test_missing_fixture_still_blocks_verified_report(self):
        evidence = fixtures(); del evidence["SR-IOV"]
        result = readiness.evaluate(verified_report(), evidence)
        self.assertEqual(result["overall"], "Blocked")
        self.assertIn("SR-IOV fixture evidence is missing", result["operators"]["SR-IOV"]["reasons"])

    def test_invalid_fixture_is_blocked_without_inventing_readiness(self):
        evidence = fixtures(); evidence["Local Storage"]["disk_path"] = "relative-path"
        result = readiness.evaluate(verified_report(), evidence)
        self.assertEqual(result["operators"]["Local Storage"]["status"], "Blocked")
        self.assertTrue(any(reason.startswith("fixture evidence is invalid:") for reason in result["operators"]["Local Storage"]["reasons"]))

    def test_cli_writes_new_owner_only_decision_and_rejects_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report_path = root / "report.json"
            report_path.write_text(json.dumps(report()))
            report_path.chmod(0o600)
            output = root / "decision.json"
            with patch("sys.argv", ["shared_operator_release_readiness.py",
                                    "--report", str(report_path), "--output", str(output)]):
                status = readiness.main()
            self.assertEqual(status, 0)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            decision = json.loads(output.read_text())
            self.assertEqual(decision["overall"], "Blocked")
            with patch("sys.argv", ["shared_operator_release_readiness.py",
                                    "--report", str(report_path), "--output", str(output)]):
                errors = io.StringIO()
                with contextlib.redirect_stderr(errors):
                    status = readiness.main()
            self.assertEqual(status, 2)
            self.assertIn("output already exists", errors.getvalue())

    def test_cli_prints_decision_and_accepts_fixture_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report_path = root / "report.json"
            report_path.write_text(json.dumps(verified_report()))
            report_path.chmod(0o600)
            fixtures_path = root / "fixtures.json"
            fixtures_path.write_text(json.dumps(fixtures()))
            fixtures_path.chmod(0o600)
            output = io.StringIO()
            with patch("sys.argv", ["shared_operator_release_readiness.py",
                                    "--report", str(report_path),
                                    "--fixtures", str(fixtures_path)]):
                with contextlib.redirect_stdout(output):
                    status = readiness.main()
            self.assertEqual(status, 0)
            decision = json.loads(output.getvalue())
            self.assertEqual(decision["overall"], "Ready for separate authorization")

    def test_report_contract_is_strict(self):
        bad = report(); bad["schema"] = "wrong"; self.assertRaisesRegex(readiness.ReadinessError, "scope", readiness.evaluate, bad)
        bad = report(); bad["surprise"] = True; self.assertRaisesRegex(readiness.ReadinessError, "keys mismatch", readiness.evaluate, bad)
        bad = report(); bad["runtime_mutation_authorized"] = True; self.assertRaisesRegex(readiness.ReadinessError, "runtime mutation", readiness.evaluate, bad)
        bad = report(); bad["operators"]["Virtualization"]["transition_qualification"] = "Passed"; self.assertRaisesRegex(readiness.ReadinessError, "transition_qualification", readiness.evaluate, bad)


if __name__ == "__main__":
    unittest.main()
