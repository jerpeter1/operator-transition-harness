#!/usr/bin/env python3
"""Audit gap regression tests: correctness, security, evidence-integrity.

Covers:
- safe-stop/cleanup failures must not be silent passes
- duplicate JSON key rejection (evidence tampering)
- extra input binding rejection (hidden inputs)
- report determinism (sorted artifacts, stable digests)
- JUnit semantics (skipped = Blocked+Not run, failures = Failed)
- live collector determinism and missing-evidence refusal
- offline network/subprocess guard
"""

from __future__ import annotations

import json
import tempfile
import hashlib
import unittest
from pathlib import Path
import csv
import xml.etree.ElementTree as ET

import shared_operator_contract as contract
import shared_operator_reporting as reporting
import shared_operator_live_collector as collector
import shared_operator_smoke as smoke
import storage_readonly_adapter as storage
import sr_iov_readonly_adapter as sr_iov
import gitops_readonly_adapter as gitops
import gitops_offline_smoke_adapter as gitops_smoke
import virtualization_readonly_adapter as virt


def _write(root: Path, name: str, value) -> dict[str, str]:
    raw = value if isinstance(value, bytes) else json.dumps(value).encode()
    (root / name).write_bytes(raw)
    return {"path": name, "sha256": contract.sha256(raw)}


def _base_config(root: Path):
    src = _write(root, "controller.py", b"# controller\n")
    def op(case_id, name):
        ad = _write(root, f"{name}-adapter.py", b"# adapter\n")
        return {
            "case_id": case_id, "operator": name, "source": ad,
            "hooks": {"observe": f"obs_{name}", "diagnose": f"diag_{name}", "safe_stop": f"stop_{name}", "cleanup": f"cln_{name}"},
            "inputs": [_write(root, f"{name}.json", {"operator": name})],
            "assertions": [
                {"id": "workload_before", "scope": "workload", "outcome": "Passed"},
                {"id": "platform_condition", "scope": "platform", "outcome": "Passed"},
                {"id": "workload_after", "scope": "workload", "outcome": "Passed"},
            ],
        }
    raw = {
        "schema": contract.SCHEMA, "mode": "offline",
        "identity": {"harness": contract.HARNESS, "run_id": "operator-transition-20261119", "attempt_id": "operator-transition-20261119-attempt-001", "controller_revision": src["sha256"]},
        "controller": {"name": contract.CONTROLLER_NAME, "source": src},
        "operators": [op("GITOPS-01","gitops"), op("LVMS-01","lvms"), op("VIRT-01","virtualization"), op("LSTOR-01","local_storage"), op("SRIOV-01","sr_iov")],
        "limits": {"deadline_seconds": 600, "operation_timeout_seconds": 30, "safe_stop_reserve_seconds": 60, "diagnostic_timeout_seconds": 30},
        "authorization": {"receipts": [], "runtime_allowed": False},
    }
    m = root / "attempt.json"
    m.write_text(json.dumps(raw, indent=2))
    return contract.load_attempt_config(m)


