import base64
import copy
import datetime as dt
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "lab/gitops-02-contract.json").read_text())

def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


v1 = load_module("check_gitops_02_drift_v1", ROOT / "lab/check-gitops-02-drift.py")
v2 = load_module("check_gitops_02_freshness_v2", ROOT / "lab/check-gitops-02-freshness.py")


def stamp(seconds, *, base=dt.datetime(2026, 11, 11, 21, 0, tzinfo=dt.timezone.utc), micros=0):
    return (base + dt.timedelta(seconds=seconds, microseconds=micros)).isoformat().replace("+00:00", "Z")


def deployment(generation, replicas, *, healthy=True):
    spec = copy.deepcopy(CONTRACT["expected_deployment_spec"])
    spec["replicas"] = replicas
    status = {"observedGeneration": generation if healthy else generation - 1,
              "replicas": 1, "readyReplicas": 1, "updatedReplicas": 1,
              "availableReplicas": 1}
    return {"metadata": {**CONTRACT["expected_deployment"], "uid": "deploy-uid",
                          "generation": generation}, "spec": spec, "status": status}


def application(*, post=False, operation_started=None, operation_finished=None):
    result = {
        "metadata": {**CONTRACT["expected_application"], "uid": "application-uid"},
        "spec": copy.deepcopy(CONTRACT["expected_application_spec"]),
        "status": {"sync": {"status": "Synced", "revision": CONTRACT["expected_application_revision"]},
                   "health": {"status": "Healthy"}},
    }
    if not post:
        result["status"]["operationState"] = {
            "phase": "Succeeded", "startedAt": stamp(-600), "finishedAt": stamp(-599),
            "operation": {"initiatedBy": {"automated": True},
                          "sync": {"revision": CONTRACT["expected_application_revision"]}},
        }
        return result
    result["status"]["operationState"] = {
        "phase": "Succeeded", "startedAt": operation_started or stamp(10),
        "finishedAt": operation_finished or stamp(16),
        "operation": {"initiatedBy": {"automated": True},
                      "sync": {"revision": CONTRACT["expected_application_revision"]}},
        "syncResult": {"resources": [{
            "group": "apps", "version": "v1", "kind": "Deployment",
            "namespace": "operator-lab-app", "name": "operator-lab-http", "status": "Synced",
        }]},
    }
    return result


def original_evidence():
    started = stamp(10)
    finished = stamp(16)
    operation = application(post=True, operation_started=started,
                            operation_finished=finished)["status"]["operationState"]
    return {
        "pre": {"captured_utc": stamp(9), "deployment": deployment(1, 1),
                "application": application()},
        "drift": {"captured_utc": stamp(10, micros=446567),
                  "deployment": deployment(2, 2, healthy=False)},
        "events": {
            "interventions": [],
            "drift_patch_receipt": {
                "resource": CONTRACT["expected_patch_resource"], "uid": "deploy-uid",
                "started_utc": stamp(10, micros=249899),
                "finished_utc": stamp(10, micros=446530), "exit_code": 0,
                "patch": {"spec": {"replicas": 2}},
            },
        },
        "observation_timeout_seconds": 600,
        "observations": [{
            "observed_utc": stamp(16, micros=200000), "replicas": 1, "generation": 3,
            "sync": {"status": "Synced", "revision": CONTRACT["expected_application_revision"]},
            "health": {"status": "Healthy"}, "operation_state": operation,
        }],
    }


def restoration_capture():
    return {
        "deployment_captured_utc": "2026-11-11T21:00:25.117156+00:00",
        "application_captured_utc": "2026-11-11T21:00:25.234567+00:00",
        "deployment": deployment(3, 1),
        "application": application(post=True),
    }


