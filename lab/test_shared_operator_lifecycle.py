import hashlib
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import shared_operator_contract as contract
import shared_operator_lifecycle as lifecycle


class SharedLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def run_scenario(self, scenario, name="attempt"):
        output = self.root / name
        report = lifecycle.run_lifecycle(output, scenario)
        actual = {p.relative_to(output).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in output.rglob("*") if p.is_file() and p.name != "lifecycle-manifest.json"}
        self.assertEqual(report["artifacts"], actual)
        self.assertEqual(report, json.loads((output / "lifecycle-manifest.json").read_text()))
        self.assertFalse(report["runtime_allowed"])
        self.assertEqual(report["evidence_kind"], "Synthetic only")
        return report, output

    def test_all_present_real_adapters_and_deterministic_bundle(self):
        report, output = self.run_scenario("all-present")
        second, _ = self.run_scenario("all-present", "repeat")
        self.assertEqual(report, second)
        self.assertEqual(report["overall"], "Passed")
        self.assertEqual([e["phase"] for e in report["events"]], [
            "authorize_offline", "setup", "start_probes", "checkpoint", "transition", "assert_after", "safe_stop", "cleanup",
        ])
        result = json.loads((output / "observations/result.json").read_text())
        self.assertEqual(result["attempt_id"], report["attempt_id"])
        self.assertEqual(len(result["cases"]), 5)
        self.assertTrue(all(c["verdict"] == "Passed" for c in result["cases"]))

    def test_mixed_real_adapter_verdicts_manifest_and_junit(self):
        report, output = self.run_scenario("mixed")
        self.assertEqual(report["overall"], "Failed")
        root = output / "observations"
        result = json.loads((root / "result.json").read_text())
        manifest = json.loads((root / "run-manifest.json").read_text())
        attempt = contract.load_attempt_config(root / "attempt.json")
        self.assertEqual(attempt.attempt_id, report["attempt_id"])
        self.assertEqual(attempt.digest, manifest["attempt_digest"])
        self.assertTrue(set(attempt.snapshot) <= {a["path"] for a in manifest["artifacts"].values()})
        expected = {"gitops": "Not run", "lvms": "Passed", "virtualization": "Failed",
                    "local_storage": "Passed", "sr_iov": "Blocked"}
        self.assertEqual({c["operator"]: c["verdict"] for c in result["cases"]}, expected)
        self.assertEqual({c["operator"]: c["verdict"] for c in manifest["cases"]}, expected)
        xml = ET.parse(root / "junit.xml").getroot()
        self.assertEqual((xml.get("tests"), xml.get("failures"), xml.get("skipped")), ("5", "1", "2"))
        self.assertEqual([e["phase"] for e in report["events"][-3:]], ["diagnose", "safe_stop", "cleanup"])

    def test_failed_transition_skips_post_check_but_unwinds(self):
        report, output = self.run_scenario("transition-fails")
        self.assertEqual(report["overall"], "Failed")
        self.assertEqual(report["observation_verdict"], "Not run")
        self.assertFalse((output / "observations").exists())
        self.assertEqual([e["phase"] for e in report["events"][-4:]], ["transition", "diagnose", "safe_stop", "cleanup"])

    def test_failed_stop_prevents_cleanup_even_with_passed_observations(self):
        report, _ = self.run_scenario("stop-fails")
        self.assertEqual(report["overall"], "Failed")
        self.assertEqual(report["observation_verdict"], "Passed")
        self.assertEqual(report["events"][-2:], [{"phase": "safe_stop", "outcome": "Failed"},
                                               {"phase": "cleanup", "outcome": "Not run"}])

    def test_post_check_exception_unwinds_and_keeps_message_private(self):
        with patch.object(lifecycle.observation, "run_live_attempt", side_effect=ValueError("private sentinel")):
            report, output = self.run_scenario("all-present")
        self.assertEqual(report["overall"], "Failed")
        self.assertEqual(report["error_type"], "ValueError")
        self.assertNotIn("private sentinel", (output / "lifecycle-manifest.json").read_text())
        self.assertEqual([e["phase"] for e in report["events"][-4:]], ["operation_error", "diagnose", "safe_stop", "cleanup"])

    def test_unapproved_runtime_and_overwrites_never_dispatch(self):
        with patch.object(lifecycle, "SyntheticTransition") as backend:
            output = self.root / "new"
            with self.assertRaisesRegex(ValueError, "refuses runtime"):
                lifecycle.run_lifecycle(output, "all-present", runtime_allowed=True)
            self.assertFalse(output.exists())
            with self.assertRaises(FileExistsError):
                lifecycle.run_lifecycle(self.root, "all-present")
            backend.assert_not_called()
