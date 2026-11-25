import base64
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import local_storage_candidate_packet as candidate
import lvms_data_probe as probe
import operator_probe_capture as capture
import shared_operator_approval as auth
import shared_operator_host_guard as host_guard
import shared_operator_lab_transport as transport
import shared_operator_live_cases as cases
import shared_operator_phases as phases
import shared_operator_release_readiness as readiness


def verified_report():
    return {
        "schema": readiness.SCHEMA,
        "issue": readiness.ISSUE,
        "attempt_id": "discovery-attempt-001",
        "payload_version": "5.1.0-fixture",
        "payload_digest": "sha256:" + "a" * 64,
        "nodes": {"nodes_observed": 3, "kvm_advertising_nodes": 1,
                  "assessment": "Inventory only"},
        "catalog_source": {"image_digest": None, "connection_ready": True,
                           "assessment": "Catalog inventory only"},
        "operators": {
            name: {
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
            } for name in readiness.OPERATORS
        },
        "issues": {},
        "raw_receipt_sha256": {"platform": "b" * 64},
        "runtime_mutation_authorized": False,
        "assessment": "Discovery only",
    }


def blocked_report():
    value = verified_report()
    for name in readiness.OPERATORS:
        value["operators"][name] = {
            "candidate": {"assessment": "Unverified"},
            "installed": {"assessment": "No matching subscription in the expected namespace"},
            "transition_qualification": "Not run",
        }
    return value


def local_storage_fixture():
    return {
        "node": "worker-0",
        "disk_path": "/dev/disk/by-id/fixture-disk",
        "disk_serial": "SERIAL123",
        "pv_name": "pvc-fixture",
        "pvc_name": "fixture-pvc",
        "evidence_sha256": "f" * 64,
    }


def host_binding():
    guests = ["00000000-0000-0000-0000-000000000001"]
    volumes = ["vol-0123456789abcdef0"]
    return {
        "instance_id": "i-0123456789abcdef0",
        "region": "us-east-1",
        "instance_type": "m6i.2xlarge",
        "guest_uuids": guests,
        "retained_volumes": volumes,
        "timer_sha256": "a" * 64,
        "may_run": guests,
        "inactive_pins": {
            guests[0]: {"xml_sha256": "b" * 64, "block_map_sha256": "c" * 64},
        },
    }


def programs():
    return {phase: f"# fixture phase={phase}\ntrue\n".encode() for phase in transport.PHASES}


