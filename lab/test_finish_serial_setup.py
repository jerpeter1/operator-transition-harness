import contextlib
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import finish_serial_setup as setup
from prepare_proxy_ca_precheck import ProxyPrecheckError

NOW = dt.datetime(2026, 11, 12, 21, 0, tzinfo=dt.timezone.utc)


def jwrite(path, value):
    Path(path).write_text(json.dumps(value), encoding="utf-8")


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += dt.timedelta(seconds=seconds)


class FinishSerialSetupTests(unittest.TestCase):
    def test_deadline_is_launch_relative_and_keeps_park_reserve(self):
        launch = {"started_utc": "2026-11-12T20:00:00Z"}
        self.assertEqual(setup.install_deadline(launch, "2026-11-12T23:00:00Z"),
                         dt.datetime(2026, 11, 12, 21, 45, tzinfo=dt.timezone.utc))
        self.assertEqual(setup.install_deadline(launch, "2026-11-12T21:30:00Z"),
                         dt.datetime(2026, 11, 12, 21, 0, tzinfo=dt.timezone.utc))

    def test_observation_rejects_stale_terminal_and_resource_breach(self):
        launch = {"pid": 51, "proc_start_ticks": "900", "started_utc": NOW.isoformat()}
        base = {"observed_utc": NOW.isoformat(), "host_available_mib": 4096,
                "host_free_gib": 40, "same_process": True, "process_state": "S"}
        self.assertIsNone(setup.validate_install_observation(base, launch, NOW))
        self.assertEqual(setup.validate_install_observation(
            dict(base, result={"exit": 0}), launch, NOW), {"exit": 0})
        for changed in (dict(base, observed_utc=(NOW - dt.timedelta(seconds=151)).isoformat()),
                        dict(base, observed_utc=(NOW + dt.timedelta(seconds=6)).isoformat()),
                        dict(base, result={"exit": 2}), dict(base, process_state="Z"),
                        dict(base, host_free_gib=39.9)):
            with self.assertRaises(ProxyPrecheckError):
                setup.validate_install_observation(changed, launch, NOW)

    def fixture(self, *, observed=None, include_binding=True, parking="2026-11-12T23:00:00Z"):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        state = root / "lab" / "private" / "serial3h"
        state.mkdir(parents=True, mode=0o700)
        os.chmod(state, 0o700)
        launch = {"pid": 51, "proc_start_ticks": "900", "started_utc": "2026-11-12T20:00:00Z"}
        jwrite(state / "install-wait-launch.json", launch)
        jwrite(state / "boot-sno.json", {"new_sno_running": True, "domain_uuid_bound": True,
                                        "native_autostop_active": True})
        jwrite(state / "window.json", {"parking_start_utc": parking})
        jwrite(state / "latest-install.json", observed or {
            "observed_utc": NOW.isoformat(), "same_process": True, "process_state": "S",
            "host_available_mib": 9000, "host_free_gib": 90, "result": {"exit": 0, "summary": "ok"}})
        jwrite(state / "proxy-ca-precheck-intent.json", {"deadline_utc": "2026-11-12T22:00:00Z"})
        if include_binding:
            jwrite(state / "proxy-ca-binding.json", {"config_bytes_preserved": True, "permissions_preserved": True})
        protocol = {"run": "serial3h", "duration_seconds": 10800}
        common = types.SimpleNamespace(HERE=state, ROOT=root, host_python=mock.Mock(return_value={
            "launch": launch, "result": {"exit": 0, "summary": "ok"},
            "timer_active": True, "sno_running": True}))

        @contextlib.contextmanager
        def runtime(project, state_path):
            yield protocol, common
        self.addCleanup(tmp.cleanup)
        return root, state, launch, common, runtime

    def test_success_revalidates_remote_once_then_runs_reviewed_steps_in_order(self):
        root, state, launch, common, runtime = self.fixture()
        calls, messages = [], []

        def runner(argv, **kwargs):
            calls.append((Path(argv[1]).name, kwargs))
            return types.SimpleNamespace(returncode=0, stdout="sensitive", stderr="private")

        with mock.patch.object(setup, "generated_runtime", runtime):
            result = setup.finish_setup(root, state, clock=Clock(), sleep=lambda _: None,
                                        runner=runner, printer=messages.append)
        self.assertEqual([item[0] for item in calls], list(setup.SCRIPTS))
        self.assertEqual([phase for phase, _ in result], list(setup.SCRIPTS))
        self.assertTrue(all(kwargs["capture_output"] and kwargs["text"] for _, kwargs in calls))
        self.assertEqual(common.host_python.call_count, 1)
        remote_script = common.host_python.call_args.args[0]
        self.assertIn("install-wait-launch.json", remote_script)
        self.assertIn("lab-autostop.timer", remote_script)
        self.assertIn("virsh", remote_script)
        self.assertNotIn("sensitive", " ".join(messages))
        self.assertEqual((state / "setup-bind-sno-key.py.stdout.log").read_text(), "sensitive")
        self.assertEqual((state / "setup-bind-sno-key.py.stderr.log").read_text(), "private")
        self.assertEqual(json.loads((state / "install-wait-result.json").read_text()), {"exit": 0, "summary": "ok"})
        self.assertEqual(os.stat(state / setup.INTENT).st_mode & 0o777, 0o600)

    def test_no_step_runs_before_success_or_when_observer_is_stale(self):
        launch = {"pid": 51, "proc_start_ticks": "900", "started_utc": NOW.isoformat()}
        for observation in (
                {"observed_utc": NOW.isoformat(), "same_process": True, "process_state": "S",
                 "host_available_mib": 9000, "host_free_gib": 90, "result": {"exit": 7}},
                {"observed_utc": (NOW-dt.timedelta(seconds=151)).isoformat(), "same_process": True,
                 "process_state": "S", "host_available_mib": 9000, "host_free_gib": 90}):
            root, state, _, common, runtime = self.fixture(observed=observation)
            runner = mock.Mock()
            with mock.patch.object(setup, "generated_runtime", runtime):
                with self.assertRaises(ProxyPrecheckError):
                    setup.finish_setup(root, state, clock=Clock(), runner=runner)
            runner.assert_not_called()
            common.host_python.assert_not_called()

    def test_binding_receipt_must_preserve_config_and_permissions(self):
        root, state, _, common, runtime = self.fixture()
        jwrite(state / "proxy-ca-binding.json", {"config_bytes_preserved": True, "permissions_preserved": False})
        runner = mock.Mock()
        with mock.patch.object(setup, "generated_runtime", runtime):
            with self.assertRaises(ProxyPrecheckError):
                setup.finish_setup(root, state, clock=Clock(), runner=runner)
        runner.assert_not_called()

    def test_boot_receipt_is_required_before_intent_or_remote_validation(self):
        root, state, _, common, runtime = self.fixture()
        jwrite(state / "boot-sno.json", {"new_sno_running": True, "domain_uuid_bound": False,
                                        "native_autostop_active": True})
        with mock.patch.object(setup, "generated_runtime", runtime):
            with self.assertRaises(ProxyPrecheckError):
                setup.finish_setup(root, state, clock=Clock())
        self.assertFalse((state / setup.INTENT).exists())
        common.host_python.assert_not_called()

    def test_invalid_existing_identity_refuses_without_rebinding(self):
        root, state, _, _, runtime = self.fixture()
        bad_receipts = [
            {"private_key_exported": True},
            {"strict_ssh_exit": 0, "private_key_exported": False, "ssh_policy_weakened": False,
             "public_key_binding": {"boot_id": "boot-1", "domain_uuid": "uuid-1", "hostname": "master-0",
                                    "keys": [{"algorithm": "ssh-ed25519"}]},
             "guest_identity": "hostname=master-00\nuuid=uuid-1\nboot_id=boot-1\n"},
        ]
        for receipt in bad_receipts:
            jwrite(state / "sno-ssh-identity.json", receipt)
            runner = mock.Mock()
            with mock.patch.object(setup, "generated_runtime", runtime):
                with self.assertRaises(ProxyPrecheckError):
                    setup.finish_setup(root, state, clock=Clock(), runner=runner)
            runner.assert_not_called()
            (state / "sno-ssh-identity.json").unlink()

    def test_valid_identity_receipt_skips_only_the_key_binding_step(self):
        root, state, _, _, runtime = self.fixture()
        jwrite(state / "sno-ssh-identity.json", {
            "strict_ssh_exit": 0, "private_key_exported": False, "ssh_policy_weakened": False,
            "public_key_binding": {"boot_id": "boot-1", "domain_uuid": "uuid-1", "hostname": "master-0",
                                    "keys": [{"algorithm": "ssh-ed25519"}]},
            "guest_identity": "hostname=master-0\nuuid=uuid-1\nboot_id=boot-1\n"})
        calls = []

        def runner(argv, **kwargs):
            calls.append(Path(argv[1]).name)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch.object(setup, "generated_runtime", runtime):
            result = setup.finish_setup(root, state, clock=Clock(), sleep=lambda _: None,
                                        runner=runner, printer=lambda _: None)
        self.assertEqual(calls, list(setup.SCRIPTS[1:]))
        self.assertEqual(result[0], ("bind-sno-key.py", "skipped-valid-receipt"))

    def test_step_timeout_keeps_partial_output_and_does_not_retry(self):
        root, state, _, _, runtime = self.fixture()

        def runner(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"], output="partial", stderr="private")

        with mock.patch.object(setup, "generated_runtime", runtime):
            with self.assertRaises(TimeoutError):
                setup.finish_setup(root, state, clock=Clock(), runner=runner, printer=lambda _: None)
        self.assertEqual((state / "setup-bind-sno-key.py.stdout.log").read_text(), "partial")
        self.assertEqual((state / "setup-bind-sno-key.py.stderr.log").read_text(), "private")


if __name__ == "__main__":
    unittest.main()
