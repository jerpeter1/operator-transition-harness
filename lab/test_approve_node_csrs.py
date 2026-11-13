import base64
import contextlib
import datetime as dt
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("approve_node_csrs", ROOT / "lab/approve-node-csrs.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)


class ApproveNodeCSRTests(unittest.TestCase):
    def test_plan_validation_only_has_no_api_calls_or_writes(self):
        path = self.root / 'plan-validation-only.json'
        path.write_text(json.dumps(self.plan()))
        with patch.object(tool, 'run', side_effect=AssertionError('must not contact API')), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(tool.main(['--plan', str(path), '--validate-plan-only']), 0)

    def test_empty_valid_csr_list_is_only_allowed_explicitly(self):
        path = self.root / 'empty-csr-plan.json'
        path.write_text(json.dumps(self.plan()))
        snapshot = self.root / 'empty-csr-snapshot.json'
        snapshot.write_text(json.dumps({'clusterversion': {'spec': {'clusterID': 'test-cluster-id'}}, 'items': []}))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(tool.main(['--plan', str(path), '--snapshot', str(snapshot)]), 2)
            self.assertEqual(tool.main(['--plan', str(path), '--snapshot', str(snapshot), '--allow-empty']), 0)

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.keys = {}
        cls.pems = {}
        for node in ("master-1", "master-2"):
            for signer in ("client", "serving"):
                key = cls.root / f"{node}-{signer}.key"
                subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(key)], check=True, capture_output=True)
                cls.keys[node, signer] = key
                san = ["-addext", f"subjectAltName=DNS:{node},DNS:{node}.example.invalid,IP:192.0.2.{21 if node == 'master-1' else 22}"] if signer == "serving" else []
                cls.pems[node, signer] = cls.make_pem(key, node, san)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def make_pem(cls, key, node, extension_args=None, subject_node=None):
        out = cls.root / f"request-{len(list(cls.root.glob('request-*.pem')))}.pem"
        subject_node = subject_node or node
        subprocess.run([
            "openssl", "req", "-new", "-key", str(key), "-out", str(out),
            "-subj", f"/O=system:nodes/CN=system:node:{subject_node}",
        ] + (extension_args or []), check=True, capture_output=True)
        return out.read_bytes()

    @staticmethod
    def spki_pin(pem):
        with tempfile.NamedTemporaryFile() as csr:
            csr.write(pem)
            csr.flush()
            pub = subprocess.run(["openssl", "req", "-in", csr.name, "-pubkey", "-noout"], check=True, capture_output=True).stdout
        der = subprocess.run(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pub, check=True, capture_output=True).stdout
        return hashlib.sha256(der).hexdigest()

    def plan(self):
        signers = {
            "client": "kubernetes.io/kube-apiserver-client-kubelet",
            "serving": "kubernetes.io/kubelet-serving",
        }
        nodes = {}
        for node in ("master-1", "master-2"):
            rules = {}
            for key, signer in signers.items():
                rules[signer] = {
                    "spkiSha256": self.spki_pin(self.pems[node, key]),
                    "permittedRequesters": [f"system:node:{node}"],
                    "permittedGroups": ["system:nodes", "system:authenticated"],
                    "requiredGroups": ["system:nodes"],
                    "usages": ["digital signature", "key encipherment", "client auth" if key == "client" else "server auth"],
                }
                if key == "serving":
                    rules[signer]["sans"] = {
                        "dns": [node, f"{node}.example.invalid"],
                        "ip": [f"192.0.2.{21 if node == 'master-1' else 22}"],
                    }
            nodes[node] = {"nodeName": node, "signers": rules}
        return {"clusterID": "test-cluster-id", "eligibilityStartUtc": "2026-11-05T00:00:00Z", "maxAgeSeconds": 1800, "nodes": nodes}

    def csr(self, node="master-1", signer="client", pem=None, *, name="csr-node-1", created="2026-11-05T15:00:00Z", conditions=None, rv="17"):
        signer_name = "kubernetes.io/kube-apiserver-client-kubelet" if signer == "client" else "kubernetes.io/kubelet-serving"
        return {
            "metadata": {"name": name, "uid": f"uid-{name}", "resourceVersion": rv, "creationTimestamp": created},
            "spec": {
                "request": base64.b64encode(pem or self.pems[node, signer]).decode(),
                "signerName": signer_name,
                "username": f"system:node:{node}",
                "groups": ["system:nodes", "system:authenticated"],
                "usages": ["digital signature", "key encipherment", "client auth" if signer == "client" else "server auth"],
            },
            "status": {"conditions": conditions or []},
        }

    def test_accepts_pinned_client_and_serving_csrs(self):
        plan = tool.validate_plan(self.plan())
        now = dt.datetime.fromisoformat("2026-11-05T15:01:00+00:00")
        for signer in ("client", "serving"):
            got = tool.check_csr(self.csr(signer=signer), plan, now)
            self.assertEqual(got["node"], "master-1")

    def test_example_null_pins_and_cluster_id_fail_closed(self):
        example = json.loads((ROOT / "docs/csr-identity-plan.example.json").read_text())
        with self.assertRaises(tool.Refusal):
            tool.validate_plan(example)
        example["clusterID"] = "configured-cluster"
        with self.assertRaises(tool.Refusal):
            tool.validate_plan(example)

    def test_wrong_key_or_subject_is_rejected(self):
        policy = tool.validate_plan(self.plan())
        now = dt.datetime.fromisoformat("2026-11-05T15:01:00+00:00")
        wrong_key = self.csr(pem=self.pems["master-2", "client"])
        with self.assertRaises(tool.Refusal):
            tool.check_csr(wrong_key, policy, now)
        wrong_subject_pem = self.make_pem(self.keys["master-1", "client"], "master-1", subject_node="master-2")
        with self.assertRaises(tool.Refusal):
            tool.check_csr(self.csr(pem=wrong_subject_pem), policy, now)

    def test_wrong_signer_requester_or_usages_is_rejected(self):
        policy = tool.validate_plan(self.plan())
        now = dt.datetime.fromisoformat("2026-11-05T15:01:00+00:00")
        for mutate in (
            lambda c: c["spec"].update(signerName="example.invalid/unknown"),
            lambda c: c["spec"].update(username="system:node:master-2"),
            lambda c: c["spec"].update(usages=["digital signature"]),
        ):
            candidate = self.csr()
            mutate(candidate)
            with self.assertRaises(tool.Refusal):
                tool.check_csr(candidate, policy, now)

    def test_serving_san_must_match_and_uri_is_forbidden(self):
        policy = tool.validate_plan(self.plan())
        now = dt.datetime.fromisoformat("2026-11-05T15:01:00+00:00")
        bad_dns = self.make_pem(self.keys["master-1", "serving"], "master-1", ["-addext", "subjectAltName=DNS:other.example.invalid,IP:192.0.2.21"])
        with self.assertRaises(tool.Refusal):
            tool.check_csr(self.csr(signer="serving", pem=bad_dns), policy, now)
        bad_uri = self.make_pem(self.keys["master-1", "serving"], "master-1", ["-addext", "subjectAltName=DNS:master-1,IP:192.0.2.21,URI:spiffe://bad"])
        with self.assertRaises(tool.Refusal):
            tool.check_csr(self.csr(signer="serving", pem=bad_uri), policy, now)

    def test_unknown_extension_oid_is_not_ignored(self):
        policy = tool.validate_plan(self.plan())
        now = dt.datetime.fromisoformat("2026-11-05T15:01:00+00:00")
        unknown_ext = self.make_pem(
            self.keys["master-1", "client"], "master-1",
            ["-addext", "1.2.3.4=DER:01:01:FF"],
        )
        with self.assertRaises(tool.Refusal):
            tool.check_csr(self.csr(pem=unknown_ext), policy, now)

    def test_stale_already_decided_and_missing_uid_are_rejected(self):
        policy = tool.validate_plan(self.plan())
        now = dt.datetime.fromisoformat("2026-11-05T15:01:00+00:00")
        for candidate in (
            self.csr(created="2026-11-05T14:00:00Z"),
            self.csr(conditions=[{"type": "Denied", "status": "True"}]),
        ):
            with self.assertRaises(tool.Refusal):
                tool.check_csr(candidate, policy, now)
        missing = self.csr()
        del missing["metadata"]["uid"]
        with self.assertRaises(tool.Refusal):
            tool.check_csr(missing, policy, now)

    def _run_main_with_mock_oc(self, candidates, *, approve=False, mutate_on_reread=None, fail_csr=False, report_path_override=None):
        plan_path = self.root / "plan.json"
        plan_path.write_text(json.dumps(self.plan()))
        calls = []
        csr_reads = 0
        real_run = tool.run

        def fake_run(argv, *, input_text=None):
            nonlocal csr_reads
            if argv[0] != "oc":
                return real_run(argv, input_text=input_text)
            if "replace" in argv:
                calls.append((argv, input_text))
                return "{}"
            if "clusterversion" in argv:
                return json.dumps({"spec": {"clusterID": "test-cluster-id"}})
            if "csr" in argv:
                csr_reads += 1
                if fail_csr:
                    raise tool.Refusal("mock CSR retrieval failure")
                current = json.loads(json.dumps(candidates))
                if mutate_on_reread and csr_reads > 1:
                    mutate_on_reread(current[0])
                return json.dumps({"items": current})
            raise AssertionError(f"unexpected oc command {argv}")

        report_path = report_path_override or self.root / f"report-{len(list(self.root.glob('report-*.json')))}.json"
        argv = ["--plan", str(plan_path)] + (["--approve", "--report", str(report_path)] if approve else [])
        fixed_now = dt.datetime.fromisoformat("2026-11-05T15:01:00+00:00")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with patch.object(tool, "run", side_effect=fake_run), patch.object(tool, "utc_now", return_value=fixed_now), patch.dict(os.environ, {"KUBECONFIG": "/tmp/test-kubeconfig"}):
                rc = tool.main(argv)
        return rc, calls, report_path

    def test_fail_retrieval_and_invalid_batch_have_no_writes(self):
        good = self.csr()
        rc, calls, _ = self._run_main_with_mock_oc([good], approve=True, fail_csr=True)
        self.assertEqual(rc, 2)
        self.assertEqual(calls, [])
        bad = self.csr(name="csr-foreign", pem=self.pems["master-2", "client"])
        rc, calls, _ = self._run_main_with_mock_oc([good, bad], approve=True)
        self.assertEqual(rc, 2)
        self.assertEqual(calls, [])

    def test_race_on_reread_refuses_without_write(self):
        candidate = self.csr()
        rc, calls, report_path = self._run_main_with_mock_oc([candidate], approve=True, mutate_on_reread=lambda item: item["metadata"].update(resourceVersion="18"))
        self.assertEqual(rc, 2)
        self.assertEqual(calls, [])
        self.assertEqual(json.loads(report_path.read_text())["writes"], [])

    def test_already_decided_history_is_skipped_without_becoming_a_candidate(self):
        active = self.csr(name="csr-current")
        old = self.csr(name="csr-old", created="2026-11-04T00:00:00Z", conditions=[{"type": "Approved", "status": "True"}])
        rc, calls, _ = self._run_main_with_mock_oc([old, active], approve=True)
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 1)

    def test_approval_uses_uid_resource_version_and_raw_approval_endpoint(self):
        candidate = self.csr()
        rc, calls, report_path = self._run_main_with_mock_oc([candidate], approve=True)
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 1)
        argv, payload = calls[0]
        self.assertIn("replace", argv)
        self.assertIn("--raw", argv)
        self.assertIn("/apis/certificates.k8s.io/v1/certificatesigningrequests/csr-node-1/approval", argv)
        body = json.loads(payload)
        self.assertEqual(body["metadata"], {"name": "csr-node-1", "uid": "uid-csr-node-1", "resourceVersion": "17"})
        self.assertEqual(body["spec"], candidate["spec"])
        self.assertEqual(body["status"]["conditions"][0]["type"], "Approved")
        self.assertEqual(report_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(report_path.read_text())["writes"][0]["uid"], "uid-csr-node-1")

    def test_existing_report_is_never_overwritten_or_used_for_approval(self):
        existing = self.root / "existing-report.json"
        existing.write_text('{"keep": true}\n')
        original = existing.read_text()
        rc, calls, _ = self._run_main_with_mock_oc([self.csr()], approve=True, report_path_override=existing)
        self.assertEqual(rc, 2)
        self.assertEqual(calls, [])
        self.assertEqual(existing.read_text(), original)

    def test_snapshot_cannot_be_combined_with_approve(self):
        plan_path = self.root / "plan.json"
        plan_path.write_text(json.dumps(self.plan()))
        snapshot_path = self.root / "snapshot.json"
        snapshot_path.write_text("{}")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(tool.main(["--plan", str(plan_path), "--snapshot", str(snapshot_path), "--approve"]), 2)

    def test_offline_snapshot_reports_without_oc_or_writes(self):
        plan_path = self.root / "plan-offline.json"
        plan_path.write_text(json.dumps(self.plan()))
        snapshot_path = self.root / "snapshot-valid.json"
        snapshot_path.write_text(json.dumps({
            "clusterversion": {"spec": {"clusterID": "test-cluster-id"}},
            "items": [self.csr()],
        }))
        calls = []
        real_run = tool.run

        def no_oc(argv, *, input_text=None):
            if argv[0] == "oc":
                calls.append(argv)
                raise AssertionError("offline snapshot attempted an API call")
            return real_run(argv, input_text=input_text)

        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch.object(tool, "run", side_effect=no_oc), patch.object(
            tool, "utc_now", return_value=dt.datetime.fromisoformat("2026-11-05T15:01:00+00:00")
        ):
            rc = tool.main(["--plan", str(plan_path), "--snapshot", str(snapshot_path)])
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])
        report = json.loads(output.getvalue())
        self.assertEqual(report["mode"], "snapshot")
        self.assertEqual(report["writes"], [])


if __name__ == "__main__":
    unittest.main()
