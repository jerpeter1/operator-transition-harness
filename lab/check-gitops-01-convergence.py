#!/usr/bin/env python3
"""Offline evaluator for a bounded GITOPS-01 transition observation."""
import argparse
import csv
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import sys


_HERE = Path(__file__).resolve().parent
_BASE_SPEC = importlib.util.spec_from_file_location("check_baseline", _HERE / "check-baseline.py")
_BASELINE = importlib.util.module_from_spec(_BASE_SPEC)
_BASE_SPEC.loader.exec_module(_BASELINE)
_SNO_SPEC = importlib.util.spec_from_file_location("qualify_sno", _HERE / "qualify-sno.py")
_SNO = importlib.util.module_from_spec(_SNO_SPEC)
_SNO_SPEC.loader.exec_module(_SNO)

MAX_CAPTURE_AGE_SECONDS = 600
EXPECTED_APPLICATION = ("operator-lab-http", "operator-lab-gitops")
EXPECTED_ARGOCD = ("operator-lab", "operator-lab-gitops")
EXPECTED_DEPLOYMENT = ("operator-lab-http", "operator-lab-app")


def _utc(value, name):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError(f"{name} must be an RFC3339 UTC timestamp ending in Z")
    parsed = dt.datetime.fromisoformat(value[:-1] + "+00:00")
    if parsed.utcoffset() != dt.timedelta(0):
        raise ValueError(f"{name} must be UTC")
    return parsed


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def _read_capture(directory, name, at_time, max_age=MAX_CAPTURE_AGE_SECONDS):
    manifest = directory / "capture.tsv"
    rows = {}
    try:
        with manifest.open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream, delimiter="\t")
            required = {"resource", "started_utc", "finished_utc", "exit_code"}
            if not reader.fieldnames or not required.issubset(reader.fieldnames):
                raise ValueError("capture manifest lacks required columns")
            for row in reader:
                resource = row.get("resource")
                if not isinstance(resource, str) or not resource:
                    raise ValueError("capture manifest has an empty resource name")
                if resource in rows:
                    raise ValueError(f"{resource}: duplicate capture receipt")
                rows[resource] = row
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValueError(f"{name}: missing or unreadable capture manifest") from exc
    row = rows.get(name)
    if not isinstance(row, dict):
        raise ValueError(f"{name}: missing capture receipt")
    if row.get("exit_code") != "0":
        raise ValueError(f"{name}: capture command did not exit 0")
    started = _utc(row.get("started_utc"), f"{name}.started_utc")
    finished = _utc(row.get("finished_utc"), f"{name}.finished_utc")
    if started > finished:
        raise ValueError(f"{name}: capture started after it finished")
    if finished > at_time:
        raise ValueError(f"{name}: capture finished after the observation time")
    age = (at_time - finished).total_seconds()
    if age > max_age:
        raise ValueError(f"{name}: capture is stale")
    try:
        value = json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{name}: missing, unreadable, or malformed JSON capture") from exc
    return _object(value, f"{name} capture")


def _condition_map(resource, label):
    status = _object(resource.get("status"), f"{label}.status")
    conditions = status.get("conditions")
    if not isinstance(conditions, list):
        raise ValueError(f"{label}.status.conditions must be an array")
    result = {}
    for condition in conditions:
        condition = _object(condition, f"{label} condition")
        kind = condition.get("type")
        state = condition.get("status")
        if not isinstance(kind, str) or not isinstance(state, str) or kind in result:
            raise ValueError(f"{label} conditions are malformed or duplicated")
        result[kind] = condition
    return result


def _identity(resource, expected, label):
    metadata = _object(resource.get("metadata"), f"{label}.metadata")
    actual = (metadata.get("name"), metadata.get("namespace"))
    if actual != expected:
        raise ValueError(f"{label} identity must be {expected[1]}/{expected[0]}")


