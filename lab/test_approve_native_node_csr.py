import base64
import datetime as dt
import hashlib
import importlib.util
import inspect
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock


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

    def serving_csr(self, key, san="DNS:master-1,IP:192.168.112.81", *, name="csr-serving-1", usages=None):
        pem = self.root / (name + ".csr")
        args = ["openssl", "req", "-new", "-key", str(key), "-out", str(pem), "-subj", "/O=system:nodes/CN=system:node:master-1", "-addext", "subjectAltName=" + san]
        subprocess.run(args, check=True, capture_output=True)
        now = dt.datetime.now(dt.timezone.utc)
        return {"metadata": {"name": name, "uid": "uid-" + name, "resourceVersion": "42", "creationTimestamp": now.isoformat().replace("+00:00", "Z")}, "spec": {"request": base64.b64encode(pem.read_bytes()).decode(), "signerName": tool.SERVING, "username": "system:node:master-1", "groups": ["system:nodes", "system:authenticated"], "usages": usages or ["digital signature", "server auth"]}, "status": {"conditions": []}}, now

    def test_serving_csr_uses_live_address_policy_and_exact_groups(self):
        key = self.root / "serving-ecdsa.key"
        subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(key)], check=True, capture_output=True)
        csr, now = self.serving_csr(key)
        rule = dict(self.rule1, servingSans={"dns": ["master-1"], "ip": ["192.168.112.81"]})
        journal = {"name": "csr-serving-1", "created": now}
        item = tool.verify_csr(csr, "master-1", rule, journal, "serving", now)
        self.assertEqual(item["signer"], tool.SERVING)
        self.assertEqual(tool.csr_key_family(tool._strict.csr_request(csr)), "other")

    def test_rsa_serving_csr_requires_native_key_encipherment_usage(self):
        key = self.root / "serving-rsa.key"
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(key)], check=True, capture_output=True)
        csr, now = self.serving_csr(key, usages=["digital signature", "key encipherment", "server auth"])
        rule = dict(self.rule1, servingSans={"dns": ["master-1"], "ip": ["192.168.112.81"]})
        item = tool.verify_csr(csr, "master-1", rule, {"name": csr["metadata"]["name"], "created": now}, "serving", now)
        self.assertEqual(tool.csr_key_family(tool._strict.csr_request(csr)), "rsa")
        self.assertEqual(item["signer"], tool.SERVING)

    def test_serving_rejects_added_fqdn_unknown_ip_or_wrong_key_usages(self):
        key = self.root / "serving-ecdsa-bad.key"
        subprocess.run(["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(key)], check=True, capture_output=True)
        rule = dict(self.rule1, servingSans={"dns": ["master-1"], "ip": ["192.168.112.81"]})
        for san, usages in (("DNS:master-1,DNS:master-1.test.metalkube.org,IP:192.168.112.81", None), ("DNS:master-1,IP:192.168.112.81,IP:192.168.112.82", None), ("DNS:master-1,IP:192.168.112.81", ["digital signature", "key encipherment", "server auth"])):
            csr, now = self.serving_csr(key, san, name="csr-serving-bad-" + str(len(san)), usages=usages)
            with self.subTest(san=san, usages=usages), self.assertRaises(tool.Refusal):
                tool.verify_csr(csr, "master-1", rule, {"name": csr["metadata"]["name"], "created": now}, "serving", now)
        csr, now = self.serving_csr(key, name="csr-serving-bad-groups")
        csr["spec"]["groups"] = ["system:nodes"]
        with self.assertRaises(tool.Refusal):
            tool.verify_csr(csr, "master-1", rule, {"name": csr["metadata"]["name"], "created": now}, "serving", now)

    def test_serving_san_derivation_rejects_uuid_unknown_node_address_and_guest_ip(self):
        self.rule1["ip"] = "192.168.112.81"
        node = {"metadata": {"name": "master-1"}, "status": {"nodeInfo": {"systemUUID": self.rule1["domainUUID"]}, "addresses": [{"type": "InternalIP", "address": "192.168.112.81"}, {"type": "Hostname", "address": "master-1"}]}}
        self.assertEqual(tool.derive_serving_sans(node, "master-1", self.rule1, ["192.168.112.81"]), {"dns": ["master-1"], "ip": ["192.168.112.81"]})
        wrong_uuid = json.loads(json.dumps(node)); wrong_uuid["status"]["nodeInfo"]["systemUUID"] = "22222222-2222-4222-8222-222222222222"
        extra_address = json.loads(json.dumps(node)); extra_address["status"]["addresses"].append({"type": "InternalDNS", "address": "master-1.example.invalid"})
        for candidate, ips in ((wrong_uuid, ["192.168.112.81"]), (extra_address, ["192.168.112.81"]), (node, ["192.168.112.82"])):
            with self.assertRaises(tool.Refusal):
                tool.derive_serving_sans(candidate, "master-1", self.rule1, ips)

    def test_issued_client_chain_matches_csr_guest_and_public_ca(self):
        ca_key = self.root / "client-ca.key"
        ca_pem = self.root / "client-ca.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3", "-keyout", str(ca_key), "-out", str(ca_pem), "-subj", "/CN=Fixture Client CA"], check=True, capture_output=True)
        ext = self.root / "client.ext"
        ext.write_text("basicConstraints=CA:FALSE\nkeyUsage=digitalSignature\nextendedKeyUsage=clientAuth\n", encoding="ascii")
        cert_pem = self.root / "issued-client.pem"
        subprocess.run(["openssl", "x509", "-req", "-in", str(self.pem), "-CA", str(ca_pem), "-CAkey", str(ca_key), "-CAcreateserial", "-days", "2", "-extfile", str(ext), "-out", str(cert_pem)], check=True, capture_output=True)
        csr = self.csr
        csr["status"]["conditions"] = [{"type": "Approved", "status": "True"}]
        csr["status"]["certificate"] = base64.b64encode(cert_pem.read_bytes()).decode()
        chain = tool.pem_chain_der_hashes(cert_pem.read_bytes())
        got = tool.confirm_issued_client_identity(csr, "master-1", "csr-node-fresh-1", "uid-fresh-1", ca_pem.read_text(), chain)
        self.assertEqual(got["chainSha256"], chain)

        with self.assertRaises(tool.Refusal):
            tool.confirm_issued_client_identity(csr, "master-1", "csr-node-fresh-1", "uid-fresh-1", ca_pem.read_text(), ["0"*64])
        other_ca = self.root / "other-ca.pem"
        other_key = self.root / "other-ca.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3", "-keyout", str(other_key), "-out", str(other_ca), "-subj", "/CN=Other Client CA"], check=True, capture_output=True)
        other_cert = self.root / "other-issued-client.pem"
        subprocess.run(["openssl", "x509", "-req", "-in", str(self.pem), "-CA", str(other_ca), "-CAkey", str(other_key), "-CAcreateserial", "-days", "2", "-extfile", str(ext), "-out", str(other_cert)], check=True, capture_output=True)
        csr["status"]["certificate"] = base64.b64encode(other_cert.read_bytes()).decode()
        with self.assertRaises(tool.Refusal):
            tool.confirm_issued_client_identity(csr, "master-1", "csr-node-fresh-1", "uid-fresh-1", ca_pem.read_text(), tool.pem_chain_der_hashes(other_cert.read_bytes()))

        other_key = self.root / "different-client.key"
        other_request = self.root / "different-client.csr"
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(other_key)], check=True, capture_output=True)
        subprocess.run(["openssl", "req", "-new", "-key", str(other_key), "-out", str(other_request), "-subj", "/O=system:nodes/CN=system:node:master-1"], check=True, capture_output=True)
        mismatched_cert = self.root / "different-issued-client.pem"
        subprocess.run(["openssl", "x509", "-req", "-in", str(other_request), "-CA", str(ca_pem), "-CAkey", str(ca_key), "-CAcreateserial", "-days", "2", "-extfile", str(ext), "-out", str(mismatched_cert)], check=True, capture_output=True)
        csr["status"]["certificate"] = base64.b64encode(mismatched_cert.read_bytes()).decode()
        with self.assertRaises(tool.Refusal):
            tool.confirm_issued_client_identity(csr, "master-1", "csr-node-fresh-1", "uid-fresh-1", ca_pem.read_text(), tool.pem_chain_der_hashes(mismatched_cert.read_bytes()))

    def test_embedded_guest_cert_collection_decodes_chain_and_stops_before_private_body(self):
        source = inspect.getsource(tool.observe_guest)
        match = re.search(r'guest=r"""(.*?)"""\.replace\(', source, re.S)
        self.assertIsNotNone(match, "embedded guest script was not found")
        guest = match.group(1).replace("CSIGNER", tool.SERVING)
        start = guest.index("client_chain=[]")
        end = guest.index("print(json.dumps(", start)
        snippet = guest[start:end].replace("'/var/lib/kubelet/pki'", repr(str(self.root)))

        ca_key = self.root / "guest-chain.key"
        ca_pem = self.root / "guest-chain.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3", "-keyout", str(ca_key), "-out", str(ca_pem), "-subj", "/CN=Fixture Guest Chain"], check=True, capture_output=True)
        pem_path = self.root / "kubelet-client-1.pem"
        pem_path.write_bytes(ca_pem.read_bytes() + b"-----BEGIN PRIVATE KEY-----\nPRIVATE_BODY_SENTINEL\n-----END PRIVATE KEY-----\n")
        current = self.root / "kubelet-client-current.pem"
        current.symlink_to(pem_path.name)
        expected = tool.pem_chain_der_hashes(ca_pem.read_bytes())
        sentinel_read = False
        real_open = Path.open

        class GuardedStream:
            def __init__(self, stream):
                self.stream = stream

            def __enter__(self):
                self.stream.__enter__()
                return self

            def __exit__(self, *args):
                return self.stream.__exit__(*args)

            def __iter__(self):
                return self

            def __next__(self):
                nonlocal sentinel_read
                line = next(self.stream)
                if b"PRIVATE_BODY_SENTINEL" in line:
                    sentinel_read = True
                    raise AssertionError("private-key body was read")
                return line

        def guarded_open(path, *args, **kwargs):
            stream = real_open(path, *args, **kwargs)
            return GuardedStream(stream) if path == pem_path else stream

        with mock.patch.object(Path, "open", guarded_open):
            namespace = {"pathlib": __import__("pathlib"), "base64": base64, "hashlib": hashlib}
            exec(snippet, namespace)
        self.assertEqual(namespace["client_chain"], expected)
        self.assertFalse(sentinel_read)


if __name__ == "__main__":
    unittest.main()
