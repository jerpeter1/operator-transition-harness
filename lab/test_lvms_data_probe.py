import json
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import lvms_data_probe as probe


class DurableProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = self.root / "pvc" / "records.jsonl"
        self.witness = self.root / "host" / "acks.jsonl"
        self.run = "lvms-case-01-unique"

    def tearDown(self):
        self.temp.cleanup()

    def write_jsonl(self, path, items):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"".join(probe.canonical(item) + b"\n" for item in items))

    def dataset(self, data_sequences=(1, 2), ack_sequences=(1, 2), run=None):
        run = run or self.run
        records = []
        for seq in data_sequences:
            records.append(dict(probe.record_for(run, seq), written_at="2026-11-16T12:00:00+00:00"))
        acks = [{"schema": probe.ACK_SCHEMA, "run_id": run, "sequence": seq,
                 "checksum_sha256": probe.record_for(run, seq)["checksum_sha256"],
                 "acknowledged_at": "2026-11-16T12:00:01+00:00", "restart_id": "writer-a"}
                for seq in ack_sequences]
        self.write_jsonl(self.data, records)
        self.write_jsonl(self.witness, acks)

    def test_valid_records_pass_and_report_restart_identity(self):
        self.dataset()
        result = probe.verify(self.data, self.witness, self.run)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["assessment"], "Passed")
        self.assertEqual(result["acknowledged_records"], result["verified_records"])
        self.assertTrue(result["witness_complete"])
        self.assertEqual(result["acknowledged_high_water"], 2)
        self.assertEqual(result["restart_ids"], ["writer-a"])

    def test_corrupted_acknowledged_content_fails(self):
        self.dataset()
        records = probe.read_jsonl(self.data, "data")
        records[0]["payload"] = "0" * 64
        self.write_jsonl(self.data, records)
        result = probe.verify(self.data, self.witness, self.run)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("sequence 1" in item and "checksum" in item for item in result["errors"]))

    def test_missing_acknowledged_data_fails(self):
        self.dataset(data_sequences=(1,), ack_sequences=(1, 2))
        result = probe.verify(self.data, self.witness, self.run)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("acknowledged sequence 2: data missing" == item for item in result["errors"]))

    def test_unacknowledged_crash_tail_is_reported_without_failure(self):
        self.dataset(data_sequences=(1, 2, 3), ack_sequences=(1, 2))
        result = probe.verify(self.data, self.witness, self.run)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["unacknowledged_tail_sequences"], [3])

    def test_zero_acknowledgements_are_blocked(self):
        self.dataset(data_sequences=(), ack_sequences=())
        result = probe.verify(self.data, self.witness, self.run)
        self.assertEqual(result["assessment"], "Blocked")
        self.assertEqual(result["acknowledged_records"], 0)
        self.assertFalse(result["witness_complete"])

    def test_witness_gap_is_incomplete_even_when_data_exists(self):
        self.dataset(data_sequences=(1, 2, 3), ack_sequences=(1, 3))
        result = probe.verify(self.data, self.witness, self.run, high_water=3)
        self.assertEqual(result["status"], "INCOMPLETE_WITNESS")
        self.assertEqual(result["assessment"], "Blocked")
        self.assertFalse(result["witness_complete"])
        self.assertEqual(result["witness_gaps"], [2])
        self.assertEqual(result["unacknowledged_tail_sequences"], [])

    def test_unterminated_data_tail_after_verified_high_water_is_unacknowledged(self):
        self.dataset(data_sequences=(1, 2), ack_sequences=(1, 2))
        with self.data.open("ab") as stream:
            stream.write(b'{"schema":"lvms-data-record-v1","sequence":3')
        with self.assertRaisesRegex(ValueError, "incomplete JSON"):
            probe.read_jsonl(self.data, "data")
        result = probe.verify(self.data, self.witness, self.run, high_water=2)
        self.assertEqual(result["assessment"], "Passed")
        self.assertTrue(result["data_torn_tail"])
        self.assertTrue(result["unacknowledged_torn_tail"])
        self.assertTrue(any("follows the verified acknowledged high-water" in item
                            for item in result["problems"]))

    def test_unterminated_data_tail_before_acknowledged_high_water_fails(self):
        self.dataset(data_sequences=(1,), ack_sequences=(1, 2))
        with self.data.open("ab") as stream:
            stream.write(b'{"schema":"lvms-data-record-v1","sequence":2')
        result = probe.verify(self.data, self.witness, self.run, high_water=2)
        self.assertEqual(result["assessment"], "Failed")
        self.assertFalse(result["unacknowledged_torn_tail"])
        self.assertTrue(any("acknowledged sequence 2: data missing" in item
                            for item in result["errors"]))

    def test_torn_witness_always_blocks_even_with_explicit_high_water(self):
        self.dataset(data_sequences=(1, 2), ack_sequences=(1, 2))
        with self.witness.open("ab") as stream:
            stream.write(b'{"schema":"lvms-data-ack-v1","sequence":3')
        result = probe.verify(self.data, self.witness, self.run, high_water=2)
        self.assertEqual(result["assessment"], "Blocked")
        self.assertTrue(result["witness_torn_tail"])
        self.assertFalse(result["witness_complete"])

    def test_unterminated_valid_witness_record_is_still_incomplete_capture(self):
        self.dataset(data_sequences=(1,), ack_sequences=(1,))
        self.witness.write_bytes(self.witness.read_bytes().rstrip(b"\n"))
        result = probe.verify(self.data, self.witness, self.run, high_water=1)
        self.assertEqual(result["assessment"], "Blocked")
        self.assertTrue(result["witness_torn_tail"])

    def test_newline_terminated_malformed_data_never_passes(self):
        self.dataset(data_sequences=(1, 2), ack_sequences=(1, 2))
        with self.data.open("ab") as stream:
            stream.write(b'{"broken":}\n')
        result = probe.verify(self.data, self.witness, self.run)
        self.assertEqual(result["assessment"], "Blocked")
        self.assertFalse(result["data_torn_tail"])
        self.assertTrue(any("data evidence" in item for item in result["problems"]))

    def test_high_water_requires_positive_non_boolean_integer(self):
        self.dataset()
        for value in (0, -1, True, 1.5, "2"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "positive integer"):
                probe.verify(self.data, self.witness, self.run, value)

    def test_omitted_run_id_still_rejects_mixed_run_records(self):
        self.dataset(data_sequences=(1,), ack_sequences=(1,))
        data = probe.read_jsonl(self.data, "data")
        second = dict(probe.record_for("other-run", 2), written_at="2026-11-16T12:00:02+00:00")
        self.write_jsonl(self.data, data + [second])
        acks = probe.read_jsonl(self.witness, "witness")
        second_ack = {"schema": probe.ACK_SCHEMA, "run_id": "other-run", "sequence": 2,
                      "checksum_sha256": second["checksum_sha256"],
                      "acknowledged_at": "2026-11-16T12:00:03+00:00", "restart_id": "writer-b"}
        self.write_jsonl(self.witness, acks + [second_ack])
        result = probe.verify(self.data, self.witness)
        self.assertEqual(result["assessment"], "Failed")
        self.assertTrue(any("run_id mismatch" in item for item in result["errors"]))

    def test_run_mismatch_fails(self):
        self.dataset(run="different-run")
        result = probe.verify(self.data, self.witness, self.run)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("run_id mismatch" in item for item in result["errors"]))

    def test_writer_refuses_existing_data_or_witness_paths(self):
        self.data.parent.mkdir(parents=True)
        self.data.write_text("existing\n")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(FileExistsError):
            probe.write_probe(self.data, self.run, 0.01, 0.001)
        self.data.unlink()
        self.witness.parent.mkdir(parents=True)
        self.witness.write_text("existing\n")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(FileExistsError):
            probe.write_probe(self.data, self.run, 0.01, 0.001, self.witness)
        self.assertFalse(self.data.exists())

    def test_writer_creates_fsynced_records_and_acknowledgements(self):
        # A short finite invocation validates the on-disk interchange format.
        from unittest.mock import patch
        output = io.BytesIO()
        with patch.object(probe.sys, "stdout", type("Stdout", (), {"buffer": output})()):
            written = probe.write_probe(self.data, self.run, 0.025, 0.005, self.witness)
        self.assertGreaterEqual(written, 1)
        self.assertEqual(len(probe.read_jsonl(self.data, "data")), written)
        self.assertEqual(len(probe.read_jsonl(self.witness, "witness")), written)
        ack_lines = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([item["sequence"] for item in ack_lines], list(range(1, written + 1)))
        self.assertEqual(probe.verify(self.data, self.witness, self.run)["status"], "PASS")

    def test_natural_cli_completion_retains_requested_and_actual_window(self):
        from unittest.mock import patch
        output, errors = io.BytesIO(), io.StringIO()
        with patch.object(probe.sys, 'stdout', type('Stdout', (), {'buffer': output})()), contextlib.redirect_stderr(errors):
            code = probe.main(['write', '--data', str(self.data), '--run-id', self.run,
                               '--duration', '0.025', '--interval', '0.005'])
        frames = [json.loads(line) for line in output.getvalue().splitlines()]
        receipt = frames[-1]
        self.assertEqual(code, 0)
        self.assertEqual(receipt['requested_duration_seconds'], 0.025)
        self.assertGreaterEqual(receipt['elapsed_seconds'], 0.025)
        self.assertEqual(errors.getvalue(), '')
        self.assertEqual(receipt['event'], 'writer_finished')
        self.assertEqual(receipt['records'], len(frames) - 1)
        self.assertLessEqual(receipt['started_at'], receipt['finished_at'])


if __name__ == "__main__":
    unittest.main()