def _select_exact(capture, expected, label):
    if not isinstance(capture, dict) or not isinstance(capture.get("items"), list):
        raise ValueError(f"{label} capture must contain an items array")
    matches = []
    for index, item in enumerate(capture["items"]):
        item = _object(item, f"{label} item {index}")
        metadata = _object(item.get("metadata"), f"{label} item {index}.metadata")
        if (metadata.get("name"), metadata.get("namespace")) == expected:
            matches.append(item)
    if len(matches) != 1:
        raise ValueError(f"{label} must contain exactly one {expected[1]}/{expected[0]}")
    return matches[0]


def _check_application(app, expected_revision, label):
    _identity(app, EXPECTED_APPLICATION, label)
    spec = _object(app.get("spec"), f"{label}.spec")
    source = _object(spec.get("source"), f"{label}.spec.source")
    if source.get("targetRevision") != expected_revision:
        raise ValueError(f"{label} target revision differs from the pinned fixture commit")
    status = _object(app.get("status"), f"{label}.status")
    sync = _object(status.get("sync"), f"{label}.status.sync")
    health = _object(status.get("health"), f"{label}.status.health")
    if sync.get("status") != "Synced" or sync.get("revision") != expected_revision:
        raise ValueError(f"{label} must be Synced at the pinned fixture revision")
    if health.get("status") != "Healthy":
        raise ValueError(f"{label} must be Healthy")
    return spec


def _check_argocd(argocd, label):
    _identity(argocd, EXPECTED_ARGOCD, label)
    spec = _object(argocd.get("spec"), f"{label}.spec")
    ha = _object(spec.get("ha"), f"{label}.spec.ha")
    if ha.get("enabled") is not False:
        raise ValueError(f"{label} spec.ha.enabled must be false")
    return spec


def _check_deployment(deployment, label):
    _identity(deployment, EXPECTED_DEPLOYMENT, label)
    metadata = _object(deployment.get("metadata"), f"{label}.metadata")
    spec = _object(deployment.get("spec"), f"{label}.spec")
    _object(spec.get("template"), f"{label}.spec.template")
    status = _object(deployment.get("status"), f"{label}.status")
    generation = metadata.get("generation")
    observed = status.get("observedGeneration")
    if type(generation) is not int or generation < 1 or type(observed) is not int or observed < generation:
        raise ValueError(f"{label} observedGeneration must cover metadata.generation")
    if any(status.get(field) != 1 for field in ("replicas", "readyReplicas", "updatedReplicas", "availableReplicas")) or spec.get("replicas") != 1:
        raise ValueError(f"{label} must have one desired, updated, available, and Ready replica")
    return spec


def _feature_gate_state(data, desired_version, label):
    spec = _object(data.get("spec"), f"{label}.spec")
    status = _object(data.get("status"), f"{label}.status")
    feature_set = spec.get("featureSet")
    entries = status.get("featureGates")
    if not isinstance(feature_set, str) or not isinstance(entries, list):
        raise ValueError(f"{label} feature gate configuration is malformed")
    matching = [entry for entry in entries if isinstance(entry, dict) and entry.get("version") == desired_version]
    if len(matching) != 1:
        raise ValueError(f"{label} must have exactly one versioned feature gate entry")
    entry = matching[0]
    enabled = entry.get("enabled")
    disabled = entry.get("disabled")
    if not isinstance(enabled, list) or not isinstance(disabled, list):
        raise ValueError(f"{label} versioned gates are malformed")
    if sum(isinstance(item, dict) and item.get("name") == "MutableTopology" for item in enabled) != 1:
        raise ValueError(f"{label} MutableTopology must be enabled exactly once")
    if any(isinstance(item, dict) and item.get("name") == "MutableTopology" for item in disabled):
        raise ValueError(f"{label} MutableTopology must not be disabled")
    return {"featureSet": feature_set, "entry": entry}


