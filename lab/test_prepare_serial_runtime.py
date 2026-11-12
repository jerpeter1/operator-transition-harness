import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


LAB = Path(__file__).resolve().parent
if str(LAB) not in sys.path:
    sys.path.insert(0, str(LAB))

import prepare_serial_runtime as builder
import observation_protocol


RUN = "gitops-full-20261113-serial"
DURATION = 10800


class PrepareSerialRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.output = self.root / RUN
        builder.build_run(self.output, RUN, DURATION, lab=LAB)

    def tearDown(self):
        self.temp.cleanup()

    def _verify_generated_binding(self, directory):
        code = (
            "from protocol_binding import verify; "
            "p=verify('.'); print(p['run'])"
        )
        return subprocess.run(
            [sys.executable, "-c", code], cwd=directory,
            text=True, capture_output=True, check=False,
        )

    def _generated_guard_result(self, script):
        return subprocess.run(
            [sys.executable, "-c", script, str(self.output / "guards"),
             str(LAB / "fresh-retained-run/test_boot_added.py")],
            text=True, capture_output=True, check=False,
        )

    def test_builder_compiles_sources_and_manifest_hashes_match(self):
        manifest = json.loads((self.output / "generated-source-manifest.json").read_text())
        self.assertTrue(manifest["source_only"])
        self.assertEqual(manifest["run"], RUN)
        self.assertEqual(set(manifest["files"]), {
            str(path.relative_to(self.output)).replace(os.sep, "/")
            for path in self.output.rglob("*") if path.is_file()
            and path.name not in {"run-protocol.json", "generated-source-manifest.json"}
        })
        for name, expected in manifest["files"].items():
            source = (self.output / name).read_bytes()
            self.assertEqual(hashlib.sha256(source).hexdigest(), expected, name)
            if name.endswith(".py"):
                ast.parse(source.decode(), filename=name)

        source_manifest = json.loads((LAB / "retained-gitops-run-20261112/source-manifest.json").read_text())
        expected_inputs = {
            "runtime/" + item["file"]: item["sha256"]
            for item in source_manifest["files"]
            if item["file"] not in builder.HISTORICAL_ONLY
        }
        expected_inputs.update({
            "guards/" + name: hashlib.sha256((LAB / "fresh-retained-run" / name).read_bytes()).hexdigest()
            for name in builder.GUARDS
        })
        expected_inputs.update({
            "evaluation/" + name: hashlib.sha256((LAB / name).read_bytes()).hexdigest()
            for name in builder.EVALUATION_FILES
        })
        expected_inputs.update({
            key: hashlib.sha256((LAB / name).read_bytes()).hexdigest()
            for key, name in (
                ("evaluator/qualify-fresh-gitops-run.py", "qualify-fresh-gitops-run.py"),
                ("shared/observation_protocol.py", "observation_protocol.py"),
                ("shared/retained_inventory.py", "retained_inventory.py"),
                ("shared/restore_retained_storage.py", "restore_retained_storage.py"),
                ("shared/serial_ssh_transport.py", "serial_ssh_transport.py"),
                ("generator/prepare_serial_runtime.py", "prepare_serial_runtime.py"),
            )
        })
        self.assertEqual(manifest["source_inputs"], expected_inputs)

    def test_builder_refuses_existing_directory_and_historical_identity_without_changes(self):
        before = {p.relative_to(self.output): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in self.output.rglob("*") if p.is_file()}
        with self.assertRaises(ValueError):
            builder.build_run(self.output, RUN, DURATION, lab=LAB)
        after = {p.relative_to(self.output): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in self.output.rglob("*") if p.is_file()}
        self.assertEqual(after, before)
        historical_output = self.root / "gitops-full-20261112"
        with self.assertRaises(ValueError):
            builder.build_run(historical_output, "gitops-full-20261112", 7200, lab=LAB)
        self.assertFalse(historical_output.exists())

    def test_tampered_preserved_source_hash_is_rejected_before_output_creation(self):
        fixture_lab = self.root / "lab-copy"
        shutil.copytree(LAB, fixture_lab, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        source = fixture_lab / "retained-gitops-run-20261112" / "common.py"
        source.write_text(source.read_text() + "\n# altered fixture\n")
        target_run = "gitops-full-20261114-serial"
        target = self.root / target_run
        with self.assertRaisesRegex(ValueError, "Preserved runtime source hash changed"):
            builder.build_run(target, target_run, DURATION, lab=fixture_lab)
        self.assertFalse(target.exists())

    def test_generated_binding_rejects_changed_declaration_before_use(self):
        valid = self._verify_generated_binding(self.output)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertEqual(valid.stdout.strip(), RUN)

        changed = json.loads((self.output / "run-protocol.json").read_text())
        changed["run"] = "gitops-full-20261114-serial"
        changed["remote_root"] = "/home/ec2-user/gitops-full-20261114-serial"
        changed["storage_root"] = "/var/lib/libvirt/images/gitops-full-20261114-serial"
        protocol_path = self.output / "run-protocol.json"
        protocol_path.write_text(json.dumps(changed))
        protocol_path.chmod(0o600)
        rejected = self._verify_generated_binding(self.output)
        self.assertNotEqual(rejected.returncode, 0)

    def test_generated_bundle_keeps_run_paths_and_manifest_binding_together(self):
        protocol = json.loads((self.output / "run-protocol.json").read_text())
        binding = (self.output / "protocol_binding.py").read_text()
        manifest = json.loads((self.output / "generated-source-manifest.json").read_text())
        self.assertEqual(protocol["run"], RUN)
        self.assertEqual(protocol["duration_seconds"], DURATION)
        self.assertEqual(protocol["remote_root"], "/home/ec2-user/" + RUN)
        self.assertEqual(protocol["storage_root"], "/var/lib/libvirt/images/" + RUN)
        self.assertIn(repr(RUN), binding)
        self.assertIn(repr(protocol["remote_root"]), binding)
        self.assertIn(manifest["observation_protocol_sha256"], binding)
        for name in manifest["files"]:
            # The canonical pure protocol module deliberately retains constants
            # that identify the historical declaration so it can validate it.
            if name in {
                "observation_protocol.py", "guards/observation_protocol.py",
                "guards/restore_retained_storage.py",
                "prior-run-directories.json",
            }:
                continue
            text = (self.output / name).read_text()
            self.assertNotIn(builder.OLD_REMOTE, text, name)
            self.assertNotRegex(text, re.escape(builder.OLD_RUN) + r"(?=[/'\"]|$)")

        other = observation_protocol.make_protocol("gitops-full-20261114-serial", DURATION)
        path = self.output / "run-protocol.json"
        path.write_text(json.dumps(other))
        path.chmod(0o600)
        rejected = self._verify_generated_binding(self.output)
        self.assertNotEqual(rejected.returncode, 0)

    def test_duration_bound_cutoffs_and_fixed_reserves_are_preserved(self):
        second = (self.output / "start-second-add.py").read_text()
        self.assertIn("seconds=7200", second)  # 10,800 observation minus 3,600 seconds.
        self.assertNotIn("seconds=3600", second)
        guard = (self.output / "guards/boot_added.py").read_text()
        self.assertIn("MIN_HTTP_REMAINING_SECONDS = 3600", guard)

        protocol = json.loads((self.output / "run-protocol.json").read_text())
        self.assertEqual(protocol["topology_confirmation_reserve_seconds"], 1900)
        self.assertEqual(protocol["convergence_seconds"], 1800)
        two_wait = (self.output / "await-two-node-health.py").read_text()
        self.assertIn("observation_end()", two_wait)
        self.assertNotIn("time.monotonic()+1200", two_wait)
        first = (self.output / "start-first-add.py").read_text()
        self.assertIn("'await-two-node-health.py',[],11400", first)

    def test_generated_start_http_fstring_and_embedded_python_are_parseable(self):
        path = self.output / "start-http.py"
        tree = ast.parse(path.read_text(), filename=str(path))
        script_expr = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "script" for target in node.targets
            ):
                if isinstance(node.value, ast.JoinedStr):
                    script_expr = node.value
                    break
        self.assertIsNotNone(script_expr)
        protocol = json.loads((self.output / "run-protocol.json").read_text())
        rendered = eval(compile(ast.Expression(script_expr), str(path), "eval"), {
            "remote": protocol["remote_root"],
            "probe": "cHJvYmU=",
            "ready": {"url": "https://example.invalid/health", "expected_body_sha256": "a" * 64},
            "shlex": shlex,
        })
        heredocs = re.findall(r"<<'(?P<tag>INNER|PROCESS)'\n(?P<body>.*?)\n(?P=tag)", rendered, re.S)
        self.assertEqual({tag for tag, _ in heredocs}, {"INNER", "PROCESS"})
        for tag, body in heredocs:
            compile(body, f"{path}:{tag}", "exec")

        header = {
            "type": "start", "model": "fixed-cadence-bounded",
            "started_utc": "2026-11-13T17:00:00.123456Z",
            "duration_seconds": 10800.0, "interval_seconds": 1.0,
            "timeout_seconds": 5.0, "max_in_flight": 6,
        }
        self.assertIsNone(observation_protocol.validate_header(
            protocol, header, declared_sha256=observation_protocol.protocol_sha256(protocol)
        ))

    def test_generated_boot_guard_enforces_actual_10800_second_admission_budget(self):
        script = r'''
import datetime as dt, importlib.util, sys
guard, fixture_path = sys.argv[1:]
sys.path.insert(0, guard)
import boot_added
spec = importlib.util.spec_from_file_location("boot_added_fixtures", fixture_path)
fixtures = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixtures)
now = dt.datetime.fromisoformat("2026-11-13T19:00:00+00:00")
header = {"type":"start", "model":"fixed-cadence-bounded",
          "started_utc":"2026-11-13T17:00:00Z", "duration_seconds":10800,
          "interval_seconds":1, "timeout_seconds":5, "max_in_flight":6,
          "url":"https://fixture.example/", "expected_body_sha256":"d"*64}
proof = {"started_utc":header["started_utc"], "duration_seconds":10800,
         "url":header["url"], "expected_sha256":header["expected_body_sha256"]}
window = {"parking_start_utc":"2026-11-13T21:00:00Z"}
first = dt.datetime.fromisoformat("2026-11-13T17:10:00+00:00")
end = boot_added.validate_observation_budget(header, proof, window, first, now=now)
assert end == dt.datetime.fromisoformat("2026-11-13T20:00:00+00:00")
try:
    boot_added.validate_observation_budget(header, proof, window, first,
        now=now + dt.timedelta(seconds=1))
except boot_added.GuardError:
    pass
else:
    raise AssertionError("budget must reject one second below the 3,600-second minimum")
short = dict(header, duration_seconds=7200)
short_proof = dict(proof, duration_seconds=7200)
try:
    boot_added.validate_observation_budget(short, short_proof, window, first, now=now)
except boot_added.GuardError:
    pass
else:
    raise AssertionError("a mismatched 7,200-second header must be rejected")

fixture = fixtures.AddedNodePreflightTests(); fixture.setUp()
platform = dict(fixture.platform, expected_nodes=2)
etcd = dict(fixture.etcd)  # one voter is insufficient for a node-2 admission
try:
    boot_added.validate_pre_add_receipts(fixture.marker, fixture.baseline, platform, etcd,
        plan=fixture.plan, plan_sha256=fixture.plan_sha, index=2, now=fixture.now)
except boot_added.GuardError as exc:
    assert "exact expected voters" in str(exc), str(exc)
else:
    raise AssertionError("node-2 admission must reject the one-voter fixture")
'''
        result = self._generated_guard_result(script)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_generated_binding_checks_receipt_digests_and_original_window(self):
        digest = json.loads((self.output / "generated-source-manifest.json").read_text())[
            "observation_protocol_sha256"
        ]

        def verify():
            return self._verify_generated_binding(self.output)

        for name in ("plan.json", "first-mutation.json", "http-process.json"):
            path = self.output / name
            for receipt in ({"run": RUN}, {"run": RUN, "observation_protocol_sha256": "0" * 64}):
                path.write_text(json.dumps(receipt))
                self.assertNotEqual(verify().returncode, 0, name)
            path.unlink()

        window = {"parking_start_utc": "2026-11-13T21:00:00Z", "deadline_utc": "2026-11-13T21:10:00Z"}
        (self.output / "window.json").write_text(json.dumps(window))
        marker = {"run": RUN, "observation_protocol_sha256": digest,
                  "gates": {"window": window}}
        marker_path = self.output / "first-mutation.json"
        marker_path.write_text(json.dumps(marker))
        self.assertEqual(verify().returncode, 0)
        altered_window = dict(window, parking_start_utc="2026-11-13T21:01:00Z")
        (self.output / "window.json").write_text(json.dumps(altered_window))
        self.assertNotEqual(verify().returncode, 0)

    def test_same_date_new_run_does_not_replace_its_suffix_twice(self):
        same_date = 'gitops-full-20261112-serial3h'
        output = self.root / same_date
        builder.build_run(output, same_date, DURATION, lab=LAB)
        common = (output/'common.py').read_text()
        self.assertIn('/home/ec2-user/'+same_date+'/install/auth/kubeconfig', common)
        self.assertNotIn(same_date+'-serial3h', common)
        self.assertEqual(self._verify_generated_binding(output).returncode, 0)

    def test_declared_7200_second_new_run_builds_with_3600_second_node_cutoff(self):
        run = "gitops-full-20261115-serial"
        output = self.root / run
        manifest = builder.build_run(output, run, 7200, lab=LAB)
        protocol = json.loads((output / "run-protocol.json").read_text())
        second = (output / "start-second-add.py").read_text()
        self.assertEqual(protocol["duration_seconds"], 7200)
        self.assertEqual(manifest["run"], run)
        self.assertIn("seconds=3600", second)
        self.assertNotIn("seconds=7200", second)


if __name__ == "__main__":
    unittest.main()
