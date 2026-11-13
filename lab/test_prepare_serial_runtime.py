import ast
import contextlib
import datetime as dt
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock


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
                ("shared/declared_guard_retirement.py", "declared_guard_retirement.py"),
                ("shared/http_start_evidence.py", "http_start_evidence.py"),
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

    def _generated_protocol_binding(self):
        spec = importlib.util.spec_from_file_location(
            "generated_protocol_binding_for_auth_test", self.output / "protocol_binding.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _execution_authorization(self):
        digest = json.loads((self.output / "generated-source-manifest.json").read_text())[
            "observation_protocol_sha256"]
        return {
            "schema": "serial-execution-authorization-v1",
            "authorization_id": "approval-fixture-001",
            "run": RUN,
            "observation_protocol_sha256": digest,
            "authorized_scope": "fresh-serial-run-transition",
            "authorized": True,
            "node_addition_authorized": True,
            "topology_confirmation_authorized": True,
            "authorized_utc": "2026-11-13T17:00:00Z",
            "expires_utc": "2026-11-13T23:00:00Z",
            "convergence_seconds": 1800,
            "outage_sla_seconds": None,
            "automatic_repair_authorized": False,
        }

    def test_generated_execution_authorization_is_explicit_run_bound_fresh_and_owner_only(self):
        path = self.output / "execution-authorization.json"
        module = self._generated_protocol_binding()
        now = dt.datetime.fromisoformat("2026-11-13T18:00:00+00:00")
        with self.assertRaisesRegex(ValueError, "missing"):
            module.validate_execution_authorization(self.output, now=now)

        valid = self._execution_authorization()

        def write(value, mode=0o600):
            path.write_text(json.dumps(value))
            path.chmod(mode)

        write(valid)
        accepted = module.validate_execution_authorization(self.output, now=now)
        self.assertEqual(accepted["record"], valid)
        self.assertEqual(accepted["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())

        invalid_records = (
            {**valid, "authorized": False},
            {**valid, "node_addition_authorized": False},
            {**valid, "topology_confirmation_authorized": False},
            {**valid, "run": "gitops-full-20261112-serial3h"},
            {**valid, "observation_protocol_sha256": "0" * 64},
            {**valid, "authorized_scope": "standing-goal-only"},
            {**valid, "convergence_seconds": 1801},
            {**valid, "outage_sla_seconds": 1800},
            {**valid, "automatic_repair_authorized": True},
            {**valid, "authorized_utc": "2026-11-13T09:59:59Z",
             "expires_utc": "2026-11-13T17:59:59Z"},
            {**valid, "authorized_utc": "2026-11-13T18:01:01Z"},
            {**valid, "expires_utc": "2026-11-13T17:59:59Z"},
            {**valid, "expires_utc": "2026-11-14T02:00:01Z"},
        )
        for candidate in invalid_records:
            with self.subTest(candidate=candidate):
                write(candidate)
                with self.assertRaises(ValueError):
                    module.validate_execution_authorization(self.output, now=now)

        write(valid, mode=0o644)
        with self.assertRaisesRegex(ValueError, "mode-0600"):
            module.validate_execution_authorization(self.output, now=now)

        start_host = (self.output / "start-host.py").read_text()
        self.assertIn("validate_execution_authorization(p)", start_host)
        self.assertLess(start_host.index("validate_execution_authorization(p)"),
                        start_host.index("def aws("))
        self.assertLess(start_host.index("validate_execution_authorization(p)"),
                        start_host.index("start-instances"))
        confirm = (self.output / "confirm-topology.py").read_text()
        self.assertNotIn("execution-contract.json", confirm)
        self.assertIn("validate_execution_authorization(HERE)", confirm)
        self.assertLess(confirm.index("validate_execution_authorization(HERE)"),
                        confirm.index("host_python(script, 200)"))
        self.assertIn("topology_confirmation_authorized", confirm)

    def test_generated_confirmation_stages_exact_verified_serving_receipts_without_overwrite(self):
        source = (self.output / "confirm-topology.py").read_text()
        tree = ast.parse(source)
        template_node = next(node for node in ast.walk(tree)
                             if isinstance(node, ast.Assign)
                             and any(isinstance(target, ast.Name)
                                     and target.id == "stage_script_template"
                                     for target in node.targets))
        template = ast.literal_eval(template_node.value)
        confirm = source
        self.assertLess(confirm.index("staged_serving = host_python(stage_script, 45)"),
                        confirm.index("x = host_python(script, 200)"))
        self.assertIn("receipt_stat.st_mode & 0o777 == 0o600", confirm)
        self.assertIn('consumed["csr"] == serving["name"]', confirm)
        self.assertIn('consumed["uid"] == serving["uid"]', confirm)
        self.assertIn('consumed["node"] == node', confirm)
        self.assertIn("actual=path.read_bytes();assert actual==raw", template)
        self.assertIn("os.O_EXCL", template)
        self.assertIn("hashlib.sha256(actual).hexdigest()==expected", template)

        def entries():
            result = {}
            for node, csr, uid in (("master-1", "csr-serving-1", "uid-1"),
                                   ("master-2", "csr-serving-2", "uid-2")):
                raw = json.dumps({"status": "Passed", "node": node,
                                  "csr": csr, "uid": uid}, sort_keys=True).encode()
                result[node] = {"raw_base64": __import__("base64").b64encode(raw).decode(),
                                "sha256": hashlib.sha256(raw).hexdigest()}
            return result

        def run_stage(root, values):
            payload = __import__("base64").b64encode(
                json.dumps(values, sort_keys=True).encode()).decode()
            script = template.replace("REMOTE_ROOT", repr(str(root))).replace(
                "SERVING_PAYLOAD", payload)
            return subprocess.run([sys.executable, "-c", script], text=True,
                                  capture_output=True, check=False)

        with tempfile.TemporaryDirectory() as directory:
            remote = Path(directory)
            payload = entries()
            first = run_stage(remote, payload)
            self.assertEqual(first.returncode, 0, first.stderr)
            expected = {node: entry["sha256"] for node, entry in payload.items()}
            self.assertEqual(json.loads(first.stdout), {"files": expected})
            inodes = {}
            for node, entry in payload.items():
                path = remote / ("serving-consumed-" + node + ".json")
                self.assertEqual(path.read_bytes(), __import__("base64").b64decode(entry["raw_base64"]))
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                inodes[node] = path.stat().st_ino
            repeated = run_stage(remote, payload)
            self.assertEqual(repeated.returncode, 0, repeated.stderr)
            self.assertEqual({node: (remote / ("serving-consumed-" + node + ".json")).stat().st_ino
                              for node in payload}, inodes)

            conflict_path = remote / "serving-consumed-master-2.json"
            conflict = b'{"status":"Passed","node":"master-2","csr":"other","uid":"other"}'
            conflict_path.write_bytes(conflict)
            conflict_path.chmod(0o600)
            refused = run_stage(remote, payload)
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(conflict_path.read_bytes(), conflict)

        with tempfile.TemporaryDirectory() as directory:
            remote = Path(directory)
            corrupt = entries()
            corrupt["master-1"]["sha256"] = "0" * 64
            refused = run_stage(remote, corrupt)
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(list(remote.iterdir()), [])

    def test_generated_confirmation_imports_local_and_remote_receipt_dependencies(self):
        source = (self.output / "confirm-topology.py").read_text()
        tree = ast.parse(source)

        # Execute the generated module's real local import block, then run its
        # inserted receipt-validation fragment against a private temp receipt.
        namespace = {"__builtins__": __builtins__}
        for statement in tree.body:
            if isinstance(statement, (ast.Import, ast.ImportFrom)):
                if isinstance(statement, ast.ImportFrom) and statement.module == "common":
                    break
                exec(compile(ast.Module(body=[statement], type_ignores=[]),
                             "generated-confirm-imports.py", "exec"), namespace)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            consumed = {"status": "Passed", "node": "master-1",
                        "csr": "serving-master-1", "uid": "uid-1"}
            (root / "serving-consumed-master-1.json").write_text(json.dumps(consumed))
            namespace.update({"HERE": root, "consumed": consumed,
                              "serving": {"name": "serving-master-1", "uid": "uid-1"},
                              "node": "master-1", "serving_receipts": {}})
            start = source.index("    receipt_path = HERE / (\"serving-consumed-\" + node")
            end = source.index("serving_receipt_hashes =", start)
            fragment = "\n".join(line[4:] if line.startswith("    ") else line
                                  for line in source[start:end].splitlines())
            exec(compile(fragment, "generated-confirm-local-receipt-gate.py", "exec"),
                 namespace)
            self.assertEqual(namespace["serving_receipts"]["master-1"]["sha256"],
                             hashlib.sha256((root / "serving-consumed-master-1.json").read_bytes()).hexdigest())

        # Extract the generated remote script expression without executing it,
        # then execute only its import and receipt-hash decode lines locally.
        script_assignment = next(node for node in ast.walk(tree)
                                 if isinstance(node, ast.Assign)
                                 and any(isinstance(target, ast.Name) and target.id == "script"
                                         for target in node.targets))
        script_env = {
            "base64": __import__("base64"), "json": json,
            "marker_hash": "marker-hash", "approval_payload": "[]",
            "execution_authorization_sha256": "auth-hash",
            "serving_receipt_hashes": {"master-1": "a" * 64, "master-2": "b" * 64},
        }
        remote_script = eval(compile(ast.Expression(script_assignment.value),
                                     "generated-confirm-remote-template.py", "eval"),
                             {"__builtins__": {}}, script_env)
        decode_line = next(line for line in remote_script.splitlines()
                           if line.startswith("serving_receipt_sha256="))
        remote_namespace = {}
        exec(remote_script.splitlines()[0] + "\n" + decode_line,
             remote_namespace)
        self.assertEqual(remote_namespace["serving_receipt_sha256"],
                         script_env["serving_receipt_hashes"])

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
        process_body = next(body for tag, body in heredocs if tag == "PROCESS")
        self.assertLess(process_body.index("sys.path.insert(0,"),
                        process_body.index("from protocol_binding import verify"))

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

    def test_recovered_http_start_is_resolved_and_provenance_is_bound_end_to_end(self):
        manifest = json.loads((self.output / "generated-source-manifest.json").read_text())
        self.assertIn("http_start_evidence.py", manifest["files"])
        self.assertEqual(hashlib.sha256((self.output / "http_start_evidence.py").read_bytes()).hexdigest(),
                         manifest["files"]["http_start_evidence.py"])
        checks = {
            "common.py": "proof=resolve_http_start(HERE)['proof']",
            "start-second-add.py": "resolve_http_start(HERE)",
            "continue-topology.py": "resolve_http_start(HERE)",
            "prepare-join-media.py": "resolve_http_start",
            "mark-first-addition.py": "http_start_evidence",
            "confirm-topology.py": "http_start_evidence",
            "verify-topology-completion.py": "http_start_evidence",
            "evaluate-full.py": "resolve_http_start(directory)",
        }
        for name, anchor in checks.items():
            with self.subTest(name=name):
                self.assertIn(anchor, (self.output / name).read_text())
        for name in ("common.py", "start-second-add.py", "continue-topology.py",
                     "prepare-join-media.py", "confirm-topology.py",
                     "verify-topology-completion.py"):
            source = (self.output / name).read_text()
            self.assertNotIn("start['exit']==0", source, name)
            self.assertNotIn('start["exit"] == 0', source, name)
        marker = (self.output / "mark-first-addition.py").read_text()
        self.assertIn("'http_start_evidence':http_start['provenance']", marker)
        self.assertIn("validate_first_mutation_budget", marker)
        self.assertIn("header_raw=(b/'http-continuous.jsonl').read_bytes().splitlines()[0]", marker)
        self.assertIn("c['observation_budget']=validate_first_mutation_budget", marker)
        self.assertNotIn("total_seconds()>10800", marker)
        confirmation = (self.output / "confirm-topology.py").read_text()
        self.assertIn("'http_start_evidence':http_start_provenance", confirmation)
        completion = (self.output / "verify-topology-completion.py").read_text()
        self.assertIn('"http_start_evidence": http_start_provenance', completion)
        evaluator = (self.output / "evaluate-full.py").read_text()
        self.assertIn("marker['gates']['http_start_evidence']==confirmation['http_start_evidence']==topology['http_start_evidence']==http_start_provenance", evaluator)
        self.assertIn("details['observation_budget']=budget", evaluator)
        self.assertIn("expected_budget=validate_first_mutation_budget(protocol", evaluator)
        self.assertIn("need(budget==expected_budget", evaluator)
        self.assertIn("'kind':'pre-mutation observation budget correction'", evaluator)
        self.assertIn("'observation_budget':details['observation_budget']", evaluator)

        media_tree = ast.parse((self.output / "prepare-join-media.py").read_text())
        verify_http = next(node for node in media_tree.body
                           if isinstance(node, ast.FunctionDef) and node.name == "verify_http")
        code_assign = next(node for node in verify_http.body
                           if isinstance(node, ast.Assign) and any(
                               isinstance(t, ast.Name) and t.id == "code" for t in node.targets))
        media_remote = eval(compile(ast.Expression(code_assign.value), "media-http-source", "eval"), {
            "HOST_PROOF": "/fixture/http-process.json", "BODY_SHA": "a" * 64,
            "HOST_ROOT": "/fixture/run", "fixture": {"url": "https://fixture.invalid/",},
        })
        compile(media_remote, "generated-media-http-remote", "exec")
        for name in ("mark-first-addition.py", "confirm-topology.py"):
            tree = ast.parse((self.output / name).read_text())
            remote = next(value.value for value in ast.walk(tree)
                          if isinstance(value, ast.Constant) and isinstance(value.value, str)
                          and "proof_sha256" in value.value
                          and "http_start_evidence" in value.value
                          and "pathlib.Path(" in value.value)
            compile(remote.replace("PAYLOAD", "e30="), "generated-" + name + "-remote", "exec")
            if name == "mark-first-addition.py":
                lines = remote.replace("PAYLOAD", "e30=").splitlines()
                early = next(line.strip() for line in lines
                             if line.lstrip().startswith("assert dt.datetime.fromisoformat(h['started_utc']"))
                late_budget = next(line.strip() for line in lines
                                   if line.startswith("c['observation_budget']=validate_first_mutation_budget("))
                marker_write = next(line.strip() for line in lines
                                     if line.startswith("value={") and "'first_mutation_utc':mutation_utc.isoformat()" in line)
                start = "2026-11-13T17:00:00Z"
                budget_protocol = observation_protocol.make_protocol(RUN, DURATION)
                mutation_time = dt.datetime.fromisoformat("2026-11-13T18:30:00+00:00")
                namespace = {
                    "dt": dt, "h": {"started_utc": start}, "proof": {"started_utc": start},
                    "header": {"started_utc": start}, "c": {"baseline": {"window_started_utc": start}},
                }
                exec(early, namespace)
                self.assertNotIn("observation_budget", namespace["c"])
                namespace.update({
                    "validate_first_mutation_budget": observation_protocol.validate_first_mutation_budget,
                    "protocol": budget_protocol, "mutation_utc": mutation_time,
                    "parking_start": "2026-11-13T21:20:00Z",
                })
                namespace["c"]["window"] = {"parking_start_utc": namespace["parking_start"]}
                namespace["c"]["baseline"]["window_started_utc"] = start
                exec(late_budget, namespace)
                namespace.update({"p": {"run": RUN}, "proofs": {"http": {}, "resource": {}},
                                  "pbytes": b"plan", "hashlib": hashlib})
                exec(marker_write, namespace)
                self.assertEqual(namespace["value"]["gates"]["observation_budget"],
                                 namespace["c"]["observation_budget"])
                self.assertEqual(namespace["value"]["first_mutation_utc"],
                                 namespace["c"]["observation_budget"]["checked_utc"])

        outside = self.root / "outside-cwd"
        outside.mkdir()
        script = ("import pathlib,sys;sys.path.insert(0,sys.argv[1]);"
                  "import http_start_evidence;"
                  "assert pathlib.Path(http_start_evidence.__file__).resolve().parent==pathlib.Path(sys.argv[1]).resolve()")
        imported = subprocess.run([sys.executable, "-c", script, str(self.output)],
                                  cwd=outside, text=True, capture_output=True)
        self.assertEqual(imported.returncode, 0, imported.stderr)

    def test_generated_topology_event_write_returns_and_validates_remote_receipt(self):
        source = (self.output / "verify-topology-completion.py").read_text()
        tree = ast.parse(source)
        assignment = next(node for node in ast.walk(tree)
                          if isinstance(node, ast.Assign)
                          and any(isinstance(target, ast.Name) and target.id == "host_script"
                                  for target in node.targets))
        expected_events = {
            "run": RUN,
            "first_mutation_utc": "2026-11-13T17:00:00+00:00",
            "confirmed_utc": "2026-11-13T18:00:00+00:00",
            "converged_utc": "2026-11-13T18:20:00+00:00",
        }
        payload = __import__("base64").b64encode(json.dumps(expected_events).encode()).decode()
        host_script = eval(compile(ast.Expression(assignment.value),
                                   "generated-topology-event-write.py", "eval"),
                           {"__builtins__": {"repr": repr}}, {"payload": payload})
        path_match = re.search(r"pathlib\.Path\('([^']+)/case-events-progress\.json'\)",
                               host_script)
        self.assertIsNotNone(path_match)
        old_root = path_match.group(1)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload_match = re.search(r"base64\.b64decode\('([^']+)'\)", host_script)
            self.assertIsNotNone(payload_match)
            self.assertEqual(json.loads(__import__("base64").b64decode(
                payload_match.group(1))), expected_events)
            events_path = root / "case-events-progress.json"
            previous = {key: expected_events[key] for key in
                        ("run", "first_mutation_utc", "confirmed_utc")}
            events_path.write_text(json.dumps(previous))
            adapted = host_script.replace(old_root, str(root))
            result = subprocess.run([sys.executable, "-c", adapted], text=True,
                                    capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            receipt = json.loads(result.stdout)
            self.assertEqual(receipt, {
                "run": expected_events["run"],
                "first_mutation_utc": expected_events["first_mutation_utc"],
                "confirmed_utc": expected_events["confirmed_utc"],
                "converged_utc": expected_events["converged_utc"],
                "sha256": hashlib.sha256(events_path.read_bytes()).hexdigest(),
            })
            self.assertEqual(json.loads(events_path.read_text()), expected_events)

        self.assertIn("remote_event_receipt=host_python(host_script, 45)", source)
        self.assertIn("expected_event_sha256=hashlib.sha256(json.dumps(events,indent=2).encode()).hexdigest()", source)
        self.assertIn("assert remote_event_receipt ==", source)

    def test_generated_first_mutation_uses_original_header_budget_without_resetting_clock(self):
        protocol = observation_protocol.make_protocol(RUN, DURATION)
        start = "2026-11-13T17:00:00Z"
        baseline = start
        parking = "2026-11-13T21:20:00Z"
        budget = observation_protocol.validate_first_mutation_budget(
            protocol, original_start_utc=start, baseline_start_utc=baseline,
            parking_start_utc=parking, now_utc="2026-11-13T18:30:00Z")
        self.assertEqual(budget["basis"], "original-declared-http-header")
        self.assertEqual(budget["original_http_started_utc"], "2026-11-13T17:00:00+00:00")
        self.assertTrue(budget["legacy_duration_from_mutation_gate_would_refuse"])
        self.assertEqual(budget["first_node_health_cutoff_utc"], "2026-11-13T18:58:00+00:00")

        for kwargs in (
            {"original_start_utc": "2026-11-13T17:00:01Z", "baseline_start_utc": baseline,
             "parking_start_utc": parking, "now_utc": "2026-11-13T18:30:00Z"},
            {"original_start_utc": start, "baseline_start_utc": baseline,
             "parking_start_utc": "2026-11-13T20:19:59Z", "now_utc": "2026-11-13T18:30:00Z"},
            {"original_start_utc": start, "baseline_start_utc": baseline,
             "parking_start_utc": parking, "now_utc": "2026-11-13T18:58:00Z"},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                observation_protocol.validate_first_mutation_budget(protocol, **kwargs)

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

    def test_generated_rollover_guard_binds_exact_retired_session_before_cloud_checks(self):
        guard_path = self.output / "guards/rollover_setup_window.py"
        source = guard_path.read_text()
        self.assertNotIn("32951", source)
        self.assertIn("expected_guard_session", source)
        tree = ast.parse(source)
        main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")
        calls = [node for node in ast.walk(main) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)]
        positions = {}
        for name in ("validate_retired_guard", "validate_receipts", "aws_instance"):
            positions[name] = min(call.lineno for call in calls if call.func.id == name)
        self.assertLess(positions["validate_retired_guard"], positions["validate_receipts"])
        self.assertLess(positions["validate_receipts"], positions["aws_instance"])

        script = r'''import datetime as dt,sys
sys.path.insert(0,sys.argv[1])
import rollover_setup_window as g
window={'started_utc':'2026-11-13T17:00:00Z','parking_start_utc':'2026-11-13T20:30:00Z','deadline_utc':'2026-11-13T20:45:00Z'}
retired={'run':'gitops-full-20261113-serial','old_window_sha256':'a'*64,'guard_session_id':14784,
         'guard_exit_code':0,'observed_utc':'2026-11-13T17:30:00Z','parked_snapshot_sha256':'b'*64,'compute_final_sha256':'c'*64}
parked={'run':retired['run'],'window':window,'observed_utc':'2026-11-13T17:10:00Z',
        'no_addition_mutation':True,'no_http_probe':True,'all_guests_off':True}
final={'host_state':'stopped','forced_shutdown':False,'observed_utc':'2026-11-13T17:20:00Z'}
now=dt.datetime.fromisoformat('2026-11-13T18:00:00+00:00')
g.validate_receipts(window,retired,parked,final,window_sha='a'*64,expected_guard_session=14784,now=now)
try:g.validate_receipts(window,retired,parked,final,window_sha='a'*64,expected_guard_session=32951,now=now)
except ValueError:pass
else:raise AssertionError('a different tool-session ID must fail closed')
'''
        result = subprocess.run([sys.executable, "-c", script, str(guard_path.parent)],
                                text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def _execute_generated_resume(self, restore_receipt):
        source = (self.output / "prepare-resumed-window.py").read_text()
        state = self.output
        for name, data in {
            "full-window-guard-launch.json": {"pid": 1},
            "volume-binding.json": {"volume_id": "vol-new", "root_volume_id": "vol-root"},
            "retained-storage.json": {
                "prior_run": "gitops-full-20261112",
                "binding": {"volume_id": "vol-old"},
                "format_intent": {"filesystem_uuid": "fs-old", "pool": "/var/lib/libvirt/images/gitops-full-20261112"},
            },
        }.items():
            (state / name).write_text(json.dumps(data))
        initial = state / "retained-storage-restored.json"
        initial.write_text('{"initial_proof":true}')
        resumed_receipt = {"existing_sno_running": True, "os_reinstalled": False,
                           "all_other_guests_off": True}
        events, remote_scripts = [], []
        common = types.ModuleType("common")
        common.HERE = state
        common.run = lambda *args, **kwargs: (events.append("ssh-preflight") or types.SimpleNamespace(returncode=0))
        def host_python(script, timeout):
            remote_scripts.append(script)
            if "restore_retained_storage as helper" in script:
                events.append("restore-old-pool")
                return restore_receipt
            if "resume_sno.py" in script:
                events.append("boot-existing-sno")
                return {"receipt_base64": __import__("base64").b64encode(json.dumps(resumed_receipt).encode()).decode()}
            raise AssertionError("unexpected remote script")
        common.host_python = host_python
        common.save = lambda name, value: (state / name).write_text(json.dumps(value))
        def run(argv, **kwargs):
            events.append(Path(argv[1]).name)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.dict(sys.modules, {"common": common}), mock.patch("subprocess.run", side_effect=run):
            with contextlib.redirect_stdout(io.StringIO()):
                exec(compile(source, "prepare-resumed-window.py", "exec"), {"__name__": "generated_resume"})
        return state, events, remote_scripts, initial.read_text()

    def test_generated_resume_restores_prior_pool_before_boot_and_preserves_initial_receipt(self):
        receipt = {
            "schema": "retained-storage-restore-v1", "restored_utc": "2026-11-13T18:00:00Z",
            "prior_run": "gitops-full-20261112", "volume_id": "vol-old", "root_volume_id": "vol-root",
            "filesystem_uuid": "fs-old", "pool": "/var/lib/libvirt/images/gitops-full-20261112",
            "mounted_and_verified": True, "mounted_by_helper": True, "format_performed": False,
            "guest_actions": [], "all_six_guests_off": True, "autostop_timer_active": True,
            "prior_disks_modified": False,
        }
        state, events, remote_scripts, initial_bytes = self._execute_generated_resume(receipt)
        self.assertLess(events.index("archive-remote-setup.py"), events.index("restore-old-pool"))
        self.assertLess(events.index("bound-test-connectivity.py"), events.index("restore-old-pool"))
        self.assertLess(events.index("restore-old-pool"), events.index("boot-existing-sno"))
        self.assertLess(events.index("boot-existing-sno"), events.index("start-resource-monitor.py"))
        self.assertIn("helper.OUTPUT_NAME='resume-retained-storage-restored.json'", remote_scripts[0])
        self.assertIn("helper.main(['--state-dir',str(b)])", remote_scripts[0])
        self.assertEqual((state / "retained-storage-restored.json").read_text(), initial_bytes)
        saved = json.loads((state / "resume-retained-storage-restored.json").read_text())
        self.assertEqual(saved, receipt)

    def test_generated_resume_refuses_bad_restore_receipt_before_sno_boot(self):
        receipt = {
            "schema": "retained-storage-restore-v1", "restored_utc": "2026-11-13T18:00:00Z",
            "prior_run": "gitops-full-20261112", "volume_id": "vol-old", "root_volume_id": "vol-root",
            "filesystem_uuid": "fs-old", "pool": "/var/lib/libvirt/images/gitops-full-20261112",
            "mounted_and_verified": True, "mounted_by_helper": True, "format_performed": True,
            "guest_actions": [], "all_six_guests_off": True, "autostop_timer_active": True,
            "prior_disks_modified": False,
        }
        source = (self.output / "prepare-resumed-window.py").read_text()
        state = self.output
        for name, data in {
            "full-window-guard-launch.json": {"pid": 1},
            "volume-binding.json": {"volume_id": "vol-new", "root_volume_id": "vol-root"},
            "retained-storage.json": {"prior_run": "gitops-full-20261112", "binding": {"volume_id": "vol-old"},
                "format_intent": {"filesystem_uuid": "fs-old", "pool": "/var/lib/libvirt/images/gitops-full-20261112"}},
        }.items(): (state / name).write_text(json.dumps(data))
        events=[];common=types.ModuleType("common");common.HERE=state
        common.run=lambda *a,**k:types.SimpleNamespace(returncode=0)
        common.host_python=lambda script,timeout:(events.append("restore") or receipt)
        common.save=lambda *a,**k:None
        def run(argv, **kwargs): events.append(Path(argv[1]).name);return types.SimpleNamespace(returncode=0,stdout="",stderr="")
        with mock.patch.dict(sys.modules,{"common":common}),mock.patch("subprocess.run",side_effect=run):
            with self.assertRaises(AssertionError):
                with contextlib.redirect_stdout(io.StringIO()): exec(compile(source,"prepare-resumed-window.py","exec"),{"__name__":"generated_resume"})
        self.assertEqual(events.count("restore"),1)
        self.assertNotIn("resume_sno.py",events)

    def test_generated_baseline_applies_http_budget_before_any_probe_subprocess(self):
        state = self.output
        now = dt.datetime(2026, 11, 13, 17, 0, tzinfo=dt.timezone.utc)
        protocol = json.loads((state / "run-protocol.json").read_text())
        source = (state / "begin-full-baseline.py").read_text()
        def execute(remaining):
            for name, value in {
                "resumed-prebaseline-ready.json": {"status":"Passed","same_installed_cluster":True},
                "fresh-kvm-qualification.json": {"actual_l2_kvm_pass":True},
                "window.json": {"parking_start_utc":(now+dt.timedelta(seconds=remaining)).isoformat()},
                "latest-platform-qualification.json": {"observed_utc":now.isoformat()},
                "latest-etcd-health.json": {"observed_utc":now.isoformat()},
                "current-fixture-ready.json": {"observed_utc":now.isoformat()},
            }.items(): (state/name).write_text(json.dumps(value))
            fake_dt=types.ModuleType("datetime")
            class FrozenDateTime:
                @classmethod
                def now(cls, tz=None): return now
                @classmethod
                def fromisoformat(cls, value): return dt.datetime.fromisoformat(value)
            fake_dt.datetime=FrozenDateTime;fake_dt.timedelta=dt.timedelta;fake_dt.timezone=dt.timezone
            common=types.ModuleType("common");common.HERE=state;common.PROTOCOL=protocol
            common.save=lambda name,value:(state/name).write_text(json.dumps(value))
            calls=[]
            def run(argv,**kwargs): calls.append(Path(argv[1]).name);return types.SimpleNamespace(returncode=0)
            with mock.patch.dict(sys.modules,{"common":common,"datetime":fake_dt}),mock.patch("subprocess.run",side_effect=run):
                try:
                    with contextlib.redirect_stdout(io.StringIO()): exec(compile(source,"begin-full-baseline.py","exec"),{"__name__":"generated_baseline"})
                except Exception as exc:
                    return calls,exc
            return calls,None
        calls,error=execute(12029)
        self.assertTrue(calls==[] and error is not None, (calls,error))
        calls,error=execute(12030)
        self.assertIsNone(error)
        self.assertEqual(calls[0],"start-http.py")


if __name__ == "__main__":
    unittest.main()
