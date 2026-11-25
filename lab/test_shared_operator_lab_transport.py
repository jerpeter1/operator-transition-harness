import base64
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

import lvms_data_probe as probe
import operator_probe_capture as capture
import shared_operator_approval as auth
import shared_operator_reporting as reporting
import shared_operator_lab_transport as transport
import shared_operator_live_cases as cases
import shared_operator_phases as phases

TARGET = "i-0123456789abcdef0"
VOLUME = "vol-0123456789abcdef0"
GUEST = "00000000-0000-0000-0000-000000000001"
BOOT = "00000000-0000-0000-0000-000000000002"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/shared-operator-lifecycle"


class BoundedLabTests(unittest.TestCase):
    def setUp(self):
        self.lab = transport.LabBinding(TARGET, "us-east-1", "m6i.2xlarge", (GUEST,), (VOLUME,), "a" * 64)
        self.programs = {phase: f"# fixture phase={phase}\ntrue\n".encode() for phase in transport.PHASES}
        self.plan = phases.Plan("live", "fixture-attempt-001", TARGET, transport.backend_source_digest(),
                                transport.inputs_digest(self.lab, self.programs), ("VIRT-01", "LSTR-01", "SRIOV-01"), "stop", 120, 20, 30)
        self.ssh = Mock(side_effect=self.ssh_stub)
        self.aws = Mock(side_effect=self.aws_stub)
        self.cloud_state = "running"
        self.exported = {}
        self.corrupt_case = None
        self.missing_case = None
        self.timer_reset = False
        self.no_timer = False
        self.bad_volume = False
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.claims = self.root / "claim"
        self.claims.mkdir(mode=0o700)

    def _ports(self):
        return (transport.SealedTransport(self.plan, self.lab, self.programs, self.ssh),
                transport.BoundEC2(self.lab, Path("/fixture/aws"), run=self.aws))

    def export(self, filename, raw):
        self.assertNotIn(filename, self.exported)
        self.exported[filename] = raw

    def approval(self):
        now = int(time.time())
        signer = auth.Signer("operator@example.test", self.root / "test-pin", "a" * 64)
        message = auth.approval_bytes(self.plan, principal=signer.principal, not_before=now-1, expires_at=now+240)
        return auth.SignedApproval(message, b"fixture-signed", signer, self.claims)

    def timer(self, mono):
        return {"active": not self.no_timer, "unit_sha256": self.lab.timer_sha256, "target_service": "lab-autostop.service",
                "boot_id": BOOT, "next_mono_us": 999_000_000, "observed_mono_us": mono, "remaining_seconds": 900}

    def ssh_stub(self, shell, *, timeout):
        self.assertGreater(timeout, 0)
        phase = shell.split("# fixture phase=", 1)[1].splitlines()[0]
        scope = {"attempt_id": self.plan.attempt_id, "target": TARGET, "plan_sha256": self.plan.digest, "phase": phase}
        obj = {**scope, "result": "Passed"}
        if phase == "preflight":
            obj.update(instance_id=TARGET, timer=self.timer(1_000_000))
        if phase in {"setup", "start_probes", "checkpoint", "assert_after"}:
            obj["case_receipts"] = {case: self.case_row(case, phase) for case in self.plan.cases}
        if phase == "safe_stop":
            obj.update(disposition=self.plan.disposition, timer_before=self.timer(2_000_000), timer_after=self.timer(3_000_000),
                       domains={GUEST: {"state": "shut off", "autostart": False, "method": "graceful"}})
            if self.timer_reset:
                obj["timer_after"]["next_mono_us"] += 1
            if self.plan.disposition == "park":
                park = transport._json_bytes({"attempt_id": self.plan.attempt_id, "plan_sha256": self.plan.digest, "host_boot_id": BOOT})
                obj.update(park_sha256=hashlib.sha256(park).hexdigest(), park_body_b64=base64.b64encode(park).decode())
        return subprocess.CompletedProcess([], 0, transport._json_bytes(obj), b"")

    def case_row(self, case, phase):
        operator = cases.CASES[case][0]
        fixture_name = {"sr_iov": "sr-iov"}.get(operator, operator)
        fixture = json.loads((FIXTURES / f"{fixture_name}-phases.json").read_bytes())
        ticks = {"setup": 10, "start_probes": 20, "checkpoint": 30, "assert_after": 40, "restart_compare": 50}
        scope = {"attempt_id": self.plan.attempt_id, "target": TARGET, "case_id": case}
        row = {**scope, "phase": phase, "sample_tick": ticks[phase], "body": fixture[phase]}
        if phase in {"checkpoint", "assert_after"}:
            del row["body"]["probe"]
            n = 3 if phase == "checkpoint" else 6
            binding = capture.Binding(self.plan.attempt_id, TARGET, case, fixture["setup"]["workload_uid"], fixture["start_probes"]["probe_uid"])
            data, acks = [], []
            for seq in range(1, n + 1):
                timestamp = f"2026-11-24T19:00:{seq:02d}+00:00"
                record = {**probe.record_for(binding.run_id, seq), "written_at": timestamp}
                data.append(record)
                acks.append({"schema": probe.ACK_SCHEMA, "run_id": binding.run_id, "sequence": seq,
                             "checksum_sha256": record["checksum_sha256"], "restart_id": "fixture-writer", "acknowledged_at": timestamp})
            if case == self.corrupt_case and phase == "assert_after":
                data[1]["payload"] = "corrupted-fixture"
            if case == self.missing_case and phase == "assert_after":
                del acks[1]
            for key, rows in (("data", data), ("witness", acks)):
                row[f"{key}_b64"] = base64.b64encode(b"".join(transport._json_bytes(x) for x in rows)).decode()
            row["boundary"] = n
            if case == "LSTR-01" and phase == "assert_after":
                row["restart_compare"] = {**scope, "phase": "restart_compare", "sample_tick": 50,
                                          "body": fixture["restart_compare"]}
        return row

    def aws_stub(self, argv, **kwargs):
        self.assertIn(TARGET, argv)
        self.assertGreater(kwargs["timeout"], 0)
        self.assertNotIn("--force", argv)
        self.assertNotIn("--skip-os-shutdown", argv)
        if argv[2] == "stop-instances":
            self.cloud_state = "stopped"
            obj = {"StoppingInstances": [{"InstanceId": TARGET, "CurrentState": {"Name": "stopping"}}]}
        else:
            obj = {"Reservations": [{"Instances": [{"InstanceId": TARGET, "InstanceType": self.lab.instance_type,
                   "State": {"Name": self.cloud_state}, "BlockDeviceMappings": [{"Ebs": {"VolumeId": VOLUME if not self.bad_volume else "different"}}]}]}]}
        return subprocess.CompletedProcess(argv, 0, transport._json_bytes(obj), b"")

    def execute(self, valid=True, export=None):
        ssh, cloud = self._ports()
        with patch.object(auth.Signer, "verify", return_value=valid):
            return cases.run_approved_vm_pvc(ssh, cloud, self.approval(), export or self.export, sleep=lambda _: None)

    def test_rejected_grant_and_changed_script_never_dispatch(self):
        with self.assertRaisesRegex(ValueError, "approval"):
            self.execute(valid=False)
        self.ssh.assert_not_called()
        self.aws.assert_not_called()
        self.programs["setup"] = b"# different approved source"
        with self.assertRaisesRegex(ValueError, "changed"):
            self._ports()

    def test_full_attempt_exports_case_bodies_stops_host_and_closes(self):
        run = self.execute()
        self.assertEqual(run["overall"], "Passed")
        self.assertEqual([call.args[0][2] for call in self.aws.call_args_list],
                         ["describe-instances", "describe-instances", "stop-instances", "describe-instances"])
        self.assertEqual(hashlib.sha256(self.exported["safety-receipt.json"]).hexdigest(), run["safety"]["receipt_sha256"])
        manifest = json.loads(self.exported["prestop-manifest.json"])
        self.assertIn("virt-01-checkpoint-witness.jsonl", manifest["artifacts"])
        self.assertIn("sriov-01-checkpoint-witness.jsonl", manifest["artifacts"])
        self.assertNotIn("case-junit.xml", manifest["artifacts"])
        final = json.loads(self.exported["case-result.json"])
        self.assertEqual(final["summary"]["safe_stop_failed"], 0)
        self.assertTrue(all(row["safe_stop_outcome"] == "Passed" for row in final["cases"]))
        self.assertTrue(all(row["cleanup_outcome"] == "Passed" for row in final["cases"]))
        self.assertEqual(run["reporting_outcome"], "Passed")
        self.assertEqual(run["case_result_sha256"], reporting.result_sha256(final))
        with self.assertRaisesRegex(ValueError, "approval"):
            self.execute()
        self.assertEqual(self.aws.call_count, 4)

    def test_corruption_is_case_failed_and_other_operator_still_passes(self):
        self.corrupt_case = "VIRT-01"
        run = self.execute()
        self.assertEqual((run["overall"], run["safety_outcome"]), ("Failed", "Passed"))
        final = json.loads(self.exported["case-result.json"])
        by_id = {row["case_id"]: row["verdict"] for row in final["cases"]}
        self.assertEqual(by_id, {"VIRT-01": "Failed", "LSTR-01": "Passed", "SRIOV-01": "Passed"})
        self.assertTrue(all(row["diagnostics_outcome"] == "Passed" for row in final["cases"]))

    def test_missing_witness_is_not_loss_and_does_not_skip_other_operator(self):
        self.missing_case = "VIRT-01"
        run = self.execute()
        self.assertEqual((run["overall"], run["safety_outcome"]), ("Blocked", "Passed"))
        final = json.loads(self.exported["case-result.json"])
        by_id = {row["case_id"]: row["verdict"] for row in final["cases"]}
        self.assertEqual(by_id, {"VIRT-01": "Blocked", "LSTR-01": "Passed", "SRIOV-01": "Passed"})
        self.assertEqual(final["overall"], "Blocked")

    def test_sriov_missing_witness_is_blocked_and_other_cases_still_pass(self):
        self.missing_case = "SRIOV-01"
        run = self.execute()
        self.assertEqual((run["overall"], run["safety_outcome"]), ("Blocked", "Passed"))
        final = json.loads(self.exported["case-result.json"])
        by_id = {row["case_id"]: row["verdict"] for row in final["cases"]}
        self.assertEqual(by_id, {"VIRT-01": "Passed", "LSTR-01": "Passed", "SRIOV-01": "Blocked"})
        self.assertIn("sriov-01-checkpoint-witness.jsonl", self.exported)

    def test_bad_timer_forbids_setup_or_ec2_stop(self):
        self.no_timer = True
        run = self.execute()
        self.assertEqual((run["overall"], run["operation_verdict"]), ("Blocked", "Blocked"))
        self.assertEqual(self.aws.call_count, 1)
        self.assertEqual(self.ssh.call_count, 1)
        final = json.loads(self.exported["case-result.json"])
        self.assertEqual(final["overall"], "Not run")
        self.assertTrue(all(row["verdict"] == "Not run" for row in final["cases"]))
        self.assertTrue(all(row["safe_stop_outcome"] == "Not attempted" for row in final["cases"]))

    def test_timer_reset_after_setup_cannot_authorize_host_stop(self):
        self.timer_reset = True
        run = self.execute()
        self.assertEqual(run["safety_outcome"], "Failed")
        self.assertEqual(self.cloud_state, "running")
        final = json.loads(self.exported["case-result.json"])
        self.assertEqual(final["overall"], "Failed")
        self.assertEqual(final["summary"]["safe_stop_failed"], 3)
        self.assertTrue(all(row["verdict"] == "Failed" for row in final["cases"]))

    def test_park_retains_checkpoint_and_does_not_run_cleanup(self):
        self.plan = replace(self.plan, disposition="park")
        run = self.execute()
        self.assertEqual((run["overall"], run["cleanup_outcome"]), ("Passed", "Not run"))
        self.assertIn("park-checkpoint.json", self.exported)
        self.assertNotIn("local-finalization.json", self.exported)
        final = json.loads(self.exported["case-result.json"])
        self.assertTrue(all(row["cleanup_outcome"] == "Not attempted" for row in final["cases"]))
        self.assertEqual(final["summary"]["cleanup_failed"], 0)

    def test_final_report_export_failure_cannot_claim_success_after_safe_stop(self):
        def export(filename, raw):
            if filename == "case-result.json":
                raise OSError("fixture final report failure")
            self.export(filename, raw)
        run = self.execute(export=export)
        self.assertEqual((self.cloud_state, run["safety_outcome"]), ("stopped", "Passed"))
        self.assertEqual((run["reporting_outcome"], run["reporting_error"], run["overall"]),
                         ("Failed", "OSError", "Failed"))
        self.assertNotIn("case-result.json", self.exported)

    def test_disk_export_failure_does_not_keep_host_running(self):
        def export(filename, raw):
            if filename == "host-guest-stop.json":
                raise OSError("fixture export failure")
            self.export(filename, raw)
        run = self.execute(export=export)
        self.assertEqual((self.cloud_state, run["safety_outcome"]), ("stopped", "Failed"))
        self.assertIn("cloud-stopped.json", self.exported)

    def test_private_artifacts_no_overwrite_and_exact_readback(self):
        store = transport.PrivateArtifacts(self.root)
        store("proof.json", b"test receipt")
        self.assertEqual((self.root / "proof.json").read_bytes(), b"test receipt")
        self.assertEqual((self.root / "proof.json").stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            store("proof.json", b"replacement")
        with self.assertRaises(ValueError):
            store("../escape", b"wrong")

    def test_volume_drift_blocks_before_remote_setup(self):
        self.bad_volume = True
        run = self.execute()
        self.assertEqual(run["overall"], "Failed")
        self.assertEqual(self.aws.call_count, 1)
        self.ssh.assert_not_called()
