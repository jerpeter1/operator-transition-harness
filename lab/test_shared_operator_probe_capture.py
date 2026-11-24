import contextlib
from dataclasses import replace
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import lvms_data_probe as writer
import operator_lifecycle_evidence as evidence
import operator_probe_capture as capture
import shared_operator_lifecycle as lifecycle


class ProbeCaptureTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.binding = capture.Binding("attempt-001", "fixture", "VIRT-01", "vm-uid", "probe-uid")
        self.data, self.witness = self.root / "data", self.root / "witness"
        # Exercise the real writer's filesystem operations without tying the number
        # of records to wall-clock scheduling on an overloaded CI worker.
        simulated_time = Mock(monotonic=Mock(side_effect=[0, 0, 0.01, 0.05, 0.06, 0.1]))
        with contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")), \
                patch.object(writer, "time", simulated_time):
            count = writer.write_probe(self.data, self.binding.run_id, 0.08, 0.01, self.witness)
        self.assertEqual(count, 2)
        self.count = count

    def verify(self, **kwargs):
        return capture.capture(self.data, self.witness, self.binding,
                               **({"boundary": self.count, "prefix_end": 1} | kwargs))

    def test_real_writer_receipt_binds_exact_capture_bytes_and_workload(self):
        verified = self.verify()
        self.assertEqual(verified["run_id"], self.binding.run_id)
        self.assertEqual(verified["data_sha256"], hashlib.sha256(self.data.read_bytes()).hexdigest())
        self.assertEqual(verified["witness_sha256"], hashlib.sha256(self.witness.read_bytes()).hexdigest())
        with self.assertRaises(capture.WorkloadIntegrityFailure):
            capture.capture(self.data, self.witness, replace(self.binding, workload_uid="replacement"),
                            boundary=self.count, prefix_end=1)

    def test_missing_independent_witness_is_not_acknowledged_data_loss(self):
        with self.assertRaisesRegex(evidence.EvidenceUnavailable, "does not cover"):
            self.verify(boundary=self.count + 1)

    def test_available_witness_and_corrupt_data_is_failure(self):
        rows = self.data.read_bytes().splitlines()
        first = json.loads(rows[0])
        first["payload"] = "bad"
        self.data.write_bytes(b"\n".join([writer.canonical(first), *rows[1:]]) + b"\n")
        with self.assertRaises(capture.WorkloadIntegrityFailure):
            self.verify()

    def test_rejects_torn_capture_and_data_witness_same_inode(self):
        alias = self.root / "witness-alias"
        os.link(self.data, alias)
        with self.assertRaisesRegex(evidence.EvidenceUnavailable, "distinct"):
            capture.capture(self.data, alias, self.binding, boundary=self.count, prefix_end=1)
        self.witness.write_bytes(self.witness.read_bytes()[:-1])
        with self.assertRaisesRegex(evidence.EvidenceUnavailable, "incomplete"):
            self.verify()

    def test_cli_lifecycle_export_rebuilds_receipts_from_exact_bytes(self):
        path = self.root / "attempt"
        report = lifecycle.run_lifecycle(path, "witnessed-local")
        self.assertEqual(report["overall"], "Passed")
        result = json.loads((path / "observations/result.json").read_bytes())
        by_operator = {r["operator"]: r for r in result["cases"]}
        for op, case_id in (("virtualization", "VIRT-01"), ("local_storage", "LSTR-01")):
            self.assertEqual(by_operator[op]["verdict"], "Passed")
            case = evidence.CaseEvidence(case_id, report["attempt_id"], "synthetic-fixtures")
            for phase in ("setup", "start_probes"):
                case.add(phase, json.loads((path / f"{op}-{phase}.json").read_bytes()))
            for phase, boundary in (("checkpoint", 3), ("assert_after", 6)):
                recorded = json.loads((path / f"{op}-{phase}.json").read_bytes())
                metadata = {key: value for key, value in recorded["body"].items() if key != "probe"}
                base = f"{case_id.lower()}-{phase}"
                rebuilt = capture.add_phase(case, phase, metadata, recorded["sample_tick"],
                                            path / f"{base}-data.jsonl", path / f"{base}-witness.jsonl",
                                            boundary=boundary)
                self.assertEqual(recorded, rebuilt)
            before, after = case.continuity()
            self.assertEqual(before, after)
            self.assertEqual(case.body("assert_after")["probe"]["last_sequence"], 6)