def _node_checks(nodes, at_time, label):
    if not isinstance(nodes, dict) or not isinstance(nodes.get("items"), list):
        raise ValueError(f"{label} nodes.items must be an array")
    items = nodes["items"]
    if len(items) != 3:
        raise ValueError(f"{label} requires exactly three nodes")
    names = []
    for index, node in enumerate(items):
        node = _object(node, f"{label} node {index}")
        metadata = _object(node.get("metadata"), f"{label} node metadata")
        name = metadata.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"{label} node name is missing")
        names.append(name)
        labels = _object(metadata.get("labels"), f"{label} node labels")
        if "node-role.kubernetes.io/control-plane" not in labels:
            raise ValueError(f"{label} node {name} lacks control-plane role")
        spec = _object(node.get("spec"), f"{label} node spec")
        if spec.get("unschedulable", False) is not False:
            raise ValueError(f"{label} node {name} is not schedulable")
        conditions = _condition_map(node, f"{label} node {name}")
        for kind in ("Ready", "MemoryPressure", "DiskPressure", "PIDPressure"):
            condition = conditions.get(kind)
            expected = "True" if kind == "Ready" else "False"
            if not isinstance(condition, dict) or condition.get("status") != expected:
                raise ValueError(f"{label} node {name} {kind} must be {expected}")
        heartbeat = _utc(conditions["Ready"].get("lastHeartbeatTime"), f"{label} node {name} Ready heartbeat")
        age = (at_time - heartbeat).total_seconds()
        if age < 0 or age > MAX_CAPTURE_AGE_SECONDS:
            raise ValueError(f"{label} node {name} Ready heartbeat is future or stale")
    if len(set(names)) != 3:
        raise ValueError(f"{label} node names must be distinct")
    return set(names)


def check_pinned_cco_completion(snapshot_dir, at_time):
    """Verify the completion conditions emitted by the pinned CCO source.

    `snapshot_dir` must contain fresh, successful Infrastructure and
    operator Config captures plus their capture.tsv receipts. This helper is
    reusable by a separate transition-segment report; it does not relax the
    full GITOPS-01 pre-state, intervention, timing, or HTTP requirements.
    """
    infrastructure = _read_capture(snapshot_dir, "infrastructure", at_time)
    spec = _object(infrastructure.get("spec"), "Infrastructure.spec")
    status = _object(infrastructure.get("status"), "Infrastructure.status")
    for label, fields in (("spec", spec), ("status", status)):
        for topology in ("controlPlaneTopology", "infrastructureTopology"):
            if fields.get(topology) != "HighlyAvailable":
                raise ValueError(f"Infrastructure {label}.{topology} must be HighlyAvailable")

    config_operator = _read_capture(snapshot_dir, "configoperator", at_time)
    metadata = _object(config_operator.get("metadata"), "config.operator.openshift.io/cluster.metadata")
    if (metadata.get("name"), metadata.get("namespace")) != ("cluster", None):
        raise ValueError("config.operator.openshift.io Config identity must be cluster-scoped cluster")
    conditions = _condition_map(config_operator, "config.operator.openshift.io/cluster")
    expected_conditions = (
        ("TopologyTransitionControllerUpgradeable", "True"),
        ("TopologyTransitionControllerProgressing", "False"),
    )
    for kind, expected_status in expected_conditions:
        condition = conditions.get(kind)
        if not isinstance(condition, dict) or condition.get("status") != expected_status:
            raise ValueError(f"config.operator.openshift.io/cluster {kind} must be {expected_status}")
        if condition.get("reason") != "TopologyTransitionComplete":
            raise ValueError(f"config.operator.openshift.io/cluster {kind} reason must be TopologyTransitionComplete")

    # The pinned API defines this Infrastructure condition, but the pinned CCO
    # completion path only initializes it to Unknown. Record what was observed
    # without making it a gate; CCO's emitted operator conditions are the gate.
    topology_status = status.get("topologyTransitionStatus")
    completion_observation = {"status": "Missing", "reason": None}
    if topology_status is not None:
        topology_status = _object(topology_status, "Infrastructure.status.topologyTransitionStatus")
        condition_list = topology_status.get("conditions")
        if not isinstance(condition_list, list):
            raise ValueError("Infrastructure topologyTransitionStatus.conditions must be an array")
        matches = [item for item in condition_list
                   if isinstance(item, dict) and item.get("type") == "TopologyTransitionCompleted"]
        if len(matches) > 1:
            raise ValueError("Infrastructure TopologyTransitionCompleted condition is duplicated")
        if matches:
            observed = matches[0]
            if not isinstance(observed.get("status"), str):
                raise ValueError("Infrastructure TopologyTransitionCompleted status must be a string")
            reason = observed.get("reason")
            if reason is not None and not isinstance(reason, str):
                raise ValueError("Infrastructure TopologyTransitionCompleted reason must be a string")
            completion_observation = {"status": observed["status"], "reason": reason}

    return {
        "verified": True,
        "controlPlaneTopology": {"spec": spec["controlPlaneTopology"], "status": status["controlPlaneTopology"]},
        "infrastructureTopology": {"spec": spec["infrastructureTopology"], "status": status["infrastructureTopology"]},
        "configOperatorConfig": {
            "TopologyTransitionControllerUpgradeable": {
                "status": conditions["TopologyTransitionControllerUpgradeable"]["status"],
                "reason": conditions["TopologyTransitionControllerUpgradeable"]["reason"],
            },
            "TopologyTransitionControllerProgressing": {
                "status": conditions["TopologyTransitionControllerProgressing"]["status"],
                "reason": conditions["TopologyTransitionControllerProgressing"]["reason"],
            },
        },
        "infrastructureCompletionCondition": completion_observation,
    }


