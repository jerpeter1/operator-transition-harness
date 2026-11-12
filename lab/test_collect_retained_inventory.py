import copy
import ast
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

from collect_retained_inventory import (OLD_RUN, OUTPUT_FILES, CollectionError, collect,
                                        host_program)
from observation_protocol import make_protocol
from retained_inventory import DISK_SIZE_BYTES, canonical_sha256


def fixture_remote_payload():
    initial_nodes, current_nodes, bindings, observations = [], [], [], {}
    trusted_cpus = {i: f"{i + 1:064x}" for i in range(3)}
    for i in range(3):
        name, hostname = f"gobase_master_{i}", f"master-{i}"
        identity = {"name": name, "uuid": f"uuid-{i}", "hostname": hostname,
                    "mac": f"52:54:00:00:00:{i + 1:02x}", "ip": f"192.168.112.{80 + i}",
                    "vcpus": 8 if i == 0 else 4,
                    "memory_mib": 24576 if i == 0 else 16384, "disk_gib": 120}
        old = {"disk_path": f"/old/{hostname}.qcow2", "nvram_path": f"/old/{hostname}-VARS.fd",
               "serial_log": f"/old/{hostname}-serial.log", "media_path": f"/old/{hostname}.iso"}
        new = {"disk_path": f"/new/{hostname}.qcow2", "nvram_path": f"/new/{hostname}-VARS.fd",
               "serial_log": f"/new/{hostname}-serial.log", "media_path": f"/new/{hostname}.iso"}
        serial = None if i == 0 else f"gobase-{hostname}-root"
        initial_nodes.append({**identity, **old})
        current_nodes.append({**identity, **new, "disk_serial": serial})
        bindings.append({"old_root_disk": old["disk_path"], "old_nvram": old["nvram_path"],
                         "old_serial_log": old["serial_log"], "old_media": old["media_path"],
                         "guest_disk_serial": serial, "old_nvram_sha256": f"{i + 31:064x}",
                         "xml_sha256": f"{i + 41:064x}"})
        paths = new if i < 2 else old
        observations[i] = {
            **{k: identity[k] for k in ("name", "uuid", "hostname", "mac", "ip", "vcpus", "memory_mib")},
            "bridge": "gobasebm", "cpu_profile": trusted_cpus[i],
            "state": "shut off", "autostart_enabled": False, "paths": copy.deepcopy(paths),
            "disk": {"format": "qcow2", "virtual_size_bytes": DISK_SIZE_BYTES,
                     "actual_size_bytes": i * 4096, "serial": serial},
            "nvram_sha256": f"{i + 31:064x}", "xml_sha256": f"{i + 51:064x}"}
    initial = {"cluster": "gobase", "gateway": "192.168.112.1", "bridge": "gobasebm",
               "machine_cidr": "192.168.112.0/24", "nodes": initial_nodes,
               "pullSecret": "secret-do-not-copy"}
    current = {"run": OLD_RUN, "cluster": "gobase", "gateway": "192.168.112.1",
               "bridge": "gobasebm", "nodes": current_nodes, "retained_bindings": bindings,
               "pullSecret": "also-secret"}
    observations.update({"offline_guests": {f"ostest_master_{i}": True for i in range(3)},
                         "all_off": True})
    receipts = {i: {"booted": i < 2, "current_plan_sha256": canonical_sha256(current)}
                for i in range(3)}
    return {"initial_plan": initial, "current_plan": current,
            "domain_observations": observations, "current_boot_receipts": receipts,
            "trusted_cpu_profiles": trusted_cpus,
            "retained_storage": {"prior_run": OLD_RUN,
                "binding": {"volume_id": "vol-0123456789abcdef0",
                            "root_volume_id": "vol-aaaaaaaaaaaaaaaaa",
                            "cloud_attachment_verified": True, "encrypted": True,
                            "size_gib": 200, "type": "gp3"},
                "format_intent": {"volume_id": "vol-0123456789abcdef0",
                                  "pool": "/var/lib/libvirt/images/" + OLD_RUN,
                                  "filesystem_uuid": "7d9f82b0-36f1-4b04-8932-691f424f9c57"},
                "storage": {"volume_id": "vol-0123456789abcdef0",
                            "pool": "/var/lib/libvirt/images/" + OLD_RUN,
                            "filesystem_uuid": "7d9f82b0-36f1-4b04-8932-691f424f9c57",
                            "mounted_and_verified": True}},
            "observed_utc": "2026-11-12T20:00:00Z"}


class CollectRetainedInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/private/tmp")
        self.root = Path(self.temp.name) / "project"
        self.private = self.root / "lab" / "private"
        self.previous = self.private / OLD_RUN
        self.output = self.private / "gitops-full-20261112-serial3h"
        for path in (self.root, self.root / "lab", self.private, self.previous, self.output):
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.chmod(0o700)
        self.marker_sha = "a" * 64
        (self.previous / "first-mutation.json").write_text(json.dumps(
            {"run": OLD_RUN, "plan_sha256": self.marker_sha}))
        (self.previous / "first-mutation.json").chmod(0o600)
        protocol = make_protocol(self.output.name, 10800)
        protocol_path = self.output / "run-protocol.json"
        protocol_path.write_text(json.dumps(protocol))
        protocol_path.chmod(0o600)
        self.remote = fixture_remote_payload()
        self.remote["source_sha256"] = hashlib.sha256(
            Path(__file__).with_name("retained_inventory.py").read_bytes()).hexdigest()
        self.remote["original_current_plan_sha256"] = self.marker_sha
        self.calls = []

    def tearDown(self):
        self.temp.cleanup()

    def fake_transport(self, command, timeout):
        self.calls.append((command, timeout))
        args = shlex.split(command)
        self.assertEqual(args[:2], ["python3", "-c"])
        compile(args[2], "<remote-inventory-program>", "exec")
        return subprocess.CompletedProcess(args, 0, json.dumps(self.remote), "")

    def run_collect(self, transport=None):
        return collect(previous_run_dir=self.previous, output_dir=self.output,
                       project_root=self.root, transport_run=transport or self.fake_transport,
                       now_utc=dt.datetime(2026, 11, 12, 20, 1, tzinfo=dt.timezone.utc))

    def test_generated_remote_program_compiles_without_execution_and_is_read_only(self):
        source = host_program(self.marker_sha)
        compile(source, "<host-program>", "exec")
        for forbidden in ("mkfs", "wipefs", "virsh start", "virsh destroy", "virsh undefine",
                          "chown", "chmod", "mount -t"):
            self.assertNotIn(forbidden, source)
        self.assertIn("retained_inventory.py", source)
        self.assertIn("current plan differs from immutable first-mutation binding", source)
        self.assertIn('"net-dumpxml"', source)
        self.assertIn('"sha256sum"', source)
        self.assertNotIn("net-dhcp-leases", source)

    def test_actual_final_json_print_roundtrips_mixed_observation_keys(self):
        tree = ast.parse(host_program(self.marker_sha))
        final = tree.body[-1]
        self.assertIsInstance(final, ast.Expr)
        self.assertIsInstance(final.value, ast.Call)
        self.assertEqual(final.value.func.id, "print")
        encoded_call = final.value.args[0]
        self.assertIsInstance(encoded_call, ast.Call)
        self.assertEqual(encoded_call.func.attr, "dumps")
        result = {"domain_observations": {"all_off": True,
                    "offline_guests": {f"ostest_master_{i}": True for i in range(3)},
                    0: {"name": "gobase_master_0"}, 1: {"name": "gobase_master_1"},
                    2: {"name": "gobase_master_2"}}}
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(compile(ast.Expression(final.value), "<final-json-print>", "eval"),
                 {"json": json, "result": result, "print": print})
        decoded = json.loads(output.getvalue())
        self.assertEqual(decoded["domain_observations"]["0"]["name"], "gobase_master_0")
        self.assertTrue(decoded["domain_observations"]["all_off"])

    def test_producer_shaped_response_builds_and_writes_four_private_outputs(self):
        summary = self.run_collect()
        self.assertEqual(summary["run"], self.output.name)
        self.assertEqual(summary["node_count"], 3)
        self.assertTrue(summary["source_plan_credentials_copied"] is False)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual({p.name for p in self.output.iterdir()}, {"run-protocol.json", *OUTPUT_FILES})
        for name in OUTPUT_FILES:
            self.assertEqual(os.stat(self.output / name).st_mode & 0o777, 0o600)
        plan = json.loads((self.output / "retained-input-plan.json").read_text())
        self.assertNotIn("pullSecret", plan)
        self.assertNotIn("pullSecret", plan["nodes"][0])
        receipt = json.loads((self.output / "retained-input-receipt.json").read_text())
        self.assertEqual(receipt["output_plan_sha256"], canonical_sha256(plan))

    def test_invalid_json_or_remote_source_hash_writes_no_partial_outputs(self):
        def invalid_json(_command, timeout):
            return subprocess.CompletedProcess([], 0, "{bad json", "")
        with self.assertRaisesRegex(CollectionError, "not valid JSON"):
            self.run_collect(invalid_json)
        self.assertEqual([p.name for p in self.output.iterdir()], ["run-protocol.json"])

        self.remote["source_sha256"] = "0" * 64
        with self.assertRaisesRegex(CollectionError, "source hash"):
            self.run_collect()
        self.assertEqual([p.name for p in self.output.iterdir()], ["run-protocol.json"])

    def test_refuses_incomplete_pure_builder_input_without_writing_outputs(self):
        del self.remote["current_boot_receipts"][2]
        with self.assertRaisesRegex(CollectionError, "boot receipts"):
            self.run_collect()
        self.assertEqual([p.name for p in self.output.iterdir()], ["run-protocol.json"])

        self.remote = fixture_remote_payload()
        self.remote["source_sha256"] = hashlib.sha256(
            Path(__file__).with_name("retained_inventory.py").read_bytes()).hexdigest()
        self.remote["original_current_plan_sha256"] = self.marker_sha
        self.remote["retained_storage"]["format_intent"]["pool"] = "/wrong/pool"
        with self.assertRaisesRegex(CollectionError, "format intent and storage receipt"):
            self.run_collect()
        self.assertEqual([p.name for p in self.output.iterdir()], ["run-protocol.json"])

    def test_refuses_old_or_mismatched_output_protocol_before_transport(self):
        self.output.rename(self.private / "mismatched-folder")
        self.output = self.private / "mismatched-folder"
        with self.assertRaisesRegex((CollectionError, ValueError), "output directory|protocol"):
            self.run_collect()
        self.assertEqual(self.calls, [])

    def test_refuses_preexisting_result_files(self):
        result = self.output / OUTPUT_FILES[0]
        result.write_text("existing")
        with self.assertRaisesRegex(CollectionError, "refusing to replace"):
            self.run_collect()
        self.assertEqual(self.calls, [])

    def test_failed_remote_exit_preserves_logs_without_local_outputs(self):
        def failure(_command, timeout):
            return subprocess.CompletedProcess([], 2, "", "private diagnostic")
        with self.assertRaisesRegex(CollectionError, "inspect preserved private transport logs"):
            self.run_collect(failure)
        self.assertEqual([p.name for p in self.output.iterdir()], ["run-protocol.json"])


if __name__ == "__main__":
    unittest.main()
