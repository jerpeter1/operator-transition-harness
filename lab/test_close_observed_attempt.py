import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from types import SimpleNamespace

import close_observed_attempt as close
import observation_protocol


class CloseObservedAttemptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "workspace"
        self.repo = self.project / "repos" / "transition-readiness"
        self.repo_lab = self.repo / "lab"
        self.repo_lab.mkdir(parents=True)
        shutil.copy2(Path(__file__).resolve().parent / "collect_retained_inventory.py",
                     self.repo_lab / "collect_retained_inventory.py")
        self.lab = self.project / "lab"
        self.previous = self.lab / "private" / close.OLD_RUN
        self.next_run = self.lab / "private" / "gitops-full-20261113-serial"
        self.previous.mkdir(parents=True)
        self.next_run.mkdir(parents=True)
        self.previous.chmod(0o700)
        self.next_run.chmod(0o700)
        self.runtime = self.project / close.PUBLIC_RUNTIME
        self.runtime.mkdir(parents=True)
        source_runtime = Path(__file__).resolve().parent / "retained-gitops-run-20261112"
        self.park_source = (source_runtime / "park.py").read_text()
        (self.runtime / "park.py").write_text(self.park_source)
        (self.previous / "park.py").write_text(self.park_source)
        shutil.copy2(source_runtime / "source-manifest.json", self.runtime / "source-manifest.json")
        self.protocol = observation_protocol.make_protocol("gitops-full-20261113-serial", 10800)
        (self.next_run / "run-protocol.json").write_text(json.dumps(self.protocol))
        (self.next_run / "run-protocol.json").chmod(0o600)
        (self.next_run / "generated-source-manifest.json").write_text(json.dumps({
            "run": self.protocol["run"], "source_only": True,
            "observation_protocol_sha256": observation_protocol.protocol_sha256(self.protocol),
            "files": {},
        }))
        self._write_completion()

    def tearDown(self):
        self.temp.cleanup()

    def _write_completion(self, *, header=None, summary=None, receipt=None, outcome=None):
        header = header or {
            "type": "start", "model": "fixed-cadence-bounded",
            "started_utc": close.EXPECTED_START.isoformat(),
            "duration_seconds": 7200.0, "interval_seconds": 1.0,
            "timeout_seconds": 5.0, "max_in_flight": 6,
        }
        summary = summary or {
            "type": "summary", "model": "fixed-cadence-bounded",
            "finished_utc": (close.EXPECTED_END + dt.timedelta(seconds=2)).isoformat(),
            "observation_complete": True, "interrupted": False,
            "considered_slots": 7200,
        }
        raw = (json.dumps(header, separators=(",", ":")) + "\n" +
               json.dumps({"type": "sample", "slot": 7199}, separators=(",", ":")) + "\n" +
               json.dumps(summary, separators=(",", ":")) + "\n").encode()
        (self.previous / "http-continuous.jsonl").write_bytes(raw)
        receipt = receipt or {
            "observed_utc": (close.EXPECTED_END + dt.timedelta(seconds=5)).isoformat(),
            "summary": summary, "sha256": hashlib.sha256(raw).hexdigest(),
        }
        (self.previous / "http-natural-completion.json").write_text(json.dumps(receipt))
        outcome = outcome or {
            "run": close.OLD_RUN, "status": "Incomplete",
            "stage": "Before topology confirmation",
            "http_observation_complete": True,
            "third_node_boot_attempted": False,
            "topology_confirmation_invoked": False,
            "no_case_clock_reset": True,
        }
        (self.previous / "attempt-outcome.json").write_text(json.dumps(outcome))
        return raw, header, summary, receipt, outcome

    def test_valid_natural_completion_binds_raw_hash_header_summary_and_outcome(self):
        raw, _, summary, _, _ = self._write_completion()
        result = close.validate_natural_completion(self.previous)
        self.assertEqual(result["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(result["summary"], summary)
        self.assertEqual(result["started_utc"], close.EXPECTED_START.isoformat())

    def test_rejects_raw_hash_summary_or_attempt_state_mismatch(self):
        _, _, summary, receipt, _ = self._write_completion()
        cases = [
            (dict(receipt, sha256="0" * 64), summary, None),
            (dict(receipt, summary={**summary, "considered_slots": 7199}), summary, None),
            (None, {**summary, "interrupted": True}, None),
            (None, {**summary, "observation_complete": False}, None),
            (None, {**summary, "considered_slots": 7199}, None),
            (None, {**summary, "finished_utc": (close.EXPECTED_END - dt.timedelta(seconds=1)).isoformat()}, None),
            (None, summary, {"status": "Failed"}),
            (None, summary, {"run": close.OLD_RUN, "status": "Incomplete",
                             "stage": "Before topology confirmation", "third_node_boot_attempted": True,
                             "topology_confirmation_invoked": False, "no_case_clock_reset": True}),
            (None, summary, {"run": close.OLD_RUN, "status": "Incomplete",
                             "stage": "Before topology confirmation", "third_node_boot_attempted": False,
                             "topology_confirmation_invoked": True, "no_case_clock_reset": True}),
            (None, summary, {"run": close.OLD_RUN, "status": "Incomplete",
                             "stage": "Before topology confirmation", "third_node_boot_attempted": False,
                             "topology_confirmation_invoked": False, "no_case_clock_reset": False}),
        ]
        for changed_receipt, changed_summary, changed_outcome in cases:
            with self.subTest(case=(changed_receipt, changed_summary, changed_outcome)):
                outcome = changed_outcome or {
                    "run": close.OLD_RUN, "status": "Incomplete",
                    "stage": "Before topology confirmation",
                    "third_node_boot_attempted": False,
                    "topology_confirmation_invoked": False,
                    "no_case_clock_reset": True,
                }
                self._write_completion(summary=changed_summary, receipt=changed_receipt,
                                       outcome=outcome)
                with self.assertRaises(close.CloseError):
                    close.validate_natural_completion(self.previous)

    def test_rejects_changed_header_fields_and_late_completion_receipt(self):
        good = {
            "type": "start", "model": "fixed-cadence-bounded",
            "started_utc": close.EXPECTED_START.isoformat(),
            "duration_seconds": 7200, "interval_seconds": 1,
            "timeout_seconds": 5, "max_in_flight": 6,
        }
        for key, value in (("started_utc", "2026-11-12T17:46:01.102004+00:00"),
                           ("duration_seconds", 7201), ("interval_seconds", 2),
                           ("timeout_seconds", 4), ("max_in_flight", 7),
                           ("model", "other")):
            with self.subTest(field=key):
                header = dict(good, **{key: value})
                self._write_completion(header=header)
                with self.assertRaises(close.CloseError):
                    close.validate_natural_completion(self.previous)
        late = (close.COMPLETION_DEADLINE + dt.timedelta(seconds=1)).isoformat()
        self._write_completion(receipt={
            "observed_utc": late,
            "summary": {"type": "summary", "model": "fixed-cadence-bounded",
                        "finished_utc": late, "observation_complete": True,
                        "interrupted": False, "considered_slots": 7200},
            "sha256": "0" * 64,
        })
        with self.assertRaises(close.CloseError):
            close.validate_natural_completion(self.previous)

    def test_wait_times_out_at_fixed_deadline_without_writing_or_restarting(self):
        now = close.COMPLETION_DEADLINE
        sleeps = []
        (self.previous / "http-natural-completion.json").unlink()
        with self.assertRaises(TimeoutError):
            close.wait_for_natural_completion(
                self.previous, clock=lambda: now, sleep=sleeps.append)
        self.assertEqual(sleeps, [])
        self.assertFalse((self.previous / "http-completion-follower-start.json").exists())

    def test_preserved_park_hashes_must_match_public_manifest(self):
        verified = close.verify_preserved_park(self.project, self.previous)
        self.assertEqual(verified, self.park_source)
        (self.previous / "park.py").write_text(self.park_source + "# changed\n")
        with self.assertRaises(close.CloseError):
            close.verify_preserved_park(self.project, self.previous)

    def test_render_adds_only_guard_and_pre_stop_inventory_hook(self):
        argv = ["python3", "/workspace/repos/transition-readiness/lab/collect_retained_inventory.py",
                "--previous-run-dir", "/workspace/lab/private/previous",
                "--output-dir", "/workspace/lab/private/new", "--project-root", "/workspace"]
        rendered = close.render_park_source(self.park_source, argv)
        self.assertTrue(rendered.startswith("# BEGIN close-observed-attempt natural-completion proof guard"))
        guard_end = "# END close-observed-attempt natural-completion proof guard\n"
        self.assertIn("_close_validate(_close_here)", rendered)
        self.assertLess(rendered.index("_close_validate(_close_here)"), rendered.index("from remote import run,HERE"))
        self.assertLess(rendered.index("# END close-observed-attempt retained inventory collection"),
                        rendered.index("args=['aws'"))
        self.assertIn("timeout=180", rendered)
        self.assertIn("retained-inventory-collection.json", rendered)
        self.assertIn("sudo virsh shutdown", rendered)
        self.assertNotIn("virsh destroy", rendered)
        self.assertNotIn("kill -9", rendered)
        remainder = rendered.split(guard_end, 1)[1]
        start = remainder.index("# BEGIN close-observed-attempt retained inventory collection\n")
        end_marker = "# END close-observed-attempt retained inventory collection\n"
        end = remainder.index(end_marker, start) + len(end_marker)
        unpatched = remainder[:start] + remainder[end:]
        self.assertEqual(unpatched, self.park_source)
        self.assertEqual((self.runtime / "park.py").read_text(), self.park_source)

    def test_actual_inventory_hook_runs_with_mocked_subprocess_and_writes_receipt(self):
        argv = ["python3", "/collector.py", "--previous-run-dir", "/previous",
                "--output-dir", "/next", "--project-root", "/workspace"]
        rendered = close.render_park_source(self.park_source, argv)
        start = rendered.index("# BEGIN close-observed-attempt retained inventory collection\n")
        end_marker = "# END close-observed-attempt retained inventory collection\n"
        end = rendered.index(end_marker, start) + len(end_marker)
        snippet = rendered[start:end]
        (self.previous / "retained-inventory-collection.json").unlink(missing_ok=True)
        calls = []
        runner = lambda *args, **kwargs: calls.append((args, kwargs)) or SimpleNamespace(
            returncode=0, stdout="inventory complete", stderr="")
        exec(compile(snippet, "<inventory-hook>", "exec"), {
            "subprocess": SimpleNamespace(run=runner), "dt": close.dt,
            "HERE": self.previous, "json": json, "os": close.os, "print": lambda *a, **k: None,
        })
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0][0], argv)
        self.assertEqual(calls[0][1]["timeout"], 180)
        receipt = json.loads((self.previous / "retained-inventory-collection.json").read_text())
        self.assertEqual(receipt["exit"], 0)
        self.assertEqual(receipt["stdout"], "inventory complete")

    def test_inventory_hook_failure_records_receipt_and_does_not_raise(self):
        rendered = close.render_park_source(self.park_source, ["python3", "collector"])
        start = rendered.index("# BEGIN close-observed-attempt retained inventory collection\n")
        end_marker = "# END close-observed-attempt retained inventory collection\n"
        end = rendered.index(end_marker, start) + len(end_marker)
        snippet = rendered[start:end]
        (self.previous / "retained-inventory-collection.json").unlink(missing_ok=True)

        def timed_out(*_args, **_kwargs):
            raise TimeoutError("inventory timed out")

        exec(compile(snippet, "<inventory-hook>", "exec"), {
            "subprocess": SimpleNamespace(run=timed_out), "dt": close.dt,
            "HERE": self.previous, "json": json, "os": close.os, "print": lambda *a, **k: None,
        })
        receipt = json.loads((self.previous / "retained-inventory-collection.json").read_text())
        self.assertIsNone(receipt["exit"])
        self.assertEqual(receipt["error"], "TimeoutError")

    def test_park_executor_handles_successful_and_propagates_failed_exit(self):
        close.execute_park_source("raise SystemExit(0)\n", self.previous)
        close.execute_park_source("raise SystemExit(None)\n", self.previous)
        with self.assertRaises(SystemExit) as raised:
            close.execute_park_source("raise SystemExit(7)\n", self.previous)
        self.assertEqual(raised.exception.code, 7)

    def test_workspace_preflight_binds_real_collector_path_and_cli_without_execution(self):
        result = close.preflight_close(self.project, self.previous, self.next_run)
        self.assertEqual(result[0], self.project.resolve())
        self.assertEqual(result[1], self.previous.resolve())
        collector_argv = close.render_park_source(self.park_source, [
            "python3", str(close.verify_inventory_collector(self.project)),
            "--previous-run-dir", str(self.previous.resolve()),
            "--output-dir", str(self.next_run.resolve()),
            "--project-root", str(self.project.resolve()),
        ])
        self.assertIn("--output-dir", collector_argv)
        self.assertNotIn("--next-run-dir", collector_argv)
        self.assertEqual((self.runtime / "park.py").read_text(), self.park_source)

    def test_exclusive_intent_precedes_wait_and_mocked_execution(self):
        events = []

        def wait(directory):
            events.append("wait")
            self.assertTrue((directory / "close-attempt-intent.json").is_file())
            return close.validate_natural_completion(directory)

        def execute(source, directory):
            events.append("execute")
            self.assertIn("_close_validate(_close_here)", source)
            self.assertEqual(directory, self.previous.resolve())

        result = close.close_observed_attempt(
            self.project, self.previous, self.next_run,
            wait_fn=wait, execute_fn=execute,
            clock=lambda: close.COMPLETION_DEADLINE,
        )
        self.assertEqual(events, ["wait", "execute"])
        self.assertEqual(result["run"], close.OLD_RUN)
        self.assertEqual(json.loads((self.previous / "close-attempt-intent.json").read_text())["next_run"],
                         self.protocol["run"])

    def test_existing_intent_refuses_without_waiting_or_execution(self):
        (self.previous / "close-attempt-intent.json").write_text("{}")
        called = []
        with self.assertRaisesRegex(close.CloseError, "already exists"):
            close.close_observed_attempt(
                self.project, self.previous, self.next_run,
                wait_fn=lambda *_: called.append("wait"),
                execute_fn=lambda *_: called.append("execute"),
            )
        self.assertEqual(called, [])

    def test_rejects_wrong_previous_directory_and_non_10800_next_declaration(self):
        other = self.lab / "private" / "other-run"
        other.mkdir()
        other.chmod(0o700)
        with self.assertRaisesRegex(close.CloseError, "exact preserved private run"):
            close.validate_run_directories(self.project, other, self.next_run)
        altered = dict(self.protocol, duration_seconds=7200)
        (self.next_run / "run-protocol.json").write_text(json.dumps(altered))
        with self.assertRaisesRegex(close.CloseError, "10,800-second"):
            close.validate_run_directories(self.project, self.previous, self.next_run)


if __name__ == "__main__":
    unittest.main()
