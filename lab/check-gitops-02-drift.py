#!/usr/bin/env python3
"""Evaluate offline evidence for the exploratory GITOPS-02 drift case.

Input JSON contains `pre`, `drift`, `restored`, and `events` objects. The three
phases contain Deployment captures; `pre` and `restored` also contain
Application captures. Each phase includes its UTC capture timestamp. `events`
contains the exact one-field drift patch receipt and an empty interventions list.
See docs/gitops-02-drift-evaluator.md for the full input schema.
"""
import argparse
import copy
import datetime as dt
import json
import os
from pathlib import Path


def _utc(value, label):
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError(f"{label} must be an RFC3339 UTC timestamp ending in Z")
    parsed = dt.datetime.fromisoformat(value[:-1] + "+00:00")
    if parsed.utcoffset() != dt.timedelta(0):
        raise ValueError(f"{label} must be UTC")
    return parsed


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def _condition_map(resource, label):
    status = _object(resource.get("status"), f"{label}.status")
    conditions = status.get("conditions")
    if not isinstance(conditions, list):
        raise ValueError(f"{label}.status.conditions must be an array")
    result = {}
    for condition in conditions:
        condition = _object(condition, f"{label} condition")
        kind, state = condition.get("type"), condition.get("status")
        if not isinstance(kind, str) or not isinstance(state, str) or kind in result:
            raise ValueError(f"{label} conditions are malformed or duplicated")
        result[kind] = condition
    return result


def _identity(resource, expected, label):
    metadata = _object(resource.get("metadata"), f"{label}.metadata")
    actual = (metadata.get("name"), metadata.get("namespace"))
    if actual != (expected.get("name"), expected.get("namespace")):
        raise ValueError(f"{label} identity differs from the pinned contract")
    uid = metadata.get("uid")
    generation = metadata.get("generation")
    if not isinstance(uid, str) or not uid:
        raise ValueError(f"{label} metadata.uid is missing")
    if type(generation) is not int or generation < 1:
        raise ValueError(f"{label} metadata.generation must be a positive integer")
    return uid, generation


def _contains_expected(actual, expected, label):
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            raise ValueError(f"{label} must be an object")
        for key, value in expected.items():
            if key not in actual:
                raise ValueError(f"{label}.{key} is missing from the pinned Deployment spec")
            _contains_expected(actual[key], value, f"{label}.{key}")
    elif isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            raise ValueError(f"{label} differs from the pinned Deployment spec")
        for index, value in enumerate(expected):
            _contains_expected(actual[index], value, f"{label}[{index}]")
    elif actual != expected:
        raise ValueError(f"{label} differs from the pinned Deployment spec")


def _deployment_spec(deployment, expected, label):
    spec = _object(deployment.get("spec"), f"{label}.spec")
    _contains_expected(spec, expected, f"{label}.spec")
    return spec


def _healthy_deployment(deployment, expected, label):
    _, generation = _identity(deployment, expected, label)
    spec = _object(deployment.get("spec"), f"{label}.spec")
    status = _object(deployment.get("status"), f"{label}.status")
    observed = status.get("observedGeneration")
    if type(observed) is not int or observed < generation:
        raise ValueError(f"{label} status.observedGeneration must cover metadata.generation")
    if spec.get("replicas") != 1:
        raise ValueError(f"{label} desired replicas must be 1")
    for field in ("replicas", "readyReplicas", "updatedReplicas", "availableReplicas"):
        if status.get(field) != 1:
            raise ValueError(f"{label} status.{field} must be 1")


def _check_application(application, contract, label):
    expected_identity = contract["expected_application"]
    metadata = _object(application.get("metadata"), f"{label}.metadata")
    if (metadata.get("name"), metadata.get("namespace")) != (expected_identity["name"], expected_identity["namespace"]):
        raise ValueError(f"{label} identity differs from the pinned contract")
    spec = _object(application.get("spec"), f"{label}.spec")
    if spec != contract["expected_application_spec"]:
        raise ValueError(f"{label}.spec differs from the pinned Application contract")
    if spec["source"].get("targetRevision") != contract["expected_application_revision"]:
        raise ValueError(f"{label} source revision differs from the pinned commit")
    status = _object(application.get("status"), f"{label}.status")
    sync = _object(status.get("sync"), f"{label}.status.sync")
    health = _object(status.get("health"), f"{label}.status.health")
    revision = contract["expected_application_revision"]
    if sync.get("status") != "Synced" or sync.get("revision") != revision:
        raise ValueError(f"{label} must be Synced at the pinned revision")
    if health.get("status") != "Healthy":
        raise ValueError(f"{label} must be Healthy")
    return spec


