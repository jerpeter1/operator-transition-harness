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