class LocalStorageCandidatePacketTests(unittest.TestCase):
    def build(self, report=None, fixture=None, host=None, programs_value=None):
        return candidate.build(
            report or verified_report(),
            fixture or local_storage_fixture(),
            host or host_binding(),
            programs_value or programs(),
            attempt_id="lstr-candidate-attempt-001",
            principal="approver@example.test",
            not_before=100,
            expires_at=400,
            window_seconds=120,
            operation_seconds=20,
            safety_reserve_seconds=30,
        )

    def test_verified_candidate_binds_exact_plan_and_approval_message(self):
        packet = self.build()
        self.assertEqual(packet["schema"], candidate.SCHEMA)
        self.assertEqual(packet["operator"], candidate.OPERATOR)
        self.assertEqual(packet["case_id"], candidate.CASE_ID)
        self.assertEqual(packet["status"], "Ready for separate authorization")
        self.assertEqual(packet["runtime_mutation_authorized"], False)
        self.assertEqual(set(packet["phase_program_sha256"]), set(transport.PHASES))
        self.assertEqual(packet["approval_message"]["execution_plan"]["cases"], [candidate.CASE_ID])
        self.assertEqual(packet["approval_message_sha256"], transport._sha(
            json.dumps(packet["approval_message"], sort_keys=True, separators=(",", ":")).encode() + b"\n"
        ))

    def test_blocked_discovery_is_recorded_not_promoted(self):
        packet = self.build(report=blocked_report())
        self.assertEqual(packet["status"], "Blocked")
        self.assertIn("catalog candidate is unverified", packet["reasons"])
        self.assertEqual(packet["runtime_mutation_authorized"], False)
        self.assertIn("no transition was executed", packet["assessment"])

    def test_changed_program_or_host_changes_the_bound_plan(self):
        first = self.build()
        changed_programs = programs(); changed_programs["setup"] += b"# changed\n"
        second = self.build(programs_value=changed_programs)
        self.assertNotEqual(first["inputs_sha256"], second["inputs_sha256"])
        self.assertNotEqual(first["plan_sha256"], second["plan_sha256"])
        changed_host = host_binding(); changed_host["timer_sha256"] = "d" * 64
        third = self.build(host=changed_host)
        self.assertNotEqual(first["inputs_sha256"], third["inputs_sha256"])

    def test_invalid_inputs_fail_closed(self):
        with self.assertRaisesRegex(candidate.CandidateError, "host binding"):
            bad_host = host_binding(); del bad_host["region"]; self.build(host=bad_host)
        with self.assertRaisesRegex(candidate.CandidateError, "phase-program set"):
            bad_programs = programs(); del bad_programs["setup"]; self.build(programs_value=bad_programs)
        with self.assertRaisesRegex(candidate.CandidateError, "approval validity"):
            self.build(programs_value=programs()) if False else candidate.build(
                verified_report(), local_storage_fixture(), host_binding(), programs(),
                attempt_id="lstr-candidate-attempt-001", principal="approver@example.test",
                not_before=100, expires_at=150, window_seconds=120,
                operation_seconds=20, safety_reserve_seconds=30,
            )


    def test_candidate_packet_drives_integrated_mock_live_path(self):
        packet = self.build()
        host = host_binding()
        lab = transport.LabBinding(
            instance_id=host["instance_id"],
            region=host["region"],
            instance_type=host["instance_type"],
            guest_uuids=tuple(host["guest_uuids"]),
            retained_volumes=tuple(host["retained_volumes"]),
            timer_sha256=host["timer_sha256"],
        )
        program_bytes = programs()
        plan = phases.Plan(
            mode="live",
            attempt_id=packet["attempt_id"],
            target=lab.instance_id,
            backend_sha256=packet["backend_sha256"],
            inputs_sha256=packet["inputs_sha256"],
            cases=(candidate.CASE_ID,),
            disposition="stop",
            window_seconds=120,
            operation_seconds=20,
            safety_reserve_seconds=30,
        )
        self._plan_sha256 = plan.digest
        ssh = Mock(side_effect=self._ssh_stub)
        aws = Mock(side_effect=self._aws_stub)
        exported = {}

        def export(name, raw):
            self.assertNotIn(name, exported)
            exported[name] = raw

        ssh_port = transport.SealedTransport(plan, lab, program_bytes, ssh)
        cloud = transport.BoundEC2(lab, Path("/fixture/aws"), run=aws)
        now = int(time.time())
        signer = auth.Signer("approver@example.test", Path("/fixture/pin"), "a" * 64)
        message = auth.approval_bytes(plan, principal=signer.principal, not_before=now - 1, expires_at=now + 240)
        with tempfile.TemporaryDirectory() as directory:
            claims = Path(directory) / "claims"
            claims.mkdir(mode=0o700)
            signed = auth.SignedApproval(message, b"fixture-signed", signer, claims)
            with patch.object(auth.Signer, "verify", return_value=True):
                result = cases.run_approved_vm_pvc(ssh_port, cloud, signed, export, sleep=lambda _: None)
        self.assertEqual(result["overall"], "Passed")
        self.assertIn("lstr-01-checkpoint-witness.jsonl", exported)
        self.assertIn("case-result.json", exported)
        self.assertEqual([call.args[0][2] for call in aws.call_args_list],
                         ["describe-instances", "describe-instances", "stop-instances", "describe-instances"])

    def _ssh_stub(self, shell, *, timeout):
        self.assertGreater(timeout, 0)
        phase = shell.split("# fixture phase=", 1)[1].splitlines()[0]
        scope = {"attempt_id": "lstr-candidate-attempt-001", "target": "i-0123456789abcdef0",
                 "plan_sha256": self._plan_sha256, "phase": phase}
        obj = {**scope, "result": "Passed"}
        if phase == "preflight":
            obj.update(instance_id="i-0123456789abcdef0", timer=self._timer(1_000_000))
        if phase in {"setup", "start_probes", "checkpoint", "assert_after"}:
            obj["case_receipts"] = {candidate.CASE_ID: self._case_row(phase)}
        if phase == "safe_stop":
            obj.update(disposition="stop", timer_before=self._timer(2_000_000), timer_after=self._timer(3_000_000),
                       domains={"00000000-0000-0000-0000-000000000001": {"state": "shut off", "autostart": False, "method": "graceful"}})
        return subprocess.CompletedProcess([], 0, transport._json_bytes(obj), b"")

    def _timer(self, mono):
        return {"active": True, "unit_sha256": "a" * 64, "target_service": "lab-autostop.service",
                "boot_id": "00000000-0000-0000-0000-000000000002", "next_mono_us": 999_000_000,
                "observed_mono_us": mono, "remaining_seconds": 900}

    def _case_row(self, phase):
        fixture = json.loads((Path(__file__).parents[1] / "fixtures/shared-operator-lifecycle/local_storage-phases.json").read_bytes())
        ticks = {"setup": 10, "start_probes": 20, "checkpoint": 30, "assert_after": 40, "restart_compare": 50}
        scope = {"attempt_id": "lstr-candidate-attempt-001", "target": "i-0123456789abcdef0", "case_id": candidate.CASE_ID}
        row = {**scope, "phase": phase, "sample_tick": ticks[phase], "body": fixture[phase]}
        if phase in {"checkpoint", "assert_after"}:
            del row["body"]["probe"]
            n = 3 if phase == "checkpoint" else 6
            binding = capture.Binding("lstr-candidate-attempt-001", "i-0123456789abcdef0", candidate.CASE_ID,
                                      fixture["setup"]["workload_uid"], fixture["start_probes"]["probe_uid"])
            data, acks = [], []
            for seq in range(1, n + 1):
                timestamp = f"2026-11-24T19:00:{seq:02d}+00:00"
                record = {**probe.record_for(binding.run_id, seq), "written_at": timestamp}
                data.append(record)
                acks.append({"schema": probe.ACK_SCHEMA, "run_id": binding.run_id, "sequence": seq,
                             "checksum_sha256": record["checksum_sha256"], "restart_id": "fixture-writer",
                             "acknowledged_at": timestamp})
            for key, rows in (("data", data), ("witness", acks)):
                row[f"{key}_b64"] = base64.b64encode(b"".join(transport._json_bytes(x) for x in rows)).decode()
            row["boundary"] = n
            if phase == "assert_after":
                row["restart_compare"] = {**scope, "phase": "restart_compare", "sample_tick": 50,
                                          "body": fixture["restart_compare"]}
        return row

    def _aws_stub(self, argv, **kwargs):
        target = "i-0123456789abcdef0"
        self.assertIn(target, argv)
        self.assertGreater(kwargs["timeout"], 0)
        self.assertNotIn("--force", argv)
        self.assertNotIn("--skip-os-shutdown", argv)
        if argv[2] == "stop-instances":
            self._stopped = True
            obj = {"StoppingInstances": [{"InstanceId": target, "CurrentState": {"Name": "stopping"}}]}
        else:
            state = "stopped" if getattr(self, "_stopped", False) else "running"
            obj = {"Reservations": [{"Instances": [{"InstanceId": target, "InstanceType": "m6i.2xlarge",
                   "State": {"Name": state},
                   "BlockDeviceMappings": [{"Ebs": {"VolumeId": "vol-0123456789abcdef0"}}]}]}]}
        return subprocess.CompletedProcess(argv, 0, transport._json_bytes(obj), b"")

    def test_cli_writes_new_owner_only_packet_and_rejects_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report_path = root / "report.json"; report_path.write_text(json.dumps(verified_report()))
            fixture_path = root / "fixture.json"; fixture_path.write_text(json.dumps(local_storage_fixture()))
            host_path = root / "host.json"; host_path.write_text(json.dumps(host_binding()))
            programs_dir = root / "programs"; programs_dir.mkdir()
            for phase, raw in programs().items():
                (programs_dir / f"{phase}.py").write_bytes(raw)
            output = root / "packet.json"
            argv = [
                "local_storage_candidate_packet.py",
                "--report", str(report_path),
                "--fixture", str(fixture_path),
                "--host", str(host_path),
                "--programs-dir", str(programs_dir),
                "--attempt-id", "lstr-candidate-attempt-001",
                "--principal", "approver@example.test",
                "--not-before", "100",
                "--expires-at", "400",
                "--window-seconds", "120",
                "--operation-seconds", "20",
                "--safety-reserve-seconds", "30",
                "--output", str(output),
            ]
            with patch("sys.argv", argv):
                status = candidate.main()
            self.assertEqual(status, 0)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            packet = json.loads(output.read_text())
            self.assertEqual(packet["case_id"], candidate.CASE_ID)
            errors = io.StringIO()
            with patch("sys.argv", argv), contextlib.redirect_stderr(errors):
                status = candidate.main()
            self.assertEqual(status, 2)
            self.assertIn("output already exists", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