def audit_capture():
    record = {
        "auditID": "audit-unique-1", "verb": "patch", "stage": "ResponseComplete",
        "requestReceivedTimestamp": "2026-11-11T21:00:16.048028Z",
        "stageTimestamp": "2026-11-11T21:00:16.069177Z",
        "requestURI": "/apis/apps/v1/namespaces/operator-lab-app/deployments/operator-lab-http?fieldManager=argocd-controller",
        "userAgent": "argocd-application-controller/v0.0.0 (linux/amd64) kubernetes/$Format",
        "user": {"username": "system:serviceaccount:operator-lab-gitops:operator-lab-argocd-application-controller"},
        "objectRef": {"apiGroup": "apps", "apiVersion": "v1", "resource": "deployments",
                      "namespace": "operator-lab-app", "name": "operator-lab-http"},
        "responseStatus": {"code": 200},
    }
    return {
        "window_utc": ["2026-11-11T21:00:15Z", "2026-11-11T21:00:40Z"],
        "guests": {
            str(index): {
                "coverage_complete_for_window": True,
                "files_read": [{"coverage_start_utc": "2026-11-11T20:59:00Z",
                                 "coverage_end_utc": "2026-11-11T21:01:00Z"}],
                "events": ([{"audit_record": record, "raw_line_preserved": False,
                             "redacted_key_paths": ["/user/extra/authentication.kubernetes.io/credential-id"]}]
                           if index == 0 else []),
            } for index in range(3)
        },
    }


