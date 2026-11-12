import base64
import datetime as dt
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).with_name("approve-native-node-csr.py")
spec = importlib.util.spec_from_file_location("approve_native_node_csr", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class NativeEnrollmentVerifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.key = cls.root / "node.key"
        cls.pem = cls.root / "node.csr"
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(cls.key)], check=True, capture_output=True)
        subprocess.run(["openssl", "req", "-new", "-key", str(cls.key), "-out", str(cls.pem), "-subj", "/O=system:nodes/CN=system:node:master-1"], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.now = now
        self.plan = {
            "clusterID": "fresh-cluster-123",
            "nodes": {
                "master-1": self.rule(now),
                "master-2": dict(self.rule(now), hostname="master-2", domainUUID="22222222-2222-4222-8222-222222222222", hostKeyAlias="gobase-master-2"),
            },
        }
        self.rule1 = self.plan["nodes"]["master-1"]
        self.evidence = self.evidence_for(now)
        self.journal = tool.verify_provenance("master-1", self.rule1, self.evidence, "client")
        self.csr = {
            "metadata": {"name": "csr-node-fresh-1", "uid": "uid-fresh-1", "resourceVersion": "31", "creationTimestamp": now.isoformat().replace("+00:00", "Z")},
            "spec": {"request": base64.b64encode(self.pem.read_bytes()).decode(), "signerName": tool.CLIENT, "username": "system:serviceaccount:openshift-machine-config-operator:node-bootstrapper", "groups": ["system:authenticated", "system:serviceaccounts", "system:serviceaccounts:openshift-machine-config-operator"], "usages": ["digital signature", "client auth"]},
            "status": {"conditions": []},
        }

    def rule(self, now):
        return {"hostname": "master-1", "domainUUID": "11111111-1111-4111-8111-111111111111", "hostKeyAlias": "gobase-master-1", "hostKeyFingerprint": "SHA256:hostfingerprint", "bootstrapUsername": "system:serviceaccount:openshift-machine-config-operator:node-bootstrapper", "bootstrapGroups": ["system:authenticated", "system:serviceaccounts", "system:serviceaccounts:openshift-machine-config-operator"], "clientUsages": ["digital signature", "client auth"], "servingUsages": ["digital signature", "server auth"], "servingSans": None}

    def evidence_for(self, now):
        boot = "33333333-3333-4333-8333-333333333333"
        return {
            "identity": {"strict_ssh_exit": 0, "private_key_exported": False, "ssh_policy_weakened": False, "public_key_binding": {"alias": "gobase-master-1", "domain_uuid": "11111111-1111-4111-8111-111111111111", "boot_id": boot, "hostname": "master-1", "keys": [{"algorithm": "ssh-ed25519", "fingerprint": "SHA256:hostfingerprint"}]}, "guest_identity": f"hostname=master-1\nuuid=11111111-1111-4111-8111-111111111111\nboot_id={boot}\n"},
            "kubelet_process": {"pid": 4321, "start_ticks": "813752", "cmdline_sha256": "a"*64, "boot_id": boot},
            "request_journal": {"csr_name": "csr-node-fresh-1", "boot_id": boot, "pid": 4321, "start_ticks": "813752", "signer": "client", "created_utc": now.isoformat()},
        }

    def test_current_native_client_csr_passes(self):
        item = tool.verify_csr(self.csr, "master-1", self.rule1, self.journal, "client", self.now)
        self.assertEqual((item["name"], item["uid"], item["resourceVersion"]), ("csr-node-fresh-1", "uid-fresh-1", "31"))

    def test_wrong_serial_hostkey_boot_pid_or_journal_name_refuses(self):
        mutations = [
            lambda e: e["identity"]["public_key_binding"]["keys"][0].update(fingerprint="SHA256:other"),
            lambda e: e["kubelet_process"].update(pid=4322),
            lambda e: e["request_journal"].update(boot_id="44444444-4444-4444-8444-444444444444"),
        ]
        for mutate in mutations:
            evidence = json.loads(json.dumps(self.evidence))
            mutate(evidence)
            with self.subTest(evidence=evidence["request_journal"]):
                with self.assertRaises(tool.Refusal):
                    tool.verify_provenance("master-1", self.rule1, evidence, "client")

    def test_wrong_signer_requester_usages_stale_and_bad_signature_refuse(self):
        mutations = [
            lambda c: c["spec"].update(signerName=tool.SERVING),
            lambda c: c["spec"].update(username="system:node:master-1"),
            lambda c: c["spec"].update(usages=["client auth"]),
            lambda c: c["metadata"].update(creationTimestamp=(self.now-dt.timedelta(hours=1)).isoformat().replace("+00:00", "Z")),
            lambda c: c["spec"].update(request=base64.b64encode(b"not a signed CSR").decode()),
        ]
        for mutate in mutations:
            csr = json.loads(json.dumps(self.csr))
            mutate(csr)
            with self.subTest(spec=csr["spec"]):
                with self.assertRaises((tool.Refusal, tool._strict.Refusal)):
                    tool.verify_csr(csr, "master-1", self.rule1, self.journal, "client", self.now)

    def test_already_decided_csr_refuses(self):
        self.csr["status"]["conditions"] = [{"type": "Denied", "status": "True"}]
        with self.assertRaises((tool.Refusal, tool._strict.Refusal)):
            tool.verify_csr(self.csr, "master-1", self.rule1, self.journal, "client", self.now)

    def test_api_timestamp_must_match_journal_within_five_seconds(self):
        journal = dict(self.journal)
        journal["created"] += dt.timedelta(seconds=6)
        with self.assertRaises(tool.Refusal):
            tool.verify_csr(self.csr, "master-1", self.rule1, journal, "client", self.now)


if __name__ == "__main__":
    unittest.main()
