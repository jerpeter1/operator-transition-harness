import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import launch_declared_deadline as launch


class LaunchDeclaredDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.workspace = self.root / "workspace"
        self.repo_lab = self.workspace / launch.REPOSITORY_LAB
        self.repo_lab.mkdir(parents=True)
        shutil.copy2(Path(__file__).resolve().parent / "observation_protocol.py",
                     self.repo_lab / "observation_protocol.py")
        self.private = self.workspace / launch.PRIVATE_ROOT
        self.private.mkdir(parents=True)
        self.private.chmod(0o700)
        self.run = "gitops-full-20261112-serial3h"
        self.state = self.private / self.run
        self.state.mkdir(mode=0o700)
        self.state.chmod(0o700)
        self.protocol_module = launch._protocol_module(self.workspace)
        self.protocol = self.protocol_module.make_protocol(self.run, 10800)
        self._write_json("run-protocol.json", self.protocol, mode=0o600)
        self.deadline_source = b"# deadline waits for the declared window\n"
        self.park_source = b"# preserved graceful park source\n"
        (self.state / "deadline.py").write_bytes(self.deadline_source)
        (self.state / "park.py").write_bytes(self.park_source)
        hashes = {
            "deadline.py": hashlib.sha256(self.deadline_source).hexdigest(),
            "park.py": hashlib.sha256(self.park_source).hexdigest(),
        }
        self.manifest = {
            "run": self.run,
            "observation_protocol_sha256": self.protocol_module.protocol_sha256(self.protocol),
            "source_only": True,
            "files": hashes,
        }
        self._write_json("generated-source-manifest.json", self.manifest, mode=0o600)
        self.started = dt.datetime(2026, 11, 12, 20, 0, 0, 123456, tzinfo=dt.timezone.utc)
        self.instance = "i-0123456789abcdef0"
        self._write_window()

    def tearDown(self):
        self.temp.cleanup()

    def _write_json(self, name, value, *, mode=None):
        path = self.state / name
        path.write_text(json.dumps(value, sort_keys=True))
        if mode is not None:
            path.chmod(mode)
        return path

    def _write_window(self, *, window=None, intent=None, host=None, volume=None):
        window = window or {
            "started_utc": self.started.isoformat(),
            "parking_start_utc": (self.started + dt.timedelta(minutes=210)).isoformat(),
            "deadline_utc": (self.started + dt.timedelta(minutes=225)).isoformat(),
            "instance_id": self.instance,
        }
        intent = intent or {"instance_id": self.instance, "started_utc": self.started.isoformat()}
        host = host or {"instance_id": self.instance}
        volume = volume or {"instance_id": self.instance, "volume_id": "vol-0abcdef"}
        self._write_json("window.json", window)
        self._write_json("start-intent.json", intent)
        self._write_json("host-binding.json", host)
        self._write_json("volume-binding.json", volume)

    def test_valid_initial_window_matches_exact_identity_and_deadline_offsets(self):
        now = self.started + dt.timedelta(seconds=30)
        result = launch.validate_initial_window(self.workspace, self.state, now=now)
        self.assertEqual(result["protocol"]["run"], self.run)
        self.assertEqual(result["window"]["instance_id"], self.instance)
        self.assertEqual(result["window_raw_sha256"], hashlib.sha256((self.state / "window.json").read_bytes()).hexdigest())
        self.assertEqual(result["protocol_sha256"], self.manifest["observation_protocol_sha256"])
        self.assertEqual(result["files"]["deadline.py"], hashlib.sha256(self.deadline_source).hexdigest())

    def test_rejects_identity_mismatch_or_optional_volume_mismatch(self):
        bad_cases = [
            {"intent": {"instance_id": "i-other", "started_utc": self.started.isoformat()}},
            {"host": {"instance_id": "i-other"}},
            {"volume": {"instance_id": "i-other"}},
            {"window": {"started_utc": self.started.isoformat(),
                         "parking_start_utc": (self.started + dt.timedelta(minutes=210)).isoformat(),
                         "deadline_utc": (self.started + dt.timedelta(minutes=225)).isoformat(),
                         "instance_id": "i-other"}},
        ]
        for change in bad_cases:
            with self.subTest(change=change):
                self._write_window(**change)
                with self.assertRaises(launch.LaunchError):
                    launch.validate_initial_window(self.workspace, self.state,
                                                   now=self.started + dt.timedelta(seconds=20))
        self._write_window(volume={"volume_id": "vol-0abcdef"})
        self.assertEqual(launch.validate_initial_window(
            self.workspace, self.state, now=self.started + dt.timedelta(seconds=20))["window"]["instance_id"],
            self.instance)

    def test_rejects_timing_age_future_window_and_timing_offsets(self):
        for now in (self.started - dt.timedelta(seconds=1),
                    self.started + dt.timedelta(seconds=90)):
            with self.subTest(now=now), self.assertRaisesRegex(launch.LaunchError, "future-dated or older"):
                launch.validate_initial_window(self.workspace, self.state, now=now)
        bad_window = {
            "started_utc": self.started.isoformat(),
            "parking_start_utc": (self.started + dt.timedelta(minutes=209)).isoformat(),
            "deadline_utc": (self.started + dt.timedelta(minutes=225)).isoformat(),
            "instance_id": self.instance,
        }
        self._write_window(window=bad_window)
        with self.assertRaisesRegex(launch.LaunchError, "parking time"):
            launch.validate_initial_window(self.workspace, self.state,
                                           now=self.started + dt.timedelta(seconds=20))

    def test_rejects_old_run_path_escape_or_nested_state_directory(self):
        old = self.private / launch.OLD_RUN
        old.mkdir(mode=0o700)
        old.chmod(0o700)
        old_protocol = self.protocol_module.make_protocol(launch.OLD_RUN, 7200)
        old_hashes = {}
        for name, content in (("deadline.py", b"# old deadline\n"), ("park.py", b"# old park\n")):
            (old / name).write_bytes(content)
            old_hashes[name] = hashlib.sha256(content).hexdigest()
        (old / "run-protocol.json").write_text(json.dumps(old_protocol))
        (old / "run-protocol.json").chmod(0o600)
        self._write_json_old = json.dumps({
            "run": launch.OLD_RUN, "source_only": True,
            "observation_protocol_sha256": self.protocol_module.protocol_sha256(old_protocol),
            "files": old_hashes,
        })
        (old / "generated-source-manifest.json").write_text(self._write_json_old)
        with self.assertRaises(launch.LaunchError):
            launch.validate_initial_window(self.workspace, old, now=self.started + dt.timedelta(seconds=20))
        outside = self.root / self.run
        outside.mkdir(mode=0o700)
        with self.assertRaises(launch.LaunchError):
            launch.validate_initial_window(self.workspace, outside, now=self.started + dt.timedelta(seconds=20))
        nested = self.private / "nested" / self.run
        nested.mkdir(parents=True, mode=0o700)
        nested.chmod(0o700)
        (nested / "run-protocol.json").write_bytes((self.state / "run-protocol.json").read_bytes())
        (nested / "run-protocol.json").chmod(0o600)
        with self.assertRaises(launch.LaunchError):
            launch.validate_initial_window(self.workspace, nested, now=self.started + dt.timedelta(seconds=20))

    def test_rejects_tampered_generated_sources_manifest_and_non_private_protocol(self):
        for name in ("deadline.py", "park.py"):
            with self.subTest(source=name):
                original = (self.state / name).read_bytes()
                (self.state / name).write_bytes(original + b"# tampered\n")
                with self.assertRaisesRegex(launch.LaunchError, "hash changed"):
                    launch.validate_initial_window(self.workspace, self.state,
                                                   now=self.started + dt.timedelta(seconds=20))
                (self.state / name).write_bytes(original)
        bad_manifest = dict(self.manifest, observation_protocol_sha256="0" * 64)
        self._write_json("generated-source-manifest.json", bad_manifest, mode=0o600)
        with self.assertRaisesRegex(launch.LaunchError, "does not bind"):
            launch.validate_initial_window(self.workspace, self.state,
                                           now=self.started + dt.timedelta(seconds=20))
        self._write_json("generated-source-manifest.json", self.manifest, mode=0o600)
        (self.state / "run-protocol.json").chmod(0o644)
        with self.assertRaisesRegex(launch.LaunchError, "strict declaration"):
            launch.validate_initial_window(self.workspace, self.state,
                                           now=self.started + dt.timedelta(seconds=20))

    def test_rejects_reused_initial_or_future_mutation_artifacts(self):
        for name in launch.NO_INITIAL_ARTIFACTS:
            with self.subTest(artifact=name):
                (self.state / name).write_text("{}"); (self.state / name).unlink()
                # A symlink is also a marker and must block the initial-only path.
                target = self.state / "artifact-target"
                target.write_text("{}"); (self.state / name).symlink_to(target)
                with self.assertRaisesRegex(launch.LaunchError, "Initial-only launch refused"):
                    launch.validate_initial_window(self.workspace, self.state,
                                                   now=self.started + dt.timedelta(seconds=20))
                (self.state / name).unlink(); target.unlink()

    def test_wait_for_window_is_read_only_and_bounded_to_sixty_seconds(self):
        (self.state / "window.json").unlink()
        tick = [0.0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            tick[0] += seconds

        with self.assertRaises(TimeoutError):
            launch.wait_for_initial_window(self.state, clock=lambda: tick[0], sleep=sleep)
        self.assertEqual(sum(sleeps), 60)
        self.assertFalse((self.state / "initial-window-guard-launch.json").exists())

    def test_launch_receipt_exec_env_and_identity_are_bound_with_exec_mock(self):
        now = self.started + dt.timedelta(seconds=30)
        calls = []

        def exec_mock(path, argv):
            calls.append((path, argv))
            self.assertTrue((self.state / "initial-window-guard-launch.json").is_file())
            self.assertEqual(os.environ["GITOPS_PROJECT_ROOT"], str(self.workspace.resolve()))
            self.assertEqual(os.environ["GITOPS_RUN_DIR"], str(self.state.resolve()))

        with mock.patch.dict(os.environ, {}, clear=False):
            result = launch.launch_declared_deadline(
                self.workspace, self.state,
                wait_fn=lambda _: None,
                exec_fn=exec_mock,
                clock=lambda: now,
                pid_fn=lambda: 12345,
                proc_start_fn=lambda pid: "ps-lstart:Wed Nov 12 20:00:00 2026",
            )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], os.sys.executable)
        self.assertEqual(calls[0][1], [os.sys.executable, str(self.state.resolve() / "deadline.py")])
        receipt = json.loads((self.state / "initial-window-guard-launch.json").read_text())
        self.assertEqual(receipt["pid"], 12345)
        self.assertEqual(receipt["proc_start_string"], "ps-lstart:Wed Nov 12 20:00:00 2026")
        self.assertEqual(receipt["window_raw_sha256"], hashlib.sha256((self.state / "window.json").read_bytes()).hexdigest())
        self.assertEqual(receipt["protocol_sha256"], self.manifest["observation_protocol_sha256"])
        self.assertEqual(receipt["source_sha256"], hashlib.sha256(Path(launch.__file__).read_bytes()).hexdigest())
        self.assertTrue(result["exec_requested"])

    def test_existing_guard_receipt_refuses_relaunch_without_exec(self):
        (self.state / "initial-window-guard-launch.json").write_text("{}")
        called = []
        with self.assertRaisesRegex(launch.LaunchError, "Initial-only launch refused"):
            launch.launch_declared_deadline(
                self.workspace, self.state, wait_fn=lambda _: None,
                exec_fn=lambda *args: called.append(args),
                clock=lambda: self.started + dt.timedelta(seconds=20),
            )
        self.assertEqual(called, [])

    def test_wrapper_has_no_cloud_or_automation_timer_actions(self):
        source = Path(launch.__file__).read_text().lower()
        for forbidden in ("start-instances", "stop-instances", "aws ", "ssh ",
                          "create_automation", "create_schedule", "systemctl enable"):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
