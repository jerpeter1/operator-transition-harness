import copy
import datetime as dt
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TOOL_SPEC = importlib.util.spec_from_file_location("check_gitops_02_drift", ROOT / "lab/check-gitops-02-drift.py")
tool = importlib.util.module_from_spec(TOOL_SPEC)
TOOL_SPEC.loader.exec_module(tool)
CONTRACT = json.loads((ROOT / "lab/gitops-02-contract.json").read_text())


def stamp(seconds):
    value = dt.datetime(2026, 11, 11, 21, 0, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=seconds)
    return value.isoformat().replace("+00:00", "Z")


def deployment(generation, replicas, *, uid="deploy-uid", healthy=True):
    expected = copy.deepcopy(CONTRACT["expected_deployment_spec"])
    expected["replicas"] = replicas
    status = {"observedGeneration": generation - 1 if not healthy else generation,
              "replicas": 1, "readyReplicas": 1, "updatedReplicas": 1, "availableReplicas": 1}
    if replicas == 2:
        status.update({"replicas": 1, "readyReplicas": 1, "updatedReplicas": 1, "availableReplicas": 1})
    return {
        "metadata": {**CONTRACT["expected_deployment"], "uid": uid, "generation": generation},
        "spec": expected,
        "status": status,
    }


def application(*, post=False):
    result = {
        "metadata": CONTRACT["expected_application"],
        "spec": copy.deepcopy(CONTRACT["expected_application_spec"]),
        "status": {"sync": {"status": "Synced", "revision": CONTRACT["expected_application_revision"]},
                   "health": {"status": "Healthy"}},
    }
    if post:
        result["status"]["operationState"] = {
            "phase": "Succeeded",
            "startedAt": stamp(20),
            "finishedAt": stamp(30),
            "operation": {
                "initiatedBy": {"automated": True},
                "sync": {"revision": CONTRACT["expected_application_revision"]},
            },
            "syncResult": {"resources": [{
                "group": "apps", "version": "v1", "kind": "Deployment",
                "namespace": "operator-lab-app", "name": "operator-lab-http", "status": "Synced",
            }]},
        }
    return result


def evidence():
    return {
        "pre": {"captured_utc": stamp(0), "deployment": deployment(1, 1), "application": application()},
        "drift": {"captured_utc": stamp(15), "deployment": deployment(2, 2)},
        "restored": {"deployment_captured_utc": stamp(40), "application_captured_utc": stamp(45),
                     "deployment": deployment(3, 1), "application": application(post=True)},
        "events": {
            "interventions": [],
            "drift_patch_receipt": {
                "resource": CONTRACT["expected_patch_resource"], "uid": "deploy-uid",
                "started_utc": stamp(10), "finished_utc": stamp(11), "exit_code": 0,
                "patch": {"spec": {"replicas": 2}},
            },
        },
    }


class GitOps02DriftTests(unittest.TestCase):
    def test_complete_evidence_reports_exploratory_automatic_restoration(self):
        result = tool.evaluate(evidence(), CONTRACT)
        self.assertEqual(result["status"], "Observed", result["blockers"])
        self.assertEqual(result["outcome"], "AutomatedDriftRestored")
        self.assertEqual(result["restoration_elapsed_seconds"], 25)
        self.assertEqual(result["deadline_verdict"], "Not graded")
        self.assertFalse(result["deadline_pass_claimed"])
        self.assertEqual(result["availability_verdict"], "Not evaluated")
        self.assertFalse(result["outage_sla_claimed"])

    def test_only_the_authorized_replica_field_may_drift(self):
        altered = evidence()
        altered["drift"]["deployment"]["spec"]["template"]["spec"]["containers"][0]["image"] = "other-image"
        self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")
        altered = evidence()
        altered["events"]["drift_patch_receipt"]["patch"]["metadata"] = {"annotations": {"x": "y"}}
        self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")
        altered = evidence()
        altered["drift"]["deployment"]["spec"]["strategy"] = {"type": "Recreate"}
        self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")

    def test_unchanged_api_defaulted_spec_fields_are_allowed(self):
        altered = evidence()
        for phase in (altered["pre"], altered["drift"], altered["restored"]):
            phase["deployment"]["spec"]["strategy"] = {"type": "RollingUpdate"}
        self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Observed")

    def test_deployment_uid_and_generations_must_connect_the_three_phases(self):
        altered = evidence()
        altered["drift"]["deployment"]["metadata"]["uid"] = "replacement-uid"
        self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")
        altered = evidence()
        altered["restored"]["deployment"]["metadata"]["generation"] = 2
        self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")

    def test_restoration_requires_observed_generation_and_one_ready_available_replica(self):
        for field, value in (("observedGeneration", 2), ("readyReplicas", 0), ("availableReplicas", 0),
                             ("updatedReplicas", 0), ("replicas", 0)):
            with self.subTest(field=field):
                altered = evidence()
                altered["restored"]["deployment"]["status"][field] = value
                self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")

    def test_application_revision_health_selfheal_and_prune_policy_are_pinned(self):
        for mutation in (
                lambda app: app["spec"]["syncPolicy"]["automated"].update({"selfHeal": False}),
                lambda app: app["spec"]["syncPolicy"]["automated"].update({"prune": True}),
                lambda app: app["status"]["sync"].update({"revision": "other"}),
                lambda app: app["status"]["health"].update({"status": "Degraded"})):
            with self.subTest(mutation=mutation):
                altered = evidence()
                mutation(altered["restored"]["application"])
                self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")

    def test_automated_succeeded_operation_must_start_after_drift_and_trace_deployment(self):
        for mutation in (
                lambda app: app["status"]["operationState"].update({"phase": "Failed"}),
                lambda app: app["status"]["operationState"]["operation"]["initiatedBy"].update({"automated": False}),
                lambda app: app["status"]["operationState"].update({"startedAt": stamp(15)}),
                lambda app: app["status"]["operationState"]["syncResult"].update({"resources": []})):
            with self.subTest(mutation=mutation):
                altered = evidence()
                mutation(altered["restored"]["application"])
                self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")

    def test_interventions_or_unordered_patch_and_capture_times_block(self):
        altered = evidence()
        altered["events"]["interventions"] = ["manual restore"]
        self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")
        altered = evidence()
        altered["events"]["drift_patch_receipt"]["exit_code"] = 1
        self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")
        altered = evidence()
        altered["restored"]["application_captured_utc"] = stamp(25)
        self.assertEqual(tool.evaluate(altered, CONTRACT)["status"], "Blocked")

    def test_cli_writes_private_report_without_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            evidence_path = root / "evidence.json"
            contract_path = root / "contract.json"
            output = root / "report.json"
            evidence_path.write_text(json.dumps(evidence()))
            contract_path.write_text(json.dumps(CONTRACT))
            command = [sys.executable, str(ROOT / "lab/check-gitops-02-drift.py"),
                       "--evidence", str(evidence_path), "--contract", str(contract_path), "--output", str(output)]
            first = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            original = output.read_text()
            again = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(again.returncode, 1)
            self.assertEqual(output.read_text(), original)


if __name__ == "__main__":
    unittest.main()