def _check_patch_receipt(receipt, contract):
    receipt = _object(receipt, "events.drift_patch_receipt")
    if receipt.get("resource") != contract.get("expected_patch_resource"):
        raise ValueError("drift patch receipt target differs from the pinned Deployment")
    if type(receipt.get("exit_code")) is not int or receipt["exit_code"] != 0:
        raise ValueError("drift patch command must have exited 0")
    patch = receipt.get("patch")
    if patch != {"spec": {"replicas": 2}}:
        raise ValueError("drift patch must change only spec.replicas to 2")
    started = _utc(receipt.get("started_utc"), "drift_patch_receipt.started_utc")
    finished = _utc(receipt.get("finished_utc"), "drift_patch_receipt.finished_utc")
    if started > finished:
        raise ValueError("drift patch started after it finished")
    uid = receipt.get("uid")
    if not isinstance(uid, str) or not uid:
        raise ValueError("drift patch receipt UID is missing")
    return uid, started, finished


def _check_automated_sync(application, contract, drift_observed):
    status = _object(application.get("status"), "post Application.status")
    operation_state = _object(status.get("operationState"), "post Application.status.operationState")
    if operation_state.get("phase") != "Succeeded":
        raise ValueError("post Application operationState.phase must be Succeeded")
    operation = _object(operation_state.get("operation"), "post Application operationState.operation")
    initiated = _object(operation.get("initiatedBy"), "post Application operation initiatedBy")
    if initiated.get("automated") is not True:
        raise ValueError("post Application sync must be initiated automatically")
    sync = _object(operation.get("sync"), "post Application operation sync")
    if sync.get("revision") != contract["expected_application_revision"]:
        raise ValueError("post Application operation revision differs from the pinned commit")
    started = _utc(operation_state.get("startedAt"), "post Application operationState.startedAt")
    finished = _utc(operation_state.get("finishedAt"), "post Application operationState.finishedAt")
    if started <= drift_observed:
        raise ValueError("post Application sync must start after the drift was observed")
    if started > finished:
        raise ValueError("post Application sync started after it finished")

    sync_result = _object(operation_state.get("syncResult"), "post Application operationState.syncResult")
    resources = sync_result.get("resources")
    if not isinstance(resources, list):
        raise ValueError("post Application syncResult.resources must be an array")
    expected = contract["expected_deployment"]
    matches = [resource for resource in resources
               if isinstance(resource, dict)
               and resource.get("group") == "apps"
               and resource.get("kind") == "Deployment"
               and resource.get("namespace") == expected["namespace"]
               and resource.get("name") == expected["name"]]
    if len(matches) != 1 or matches[0].get("status") != "Synced":
        raise ValueError("successful automated sync must contain one Synced trace for the fixture Deployment")
    return started, finished


