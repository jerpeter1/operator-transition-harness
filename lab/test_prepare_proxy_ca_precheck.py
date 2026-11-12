import base64
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import types
import unittest
from unittest import mock

import prepare_proxy_ca_precheck as precheck


RUN = "gitops-full-20261112-serial3h"
INSTANCE = "i-0123456789abcdef0"
SNO_UUID = "11111111-2222-3333-4444-555555555555"
NOW = dt.datetime(2026, 11, 12, 20, 30, tzinfo=dt.timezone.utc)
CA_PEM = (
    b"-----BEGIN CERTIFICATE-----\n" +
    base64.b64encode(b"\x30\x03\x02\x01\x01") +
    b"\n-----END CERTIFICATE-----\n"
)
CA_SHA = hashlib.sha256(CA_PEM).hexdigest()


class PrepareProxyCAPrecheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.workspace = self.root / "workspace"
        self.repo_lab = self.workspace / "repos/transition-readiness/lab"
        self.repo_lab.mkdir(parents=True)
        shutil.copy2(Path(__file__).resolve().parent / "observation_protocol.py",
                     self.repo_lab / "observation_protocol.py")
        self.private = self.workspace / "lab/private"
        self.private.mkdir(parents=True)
        self.private.chmod(0o700)
        self.state = self.private / RUN
        self.state.mkdir(mode=0o700)
        self.state.chmod(0o700)
        self.protocol_module = precheck.generated_runtime.__globals__["__builtins__"]
        spec_path = self.repo_lab / "observation_protocol.py"
        spec = __import__("importlib.util", fromlist=["spec_from_file_location"])
        module_spec = spec.spec_from_file_location("proxy_test_observation_protocol", spec_path)
        self.proto = spec.module_from_spec(module_spec)
        module_spec.loader.exec_module(self.proto)
        self.protocol = self.proto.make_protocol(RUN, 10800)
        self.protocol_sha = self.proto.protocol_sha256(self.protocol)
        (self.state / "run-protocol.json").write_text(json.dumps(self.protocol))
        (self.state / "run-protocol.json").chmod(0o600)
        self.event_log = self.root / "import-order.txt"
        common_source = f'''import json,os
from pathlib import Path
HERE=Path(os.environ["GITOPS_RUN_DIR"])
ROOT=Path(os.environ["GITOPS_PROJECT_ROOT"])
EXPECTED_SHA256={self.protocol_sha!r}
with Path({str(self.event_log)!r}).open("a") as f:f.write("common\\n")
def host_python(script,timeout=150):
 with (HERE/"host-responses.json").open() as f:items=json.load(f)
 index=int((HERE/"host-call-index").read_text()) if (HERE/"host-call-index").exists() else 0
 with (HERE/"host-call-index").open("w") as f:f.write(str(index+1))
 with (HERE/"host-scripts.jsonl").open("a") as f:f.write(json.dumps({{"script":script,"timeout":timeout}})+"\\n")
 return items[index]
'''
        binding_source = f'''import hashlib,json
from pathlib import Path
from observation_protocol import load_protocol,protocol_sha256
EXPECTED_SHA256={self.protocol_sha!r}
def verify(directory):
 with Path({str(self.event_log)!r}).open("a") as f:f.write("verify\\n")
 directory=Path(directory);p=load_protocol(directory/"run-protocol.json")
 m=json.loads((directory/"generated-source-manifest.json").read_text())
 assert m["run"]==p["run"] and m["observation_protocol_sha256"]==protocol_sha256(p)
 for name,digest in m["files"].items():
  source=directory/name
  assert source.is_file() and hashlib.sha256(source.read_bytes()).hexdigest()==digest,name
 return p
'''
        for name, content in {
            "common.py": common_source.encode(),
            "protocol_binding.py": binding_source.encode(),
            "observation_protocol.py": spec_path.read_bytes(),
            "remote.py": b"# generated transport fixture\n",
            "build-image.py": b"# generated builder fixture\n",
            "bind-proxy-ca.py": b"# generated binder fixture\n",
            "deadline.py": b"# generated deadline fixture\n",
            "park.py": b"# generated park fixture\n",
        }.items():
            (self.state / name).write_bytes(content)
        hashes = {name: hashlib.sha256((self.state / name).read_bytes()).hexdigest()
                  for name in ("common.py", "protocol_binding.py", "observation_protocol.py",
                               "remote.py", "build-image.py", "bind-proxy-ca.py", "deadline.py", "park.py")}
        (self.state / "generated-source-manifest.json").write_text(json.dumps({
            "run": RUN, "observation_protocol_sha256": self.protocol_sha,
            "source_only": True, "files": hashes,
        }))
        self.window = {
            "started_utc": NOW.isoformat(),
            "parking_start_utc": (NOW + dt.timedelta(minutes=210)).isoformat(),
            "deadline_utc": (NOW + dt.timedelta(minutes=225)).isoformat(),
            "instance_id": INSTANCE,
        }
        self._write_json("window.json", self.window)
        self._write_json("host-binding.json", {"instance_id": INSTANCE})
        self._write_json("build-result.json", {"exit": 0, "iso_exists": True})

    def tearDown(self):
        self.temp.cleanup()

    def _write_json(self, name, value):
        path = self.state / name
        path.write_text(json.dumps(value))
        return path

    def _responses(self, *items):
        self._write_json("host-responses.json", list(items))

    def _ready(self, *, observed=None):
        return {
            "run": RUN, "instance_id": INSTANCE, "sno_uuid": SNO_UUID,
            "ready": True, "new_ca_sha256": CA_SHA,
            "old_ca_sha256": "a" * 64, "config_sha256": "b" * 64,
            "metadata": {"uid": 0, "gid": 0, "mode": 0o640},
            "observed_utc": (observed or NOW + dt.timedelta(seconds=10)).isoformat(),
        }

    def _not_ready(self, observed):
        return {"run": RUN, "instance_id": INSTANCE, "sno_uuid": SNO_UUID,
                "ready": False, "new_ca_sha256": CA_SHA, "observed_utc": observed.isoformat()}

    def test_pem_extraction_returns_only_public_ca_data(self):
        view = {"clusters": [{"name": "cluster", "cluster": {
            "certificate-authority-data": base64.b64encode(CA_PEM).decode(),
        }}], "users": [{"user": {"client-certificate-data": "PRIVATE-CERT",
                                  "client-key-data": "PRIVATE-KEY-MATERIAL"}}]}
        result = precheck.public_ca_from_oc_view(view)
        self.assertEqual(result, CA_PEM)
        self.assertNotIn(b"PRIVATE", result)
        for bad in (
            {"clusters": []},
            {"clusters": [{"cluster": {"certificate-authority-data": "not base64!"}}]},
            {"clusters": [{"cluster": {"certificate-authority-data": base64.b64encode(b"PRIVATE KEY").decode()}}]},
        ):
            with self.subTest(bad=bad), self.assertRaises(precheck.ProxyPrecheckError):
                precheck.public_ca_from_oc_view(bad)

    def test_deadline_is_capped_at_30_minutes_and_15_minutes_before_parking(self):
        deadline = precheck.precheck_deadline(NOW, NOW + dt.timedelta(minutes=50))
        self.assertEqual(deadline, NOW + dt.timedelta(minutes=30))
        deadline = precheck.precheck_deadline(NOW, NOW + dt.timedelta(minutes=20))
        self.assertEqual(deadline, NOW + dt.timedelta(minutes=5))
        with self.assertRaises(TimeoutError):
            precheck.precheck_deadline(NOW, NOW + dt.timedelta(minutes=15))

    def test_generated_runtime_verifies_source_graph_before_importing_common(self):
        with precheck.generated_runtime(self.workspace, self.state) as (protocol, common):
            self.assertEqual(protocol["run"], RUN)
            self.assertEqual(common.HERE.resolve(), self.state.resolve())
        self.assertEqual(self.event_log.read_text().splitlines(), ["verify", "common"])
        (self.state / "deadline.py").write_bytes(b"tampered")
        with self.assertRaises(precheck.ProxyPrecheckError):
            with precheck.generated_runtime(self.workspace, self.state):
                pass

    def test_ready_precheck_persists_only_receipt_after_tls_success(self):
        response = self._ready()
        self._responses(response)
        result = precheck.prepare_proxy_ca_precheck(
            self.workspace, self.state, clock=lambda: NOW,
            sleep=lambda _: self.fail("ready result should not poll"),
        )
        self.assertTrue(result["ready"])
        receipt = json.loads((self.state / "proxy-ca-precheck.json").read_text())
        self.assertEqual(set(receipt), {
            "old_ca_sha256", "new_ca_sha256", "config_sha256", "metadata",
            "ready", "run", "instance_id", "sno_uuid", "observed_utc",
        })
        self.assertEqual(receipt["new_ca_sha256"], CA_SHA)
        self.assertEqual(receipt["metadata"], {"uid": 0, "gid": 0, "mode": 0o640})
        self.assertEqual((self.state / precheck.PRECHECK_RECEIPT).stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.state / "api-ca.pem").exists())
        self.assertIn("\"protocol_sha256\": \"" + self.protocol_sha,
                      (self.state / precheck.PRECHECK_INTENT).read_text())
        self.assertEqual(self.event_log.read_text().splitlines(), ["verify", "common"])

    def test_not_ready_polls_every_ten_seconds_stops_at_15_minute_reserve_no_local_receipt(self):
        self.window["parking_start_utc"] = (NOW + dt.timedelta(minutes=15, seconds=30)).isoformat()
        self._write_json("window.json", self.window)
        clock = [NOW]
        self._responses(self._not_ready(NOW), self._not_ready(NOW + dt.timedelta(seconds=10)),
                        self._not_ready(NOW + dt.timedelta(seconds=20)))
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            clock[0] += dt.timedelta(seconds=seconds)

        with self.assertRaises(TimeoutError):
            precheck.prepare_proxy_ca_precheck(
                self.workspace, self.state, clock=lambda: clock[0], sleep=sleep)
        self.assertEqual(sleeps, [10, 10, 10])
        self.assertFalse((self.state / precheck.PRECHECK_RECEIPT).exists())
        self.assertFalse((self.state / "api-ca.pem").exists())
        self.assertTrue((self.state / precheck.PRECHECK_INTENT).exists())

    def test_remote_prepare_extracts_public_ca_writes_only_candidate_and_receipt(self):
        remote = self.root / "remote-run"
        remote.mkdir()
        (remote / "install/auth").mkdir(parents=True)
        (remote / "install/auth/kubeconfig").write_text("fixture only")
        (remote / "install/agent.x86_64.iso").write_bytes(b"agent iso fixture")
        (remote / "build-result.json").write_text(json.dumps({"exit": 0, "iso_exists": True}))
        nodes = [{"name": f"gobase_master_{i}", "uuid": SNO_UUID if i == 0 else f"uuid-{i}"}
                 for i in range(3)]
        (remote / "plan.json").write_text(json.dumps({"run": RUN, "nodes": nodes}))
        pem_b64 = base64.b64encode(CA_PEM).decode()
        oc_view = json.dumps({"clusters": [{"cluster": {
            "server": "https://api.gobase.test.metalkube.org:6443",
            "certificate-authority-data": pem_b64,
        }}], "users": [{"user": {"client-key-data": "do-not-print"}}]})
        old_sha, config_sha = "a" * 64, "b" * 64
        metadata = {"uid": 0, "gid": 0, "mode": 0o640}

        class FakeSubprocess:
            DEVNULL = -3

            @staticmethod
            def check_output(args, **kwargs):
                if args[:3] == ["systemctl", "is-active", "lab-autostop.timer"]:
                    return "active\n"
                if args[:3] == ["sudo", "virsh", "domstate"]:
                    name = args[3]
                    return ("running\n" if name == "gobase_master_0" else "shut off\n")
                if args[:3] == ["sudo", "virsh", "domuuid"]:
                    return next(node["uuid"] for node in nodes if node["name"] == args[3]) + "\n"
                if args[:2] == ["sudo", "sha256sum"]:
                    path = args[2]
                    return f"{old_sha if path == precheck.PROXY_CA_PATH else config_sha}  {path}\n"
                if args[:3] == ["sudo", "python3", "-c"]:
                    return json.dumps(metadata) + "\n"
                raise AssertionError(args)

            @staticmethod
            def run(args, **kwargs):
                if args[0] == "/usr/local/bin/oc":
                    return types.SimpleNamespace(returncode=0, stdout=oc_view, stderr="")
                if args[0] == "curl":
                    return types.SimpleNamespace(returncode=0, stdout="ok\n", stderr="")
                raise AssertionError(args)

        script = precheck.remote_program(RUN, "prepare", instance_id=INSTANCE)
        script = script.replace(f"b=pathlib.Path('/home/ec2-user/{RUN}')",
                                f"b=pathlib.Path({str(remote)!r})")
        output = io.StringIO()
        with mock.patch.dict(sys.modules, {"subprocess": FakeSubprocess}), contextlib.redirect_stdout(output):
            exec(compile(script, "<remote-precheck>", "exec"), {"__name__": "__main__"})
        result = json.loads(output.getvalue())
        self.assertTrue(result["ready"])
        self.assertEqual(result["new_ca_sha256"], CA_SHA)
        self.assertEqual(result["old_ca_sha256"], old_sha)
        self.assertEqual(result["config_sha256"], config_sha)
        self.assertEqual(result["metadata"], metadata)
        candidate = remote / "api-ca.pem"
        self.assertEqual(candidate.read_bytes(), CA_PEM)
        self.assertEqual(candidate.stat().st_mode & 0o777, 0o600)
        remote_receipt = json.loads((remote / "proxy-ca-precheck.json").read_text())
        self.assertTrue(remote_receipt["ready"])
        self.assertNotIn("do-not-print", output.getvalue())
        self.assertFalse((remote / "previous-proxy-api-ca.pem").exists())
        self.assertFalse((remote / "proxy-ca-binding.json").exists())

        # An identical candidate is retained without replacement. A changed one
        # fails closed before any proxy path is written.
        (remote / "proxy-ca-precheck.json").unlink()
        before = candidate.stat().st_mtime_ns
        with mock.patch.dict(sys.modules, {"subprocess": FakeSubprocess}), contextlib.redirect_stdout(io.StringIO()):
            exec(compile(script, "<remote-precheck>", "exec"), {"__name__": "__main__"})
        self.assertEqual(candidate.read_bytes(), CA_PEM)
        self.assertEqual(candidate.stat().st_mtime_ns, before)
        (remote / "proxy-ca-precheck.json").unlink()
        candidate.write_bytes(b"changed candidate")
        with mock.patch.dict(sys.modules, {"subprocess": FakeSubprocess}), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "existing candidate CA differs"):
                exec(compile(script, "<remote-precheck>", "exec"), {"__name__": "__main__"})
        self.assertFalse((remote / "proxy-ca-precheck.json").exists())

    def test_remote_program_uses_verified_tls_only_and_reads_not_writes_proxy_paths(self):
        script = precheck.remote_program(RUN, "poll", CA_SHA, INSTANCE)
        compile(script, "<remote-poll>", "exec")
        self.assertIn("--cacert", script)
        self.assertIn("--resolve", script)
        self.assertIn("https://api.gobase.test.metalkube.org:6443/readyz", script)
        self.assertNotIn("--insecure", script)
        self.assertNotIn("'curl','-k'", script)
        self.assertIn("/etc/haproxy/gobase/api-ca.pem", script)
        self.assertIn("sha256sum", script)
        self.assertNotIn("os.replace", script)
        self.assertNotIn("haproxy reload", script.lower())


if __name__ == "__main__":
    unittest.main()