def artifact(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return {"base64": base64.b64encode(raw).decode(), "sha256": hashlib.sha256(raw).hexdigest()}


def make_bundle():
    old = original_evidence()
    old_result = v1.evaluate(old, CONTRACT)
    assert old_result["status"] == "Blocked"
    assert old_result["blockers"] == ["restored must be an object"]
    return {"protocol": "gitops-02-causal-freshness-v2", "artifacts": {
        "original_evidence": artifact(old), "original_result": artifact(old_result),
        "restoration_capture": artifact(restoration_capture()),
        "audit_capture": artifact(audit_capture()),
    }}


def decoded(bundle, name):
    return json.loads(base64.b64decode(bundle["artifacts"][name]["base64"]))


def replace_artifact(bundle, name, value):
    bundle["artifacts"][name] = artifact(value)


class GitOps02CausalFreshnessTests(unittest.TestCase):
    def test_same_second_event_and_fresh_capture_are_separate_v2_observation(self):
        bundle = make_bundle()
        original = decoded(bundle, "original_evidence")
        self.assertNotIn("restored", original)
        self.assertEqual(original["observation_timeout_seconds"], 600)
        self.assertEqual(v1.evaluate(original, CONTRACT)["status"], "Blocked")

        enriched = {"pre": original["pre"], "drift": original["drift"],
                    "events": original["events"],
                    "restored": decoded(bundle, "restoration_capture")}
        strict = v2._evaluate_core(enriched, CONTRACT, allow_capture_zero_offset=True)
        self.assertEqual(strict["status"], "Blocked")
        self.assertEqual(strict["blockers"],
                         ["post Application sync must start after the drift was observed"])

        result = v2.evaluate(bundle, CONTRACT)
        self.assertEqual(result["status"], "Observed", result["blockers"])
        self.assertEqual(result["protocol"], "gitops-02-causal-freshness-v2")
        self.assertEqual(result["outcome"], "AutomaticRestorationObservedWithAuditCorroboration")
        self.assertEqual(result["original_result_status"], "Blocked")
        self.assertEqual(result["original_result_blockers"], ["restored must be an object"])
        self.assertEqual(result["automated_sync_started_utc"], stamp(10))
        self.assertEqual(result["audit_corroboration"]["actor"],
                         "system:serviceaccount:operator-lab-gitops:operator-lab-argocd-application-controller")
        self.assertEqual(result["audit_corroboration"]["response_code"], 200)
        self.assertEqual(result["restoration_observed_upper_bound_utc"],
                         "2026-11-11T21:00:25.117156+00:00")
        self.assertEqual(result["restored_utc"], "2026-11-11T21:00:25.117156+00:00")
        self.assertNotIn("restoration_elapsed_seconds", result)
        self.assertFalse(result["deadline_pass_claimed"])
        self.assertFalse(result["outage_sla_claimed"])
        self.assertIn("within or outside", " ".join(result["limitations"]))
        for key in ("evidence_sha256", "evaluator_sha256", "original_evidence_sha256", "original_result_sha256"):
            self.assertRegex(result[key], r"^[0-9a-f]{64}$")

    def test_original_result_must_remain_the_actual_missing_restoration_block(self):
        bundle = make_bundle()
        old = decoded(bundle, "original_evidence")
        original = v1.evaluate(old, CONTRACT)
        self.assertEqual(original["status"], "Blocked")
        self.assertEqual(original["blockers"], ["restored must be an object"])
        bad_result = {**original, "status": "Observed", "blockers": []}
        replace_artifact(bundle, "original_result", bad_result)
        self.assertEqual(v2.evaluate(bundle, CONTRACT)["status"], "Blocked")

    def test_artifact_hash_tampering_and_missing_restoration_are_rejected(self):
        bundle = make_bundle()
        bundle["artifacts"]["audit_capture"]["sha256"] = "0" * 64
        self.assertEqual(v2.evaluate(bundle, CONTRACT)["status"], "Blocked")

        bundle = make_bundle()
        capture = decoded(bundle, "restoration_capture")
        del capture["application"]
        replace_artifact(bundle, "restoration_capture", capture)
        self.assertEqual(v2.evaluate(bundle, CONTRACT)["status"], "Blocked")

    def test_same_second_exception_does_not_accept_stale_or_nonzero_offset_timestamps(self):
        bundle = make_bundle()
        capture = decoded(bundle, "restoration_capture")
        capture["application"]["status"]["operationState"]["startedAt"] = stamp(9)
        original = decoded(bundle, "original_evidence")
        original["observations"][0]["operation_state"]["startedAt"] = stamp(9)
        replace_artifact(bundle, "original_evidence", original)
        replace_artifact(bundle, "restoration_capture", capture)
        replace_artifact(bundle, "original_result", v1.evaluate(original, CONTRACT))
        self.assertEqual(v2.evaluate(bundle, CONTRACT)["status"], "Blocked")

        bundle = make_bundle()
        capture = decoded(bundle, "restoration_capture")
        capture["deployment_captured_utc"] = "2026-11-11T22:00:25+01:00"
        replace_artifact(bundle, "restoration_capture", capture)
        self.assertEqual(v2.evaluate(bundle, CONTRACT)["status"], "Blocked")

    def test_wrong_actor_target_revision_generation_spec_manual_operation_and_intervention_block(self):
        mutations = [
            ("audit_capture", lambda x: x["guests"]["0"]["events"][0]["audit_record"]["user"].update({"username": "system:admin"})),
            ("audit_capture", lambda x: x["guests"]["0"]["events"][0]["audit_record"]["objectRef"].update({"name": "other"})),
            ("restoration_capture", lambda x: x["application"]["spec"]["source"].update({"targetRevision": "other"})),
            ("restoration_capture", lambda x: x["deployment"]["metadata"].update({"generation": 2})),
            ("restoration_capture", lambda x: x["deployment"]["metadata"].update({"generation": 4})),
            ("restoration_capture", lambda x: x["deployment"]["spec"]["template"]["spec"]["containers"][0].update({"image": "other"})),
            ("restoration_capture", lambda x: x["application"]["metadata"].update({"uid": "replacement-app"})),
            ("restoration_capture", lambda x: x["application"]["status"]["operationState"]["operation"]["initiatedBy"].update({"automated": False})),
            ("original_evidence", lambda x: x["events"].update({"interventions": ["manual sync"]})),
        ]
        for name, mutate in mutations:
            with self.subTest(name=name, mutate=mutate):
                bundle = make_bundle()
                value = decoded(bundle, name)
                mutate(value)
                replace_artifact(bundle, name, value)
                if name == "original_evidence":
                    replace_artifact(bundle, "original_result", v1.evaluate(value, CONTRACT))
                self.assertEqual(v2.evaluate(bundle, CONTRACT)["status"], "Blocked")

    def test_cli_hashes_entire_input_and_writes_exclusive_private_result(self):
        bundle = make_bundle()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            evidence_path = root / "bundle.json"
            contract_path = root / "contract.json"
            output = root / "report.json"
            raw = json.dumps(bundle, indent=1).encode()
            evidence_path.write_bytes(raw)
            contract_path.write_text(json.dumps(CONTRACT))
            command = [sys.executable, str(ROOT / "lab/check-gitops-02-freshness.py"),
                       "--evidence", str(evidence_path), "--contract", str(contract_path),
                       "--output", str(output)]
            first = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(first.returncode, 0, first.stderr)
            report = json.loads(output.read_text())
            self.assertEqual(report["evidence_sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            original = output.read_bytes()
            again = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(again.returncode, 1)
            self.assertEqual(output.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
