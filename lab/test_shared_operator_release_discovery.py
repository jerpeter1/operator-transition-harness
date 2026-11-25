import contextlib
import io
import json
from dataclasses import replace
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import shared_operator_lab_transport as transport
import shared_operator_release_discovery as survey


class ReleaseDiscoveryTests(unittest.TestCase):
    DIGEST = "sha256:" + "a" * 64
    URL = "https://api.example.invalid:6443"
    CLUSTER = "fictional-cluster"

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cfg = self.root / "kubeconfig"
        self.cfg.write_bytes(b"private-synthetic-config")
        self.cfg.chmod(0o600)
        self.oc = self.root / "oc"
        self.oc.write_bytes(b"fixed-synthetic-client")
        self.binding = survey.Binding("discovery-fixture", self.CLUSTER, self.DIGEST, self.URL, "default/api.example.invalid:6443/operator",
                                      self.cfg, survey.sha(self.cfg.read_bytes()), self.oc, survey.sha(self.oc.read_bytes()))
        self.exported = {}
        self.clients = Mock(side_effect=self.fake_oc)
        self.server_id = self.CLUSTER
        self.client_plugin = False
        self.image = f"registry.example.invalid/platform@{self.DIGEST}"
        self.actual_payload = self.image
        self.source = survey.CATALOG
        self.catalog_disabled = False
        self.package_failures = 0
        self.capture_expired = False
        self.clock = 100

    def fake_oc(self, argv, **kwargs):
        self.assertEqual(argv[1], f"--kubeconfig={self.cfg}")
        self.assertGreater(kwargs["timeout"], 0)
        if argv[3] == "config":
            self.assertEqual(argv[3:], ["config", "view", "--minify", "-o", "json"])
            user = {"exec": {"command": "unsafe-fixture"}} if self.client_plugin else {"token": "REDACTED"}
            raw = {"clusters": [{"name": "bound-cluster", "cluster": {"server": self.URL}}],
                   "users": [{"name": "operator", "user": user}],
                   "contexts": [{"name": self.binding.context, "context": {"cluster": "bound-cluster", "user": "operator"}}]}
        else:
            self.assertIn("--insecure-skip-tls-verify=false", argv)
            self.assertEqual(argv[6], "get")
            resource = argv[7]
            if resource == "clusterversions.config.openshift.io":
                raw = {"spec": {"clusterID": self.server_id}, "status": {
                    "desired": {"image": self.actual_payload, "version": "5.1.0-fixture"},
                    "history": [{"state": "Completed", "image": self.actual_payload}],
                }}
            elif resource == "nodes":
                raw = {"items": [{"status": {"allocatable": {"devices.kubevirt.io/kvm": "1"}}},
                                 {"status": {"allocatable": {}}}]}
            elif resource == "catalogsources.operators.coreos.com":
                raw = {"metadata": {"name": survey.CATALOG, "namespace": survey.CATALOG_NS},
                       "spec": {"image": "registry.example.invalid/redhat-catalog:mutable"},
                       "status": {"connectionState": {"lastObservedState": "READY"}}}
            elif resource == "packagemanifests.packages.operators.coreos.com":
                self.assertNotIn("-n", argv)
                if self.catalog_disabled:
                    return subprocess.CompletedProcess(argv, 1, b"", b"no catalog")
                if self.package_failures > 0:
                    self.package_failures -= 1
                    return subprocess.CompletedProcess(argv, 1, b"", b"temporary package-server unavailability")
                package = argv[8]
                raw = {"metadata": {"name": package}, "status": {
                    "packageName": package, "catalogSource": self.source, "catalogSourceNamespace": survey.CATALOG_NS,
                    "defaultChannel": "stable", "channels": [{"name": "stable", "currentCSV": package+".v1",
                       "currentCSVDesc": {"relatedImages": [self.image, "registry.example.invalid/image:unresolved"]}}],
                }}
            elif resource == "subscriptions.operators.coreos.com":
                raw = {"items": []}
                if "openshift-cnv" in argv:
                    raw["items"].append({"spec": {"name": "kubevirt-hyperconverged"},
                                         "status": {"installedCSV": "kubevirt-hyperconverged.v0"}})
            else:
                self.assertEqual(resource, "clusterserviceversions.operators.coreos.com")
                raw = {"metadata": {"name": argv[8]}, "status": {"phase": "Succeeded"},
                       "spec": {"relatedImages": [{"image": self.image}]}}
        if self.capture_expired:
            self.clock = 1000
        return subprocess.CompletedProcess(argv, 0, json.dumps(raw).encode(), b"")

    def execute(self):
        return survey.discover(self.binding, deadline=300, export=self.exported.__setitem__,
                               run=self.clients, clock=lambda: self.clock, sleep=lambda _: None)

    def test_exact_read_only_commands_and_catalog_not_installed(self):
        result = self.execute()
        virt = result["operators"]["Virtualization"]
        self.assertEqual(virt["candidate"]["csv"], "kubevirt-hyperconverged.v1")
        self.assertEqual(virt["installed"]["csv"], "kubevirt-hyperconverged.v0")
        self.assertEqual(virt["candidate"]["unresolved_image_reference_count"], 1)
        self.assertEqual(virt["transition_qualification"], "Not run")
        self.assertIsNone(result["catalog_source"]["image_digest"])
        self.assertEqual(result["nodes"]["kvm_advertising_nodes"], 1)
        self.assertFalse(result["runtime_mutation_authorized"])
        for name, digest in result["raw_receipt_sha256"].items():
            self.assertEqual(survey.sha(self.exported[name+".json"]), digest)
        self.assertNotIn(b"REDACTED", b"".join(self.exported.values()))

    def test_wrong_cluster_stops_before_any_operator_reads(self):
        self.server_id = "different-cluster"
        with self.assertRaisesRegex(survey.Unavailable, "cluster identity"):
            self.execute()
        self.assertEqual(self.clients.call_count, 2)

    def test_release_drift_and_time_expiry_stop_before_operator_reads(self):
        self.actual_payload = "registry.example.invalid/platform@sha256:" + "b" * 64
        with self.assertRaisesRegex(survey.Unavailable, "retained release"):
            self.execute()
        self.assertEqual(self.clients.call_count, 2)
        self.clients.reset_mock()
        self.capture_expired = True
        with self.assertRaisesRegex(survey.Unavailable, "time remains|bounded read|deadline|config scope"):
            self.execute()
        self.assertEqual(self.clients.call_count, 1)

    def test_dynamic_credential_mechanism_and_source_drift_refused(self):
        self.client_plugin = True
        with self.assertRaisesRegex(survey.Unavailable, "dynamic credential"):
            self.execute()
        self.assertEqual(self.clients.call_count, 1)
        self.clients.reset_mock()
        self.binding = replace(self.binding, kubeconfig_sha256="0" * 64)
        with self.assertRaisesRegex(survey.Unavailable, "scope changed"):
            self.execute()
        self.clients.assert_not_called()

    def test_package_manifest_read_retries_transient_failure(self):
        self.package_failures = 1
        result = self.execute()
        virt = result["operators"]["Virtualization"]
        self.assertEqual(virt["candidate"]["csv"], "kubevirt-hyperconverged.v1")
        self.assertIn("package-1-stderr.txt", self.exported)
        self.assertEqual(self.exported["package-1-stderr.txt"], b"temporary package-server unavailability")
        self.assertNotIn("package-1-stderr-2.txt", self.exported)

    def test_unexpected_or_unavailable_catalog_never_claims_ready(self):
        self.source = "other-catalog"
        result = self.execute()
        self.assertEqual(result["operators"]["Local Storage"]["candidate"]["assessment"], "Unverified")
        self.catalog_disabled = True
        result = self.execute()
        self.assertEqual(result["operators"]["SR-IOV"]["candidate"]["assessment"], "Unverified")
        self.assertEqual(result["operators"]["SR-IOV"]["transition_qualification"], "Not run")
        for index in range(1, len(survey.PACKAGES) + 1):
            self.assertIn(f"package-{index}-stderr.txt", self.exported)
            self.assertEqual(self.exported[f"package-{index}-stderr.txt"], b"no catalog")

    def test_cli_end_to_end_uses_fake_oc_and_writes_private_evidence(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root.chmod(0o700)
        kube = root / "kubeconfig"
        kube.write_bytes(b"private-synthetic-config\n")
        kube.chmod(0o600)
        client = root / "oc"
        client.write_bytes(b"fixed-synthetic-client")
        client.chmod(0o700)
        evidence = root / "evidence"
        evidence.mkdir(mode=0o700)
        raw = {
            "attempt_id": "cli-e2e-attempt-001", "cluster_id": self.CLUSTER,
            "payload_digest": self.DIGEST, "api_server": self.URL, "context": self.binding.context,
            "kubeconfig": str(kube), "kubeconfig_sha256": survey.sha(kube.read_bytes()),
            "oc": str(client), "oc_sha256": survey.sha(client.read_bytes()),
        }
        binding = root / "binding.json"
        binding.write_text(json.dumps(raw))
        binding.chmod(0o600)
        self.cfg = kube
        self.oc = client
        original_discover = survey.discover
        def discover_with_fake_oc(binding, *, deadline, export):
            return original_discover(binding, deadline=deadline, export=export,
                                     run=self.fake_oc, clock=time.monotonic)
        survey.discover = discover_with_fake_oc
        try:
            output = io.StringIO()
            with patch("sys.argv", ["shared_operator_release_discovery.py",
                                   "--binding", str(binding), "--evidence-directory", str(evidence),
                                   "--timeout-seconds", "30"]):
                with contextlib.redirect_stdout(output):
                    status = survey.main()
        finally:
            survey.discover = original_discover
        self.assertEqual(status, 0)
        self.assertIn("Discovery receipts captured privately", output.getvalue())
        names = {path.name for path in evidence.iterdir()}
        self.assertIn("discovery-report.json", names)
        self.assertIn("platform.json", names)
        self.assertIn("nodes.json", names)
        report = json.loads((evidence / "discovery-report.json").read_text())
        self.assertEqual(report["schema"], "ocpedge-retained-release-discovery-v1")
        for name, digest in report["raw_receipt_sha256"].items():
            self.assertEqual(survey.sha((evidence / f"{name}.json").read_bytes()), digest)

    def test_cli_retry_rejects_partially_written_evidence_directory(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root.chmod(0o700)
        kube = root / "kubeconfig"
        kube.write_bytes(b"private-synthetic-config\n")
        kube.chmod(0o600)
        client = root / "oc"
        client.write_bytes(b"fixed-synthetic-client")
        client.chmod(0o700)
        evidence = root / "evidence"
        evidence.mkdir(mode=0o700)
        raw = {
            "attempt_id": "cli-retry-attempt-001", "cluster_id": self.CLUSTER,
            "payload_digest": self.DIGEST, "api_server": self.URL, "context": self.binding.context,
            "kubeconfig": str(kube), "kubeconfig_sha256": survey.sha(kube.read_bytes()),
            "oc": str(client), "oc_sha256": survey.sha(client.read_bytes()),
        }
        binding = root / "binding.json"
        binding.write_text(json.dumps(raw))
        binding.chmod(0o600)
        self.cfg = kube
        self.oc = client
        original_discover = survey.discover

        def discover_partial_then_fail(binding, *, deadline, export):
            export("platform.json", b"{}\n")
            raise survey.Unavailable("fixture read failure")

        survey.discover = discover_partial_then_fail
        try:
            errors = io.StringIO()
            with patch("sys.argv", ["shared_operator_release_discovery.py",
                                    "--binding", str(binding), "--evidence-directory", str(evidence),
                                    "--timeout-seconds", "30"]):
                with contextlib.redirect_stderr(errors):
                    first = survey.main()
            self.assertEqual(first, 2)
            self.assertIn("Unavailable: fixture read failure", errors.getvalue())
            self.assertEqual([path.name for path in evidence.iterdir()], ["platform.json"])

            errors = io.StringIO()
            with patch("sys.argv", ["shared_operator_release_discovery.py",
                                    "--binding", str(binding), "--evidence-directory", str(evidence),
                                    "--timeout-seconds", "30"]):
                with contextlib.redirect_stderr(errors):
                    retry = survey.main()
            self.assertEqual(retry, 2)
            self.assertIn("Unavailable: survey requires a fresh evidence destination", errors.getvalue())
            self.assertEqual([path.name for path in evidence.iterdir()], ["platform.json"])

            def discover_with_fake_oc(binding, *, deadline, export):
                return original_discover(binding, deadline=deadline, export=export,
                                         run=self.fake_oc, clock=time.monotonic)

            survey.discover = discover_with_fake_oc
            fresh = root / "fresh-evidence"
            fresh.mkdir(mode=0o700)
            output = io.StringIO()
            with patch("sys.argv", ["shared_operator_release_discovery.py",
                                    "--binding", str(binding), "--evidence-directory", str(fresh),
                                    "--timeout-seconds", "30"]):
                with contextlib.redirect_stdout(output):
                    success = survey.main()
            self.assertEqual(success, 0)
            self.assertIn("discovery-report.json", {path.name for path in fresh.iterdir()})
        finally:
            survey.discover = original_discover

    def test_cli_success_path_uses_private_artifacts_and_returns_zero(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root.chmod(0o700)
        kube = root / "kubeconfig"
        kube.write_bytes(b"{}\n")
        kube.chmod(0o600)
        client = root / "oc"
        client.write_bytes(b"client")
        client.chmod(0o700)
        evidence = root / "evidence"
        evidence.mkdir(mode=0o700)
        raw = {
            "attempt_id": "cli-attempt-002", "cluster_id": self.CLUSTER,
            "payload_digest": self.DIGEST, "api_server": self.URL, "context": self.binding.context,
            "kubeconfig": str(kube), "kubeconfig_sha256": survey.sha(kube.read_bytes()),
            "oc": str(client), "oc_sha256": survey.sha(client.read_bytes()),
        }
        binding = root / "binding.json"
        binding.write_text(json.dumps(raw))
        binding.chmod(0o600)
        expected = {"schema": "fixture", "raw_receipt_sha256": {}}
        with patch.object(survey, "discover", return_value=expected) as discover:
            output = io.StringIO()
            with patch("sys.argv", ["shared_operator_release_discovery.py",
                                   "--binding", str(binding), "--evidence-directory", str(evidence),
                                   "--timeout-seconds", "10"]):
                with contextlib.redirect_stdout(output):
                    status = survey.main()
        self.assertEqual(status, 0)
        self.assertIn("Discovery receipts captured privately", output.getvalue())
        discover.assert_called_once()
        self.assertEqual(discover.call_args.kwargs["deadline"] > 0, True)
        self.assertIsInstance(discover.call_args.kwargs["export"], transport.PrivateArtifacts)
        self.assertEqual(list(evidence.iterdir()), [])

    def test_cli_reports_bounded_failure_reason_and_python39_hash(self):
        source = Path(survey.__file__).read_text(encoding="utf-8")
        self.assertNotIn("hashlib.file_digest", source)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root.chmod(0o700)
        kube = root / "kubeconfig"
        kube.write_bytes(b"{}\n")
        kube.chmod(0o600)
        client = root / "oc"
        client.write_bytes(b"client")
        client.chmod(0o700)
        evidence = root / "evidence"
        evidence.mkdir(mode=0o700)
        raw = {
            "attempt_id": "cli-attempt-001", "cluster_id": self.CLUSTER,
            "payload_digest": self.DIGEST, "api_server": self.URL, "context": self.binding.context,
            "kubeconfig": str(kube), "kubeconfig_sha256": survey.sha(kube.read_bytes()),
            "oc": str(client), "oc_sha256": survey.sha(client.read_bytes()),
        }
        binding = root / "binding.json"
        binding.write_text(json.dumps(raw))
        binding.chmod(0o600)
        with patch.object(survey, "discover", side_effect=survey.Unavailable("fixture reason")):
            errors = io.StringIO()
            with patch("sys.argv", ["shared_operator_release_discovery.py",
                                   "--binding", str(binding), "--evidence-directory", str(evidence),
                                   "--timeout-seconds", "10"]):
                with contextlib.redirect_stderr(errors):
                    status = survey.main()
        self.assertEqual(status, 2)
        self.assertIn("Unavailable: fixture reason", errors.getvalue())
        self.assertEqual(list(evidence.iterdir()), [])