def evaluate(pre_dir, post_dir, contract_path, digest, events):
    failures = []
    result = {
        "case": "GITOPS-01", "status": "Blocked", "converged": False,
        "outage_limit_seconds": None,
        "verdict_scope": "convergence-only",
        "scope": "Offline convergence evidence only. This is not an overall GITOPS-01 pass, live verdict, outage SLA, or runtime-capacity claim. Pod-level SCC/image and HTTP body-hash checks are separate.",
    }
    try:
        if not isinstance(digest, str) or not _BASELINE._DIGEST.fullmatch(digest):
            raise ValueError("digest must be sha256 followed by 64 lowercase hexadecimal characters")
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        _object(contract, "contract")
        if (contract.get("mode") != "exploratory" or contract.get("convergence_seconds") != 1800 or
                contract.get("convergence_clock_starts") != "confirmed topology CLI invocation" or
                contract.get("outage_limit_seconds") is not None):
            raise ValueError("contract does not match exploratory 1800-second convergence with no outage limit")
        revision = contract.get("expected_application_revision")
        if not isinstance(revision, str) or not revision:
            raise ValueError("contract must pin expected_application_revision")
        _object(events, "events")
        first_mutation = _utc(events.get("first_mutation_utc"), "first_mutation_utc")
        confirmed = _utc(events.get("confirmed_utc"), "confirmed_utc")
        converged = _utc(events.get("converged_utc"), "converged_utc")
        if type(events.get("confirmation_exit_code")) is not int or events["confirmation_exit_code"] != 0:
            raise ValueError("topology confirmation command did not exit 0")
        interventions = events.get("interventions")
        if not isinstance(interventions, list):
            raise ValueError("interventions must be an array")
        if interventions:
            raise ValueError("assisted interventions prevent an unassisted convergence verdict")
        if not first_mutation <= confirmed <= converged:
            raise ValueError("mutation, confirmation, and convergence clocks are not ordered")
        duration = (converged - confirmed).total_seconds()
        if duration > 1800:
            raise ValueError("convergence exceeded the 1800-second exploratory limit")

        pre_failures = _SNO.evaluate(pre_dir, digest, first_mutation, MAX_CAPTURE_AGE_SECONDS)
        if not pre_failures["snapshot_prerequisites_pass"]:
            failures.extend("pre: " + failure for failure in pre_failures["failures"])
        post_baseline = _BASELINE.evaluate(post_dir, digest, 3, converged, MAX_CAPTURE_AGE_SECONDS)
        failures.extend("post: " + failure for failure in post_baseline)
        cco_completion = check_pinned_cco_completion(post_dir, converged)

        pre_cv = _read_capture(pre_dir, "clusterversion", first_mutation)
        post_cv = _read_capture(post_dir, "clusterversion", converged)
        pre_infra = _read_capture(pre_dir, "infrastructure", first_mutation)
        post_infra = _read_capture(post_dir, "infrastructure", converged)
        pre_featuregates = _read_capture(pre_dir, "featuregates", first_mutation)
        post_featuregates = _read_capture(post_dir, "featuregates", converged)
        pre_network = _read_capture(pre_dir, "network", first_mutation)
        post_network = _read_capture(post_dir, "network", converged)
        pre_nodes = _read_capture(pre_dir, "nodes", first_mutation)
        post_nodes = _read_capture(post_dir, "nodes", converged)
        pre_app_capture = _read_capture(pre_dir, "applications", first_mutation)
        post_app_capture = _read_capture(post_dir, "applications", converged)
        pre_argocd_capture = _read_capture(pre_dir, "argocds", first_mutation)
        post_argocd_capture = _read_capture(post_dir, "argocds", converged)
        pre_deployment_capture = _read_capture(pre_dir, "deployments", first_mutation)
        post_deployment_capture = _read_capture(post_dir, "deployments", converged)
        pre_app = _select_exact(pre_app_capture, EXPECTED_APPLICATION, "pre Applications")
        post_app = _select_exact(post_app_capture, EXPECTED_APPLICATION, "post Applications")
        pre_argocd = _select_exact(pre_argocd_capture, EXPECTED_ARGOCD, "pre ArgoCDs")
        post_argocd = _select_exact(post_argocd_capture, EXPECTED_ARGOCD, "post ArgoCDs")
        pre_deployment = _select_exact(pre_deployment_capture, EXPECTED_DEPLOYMENT, "pre Deployments")
        post_deployment = _select_exact(post_deployment_capture, EXPECTED_DEPLOYMENT, "post Deployments")

        pre_cv_spec = _object(pre_cv.get("spec"), "pre ClusterVersion.spec")
        post_cv_spec = _object(post_cv.get("spec"), "post ClusterVersion.spec")
        cluster_id = pre_cv_spec.get("clusterID")
        if not isinstance(cluster_id, str) or not cluster_id.strip() or post_cv_spec.get("clusterID") != cluster_id:
            raise ValueError("ClusterVersion.spec.clusterID is missing or changed")
        pre_cv_status = _object(pre_cv.get("status"), "pre ClusterVersion.status")
        post_cv_status = _object(post_cv.get("status"), "post ClusterVersion.status")
        pre_history = pre_cv_status.get("history")
        post_history = post_cv_status.get("history")
        if not isinstance(pre_history, list) or not pre_history or pre_history != post_history:
            raise ValueError("post ClusterVersion history must match the completed pre-transition history")
        for cv, status in ((pre_cv, pre_cv_status), (post_cv, post_cv_status)):
            desired = _object(status.get("desired"), "ClusterVersion.status.desired")
            version = desired.get("version")
            if not isinstance(version, str) or not version:
                raise ValueError("ClusterVersion desired version is missing")
            history = status["history"][0]
            if not isinstance(history, dict) or history.get("state") != "Completed" or history.get("version") != version or not isinstance(history.get("image"), str) or not history["image"].endswith("@" + digest):
                raise ValueError("ClusterVersion must retain the same completed pinned release history")
        desired_version = pre_cv_status["desired"]["version"]
        if post_cv_status["desired"].get("version") != desired_version:
            raise ValueError("ClusterVersion desired version changed")

        pre_infra_spec = _object(pre_infra.get("spec"), "pre Infrastructure.spec")
        post_infra_spec = _object(post_infra.get("spec"), "post Infrastructure.spec")
        for spec in (pre_infra_spec, post_infra_spec):
            platform = _object(spec.get("platformSpec"), "Infrastructure.spec.platformSpec")
            if platform.get("type") != "None":
                raise ValueError("platform must remain None")
        pre_infra_status = _object(pre_infra.get("status"), "pre Infrastructure.status")
        post_infra_status = _object(post_infra.get("status"), "post Infrastructure.status")
        if pre_infra_status.get("infrastructureName") != post_infra_status.get("infrastructureName"):
            raise ValueError("Infrastructure identity changed")
        for topology in ("controlPlaneTopology", "infrastructureTopology"):
            if pre_infra_status.get(topology) != "SingleReplica":
                raise ValueError(f"pre {topology} must be SingleReplica")
            if post_infra_spec.get(topology) != "HighlyAvailable" or post_infra_status.get(topology) != "HighlyAvailable":
                raise ValueError(f"post {topology} spec and status must be HighlyAvailable")

        pre_gate = _feature_gate_state(pre_featuregates, desired_version, "pre FeatureGate")
        post_gate = _feature_gate_state(post_featuregates, desired_version, "post FeatureGate")
        if pre_gate != post_gate:
            raise ValueError("featureSet or versioned MutableTopology gate changed")
        for network, label in ((pre_network, "pre Network"), (post_network, "post Network")):
            spec = _object(network.get("spec"), f"{label}.spec")
            status = _object(network.get("status"), f"{label}.status")
            if spec.get("networkType") != "OVNKubernetes" or status.get("networkType") != "OVNKubernetes":
                raise ValueError(f"{label} must remain OVNKubernetes")
        network_identity = lambda value: (value["spec"]["networkType"], value["status"]["networkType"])
        if network_identity(pre_network) != network_identity(post_network):
            raise ValueError("network type changed across transition")

        pre_node_items = _object(pre_nodes, "pre Nodes").get("items")
        if not isinstance(pre_node_items, list) or len(pre_node_items) != 1:
            raise ValueError("pre SNO snapshot must contain exactly one node")
        pre_node_metadata = _object(pre_node_items[0], "pre SNO node").get("metadata")
        pre_sno_name = _object(pre_node_metadata, "pre SNO node metadata").get("name")
        if not isinstance(pre_sno_name, str) or not pre_sno_name:
            raise ValueError("pre SNO node identity is missing")
        post_node_names = _node_checks(post_nodes, converged, "post")
        if pre_sno_name not in post_node_names:
            raise ValueError("the original SNO control-plane node is missing from the post-transition node set")
        pre_app_spec = _check_application(pre_app, revision, "pre Application")
        post_app_spec = _check_application(post_app, revision, "post Application")
        if pre_app_spec != post_app_spec:
            raise ValueError("Application.spec changed across the transition")
        pre_argocd_spec = _check_argocd(pre_argocd, "pre ArgoCD")
        post_argocd_spec = _check_argocd(post_argocd, "post ArgoCD")
        if pre_argocd_spec != post_argocd_spec:
            raise ValueError("ArgoCD.spec changed across the transition")
        pre_deployment_spec = _check_deployment(pre_deployment, "pre fixture Deployment")
        post_deployment_spec = _check_deployment(post_deployment, "post fixture Deployment")
        if pre_deployment_spec.get("template") != post_deployment_spec.get("template"):
            raise ValueError("fixture Deployment pod template changed across the transition")
        result.update({
            "cluster_id": cluster_id,
            "application_revision": revision,
            "confirmation_utc": events["confirmed_utc"],
            "first_mutation_utc": events["first_mutation_utc"],
            "converged_utc": events["converged_utc"],
            "convergence_seconds": duration,
            "runtime_capacity_qualified": False,
            "outage_sla_claimed": False,
            "security_and_http_content_validated": False,
            "pinned_cco_completion": cco_completion,
        })
    except (OSError, UnicodeError, csv.Error, json.JSONDecodeError, ValueError, TypeError, KeyError, OverflowError) as exc:
        failures.append(str(exc) or "malformed or incomplete observation")
    result["blockers"] = failures
    if not failures:
        result["status"] = "Converged"
        result["converged"] = True
    return result


def _write_new(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pre", type=Path, required=True)
    parser.add_argument("--post", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--digest", required=True)
    parser.add_argument("--events", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        events = json.loads(args.events.read_text(encoding="utf-8"))
        report = evaluate(args.pre, args.post, args.contract, args.digest, events)
        _write_new(args.output, report)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        parser.exit(1, f"Cannot write new convergence report: {exc}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["converged"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
