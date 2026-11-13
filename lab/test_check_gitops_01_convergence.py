import copy
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASE_SPEC = importlib.util.spec_from_file_location("test_check_baseline", ROOT / "lab/test_check_baseline.py")
BASE_TEST = importlib.util.module_from_spec(BASE_SPEC)
BASE_SPEC.loader.exec_module(BASE_TEST)
SNO_SPEC = importlib.util.spec_from_file_location("test_qualify_sno", ROOT / "lab/test_qualify_sno.py")
SNO_TEST = importlib.util.module_from_spec(SNO_SPEC)
SNO_SPEC.loader.exec_module(SNO_TEST)
TOOL_SPEC = importlib.util.spec_from_file_location("check_gitops_01_convergence", ROOT / "lab/check-gitops-01-convergence.py")
tool = importlib.util.module_from_spec(TOOL_SPEC)
TOOL_SPEC.loader.exec_module(tool)

DIGEST = BASE_TEST.DIGEST
REVISION = "96585cb6460c3f85142197a808fe51c577525e97"
PRE_TIME = dt.datetime(2026, 11, 4, 21, 0, tzinfo=dt.timezone.utc)
CONFIRMED = dt.datetime(2026, 11, 4, 21, 2, tzinfo=dt.timezone.utc)
POST_TIME = dt.datetime(2026, 11, 4, 21, 20, tzinfo=dt.timezone.utc)
STAMP = lambda value: value.isoformat().replace("+00:00", "Z")


def condition(kind, status, **extra):
    return {"type": kind, "status": status, **extra}


def app_capture():
    return {
        "metadata": {"name": "operator-lab-http", "namespace": "operator-lab-gitops"},
        "spec": {"source": {"targetRevision": REVISION}},
        "status": {"sync": {"status": "Synced", "revision": REVISION}, "health": {"status": "Healthy"}},
    }


def argocd_capture():
    return {"metadata": {"name": "operator-lab", "namespace": "operator-lab-gitops"}, "spec": {"ha": {"enabled": False}}}


def deployment_capture():
    return {
        "metadata": {"name": "operator-lab-http", "namespace": "operator-lab-app", "generation": 7},
        "spec": {"replicas": 1, "template": {"metadata": {"labels": {"app": "operator-lab-http"}}, "spec": {"containers": [{"name": "httpd", "image": "fixture-image@sha256:abc"}]}}},
        "status": {"observedGeneration": 7, "replicas": 1, "readyReplicas": 1, "updatedReplicas": 1, "availableReplicas": 1},
    }


def snapshots():
    pre = SNO_TEST.fixture()
    cv = pre["clusterversion"]
    cv["spec"]["clusterID"] = "test-cluster-id"
    infra_pre = pre["infrastructure"]
    infra_pre["spec"]["controlPlaneTopology"] = "SingleReplica"
    infra_pre["spec"]["infrastructureTopology"] = "SingleReplica"
    pre["applications"] = {"items": [app_capture()]}
    pre["argocds"] = {"items": [argocd_capture()]}
    pre["deployments"] = {"items": [deployment_capture()]}

    post = copy.deepcopy(pre)
    post["infrastructure"]["spec"]["controlPlaneTopology"] = "HighlyAvailable"
    post["infrastructure"]["spec"]["infrastructureTopology"] = "HighlyAvailable"
    post["infrastructure"]["status"]["controlPlaneTopology"] = "HighlyAvailable"
    post["infrastructure"]["status"]["infrastructureTopology"] = "HighlyAvailable"
    post["infrastructure"]["status"]["topologyTransitionStatus"] = {
        "conditions": [
            condition("TopologyTransitionsEvaluated", "True"),
            condition("TopologyTransitionCompleted", "Unknown", reason="TransitionStatusUnknown"),
        ]
    }
    post["configoperator"] = {
        "metadata": {"name": "cluster"},
        "status": {"conditions": [
            condition("TopologyTransitionControllerUpgradeable", "True", reason="TopologyTransitionComplete"),
            condition("TopologyTransitionControllerProgressing", "False", reason="TopologyTransitionComplete"),
        ]},
    }
    old_node = post["nodes"]["items"][0]
    post_nodes = []
    for index in range(3):
        node = copy.deepcopy(old_node)
        node["metadata"]["name"] = f"master-{index}"
        node["metadata"]["labels"] = {"node-role.kubernetes.io/control-plane": ""}
        node["spec"] = {"unschedulable": False}
        conditions = [condition("Ready", "True", lastHeartbeatTime=STAMP(POST_TIME - dt.timedelta(seconds=15)))]
        conditions.extend(condition(key, "False") for key in ("MemoryPressure", "DiskPressure", "PIDPressure"))
        node["status"]["conditions"] = conditions
        post_nodes.append(node)
    post["nodes"]["items"] = post_nodes
    return pre, post


class ConvergenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pre_dir = self.root / "pre"
        self.post_dir = self.root / "post"
        self.pre_dir.mkdir()
        self.post_dir.mkdir()
        self.pre, self.post = snapshots()
        self.contract_path = ROOT / "lab/gitops-01-contract.json"
        self.events = {
            "first_mutation_utc": STAMP(PRE_TIME),
            "confirmed_utc": STAMP(CONFIRMED),
            "converged_utc": STAMP(POST_TIME),
            "confirmation_exit_code": 0,
            "interventions": [],
        }
        self.write_snapshot(self.pre_dir, self.pre, PRE_TIME)
        self.write_snapshot(self.post_dir, self.post, POST_TIME)

    def write_snapshot(self, directory, resources, observed_at):
        rows = ["resource\tstarted_utc\tfinished_utc\texit_code"]
        finished = observed_at - dt.timedelta(seconds=10)
        started = finished - dt.timedelta(seconds=5)
        for name, value in resources.items():
            (directory / f"{name}.json").write_text(json.dumps(value))
            rows.append(f"{name}\t{STAMP(started)}\t{STAMP(finished)}\t0")
        (directory / "capture.tsv").write_text("\n".join(rows) + "\n")

    def evaluate(self, *, pre=None, post=None, events=None):
        return tool.evaluate(pre or self.pre_dir, post or self.post_dir, self.contract_path, DIGEST, events or self.events)

    def rewrite(self, directory, name, value, observed_at):
        resources = self.pre if directory == self.pre_dir else self.post
        resources[name] = value
        self.write_snapshot(directory, resources, observed_at)

    def reset_post(self):
        _, self.post = snapshots()
        self.write_snapshot(self.post_dir, self.post, POST_TIME)

    def test_complete_fixture_converges_within_contract_and_no_outage_sla(self):
        result = self.evaluate()
        self.assertEqual(result["status"], "Converged", result["blockers"])
        self.assertTrue(result["converged"])
        self.assertEqual(result["convergence_seconds"], 18 * 60)
        self.assertEqual(result["cluster_id"], "test-cluster-id")
        self.assertFalse(result["runtime_capacity_qualified"])
        self.assertFalse(result["outage_sla_claimed"])
        self.assertFalse(result["security_and_http_content_validated"])
        self.assertEqual(result["verdict_scope"], "convergence-only")
        self.assertIsNone(result["outage_limit_seconds"])
        self.assertEqual(result["pinned_cco_completion"]["controlPlaneTopology"],
                         {"spec": "HighlyAvailable", "status": "HighlyAvailable"})
        self.assertEqual(result["pinned_cco_completion"]["configOperatorConfig"]["TopologyTransitionControllerUpgradeable"],
                         {"status": "True", "reason": "TopologyTransitionComplete"})
        self.assertEqual(result["pinned_cco_completion"]["infrastructureCompletionCondition"],
                         {"status": "Unknown", "reason": "TransitionStatusUnknown"})

    def test_pinned_cco_completion_requires_both_topology_specs_and_statuses(self):
        for field in ("controlPlaneTopology", "infrastructureTopology"):
            for section in ("spec", "status"):
                with self.subTest(field=field, section=section):
                    self.reset_post()
                    self.post["infrastructure"][section][field] = "SingleReplica"
                    self.write_snapshot(self.post_dir, self.post, POST_TIME)
                    result = self.evaluate()
                    self.assertEqual(result["status"], "Blocked")
                    self.assertTrue(any(f"Infrastructure {section}.{field}" in item for item in result["blockers"]))

    def test_pinned_cco_completion_requires_exact_operator_config_conditions(self):
        for kind, status, reason in (
                ("TopologyTransitionControllerUpgradeable", "False", "TopologyTransitionComplete"),
                ("TopologyTransitionControllerProgressing", "True", "TopologyTransitionComplete"),
                ("TopologyTransitionControllerUpgradeable", "True", "OtherReason"),
                ("TopologyTransitionControllerProgressing", "False", "OtherReason")):
            with self.subTest(kind=kind, status=status, reason=reason):
                self.reset_post()
                config_conditions = self.post["configoperator"]["status"]["conditions"]
                item = next(entry for entry in config_conditions if entry["type"] == kind)
                item["status"] = status
                item["reason"] = reason
                self.write_snapshot(self.post_dir, self.post, POST_TIME)
                result = self.evaluate()
                self.assertEqual(result["status"], "Blocked")

    def test_pinned_cco_completion_requires_fresh_successful_operator_config_capture(self):
        for replacement in (
                lambda rows: rows.replace("configoperator\t", "removed-configoperator\t"),
                lambda rows: rows.replace("configoperator\t", "configoperator\t2026-11-04T21:00:00Z\t2026-11-04T21:00:05Z\t0\n# stale\t"),
                lambda rows: rows.replace("configoperator\t", "configoperator\t2026-11-04T21:19:40Z\t2026-11-04T21:19:50Z\t1\n# failed\t")):
            with self.subTest(replacement=replacement):
                self.reset_post()
                manifest = self.post_dir / "capture.tsv"
                manifest.write_text(replacement(manifest.read_text()))
                result = self.evaluate()
                self.assertEqual(result["status"], "Blocked")

    def test_pinned_cco_completion_reads_config_resource_not_clusteroperator(self):
        self.reset_post()
        self.post["configoperator"]["metadata"]["name"] = "other"
        self.write_snapshot(self.post_dir, self.post, POST_TIME)
        result = self.evaluate()
        self.assertEqual(result["status"], "Blocked")
        self.assertTrue(any("Config identity must be cluster-scoped cluster" in item for item in result["blockers"]))

    def test_timeout_or_failed_confirmation_blocks(self):
        events = dict(self.events, confirmation_exit_code=1)
        self.assertEqual(self.evaluate(events=events)["status"], "Blocked")
        events = dict(self.events, converged_utc=STAMP(CONFIRMED + dt.timedelta(seconds=1801)))
        self.assertEqual(self.evaluate(events=events)["status"], "Blocked")

    def test_intervention_and_unordered_clocks_block(self):
        events = dict(self.events, interventions=["manual ingress reset"])
        self.assertEqual(self.evaluate(events=events)["status"], "Blocked")
        events = dict(self.events, first_mutation_utc=STAMP(CONFIRMED + dt.timedelta(seconds=1)))
        self.assertEqual(self.evaluate(events=events)["status"], "Blocked")

    def test_post_requires_three_unique_ready_schedulable_unpressured_masters(self):
        altered = copy.deepcopy(self.post["nodes"])
        altered["items"][2]["metadata"]["name"] = "master-1"
        self.rewrite(self.post_dir, "nodes", altered, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")
        self.reset_post()
        altered = copy.deepcopy(self.post["nodes"])
        altered["items"][0]["metadata"]["name"] = "other-master"
        self.rewrite(self.post_dir, "nodes", altered, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")
        self.reset_post()
        altered = copy.deepcopy(self.post["nodes"])
        altered["items"][0]["spec"]["unschedulable"] = True
        self.rewrite(self.post_dir, "nodes", altered, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")

    def test_wrong_revision_or_ha_enabled_blocks(self):
        app_capture_value = copy.deepcopy(self.post["applications"])
        app_capture_value["items"][0]["status"]["sync"]["revision"] = "wrong"
        self.rewrite(self.post_dir, "applications", app_capture_value, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")
        self.reset_post()
        argocd_capture_value = copy.deepcopy(self.post["argocds"])
        argocd = argocd_capture_value["items"][0]
        argocd["spec"]["ha"]["enabled"] = True
        self.rewrite(self.post_dir, "argocds", argocd_capture_value, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")

    def test_list_captures_require_exactly_one_target_and_specs_stay_unchanged(self):
        apps = copy.deepcopy(self.post["applications"])
        apps["items"].append(copy.deepcopy(apps["items"][0]))
        self.rewrite(self.post_dir, "applications", apps, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")
        self.reset_post()
        changed = copy.deepcopy(self.post["applications"])
        changed["items"][0]["spec"]["source"]["path"] = "other-path"
        self.rewrite(self.post_dir, "applications", changed, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")
        self.reset_post()
        changed = copy.deepcopy(self.post["argocds"])
        changed["items"][0]["spec"]["applicationSet"] = {"enabled": True}
        self.rewrite(self.post_dir, "argocds", changed, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")

    def test_deployment_template_and_observed_replicas_must_be_continuous(self):
        capture = copy.deepcopy(self.post["deployments"])
        capture["items"][0]["spec"]["template"]["spec"]["containers"][0]["image"] = "other-image"
        self.rewrite(self.post_dir, "deployments", capture, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")
        self.reset_post()
        capture = copy.deepcopy(self.post["deployments"])
        capture["items"][0]["status"]["observedGeneration"] = 6
        self.rewrite(self.post_dir, "deployments", capture, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")
        self.reset_post()
        capture = copy.deepcopy(self.post["deployments"])
        capture["items"][0]["status"]["availableReplicas"] = 0
        self.rewrite(self.post_dir, "deployments", capture, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")

    def test_cluster_history_and_topology_must_match(self):
        cv = copy.deepcopy(self.post["clusterversion"])
        cv["spec"]["clusterID"] = "different-cluster"
        self.rewrite(self.post_dir, "clusterversion", cv, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")
        self.post = snapshots()[1]
        infra = copy.deepcopy(self.post["infrastructure"])
        infra["status"]["controlPlaneTopology"] = "SingleReplica"
        self.rewrite(self.post_dir, "infrastructure", infra, POST_TIME)
        self.assertEqual(self.evaluate()["status"], "Blocked")

    def test_missing_failed_stale_or_incomplete_capture_blocks(self):
        rows = (self.post_dir / "capture.tsv").read_text().replace("applications\t", "removed-apps\t")
        (self.post_dir / "capture.tsv").write_text(rows)
        self.assertEqual(self.evaluate()["status"], "Blocked")
        self.write_snapshot(self.post_dir, self.post, POST_TIME)
        rows = (self.post_dir / "capture.tsv").read_text().replace("deployments\t", "deployments\t2026-11-04T20:00:00Z\t2026-11-04T20:00:05Z\t0\n# old\t")
        (self.post_dir / "capture.tsv").write_text(rows)
        self.assertEqual(self.evaluate()["status"], "Blocked")
        self.write_snapshot(self.post_dir, self.post, POST_TIME)
        rows = (self.post_dir / "capture.tsv").read_text().replace("argocds\t", "argocds\t2026-11-04T21:19:40Z\t2026-11-04T21:19:50Z\t1\n# bad\t")
        (self.post_dir / "capture.tsv").write_text(rows)
        self.assertEqual(self.evaluate()["status"], "Blocked")

    def test_cli_bad_setup_and_output_nonoverwrite(self):
        events_path = self.root / "events.json"
        events_path.write_text(json.dumps(self.events))
        output = self.root / "report.json"
        command = [sys.executable, str(ROOT / "lab/check-gitops-01-convergence.py"), "--pre", str(self.pre_dir), "--post", str(self.post_dir), "--contract", str(self.contract_path), "--digest", DIGEST, "--events", str(events_path), "--output", str(output)]
        success = subprocess.run(command, capture_output=True, text=True, check=False)
        self.assertEqual(success.returncode, 0, success.stderr)
        self.assertEqual(output.stat().st_mode & 0o777, 0o600)
        original = output.read_text()
        again = subprocess.run(command, capture_output=True, text=True, check=False)
        self.assertEqual(again.returncode, 1)
        self.assertEqual(output.read_text(), original)
        bad = subprocess.run(command[:-3] + [str(self.root / "missing-events.json"), "--output", str(self.root / "none.json")], capture_output=True, text=True, check=False)
        self.assertEqual(bad.returncode, 1)
        self.assertFalse((self.root / "none.json").exists())


if __name__ == "__main__":
    unittest.main()