def evaluate(evidence, contract):
    result = {
        "case": "GITOPS-02",
        "status": "Blocked",
        "outcome": None,
        "deadline_verdict": "Not graded",
        "deadline_pass_claimed": False,
        "availability_verdict": "Not evaluated",
        "outage_sla_claimed": False,
        "scope": "Offline evidence of one controlled replica drift and automatic reconciliation only; no deadline, outage SLA, topology, or overall GITOPS-01 verdict.",
        "blockers": [],
    }
    try:
        evidence = _object(evidence, "evidence")
        contract = _object(contract, "contract")
        if contract.get("case") != "GITOPS-02" or contract.get("mode") != "exploratory":
            raise ValueError("contract must identify exploratory GITOPS-02")
        if contract.get("deadline_seconds") is not None or contract.get("deadline_verdict") != "not graded":
            raise ValueError("GITOPS-02 contract must leave its deadline ungraded")

        pre = _object(evidence.get("pre"), "pre")
        drift = _object(evidence.get("drift"), "drift")
        restored = _object(evidence.get("restored"), "restored")
        events = _object(evidence.get("events"), "events")
        interventions = events.get("interventions")
        if not isinstance(interventions, list):
            raise ValueError("events.interventions must be an array")
        if interventions:
            raise ValueError("interventions prevent an automatic-reconciliation observation")

        pre_at = _utc(pre.get("captured_utc"), "pre.captured_utc")
        drift_at = _utc(drift.get("captured_utc"), "drift.captured_utc")
        restored_at = _utc(restored.get("deployment_captured_utc"), "restored.deployment_captured_utc")
        post_app_at = _utc(restored.get("application_captured_utc"), "restored.application_captured_utc")

        receipt_uid, patch_started, patch_finished = _check_patch_receipt(events.get("drift_patch_receipt"), contract)
        if not pre_at <= patch_started <= patch_finished <= drift_at:
            raise ValueError("pre capture, patch receipt, and observed drift timestamps are not ordered")

        deployment_expected = contract["expected_deployment"]
        expected_spec = _object(contract.get("expected_deployment_spec"), "contract.expected_deployment_spec")
        expected_revision = contract.get("expected_application_revision")
        if not isinstance(expected_revision, str) or not expected_revision:
            raise ValueError("contract must pin expected_application_revision")

        pre_deployment = _object(pre.get("deployment"), "pre.deployment")
        drift_deployment = _object(drift.get("deployment"), "drift.deployment")
        restored_deployment = _object(restored.get("deployment"), "restored.deployment")
        pre_uid, pre_generation = _identity(pre_deployment, deployment_expected, "pre Deployment")
        drift_uid, drift_generation = _identity(drift_deployment, deployment_expected, "drift Deployment")
        restored_uid, restored_generation = _identity(restored_deployment, deployment_expected, "restored Deployment")
        if len({pre_uid, drift_uid, restored_uid, receipt_uid}) != 1:
            raise ValueError("Deployment UID differs across captures and drift patch receipt")
        if not pre_generation < drift_generation < restored_generation:
            raise ValueError("Deployment generation must increase from pre-drift through restoration")
        pre_spec = _deployment_spec(pre_deployment, expected_spec, "pre Deployment")
        drift_spec = copy.deepcopy(expected_spec)
        drift_spec["replicas"] = 2
        observed_drift_spec = _deployment_spec(drift_deployment, drift_spec, "drift Deployment")
        restored_spec = _deployment_spec(restored_deployment, expected_spec, "restored Deployment")
        normalized_specs = []
        for current_spec in (pre_spec, observed_drift_spec, restored_spec):
            normalized = copy.deepcopy(current_spec)
            normalized.pop("replicas", None)
            normalized_specs.append(normalized)
        if normalized_specs[0] != normalized_specs[1] or normalized_specs[0] != normalized_specs[2]:
            raise ValueError("Deployment spec changed outside the authorized replica count")
        _healthy_deployment(pre_deployment, deployment_expected, "pre Deployment")
        _healthy_deployment(restored_deployment, deployment_expected, "restored Deployment")

        pre_application = _object(pre.get("application"), "pre.application")
        post_application = _object(restored.get("application"), "restored.application")
        pre_app_spec = _check_application(pre_application, contract, "pre Application")
        post_app_spec = _check_application(post_application, contract, "post Application")
        if pre_app_spec != post_app_spec:
            raise ValueError("Application.spec changed across the drift observation")

        operation_started, operation_finished = _check_automated_sync(post_application, contract, drift_at)
        if not drift_at < operation_started <= operation_finished <= restored_at <= post_app_at:
            raise ValueError("drift, automated sync, restored Deployment, and post Application timestamps are not ordered")

        elapsed = (restored_at - drift_at).total_seconds()
        result.update({
            "status": "Observed",
            "outcome": "AutomatedDriftRestored",
            "application_revision": expected_revision,
            "deployment_uid": pre_uid,
            "drift_observed_utc": drift_at.isoformat().replace("+00:00", "Z"),
            "automated_sync_started_utc": operation_started.isoformat().replace("+00:00", "Z"),
            "automated_sync_finished_utc": operation_finished.isoformat().replace("+00:00", "Z"),
            "restored_utc": restored_at.isoformat().replace("+00:00", "Z"),
            "restoration_elapsed_seconds": elapsed,
        })
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError) as exc:
        result["blockers"].append(str(exc) or "malformed or incomplete evidence")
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
    parser.add_argument("--evidence", type=Path, required=True, help="private JSON evidence document")
    parser.add_argument("--contract", type=Path, default=Path(__file__).with_name("gitops-02-contract.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        evidence = json.loads(args.evidence.read_text(encoding="utf-8"))
        contract = json.loads(args.contract.read_text(encoding="utf-8"))
        report = evaluate(evidence, contract)
        _write_new(args.output, report)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        parser.exit(1, f"Cannot write new GITOPS-02 report: {exc}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "Observed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
