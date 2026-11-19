#!/usr/bin/env python3
"""Offline tests for the shared five-operator transition contract."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import shared_operator_contract as uut


class AttemptConfigTests(unittest.TestCase):
    def _write(self, root: Path, name: str, value) -> dict[str, str]:
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        path = root / name
        path.write_bytes(raw)
        return {"path": name, "sha256": uut.sha256(raw)}

    def _operator(self, root: Path, case_id: str, operator: str):
        source = self._write(root, f"{operator}-adapter.py", b"# adapter\n")
        return {
            "case_id": case_id,
            "operator": operator,
            "source": source,
            "hooks": {
                "observe": f"observe_{operator}",
                "diagnose": f"diagnose_{operator}",
                "safe_stop": f"safe_stop_{operator}",
                "cleanup": f"cleanup_{operator}",
            },
            "inputs": [self._write(root, f"{operator}.json", {"operator": operator})],
            "assertions": [
                {"id": "workload_before", "scope": "workload", "outcome": "Passed"},
                {"id": "platform_condition", "scope": "platform", "outcome": "Passed"},
                {"id": "workload_after", "scope": "workload", "outcome": "Passed"},
            ],
        }

    def _config(self, root: Path, *, mode: str = "offline", runtime_allowed: bool = False):
        source = self._write(root, "controller.py", b"# shared controller\n")
        config = {
            "schema": uut.SCHEMA,
            "mode": mode,
            "identity": {
                "harness": uut.HARNESS,
                "run_id": "operator-transition-20261119",
                "attempt_id": "operator-transition-20261119-attempt-001",
                "controller_revision": source["sha256"],
            },
            "controller": {"name": uut.CONTROLLER_NAME, "source": source},
            "operators": [
                self._operator(root, "GITOPS-01", "gitops"),
                self._operator(root, "LVMS-01", "lvms"),
                self._operator(root, "VIRT-01", "virtualization"),
                self._operator(root, "LSTOR-01", "local_storage"),
                self._operator(root, "SRIOV-01", "sr_iov"),
            ],
            "limits": {
                "deadline_seconds": 600,
                "operation_timeout_seconds": 30,
                "safe_stop_reserve_seconds": 60,
                "diagnostic_timeout_seconds": 30,
            },
            "authorization": {
                "receipts": [],
                "runtime_allowed": runtime_allowed,
            },
        }
        if mode == "live":
            config["authorization"]["receipts"] = [
                self._write(root, "authorization.json", {"scope": "live"})
            ]
        manifest = root / "attempt.json"
        manifest.write_text(json.dumps(config, indent=2))
        return manifest, config

    def test_five_operator_fixture_loads_and_freezes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, raw = self._config(root)
            config = uut.load_attempt_config(manifest)
            self.assertEqual(config.mode, "offline")
            self.assertEqual(len(config.operators), 5)
            self.assertEqual(
                [item["operator"] for item in config.operators],
                ["gitops", "lvms", "virtualization", "local_storage", "sr_iov"],
            )
            self.assertEqual(config.digest, uut.sha256(uut.canonical_bytes(raw)))
            config.validate_snapshot()
            with self.assertRaises(TypeError):
                config.raw["identity"]["attempt_id"] = "mutated"
            with self.assertRaises((TypeError, AttributeError)):
                config.operators.append("mutated")

    def test_unknown_top_level_field_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, raw = self._config(root)
            raw["surprise"] = True
            (root / "attempt.json").write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "extra=\\['surprise'\\]"):
                uut.load_attempt_config(manifest)

    def test_live_mode_requires_authorization(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, raw = self._config(root, mode="live", runtime_allowed=False)
            (root / "attempt.json").write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "live mode requires"):
                uut.load_attempt_config(manifest)

    def test_offline_mode_cannot_authorize_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, raw = self._config(root, runtime_allowed=True)
            (root / "attempt.json").write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "offline mode cannot"):
                uut.load_attempt_config(manifest)

    def test_deadline_must_exceed_reserves(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, raw = self._config(root)
            raw["limits"]["deadline_seconds"] = 100
            (root / "attempt.json").write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "deadline must exceed"):
                uut.load_attempt_config(manifest)

    def test_path_escape_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, raw = self._config(root)
            raw["operators"][0]["inputs"][0]["path"] = "../escape.json"
            (root / "attempt.json").write_text(json.dumps(raw))
            with self.assertRaisesRegex(ValueError, "escapes"):
                uut.load_attempt_config(manifest)

    def test_input_hash_drift_rejected_on_load(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self._config(root)
            (root / "gitops.json").write_text('{"operator": "changed"}')
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                uut.load_attempt_config(manifest)

    def test_snapshot_survives_file_drift_after_load(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self._config(root)
            config = uut.load_attempt_config(manifest)
            (root / "gitops.json").write_text('{"operator": "changed"}')
            config.validate_snapshot()
            self.assertEqual(
                json.loads(config.snapshot["gitops.json"])["operator"], "gitops"
            )

    def test_retry_uses_new_identity_and_same_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, _ = self._config(root)
            first = uut.load_attempt_config(manifest)
            second = first.next_attempt(
                "operator-transition-20261119-attempt-002"
            )
            self.assertEqual(first.attempt_id, "operator-transition-20261119-attempt-001")
            self.assertEqual(second.attempt_id, "operator-transition-20261119-attempt-002")
            self.assertNotEqual(first.digest, second.digest)
            self.assertIs(second.snapshot, first.snapshot)
            second.validate_snapshot()
            with self.assertRaisesRegex(ValueError, "new attempt identity"):
                first.next_attempt(first.attempt_id)


class SharedControllerTests(unittest.TestCase):
    def _load_config(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)

        def write(name: str, value) -> dict[str, str]:
            raw = value if isinstance(value, bytes) else json.dumps(value).encode()
            (root / name).write_bytes(raw)
            return {"path": name, "sha256": uut.sha256(raw)}

        source = write("controller.py", b"# shared controller\n")

        def operator(case_id: str, name: str):
            source = write(f"{name}-adapter.py", b"# adapter\n")
            return {
                "case_id": case_id,
                "operator": name,
                "source": source,
                "hooks": {
                    "observe": f"observe_{name}",
                    "diagnose": f"diagnose_{name}",
                    "safe_stop": f"safe_stop_{name}",
                    "cleanup": f"cleanup_{name}",
                },
                "inputs": [write(f"{name}.json", {"operator": name})],
                "assertions": [
                    {"id": "workload_before", "scope": "workload", "outcome": "Passed"},
                    {"id": "platform_condition", "scope": "platform", "outcome": "Passed"},
                    {"id": "workload_after", "scope": "workload", "outcome": "Passed"},
                ],
            }

        raw = {
            "schema": uut.SCHEMA,
            "mode": "offline",
            "identity": {
                "harness": uut.HARNESS,
                "run_id": "operator-transition-20261119",
                "attempt_id": "operator-transition-20261119-attempt-001",
                "controller_revision": source["sha256"],
            },
            "controller": {"name": uut.CONTROLLER_NAME, "source": source},
            "operators": [
                operator("GITOPS-01", "gitops"),
                operator("LVMS-01", "lvms"),
                operator("VIRT-01", "virtualization"),
                operator("LSTOR-01", "local_storage"),
                operator("SRIOV-01", "sr_iov"),
            ],
            "limits": {
                "deadline_seconds": 600,
                "operation_timeout_seconds": 30,
                "safe_stop_reserve_seconds": 60,
                "diagnostic_timeout_seconds": 30,
            },
            "authorization": {"receipts": [], "runtime_allowed": False},
        }
        manifest = root / "attempt.json"
        manifest.write_text(json.dumps(raw))
        return uut.load_attempt_config(manifest)

    def _hooks(self, observe=None, cleanup=lambda c, o, s: "Passed"):
        calls = []
        return {
            "observe": observe or (lambda c, o, s: {
                "assertions": [
                    {"id": "workload_before", "scope": "workload", "outcome": "Passed"},
                    {"id": "platform_condition", "scope": "platform", "outcome": "Passed"},
                    {"id": "workload_after", "scope": "workload", "outcome": "Passed"},
                ]
            }),
            "diagnose": lambda c, o, s: (calls.append("diagnose"), "Passed")[1],
            "safe_stop": lambda c, o, s: (calls.append("safe_stop"), "Passed")[1],
            "cleanup": cleanup,
        }, calls

    def test_workload_failure_survives_platform_failure_and_blocks_later_assertions(self):
        config = self._load_config()
        def failing_observe(config, operator, snapshot):
            return {"assertions": [
                {"id": "workload_before", "scope": "workload", "outcome": "Failed"},
                {"id": "platform_condition", "scope": "platform", "outcome": "Failed"},
                {"id": "workload_after", "scope": "workload", "outcome": "Passed"},
            ]}
        failing_hooks, _ = self._hooks(observe=failing_observe)
        passing_hooks, _ = self._hooks()
        result = uut.run_attempt(config, {
            "gitops": failing_hooks,
            "virtualization": passing_hooks,
        })
        by_case = {case["case_id"]: case for case in result["cases"]}
        gitops = by_case["GITOPS-01"]
        self.assertEqual(gitops["verdict"], "Failed")
        self.assertEqual(gitops["platform_condition"], "Failed")
        self.assertEqual(
            [item["outcome"] for item in gitops["assertions"]],
            ["Failed", "Failed", "Blocked"],
        )
        self.assertEqual(by_case["VIRT-01"]["verdict"], "Passed")
        self.assertEqual(by_case["VIRT-01"]["platform_condition"], "Passed")
        self.assertEqual(result["summary"]["Not run"], 3)
        self.assertEqual(result["overall"], "Failed")

    def test_missing_hook_marks_case_not_run(self):
        config = self._load_config()
        hooks, _ = self._hooks()
        result = uut.run_attempt(config, {"gitops": hooks})
        not_run = [case for case in result["cases"] if case["verdict"] == "Not run"]
        self.assertEqual(len(not_run), 4)
        self.assertTrue(all(case["reason"] == "operator adapter is incomplete" for case in not_run))
        self.assertEqual(result["summary"]["Not run"], 4)
        self.assertEqual(result["overall"], "Not run")

    def test_diagnostics_and_safe_stop_run_after_failure(self):
        config = self._load_config()
        def observe(config, operator, snapshot):
            return {"assertions": [
                {"id": "workload_before", "scope": "workload", "outcome": "Failed"},
                {"id": "platform_condition", "scope": "platform", "outcome": "Passed"},
                {"id": "workload_after", "scope": "workload", "outcome": "Passed"},
            ]}
        hooks, calls = self._hooks(observe=observe)
        result = uut.run_attempt(config, {"gitops": hooks})
        case = result["cases"][0]
        self.assertEqual(case["verdict"], "Failed")
        self.assertEqual(case["diagnostics_outcome"], "Passed")
        self.assertEqual(case["safe_stop_outcome"], "Passed")
        self.assertEqual(calls, ["diagnose", "safe_stop"])

    def test_cleanup_failure_does_not_erase_workload_failure(self):
        config = self._load_config()
        def observe(config, operator, snapshot):
            return {"assertions": [
                {"id": "workload_before", "scope": "workload", "outcome": "Failed"},
                {"id": "platform_condition", "scope": "platform", "outcome": "Passed"},
                {"id": "workload_after", "scope": "workload", "outcome": "Passed"},
            ]}
        def failing_cleanup(config, operator, snapshot):
            raise RuntimeError("cleanup failed")
        hooks, _ = self._hooks(observe=observe, cleanup=failing_cleanup)
        result = uut.run_attempt(config, {"gitops": hooks})
        case = result["cases"][0]
        self.assertEqual(case["verdict"], "Failed")
        self.assertEqual(case["cleanup_outcome"], "Failed")
        self.assertEqual(result["overall"], "Failed")
        self.assertEqual(result["summary"]["cleanup_failed"], 1)

    def test_unknown_assertion_is_not_a_pass(self):
        config = self._load_config()
        def observe(config, operator, snapshot):
            return {"assertions": [
                {"id": "workload_before", "scope": "workload", "outcome": "Unknown"},
                {"id": "platform_condition", "scope": "platform", "outcome": "Passed"},
                {"id": "workload_after", "scope": "workload", "outcome": "Passed"},
            ]}
        hooks, _ = self._hooks(observe=observe)
        result = uut.run_attempt(config, {"gitops": hooks})
        case = result["cases"][0]
        self.assertEqual(case["verdict"], "Blocked")
        self.assertEqual(case["evidence_completeness"], "Unknown")
        self.assertEqual(case["assertions"][0]["outcome"], "Unknown")

    def test_observation_cannot_invent_or_omit_assertions(self):
        config = self._load_config()
        def observe(config, operator, snapshot):
            return {"assertions": [
                {"id": "unexpected", "scope": "workload", "outcome": "Passed"}
            ]}
        hooks, _ = self._hooks(observe=observe)
        result = uut.run_attempt(config, {"gitops": hooks})
        case = result["cases"][0]
        self.assertEqual(case["verdict"], "Blocked")
        self.assertIn("assertion bindings mismatch", case["reason"])

    def test_invalid_observation_blocks_case(self):
        config = self._load_config()
        def observe(config, operator, snapshot):
            return {"assertions": [], "surprise": True}
        hooks, calls = self._hooks(observe=observe)
        result = uut.run_attempt(config, {"gitops": hooks})
        case = result["cases"][0]
        self.assertEqual(case["verdict"], "Blocked")
        self.assertIn("observation failed", case["reason"])
        self.assertEqual(case["diagnostics_outcome"], "Passed")
        self.assertEqual(case["safe_stop_outcome"], "Passed")
        self.assertEqual(calls, ["diagnose", "safe_stop"])

    def test_evidence_sink_records_lifecycle(self):
        config = self._load_config()
        hooks, _ = self._hooks()
        events = []
        result = uut.run_attempt(
            config, {"gitops": hooks}, evidence_sink=events.append
        )
        self.assertEqual(events[0]["event"], "attempt_started")
        self.assertEqual(events[-1]["event"], "attempt_finished")
        self.assertEqual(events[-1]["overall"], result["overall"])
        self.assertEqual(
            [event["event"] for event in events],
            ["attempt_started", "case_started", "case_finished", "attempt_finished"],
        )


if __name__ == "__main__":
    unittest.main()
