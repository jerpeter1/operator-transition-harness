import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import observation_protocol as protocol


class ObservationProtocolTests(unittest.TestCase):
    def setUp(self):
        self.historical = protocol.make_protocol("gitops-full-20261112", 7200)
        self.new = protocol.make_protocol("gitops-full-20261113-serial", 10800)

    def test_supported_historical_and_new_protocols_are_isolated(self):
        self.assertEqual(self.historical["remote_root"], "/home/ec2-user/gitops-full-gobase-20261112")
        self.assertEqual(self.historical["storage_root"], "/var/lib/libvirt/images/gitops-full-20261112")
        self.assertEqual(self.new["remote_root"], "/home/ec2-user/gitops-full-20261113-serial")
        self.assertEqual(self.new["storage_root"], "/var/lib/libvirt/images/gitops-full-20261113-serial")
        self.assertEqual(protocol.validate_protocol(self.new), self.new)
        with self.assertRaises(ValueError):
            protocol.make_protocol("gitops-full-20261112", 10800)

    def test_unknown_keys_and_run_path_mismatch_are_rejected(self):
        altered = copy.deepcopy(self.new)
        altered["comment"] = "not in schema"
        with self.assertRaises(ValueError):
            protocol.validate_protocol(altered)
        altered = copy.deepcopy(self.new)
        altered["remote_root"] = "/home/ec2-user/another-run"
        with self.assertRaises(ValueError):
            protocol.validate_protocol(altered)
        altered = copy.deepcopy(self.new)
        altered["run"] = "gitops-full-20261112"
        with self.assertRaises(ValueError):
            protocol.validate_protocol(altered)

    def test_booleans_are_not_accepted_as_integer_fields(self):
        altered = copy.deepcopy(self.new)
        altered["duration_seconds"] = True
        with self.assertRaises(ValueError):
            protocol.validate_protocol(altered)
        altered = copy.deepcopy(self.new)
        altered["max_in_flight"] = True
        with self.assertRaises(ValueError):
            protocol.validate_protocol(altered)

    def test_header_and_declared_digest_are_bound_to_protocol(self):
        digest = protocol.protocol_sha256(self.new)
        header = {"type": "start", "model": "fixed-cadence-bounded",
                  "started_utc": "2026-11-13T17:00:00.123456Z",
                  "duration_seconds": 10800.0, "interval_seconds": 1.0,
                  "timeout_seconds": 5.0, "max_in_flight": 6}
        self.assertIsNone(protocol.validate_header(self.new, header, declared_sha256=digest))
        with self.assertRaises(ValueError):
            protocol.validate_header(self.new, header, declared_sha256="0" * 64)
        with self.assertRaises(ValueError):
            protocol.validate_header(self.new, {**header, "duration_seconds": 7200}, declared_sha256=digest)
        with self.assertRaises(ValueError):
            protocol.validate_header(self.new, {**header, "timeout_seconds": 5.1}, declared_sha256=digest)
        for bad_value in (True, float("nan"), float("inf"), 10800.5):
            with self.subTest(duration_seconds=bad_value), self.assertRaises(ValueError):
                protocol.validate_header(self.new, {**header, "duration_seconds": bad_value}, declared_sha256=digest)
        with self.assertRaises(ValueError):
            protocol.validate_header(self.new, {**header, "started_utc": "2026-11-13T17:00:00"}, declared_sha256=digest)

    def test_argv_requires_exact_values_and_rejects_duplicates(self):
        argv = ["probe-http.py", "--duration", "10800", "--interval=1", "--timeout", "5",
                "--max-in-flight", "6"]
        self.assertIsNone(protocol.validate_process_argv(self.new, argv))
        with self.assertRaises(ValueError):
            protocol.validate_process_argv(self.new, argv + ["--duration", "10800"])
        with self.assertRaises(ValueError):
            protocol.validate_process_argv(self.new, [*argv[:-1], "5"])
        with self.assertRaises(ValueError):
            protocol.validate_process_argv(self.new, ["probe-http.py", "--duration=10801", *argv[3:]])

    def test_natural_end_and_launch_budget_boundary(self):
        start = datetime(2026, 11, 13, 17, 0, tzinfo=timezone.utc)
        end = start + timedelta(seconds=10800)
        self.assertEqual(protocol.natural_end(self.new, start), end)
        self.assertIsNone(protocol.validate_launch_budget(
            self.new, proposed_start_utc=start, parking_start_utc=end + timedelta(seconds=1200)))
        with self.assertRaises(ValueError):
            protocol.validate_launch_budget(
                self.new, proposed_start_utc=start, parking_start_utc=end + timedelta(seconds=1199))
        with self.assertRaises(ValueError):
            protocol.natural_end(self.new, "2026-11-13T17:00:00")
        with self.assertRaises(ValueError):
            protocol.validate_launch_budget(
                self.new, proposed_start_utc=start, parking_start_utc="2026-11-13T20:20:00")

    def test_delayed_first_mutation_uses_original_header_without_resetting_budget(self):
        result = protocol.validate_first_mutation_budget(
            self.new, original_start_utc="2026-11-12T21:33:59+00:00",
            baseline_start_utc="2026-11-12T21:33:59+00:00",
            parking_start_utc="2026-11-13T00:56:30+00:00", now_utc="2026-11-12T22:00:00+00:00")
        self.assertEqual(result["observation_end_utc"], "2026-11-13T00:33:59+00:00")
        self.assertEqual(result["post_reserve_end_utc"], "2026-11-13T00:53:59+00:00")
        self.assertEqual(result["first_node_health_cutoff_utc"], "2026-11-12T23:31:59+00:00")
        self.assertTrue(result["legacy_duration_from_mutation_gate_would_refuse"])

    def test_mutation_rejects_shifted_header_missing_reserve_and_exhausted_cutoff(self):
        arguments = dict(original_start_utc="2026-11-12T21:33:59+00:00",
                         baseline_start_utc="2026-11-12T21:33:59+00:00",
                         parking_start_utc="2026-11-13T00:56:30+00:00",
                         now_utc="2026-11-12T22:00:00+00:00")
        for key, changed in (
            ("original_start_utc", "2026-11-12T21:34:00+00:00"),
            ("parking_start_utc", "2026-11-13T00:53:58+00:00"),
            ("now_utc", "2026-11-12T23:31:59+00:00"),
            ("now_utc", "2026-11-12T23:32:00+00:00"),
            ("now_utc", "2026-11-12T21:33:58+00:00"),
        ):
            with self.subTest(key=key, changed=changed), self.assertRaises(ValueError):
                protocol.validate_first_mutation_budget(self.new, **dict(arguments, **{key: changed}))

    def test_manifest_file_requires_regular_nonsymlink_mode_0600(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "protocol.json"
            path.write_text(json.dumps(self.new), encoding="utf-8")
            path.chmod(0o600)
            self.assertEqual(protocol.load_protocol(path), self.new)
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                protocol.load_protocol(path)
            path.chmod(0o600)
            link = Path(temp) / "protocol-link.json"
            link.symlink_to(path)
            with self.assertRaises(ValueError):
                protocol.load_protocol(link)

    def test_manifest_file_rejects_duplicate_json_keys_and_mutated_declaration(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "protocol.json"
            path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
            path.chmod(0o600)
            with self.assertRaises(ValueError):
                protocol.load_protocol(path)
            altered = copy.deepcopy(self.new)
            altered["timeout_seconds"] = 6
            path.write_text(json.dumps(altered), encoding="utf-8")
            with self.assertRaises(ValueError):
                protocol.load_protocol(path)


if __name__ == "__main__":
    unittest.main()