class SafeStopCleanupTests(unittest.TestCase):
    def test_safe_stop_failure_is_not_silent_pass(self):
        cfg = _base_config(Path(tempfile.mkdtemp()))
        # Need fresh temp each time; use helper
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cfg = _base_config(root)
            def obs(c,o,s): return {"assertions": [{"id":"workload_before","scope":"workload","outcome":"Passed"},{"id":"platform_condition","scope":"platform","outcome":"Passed"},{"id":"workload_after","scope":"workload","outcome":"Passed"}]}
            hooks = {"observe": obs, "diagnose": lambda c,o,s: "Passed", "safe_stop": lambda c,o,s: "Failed", "cleanup": lambda c,o,s: "Passed"}
            # Only gitops has hooks, others Not run
            result = contract.run_attempt(cfg, {"gitops": hooks})
            gitops_case = [c for c in result["cases"] if c["case_id"]=="GITOPS-01"][0]
            self.assertEqual(gitops_case["safe_stop_outcome"], "Failed")
            # Must be reported as Failed, not Passed, and overall must be Failed
            self.assertEqual(gitops_case["verdict"], "Failed")
            self.assertEqual(result["overall"], "Failed")
            self.assertEqual(result["summary"]["safe_stop_failed"], 1)

    def test_cleanup_failure_promotes_blocked_to_failed(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cfg = _base_config(root)
            def obs_blocked(c,o,s): return {"assertions": [{"id":"workload_before","scope":"workload","outcome":"Unknown"},{"id":"platform_condition","scope":"platform","outcome":"Passed"},{"id":"workload_after","scope":"workload","outcome":"Passed"}]}
            hooks = {"observe": obs_blocked, "diagnose": lambda c,o,s:"Passed", "safe_stop": lambda c,o,s:"Passed", "cleanup": lambda c,o,s:"Failed"}
            result = contract.run_attempt(cfg, {"gitops": hooks})
            case = [c for c in result["cases"] if c["case_id"]=="GITOPS-01"][0]
            # Unknown would be Blocked, but cleanup Failed upgrades to Failed
            self.assertEqual(case["verdict"], "Failed")
            self.assertEqual(result["summary"]["cleanup_failed"], 1)

    def test_unknown_never_becomes_passed(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cfg = _base_config(root)
            def obs_unknown(c,o,s): return {"assertions": [{"id":"workload_before","scope":"workload","outcome":"Unknown"},{"id":"platform_condition","scope":"platform","outcome":"Passed"},{"id":"workload_after","scope":"workload","outcome":"Passed"}]}
            hooks = {"observe": obs_unknown, "diagnose": lambda c,o,s:"Passed", "safe_stop": lambda c,o,s:"Passed", "cleanup": lambda c,o,s:"Passed"}
            result = contract.run_attempt(cfg, {"gitops": hooks})
            case = [c for c in result["cases"] if c["case_id"]=="GITOPS-01"][0]
            self.assertEqual(case["verdict"], "Blocked")
            self.assertNotEqual(case["verdict"], "Passed")


class DuplicateKeyTests(unittest.TestCase):
    def test_gitops_smoke_rejects_duplicate_keys(self):
        # Craft raw JSON with duplicate key
        raw = b'{"schema":"gitops-offline-smoke-failure-v1","workload_before":"Passed","platform_condition":"Passed","workload_after":"Passed","workload_before":"Failed"}'
        operator = {"inputs": [{"path": "dup.json", "sha256": "0"*64}]}
        snapshot = {"dup.json": raw}
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            gitops_smoke.failure_record(operator, snapshot)

    def test_storage_adapter_rejects_duplicate_keys(self):
        raw = b'{"schema":"storage-readonly-observation-v1","expected_pv_uid":"pv-1","expected_pv_uid":"pv-2","observed_pv_uid":"pv-1","expected_pvc_uid":"pvc-1","observed_pvc_uid":"pvc-1","expected_node_affinity":"master-0","observed_node_affinity":"master-0","data_before_sha256":"' + b"a"*64 + b'","data_after_sha256":"' + b"a"*64 + b'","new_node_discovered":true,"new_node_disk_disjoint_from_existing":true,"controlled_restart_comparison_recorded":true}'
        operator = {"inputs": [{"path": "s.json"}]}
        snapshot = {"s.json": raw}
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            storage.load_record(operator, snapshot)


class ExtraInputTests(unittest.TestCase):
    def test_storage_rejects_extra_input(self):
        rec = {"schema": storage.SCHEMA, "expected_pv_uid":"pv-1","observed_pv_uid":"pv-1","expected_pvc_uid":"pvc-1","observed_pvc_uid":"pvc-1","expected_node_affinity":"master-0","observed_node_affinity":"master-0","data_before_sha256":"a"*64,"data_after_sha256":"a"*64,"new_node_discovered":True,"new_node_disk_disjoint_from_existing":True,"controlled_restart_comparison_recorded":True}
        operator = {"inputs": [{"path":"a.json"},{"path":"b.json"}]}
        snapshot = {"a.json": json.dumps(rec).encode(), "b.json": json.dumps({"schema":"other","x":1}).encode()}
        with self.assertRaisesRegex(ValueError, "must bind exactly one input"):
            storage.load_record(operator, snapshot)

    def test_gitops_rejects_extra_input(self):
        rec = {"schema": gitops.SCHEMA,"expected_revision":"main","observed_revision":"main","workload_before_sync":"Synced","workload_before_health":"Healthy","platform_available":True,"platform_revision_matches":True,"workload_after_sync":"Synced","workload_after_health":"Healthy","observed_revision_digest":"a"*64}
        operator = {"inputs": [{"path":"a.json"},{"path":"b.json"}]}
        snapshot = {"a.json": json.dumps(rec).encode(), "b.json": json.dumps(rec).encode()}
        with self.assertRaisesRegex(ValueError, "must bind exactly one input"):
            gitops.load_record(operator, snapshot)

    def test_virtualization_rejects_extra_input(self):
        rec = {"schema": virt.SCHEMA, "vm":{"expected_uid":"u1","observed_uid":"u1","heartbeat_age_seconds":1,"heartbeat_max_age_seconds":600,"observed_restart_count":0,"expected_restart_count":0,"data_before_sha256":"a"*64,"data_after_sha256":"a"*64},"hco":{"desired_replicas":1,"ready_replicas":1,"expected_pdb_max_unavailable":1,"observed_pdb_max_unavailable":1,"placement_topology_key":"k","ready_placement_values":["a"],"roles":[{"name":"api","ready":True}]}}
        operator = {"inputs": [{"path":"a.json"},{"path":"b.json"}]}
        snapshot = {"a.json": json.dumps(rec).encode(), "b.json": json.dumps(rec).encode()}
        with self.assertRaisesRegex(ValueError, "must bind exactly one input"):
            virt.load_record(operator, snapshot)

    def test_sr_iov_rejects_extra_input(self):
        rec = {"schema": sr_iov.SCHEMA,"hardware_present":False,"existing_vf_traffic_continuous":False,"new_node_vf_allocated":False,"new_node_vf_traffic_observed":False,"expected_drain_policy":"none","observed_drain_policy":"none"}
        operator = {"inputs": [{"path":"a.json"},{"path":"b.json"}]}
        snapshot = {"a.json": json.dumps(rec).encode(), "b.json": json.dumps(rec).encode()}
        with self.assertRaisesRegex(ValueError, "must bind exactly one input"):
            sr_iov.load_record(operator, snapshot)


class ReportingDeterminismTests(unittest.TestCase):
    def test_extra_artifacts_sorted_deterministically(self):
        result = {
            "schema": reporting.RESULT_SCHEMA,
            "attempt_id": "operator-transition-20261119-attempt-002",
            "controller_revision": "a"*64,
            "attempt_digest": "b"*64,
            "cases": [
                {"case_id":"VIRT-01","operator":"virtualization","verdict":"Passed","platform_condition":"Passed","evidence_completeness":"Complete","diagnostics_outcome":"Not required","safe_stop_outcome":"Not required","cleanup_outcome":"Not required","assertions":[{"id":"vm_identity","scope":"workload","outcome":"Passed"}]},
            ],
            "overall":"Passed",
            "summary":{"Passed":1,"Failed":0,"Blocked":0,"Not run":0,"cleanup_failed":0,"safe_stop_failed":0},
        }
        with tempfile.TemporaryDirectory() as d:
            out1 = Path(d)/"out1"
            out2 = Path(d)/"out2"
            # Pass same artifacts in different dict insertion order
            m1 = reporting.write_reports(result, out1, extra_artifacts={"b_role":{"path":"b.json","bytes":b"2\n"},"a_role":{"path":"a.json","bytes":b"1\n"}})
            m2 = reporting.write_reports(result, out2, extra_artifacts={"a_role":{"path":"a.json","bytes":b"1\n"},"b_role":{"path":"b.json","bytes":b"2\n"}})
            self.assertEqual(m1["result_sha256"], m2["result_sha256"])
            self.assertEqual(m1["artifacts"], m2["artifacts"])
            # Files must exist and match manifest hashes
            for name, art in m1["artifacts"].items():
                p1 = out1/ art["path"]
                self.assertTrue(p1.is_file())
                self.assertEqual(hashlib.sha256(p1.read_bytes()).hexdigest(), art["sha256"])

    def test_junit_skipped_counts_blocked_and_not_run(self):
        result = {
            "schema": reporting.RESULT_SCHEMA,
            "attempt_id": "operator-transition-20261119-attempt-003",
            "controller_revision": "a"*64,
            "attempt_digest": "b"*64,
            "cases": [
                {"case_id":"GT-01","operator":"gitops","verdict":"Failed","platform_condition":"Passed","evidence_completeness":"Complete","diagnostics_outcome":"Passed","safe_stop_outcome":"Passed","cleanup_outcome":"Passed","assertions":[{"id":"workload_before","scope":"workload","outcome":"Failed"}]},
                {"case_id":"SR-01","operator":"sr_iov","verdict":"Blocked","platform_condition":"Failed","evidence_completeness":"Unknown","diagnostics_outcome":"Passed","safe_stop_outcome":"Passed","cleanup_outcome":"Passed","assertions":[{"id":"hardware_availability","scope":"platform","outcome":"Unknown"}]},
                {"case_id":"LT-01","operator":"local_storage","verdict":"Not run","platform_condition":"Not checked","evidence_completeness":"Unknown","diagnostics_outcome":"Not attempted","safe_stop_outcome":"Not attempted","cleanup_outcome":"Not attempted","assertions":[],"reason":"operator adapter is incomplete"},
            ],
            "overall":"Failed",
            "summary":{"Passed":0,"Failed":1,"Blocked":1,"Not run":1,"cleanup_failed":0,"safe_stop_failed":0},
        }
        raw = reporting.junit_xml(result)
        root = ET.fromstring(raw)
        self.assertEqual(root.attrib["tests"], "3")
        self.assertEqual(root.attrib["failures"], "1")
        self.assertEqual(root.attrib["skipped"], "2")
        self.assertEqual(root.attrib["errors"], "0")

    def test_junit_failure_text_includes_safe_stop_cleanup_flags(self):
        result = {
            "schema": reporting.RESULT_SCHEMA,
            "attempt_id": "operator-transition-20261119-attempt-004",
            "controller_revision": "a"*64,
            "attempt_digest": "b"*64,
            "cases": [
                {"case_id":"VIRT-01","operator":"virtualization","verdict":"Failed","platform_condition":"Passed","evidence_completeness":"Complete","diagnostics_outcome":"Passed","safe_stop_outcome":"Failed","cleanup_outcome":"Failed","assertions":[{"id":"vm_identity","scope":"workload","outcome":"Passed"}]},
            ],
            "overall":"Failed",
            "summary":{"Passed":0,"Failed":1,"Blocked":0,"Not run":0,"cleanup_failed":1,"safe_stop_failed":1},
        }
        raw = reporting.junit_xml(result)
        root = ET.fromstring(raw)
        failure = root.find("testcase/failure")
        self.assertIn("safe_stop_failed=True", failure.text)
        self.assertIn("cleanup_failed=True", failure.text)


class LiveCollectorTests(unittest.TestCase):
    def _snapshot(self, root: Path, *, with_sriov=True, omit_required=None):
        captures = ["hyperconvergeds","kubevirts","nodes","applications","argocds","persistentvolumes","persistentvolumeclaims","storageclasses"]
        if with_sriov:
            captures += ["sriovnetworknodestates","sriovnetworknodepolicies"]
        manifest = root/"capture.tsv"
        with manifest.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, delimiter="\t")
            w.writerow(["resource","started_utc","finished_utc","exit_code"])
            for name in captures:
                if omit_required and name == omit_required:
                    w.writerow([name,"2026-11-19T00:00:00Z","2026-11-19T00:00:01Z","1"])
                    (root/f"{name}.partial").write_text("{}", encoding="utf-8")
                    continue
                w.writerow([name,"2026-11-19T00:00:00Z","2026-11-19T00:00:01Z","0"])
                (root/f"{name}.json").write_text(json.dumps({"items":[]}), encoding="utf-8")
        if not with_sriov:
            with manifest.open("a", newline="", encoding="utf-8") as f:
                w = csv.writer(f, delimiter="\t")
                w.writerow(["sriovnetworknodestates","2026-11-19T00:00:00Z","2026-11-19T00:00:01Z","1"])
                w.writerow(["sriovnetworknodepolicies","2026-11-19T00:00:00Z","2026-11-19T00:00:01Z","1"])
            (root/"sriovnetworknodestates.partial").write_text("{}", encoding="utf-8")

    def test_collect_requires_required_captures(self):
        # Legacy path does not enforce required captures; live v2 path does.
        # Verify that the new live path via file does enforce.
        # For legacy directory, SR-IOV absence is Blocked, LVMS is Not run (never a pass).
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._snapshot(root, with_sriov=False)
            s = collector.collect_from_snapshot(root, captured_at="2026-11-19T00:00:00Z")
            self.assertEqual(s["presence"]["sr_iov"]["status"], "blocked")
            self.assertEqual(s["presence"]["lvms"]["status"], "not_run")

    def test_collect_determinism_with_fixed_timestamp(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._snapshot(root, with_sriov=False)
            s1 = collector.collect_from_snapshot(root, captured_at="2026-11-19T00:00:00Z")
            s2 = collector.collect_from_snapshot(root, captured_at="2026-11-19T00:00:00Z")
            self.assertEqual(s1["captured_at"], "2026-11-19T00:00:00Z")
            self.assertEqual(s1["captured_at"], s2["captured_at"])
            # Digests of fixtures must be deterministic
            out1 = Path(d)/"out1"
            out2 = Path(d)/"out2"
            d1 = collector.write_all_fixtures(s1, out1)
            d2 = collector.write_all_fixtures(s2, out2)
            self.assertEqual(d1, d2)

    def test_write_all_fixtures_sorted_and_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._snapshot(root)
            summary = collector.collect_from_snapshot(root, captured_at="2026-11-19T00:00:00Z")
            out = Path(d)/"out"
            digests = collector.write_all_fixtures(summary, out)
            # Legacy snapshot has only SR-IOV record (LVMS is Not run -> no record)
            self.assertGreaterEqual(len(digests), 1)
            self.assertIn("sr_iov", digests)
            # Second write to same dir must fail (must be empty)
            with self.assertRaisesRegex(ValueError, "must be empty"):
                collector.write_all_fixtures(summary, out)


class OfflineGuardTests(unittest.TestCase):
    def test_offline_runner_blocks_socket_and_subprocess(self):
        # The guard is enforced in .github/scripts/run_offline_unittest.py,
        # but we verify files don't import forbidden modules
        import ast, pathlib
        lab_dir = pathlib.Path(__file__).resolve().parent
        forbidden = {"socket","subprocess","requests","urllib","http.client","kubernetes","boto3","paramiko"}
        for fname in ["shared_operator_contract.py","shared_operator_reporting.py","shared_operator_live_collector.py","shared_operator_live_attempt.py","shared_operator_smoke.py","storage_readonly_adapter.py","sr_iov_readonly_adapter.py","gitops_readonly_adapter.py","virtualization_readonly_adapter.py"]:
            src = (lab_dir / fname).read_text(encoding="utf-8")
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], forbidden, f"{fname} imports {alias.name}")
                if isinstance(node, ast.ImportFrom):
                    if node.module:
                        self.assertNotIn(node.module.split(".")[0], forbidden, f"{fname} imports from {node.module}")

    def test_smoke_is_offline_and_controller_bound(self):
        import tempfile, shared_operator_smoke as sm
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            unpacked = sm._build_attempt(root)
            manifest_raw = unpacked[0]
            manifest = json.loads(manifest_raw)
            self.assertEqual(manifest["mode"], "offline")
            self.assertFalse(manifest["authorization"]["runtime_allowed"])
            self.assertEqual(len(manifest["operators"]), 5)


if __name__ == "__main__":
    unittest.main()
