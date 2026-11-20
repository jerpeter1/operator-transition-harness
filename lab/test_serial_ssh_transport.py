import importlib.util
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock


MODULE_PATH = Path(__file__).resolve().parent / "serial_ssh_transport.py"


class SerialSSHTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "workspace"
        self.run_dir = self.project / "lab" / "private" / "gitops-full-20261112-serial3h"
        self.run_dir.mkdir(parents=True)
        self.project.chmod(0o700)
        (self.project / "repos" / "transition-readiness").mkdir(parents=True)
        self.run_dir.chmod(0o700)
        self.identity = self.run_dir / 'identity key "one" \\ pinned'
        self.known_hosts = self.run_dir / 'known hosts "quoted \\ pinned'
        self.identity.write_bytes(b"private key fixture bytes\n")
        self.known_hosts.write_text(
            "[fixture.invalid]:22 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEfixturekey\n"
        )
        self.identity.chmod(0o600)
        self.known_hosts.chmod(0o600)
        self.identity_bytes = self.identity.read_bytes()
        self.known_hosts_bytes = self.known_hosts.read_bytes()
        self.binding = {
            "host": "fixture.invalid", "user": "ec2-user",
            "host_key_alias": "serial3h-transport-fixture",
            "identity_file": str(self.identity), "known_hosts_file": str(self.known_hosts),
        }
        binding_path = self.run_dir / "ssh-binding.json"
        binding_path.write_text(json.dumps(self.binding))
        binding_path.chmod(0o600)
        env = {"GITOPS_PROJECT_ROOT": str(self.project), "GITOPS_RUN_DIR": str(self.run_dir)}
        self.env_patcher = mock.patch.dict(os.environ, env, clear=False)
        self.env_patcher.start()
        spec = importlib.util.spec_from_file_location("serial_ssh_transport_test_instance", MODULE_PATH)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def tearDown(self):
        self.env_patcher.stop()
        self.temp.cleanup()

    def test_config_path_quotes_spaces_quotes_and_backslashes(self):
        expected = '"' + str(self.module.known_hosts).replace("\\", "\\\\").replace('"', '\\"') + '"'
        self.assertEqual(self.module.ssh_config_path(self.module.known_hosts), expected)

    def test_config_path_rejects_newlines_nuls_and_empty_values(self):
        for value in ("", "known\nhosts", "known\rhosts", "known\0hosts"):
            with self.subTest(value=repr(value)), self.assertRaises(ValueError):
                self.module.ssh_config_path(value)

    def test_run_passes_correct_quoted_known_hosts_and_preserves_security_options(self):
        result = subprocess.CompletedProcess(["ssh"], 0, "ok", "")
        with mock.patch.object(self.module.subprocess, "run", return_value=result) as run:
            self.assertEqual(self.module.run("true", timeout=17).stdout, "ok")
        argv = run.call_args.args[0]
        self.assertEqual(argv[argv.index("-i") + 1], str(self.module.identity))
        config_options = [argv[index + 1] for index, value in enumerate(argv[:-1]) if value == "-o"]
        expected_known_hosts = "UserKnownHostsFile=" + self.module.ssh_config_path(self.module.known_hosts)
        self.assertIn(expected_known_hosts, config_options)
        self.assertIn("HostKeyAlias=" + self.binding["host_key_alias"], config_options)
        for required in (
            "IdentitiesOnly=yes", "BatchMode=yes", "PasswordAuthentication=no",
            "KbdInteractiveAuthentication=no", "StrictHostKeyChecking=yes",
            "GlobalKnownHostsFile=/dev/null", "CheckHostIP=no", "UpdateHostKeys=no",
            "CanonicalizeHostname=no", "ConnectTimeout=10",
        ):
            with self.subTest(option=required):
                self.assertIn(required, config_options)
        self.assertEqual(run.call_args.kwargs, {
            "input": "true", "text": True, "capture_output": True, "timeout": 17, "check": False,
        })
        self.assertEqual(argv[-3:], ["ec2-user@fixture.invalid", "bash", "-s"])
        self.assertNotIn("true", argv)
        self.assertEqual(self.identity.read_bytes(), self.identity_bytes)
        self.assertEqual(self.known_hosts.read_bytes(), self.known_hosts_bytes)
        self.assertEqual(self.identity.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.known_hosts.stat().st_mode & 0o777, 0o600)

    def test_large_remote_script_is_stdin_not_an_argv_item_and_hash_is_logged(self):
        command = "# large safe fixture\n" + ("# padding xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n" * 6000) + "printf 'done\\n'\n"
        self.assertGreater(len(command), 200_000)
        result = subprocess.CompletedProcess(["ssh"], 0, "done\n", "")
        with mock.patch.object(self.module.subprocess, "run", return_value=result) as run:
            self.module.run(command, timeout=91)
        argv = run.call_args.args[0]
        self.assertEqual(argv[-3:], ["ec2-user@fixture.invalid", "bash", "-s"])
        self.assertNotIn(command, argv)
        self.assertLess(sum(len(part) for part in argv), 2048)
        self.assertEqual(run.call_args.kwargs["input"], command)
        log_path = max(self.module.LOG_DIR.glob("ssh-*.json"), key=lambda path: path.stat().st_mtime_ns)
        record = json.loads(log_path.read_text())
        self.assertEqual(record["command_sha256"], __import__("hashlib").sha256(command.encode()).hexdigest())

    def test_run_does_not_persist_remote_output_contents(self):
        stdout = "-----BEGIN OPENSSH PRIVATE KEY-----\nclient-key-data: fixture-secret\n"
        stderr = "ghp_" + "x" * 40
        result = subprocess.CompletedProcess(["ssh"], 0, stdout, stderr)
        with mock.patch.object(self.module.subprocess, "run", return_value=result):
            self.module.run("remote-secret-printer", timeout=23)

        log_path = max(self.module.LOG_DIR.glob("ssh-*.json"), key=lambda path: path.stat().st_mtime_ns)
        raw_log = log_path.read_text()
        record = json.loads(raw_log)
        self.assertNotIn("stdout_tail", record)
        self.assertNotIn("stderr_tail", record)
        for forbidden in (stdout, stderr, "PRIVATE KEY", "client-key-data", "ghp_"):
            self.assertNotIn(forbidden, raw_log)
        self.assertEqual(record["stdout_bytes"], len(stdout.encode()))
        self.assertEqual(record["stderr_bytes"], len(stderr.encode()))
        self.assertEqual(record["stdout_sha256"], hashlib.sha256(stdout.encode()).hexdigest())
        self.assertEqual(record["stderr_sha256"], hashlib.sha256(stderr.encode()).hexdigest())

    def test_timeout_does_not_persist_remote_output_contents(self):
        stdout = "client-key-data: timeout-fixture-secret\n"
        stderr = "AKIA" + "1" * 16
        exc = subprocess.TimeoutExpired(["ssh"], 31, output=stdout, stderr=stderr)
        with mock.patch.object(self.module.subprocess, "run", side_effect=exc):
            with self.assertRaises(subprocess.TimeoutExpired):
                self.module.run("remote-secret-timeout", timeout=31)

        log_path = max(self.module.LOG_DIR.glob("ssh-*.json"), key=lambda path: path.stat().st_mtime_ns)
        raw_log = log_path.read_text()
        record = json.loads(raw_log)
        self.assertEqual(record["status"], "timeout")
        self.assertNotIn("stdout_tail", record)
        self.assertNotIn("stderr_tail", record)
        for forbidden in (stdout, stderr, "client-key-data", "AKIA"):
            self.assertNotIn(forbidden, raw_log)
        self.assertEqual(record["stdout_sha256"], hashlib.sha256(stdout.encode()).hexdigest())
        self.assertEqual(record["stderr_sha256"], hashlib.sha256(stderr.encode()).hexdigest())

    def test_large_payload_runs_through_local_bash_stdin_without_ssh(self):
        payload = "# local bash stdin fixture\n" + ("# padding yyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyyy\n" * 6000) + "printf 'local-stdin-ok\\n'\n"
        self.assertGreater(len(payload), 200_000)
        result = subprocess.run(
            ["/bin/bash", "-s"], input=payload, text=True,
            capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "local-stdin-ok\n")

    def test_ssh_config_parser_accepts_quoted_path_and_rejects_raw_embedded_quote(self):
        ssh = shutil.which("ssh")
        self.assertIsNotNone(ssh, "OpenSSH client is required for its local -G parser check")
        quoted = "UserKnownHostsFile=" + self.module.ssh_config_path(self.module.known_hosts)
        accepted = subprocess.run(
            [ssh, "-G", "-F", "/dev/null", "-o", quoted, "fixture.invalid"],
            text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        parsed = next(line for line in accepted.stdout.splitlines()
                      if line.startswith("userknownhostsfile "))
        self.assertEqual(parsed, "userknownhostsfile " + str(self.module.known_hosts))

        raw = subprocess.run(
            [ssh, "-G", "-F", "/dev/null", "-o", "UserKnownHostsFile=" + str(self.module.known_hosts),
             "fixture.invalid"],
            text=True, capture_output=True, timeout=10, check=False,
        )
        self.assertNotEqual(raw.returncode, 0)
        self.assertIn("invalid quotes", raw.stderr.lower())


if __name__ == "__main__":
    unittest.main()
