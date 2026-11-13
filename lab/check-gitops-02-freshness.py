#!/usr/bin/env python3
"""Reassess GITOPS-02 restoration with versioned, hashed causal-freshness evidence.

This evaluator consumes an immutable v1 evidence/result pair plus a fresh
read-only restoration capture and bounded audit corroboration. It never changes
the original result or performs cluster operations.
"""
import argparse
import base64
import copy
import datetime as dt
import hashlib
import json
import os
import re
from urllib.parse import urlsplit
from pathlib import Path


PROTOCOL = "gitops-02-causal-freshness-v2"
MAX_BUNDLE_BYTES = 64 * 1024 * 1024
ARTIFACT_LIMITS = {
    "original_evidence": 16 * 1024 * 1024,
    "original_result": 2 * 1024 * 1024,
    "restoration_capture": 16 * 1024 * 1024,
    "audit_capture": 8 * 1024 * 1024,
}


def _utc(value, label, *, allow_zero_offset=False):
    if not isinstance(value, str):
        raise ValueError(f"{label} must be an RFC3339 UTC timestamp")
    if value.endswith("Z"):
        parsed = dt.datetime.fromisoformat(value[:-1] + "+00:00")
    elif allow_zero_offset and value.endswith("+00:00"):
        parsed = dt.datetime.fromisoformat(value)
    else:
        raise ValueError(f"{label} must be an RFC3339 UTC timestamp ending in Z")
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


def _check_automated_sync(application, contract, drift_observed, *, allow_same_second=False,
                          previous_operation_finished=None, patch_finished=None,
                          restored_capture_at=None):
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
    started_raw = operation_state.get("startedAt")
    finished_raw = operation_state.get("finishedAt")
    started = _utc(started_raw, "post Application operationState.startedAt")
    finished = _utc(finished_raw, "post Application operationState.finishedAt")
    same_second_precision = isinstance(started_raw, str) and re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", started_raw) is not None
    same_second_bucket = (same_second_precision
                          and started.replace(microsecond=0) == drift_observed.replace(microsecond=0))
    if started <= drift_observed and not (allow_same_second and same_second_bucket):
        if allow_same_second:
            raise ValueError("post Application sync must start after drift, except for its same-second timestamp bucket")
        raise ValueError("post Application sync must start after the drift was observed")
    if previous_operation_finished is not None and started <= previous_operation_finished:
        raise ValueError("post Application sync is not distinct from the pre-existing operation")
    if started > finished:
        raise ValueError("post Application sync started after it finished")
    if patch_finished is not None and finished <= patch_finished:
        raise ValueError("post Application operation must finish strictly after the drift patch")
    if restored_capture_at is not None and finished > restored_capture_at:
        raise ValueError("post Application operation finished after the restoration capture")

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


def _previous_operation_finished(application, patch_started):
    status = _object(application.get("status"), "pre Application.status")
    state = _object(status.get("operationState"), "pre Application.status.operationState")
    if state.get("phase") != "Succeeded":
        raise ValueError("pre-existing Application operation must already be Succeeded")
    started = _utc(state.get("startedAt"), "pre Application operationState.startedAt")
    finished = _utc(state.get("finishedAt"), "pre Application operationState.finishedAt")
    if started > finished or finished >= patch_started:
        raise ValueError("pre-existing Application operation is not wholly before the drift patch")
    return finished


def _validate_audit_capture(audit_capture, *, patch_finished, operation_started,
                            operation_finished, operation_finished_raw, deployment_capture_at,
                            application_capture_at):
    audit_capture = _object(audit_capture, "audit_capture")
    window = audit_capture.get("window_utc")
    if not isinstance(window, list) or len(window) != 2:
        raise ValueError("audit_capture.window_utc must contain start and end timestamps")
    window_start = _utc(window[0], "audit_capture.window_utc[0]")
    window_end = _utc(window[1], "audit_capture.window_utc[1]")
    if window_start > window_end:
        raise ValueError("audit capture window is reversed")
    guests = _object(audit_capture.get("guests"), "audit_capture.guests")
    if set(guests) != {"0", "1", "2"}:
        raise ValueError("audit capture must cover exactly the three verified guests")
    records = []
    for index in ("0", "1", "2"):
        guest = _object(guests[index], f"audit_capture.guests.{index}")
        if guest.get("coverage_complete_for_window") is not True:
            raise ValueError(f"audit capture coverage is incomplete on guest {index}")
        events = guest.get("events")
        if not isinstance(events, list):
            raise ValueError(f"audit_capture.guests.{index}.events must be an array")
        for item in events:
            item = _object(item, "audit event envelope")
            records.append(_object(item.get("audit_record"), "audit event record"))
    if len(records) != 1:
        raise ValueError("audit window must contain exactly one matching Deployment write event")
    record = records[0]
    if record.get("verb") != "patch":
        raise ValueError("audit event must be a Deployment patch")
    if record.get("stage") != "ResponseComplete":
        raise ValueError("audit event must be a completed response")
    if record.get("responseStatus", {}).get("code") != 200:
        raise ValueError("audit event response status must be 200")
    if record.get("auditID") in (None, ""):
        raise ValueError("audit event auditID is missing")
    user = _object(record.get("user"), "audit event user")
    expected_actor = "system:serviceaccount:operator-lab-gitops:operator-lab-argocd-application-controller"
    if user.get("username") != expected_actor:
        raise ValueError("audit event actor is not the authenticated Argo CD application controller")
    if not isinstance(record.get("userAgent"), str) or not record["userAgent"].startswith("argocd-application-controller/"):
        raise ValueError("audit event userAgent is not the Argo CD application controller")
    target = _object(record.get("objectRef"), "audit event objectRef")
    expected_target = {"apiGroup": "apps", "apiVersion": "v1", "resource": "deployments",
                       "namespace": "operator-lab-app", "name": "operator-lab-http"}
    if any(target.get(key) != value for key, value in expected_target.items()):
        raise ValueError("audit event target differs from the pinned fixture Deployment")
    uri = record.get("requestURI")
    expected_path = "/apis/apps/v1/namespaces/operator-lab-app/deployments/operator-lab-http"
    if not isinstance(uri, str) or urlsplit(uri).path != expected_path:
        raise ValueError("audit event requestURI differs from the pinned fixture Deployment")
    received_raw = record.get("requestReceivedTimestamp")
    stage_raw = record.get("stageTimestamp")
    received = _utc(received_raw, "audit event requestReceivedTimestamp")
    staged = _utc(stage_raw, "audit event stageTimestamp")
    if not (window_start <= received <= window_end and window_start <= staged <= window_end):
        raise ValueError("audit event timestamps fall outside the fully covered capture window")
    if received < patch_finished or staged < received:
        raise ValueError("audit event is not ordered after the successful drift patch")
    if received < operation_started:
        raise ValueError("audit event precedes the post-drift automated operation")
    # Kubernetes metav1.Time JSON uses time.RFC3339, so second-only values
    # represent a one-second bucket rather than an exact subsecond instant.
    operation_upper = operation_finished.replace(microsecond=0) + dt.timedelta(seconds=1) \
        if isinstance(operation_finished_raw, str) and re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", operation_finished_raw) else operation_finished
    if not (operation_started <= received < operation_upper and staged < operation_upper):
        raise ValueError("audit event is outside the post-operation second-precision interval")
    if staged >= deployment_capture_at or staged >= application_capture_at:
        raise ValueError("audit event must precede the full restoration capture")
    return {
        "audit_id": record["auditID"], "actor": expected_actor,
        "user_agent": record["userAgent"], "verb": record["verb"],
        "request_uri": uri, "object_ref": target,
        "request_received_utc": received_raw,
        "stage_timestamp_utc": stage_raw,
        "stage": record["stage"], "response_code": 200,
        "request_object_logged": "requestObject" in record,
        "response_object_logged": "responseObject" in record,
        "uid_resource_version_logged": bool(target.get("uid") or target.get("resourceVersion")),
        "audit_window_utc": window,
        "guest_coverage_complete": True,
        "seconds_precision_interval": {
            "start_utc": operation_started.isoformat().replace("+00:00", "Z"),
            "end_exclusive_utc": operation_upper.isoformat().replace("+00:00", "Z"),
        },
        "limitations": [
            "Audit requestObject and responseObject were not logged.",
            "The audit objectRef lacks Deployment UID and resourceVersion.",
            "The bounded audit window does not prove exhaustive writer attribution outside its coverage.",
        ],
    }


def _evaluate_core(evidence, contract, *, allow_same_second=False,
                   allow_capture_zero_offset=False, patch_finished=None,
                   previous_operation_finished=None):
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
        restored_at = _utc(restored.get("deployment_captured_utc"), "restored.deployment_captured_utc",
                           allow_zero_offset=(allow_same_second or allow_capture_zero_offset))
        post_app_at = _utc(restored.get("application_captured_utc"), "restored.application_captured_utc",
                           allow_zero_offset=(allow_same_second or allow_capture_zero_offset))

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
        if (drift_generation != pre_generation + 1
                or restored_generation != drift_generation + 1):
            raise ValueError("one authorized drift and one automatic restoration require consecutive Deployment generations")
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
        pre_app_uid = _object(pre_application.get("metadata"), "pre Application.metadata").get("uid")
        post_app_uid = _object(post_application.get("metadata"), "restored Application.metadata").get("uid")
        if not isinstance(pre_app_uid, str) or not pre_app_uid or post_app_uid != pre_app_uid:
            raise ValueError("Application UID must remain the same nonempty identity across operation evidence")
        pre_app_spec = _check_application(pre_application, contract, "pre Application")
        post_app_spec = _check_application(post_application, contract, "post Application")
        if pre_app_spec != post_app_spec:
            raise ValueError("Application.spec changed across the drift observation")

        operation_started, operation_finished = _check_automated_sync(
            post_application, contract, drift_at,
            allow_same_second=allow_same_second,
            previous_operation_finished=previous_operation_finished,
            patch_finished=patch_finished,
            restored_capture_at=restored_at if allow_same_second else None)
        if allow_same_second:
            if not operation_started <= operation_finished <= restored_at <= post_app_at:
                raise ValueError("automated sync, restored Deployment, and post Application timestamps are not ordered")
        elif not drift_at < operation_started <= operation_finished <= restored_at <= post_app_at:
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


def _decode_artifact(artifacts, name):
    item = _object(artifacts.get(name), f"artifacts.{name}")
    if set(item) != {"base64", "sha256"}:
        raise ValueError(f"artifacts.{name} must contain only base64 and sha256")
    encoded, expected = item["base64"], item["sha256"]
    if not isinstance(encoded, str) or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError(f"artifacts.{name} base64 or sha256 is malformed")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise ValueError(f"artifacts.{name} base64 is invalid") from exc
    if len(raw) > ARTIFACT_LIMITS[name]:
        raise ValueError(f"artifacts.{name} exceeds its decoded byte limit")
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected:
        raise ValueError(f"artifacts.{name} sha256 mismatch")
    try:
        value = json.loads(raw)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"artifacts.{name} does not decode to JSON") from exc
    return raw, _object(value, f"artifacts.{name} decoded JSON"), actual


def _canonical_sha256(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _check_original_timeout_observation(original_evidence, restoration, contract,
                                        patch_started, operation_started, operation_finished):
    if "restored" in original_evidence:
        raise ValueError("original collector evidence must remain unchanged without a restored phase")
    if original_evidence.get("observation_timeout_seconds") != 600:
        raise ValueError("original collector evidence must preserve its 600-second timeout")
    observations = original_evidence.get("observations")
    if not isinstance(observations, list):
        raise ValueError("original collector observations are missing")
    if not operation_started < patch_started:
        raise ValueError("whole-second automated operation timestamp does not precede the fractional patch start")
    deployment_generation = restoration["deployment"]["metadata"]["generation"]
    revision = contract["expected_application_revision"]
    for observation in observations:
        if not isinstance(observation, dict):
            continue
        op = observation.get("operation_state")
        if not isinstance(op, dict):
            continue
        initiated = op.get("operation", {}).get("initiatedBy", {})
        sync = observation.get("sync", {})
        health = observation.get("health", {})
        if (observation.get("replicas") == 1
                and observation.get("generation") == deployment_generation
                and sync.get("status") == "Synced" and sync.get("revision") == revision
                and health.get("status") == "Healthy"
                and op.get("phase") == "Succeeded"
                and op.get("startedAt") == restoration["application"]["status"]["operationState"]["startedAt"]
                and op.get("finishedAt") == restoration["application"]["status"]["operationState"]["finishedAt"]
                and initiated.get("automated") is True):
            observed = _utc(observation.get("observed_utc"), "original observation.observed_utc")
            if observed >= operation_finished:
                return
    raise ValueError("original 600-second observations do not contain the restored generation and same successful automated operation")


def evaluate(bundle, contract, *, evidence_sha256=None):
    result = {
        "case": "GITOPS-02",
        "protocol": PROTOCOL,
        "status": "Blocked",
        "outcome": None,
        "blockers": [],
        "deadline_verdict": "Not graded",
        "deadline_pass_claimed": False,
        "availability_verdict": "Not evaluated",
        "outage_sla_claimed": False,
        "evidence_sha256": None,
        "evaluator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "original_evidence_sha256": None,
        "original_result_sha256": None,
        "limitations": [
            "This separate v2 reassessment does not alter the original v1 Blocked result.",
            "The authenticated audit event has no requestObject or responseObject, Deployment UID, or resourceVersion.",
            "Bounded file-tail coverage does not prove exhaustive audit-policy coverage within or outside the window; an administrative write is absent from this audit record set.",
            "The audit event does not identify the exact generation-3 writer.",
            "Restoration timing is reported only as an observation upper bound, not an exact restore duration.",
            "No deadline, outage SLA, topology, or overall GITOPS-01 verdict is claimed.",
        ],
    }
    try:
        bundle = _object(bundle, "bundle")
        result["evidence_sha256"] = evidence_sha256 or _canonical_sha256(bundle)
        if bundle.get("protocol") != PROTOCOL:
            raise ValueError(f"bundle protocol must be {PROTOCOL}")
        artifacts = _object(bundle.get("artifacts"), "bundle.artifacts")
        names = ("original_evidence", "original_result", "restoration_capture", "audit_capture")
        if set(artifacts) != set(names):
            raise ValueError("bundle must contain exactly the four declared artifacts")
        decoded = {name: _decode_artifact(artifacts, name) for name in names}
        original_evidence = decoded["original_evidence"][1]
        original_result = decoded["original_result"][1]
        restoration = decoded["restoration_capture"][1]
        audit_capture = decoded["audit_capture"][1]
        artifact_hashes = {name: decoded[name][2] for name in names}
        result.update({
            "original_evidence_sha256": artifact_hashes["original_evidence"],
            "original_result_sha256": artifact_hashes["original_result"],
            "restoration_capture_sha256": artifact_hashes["restoration_capture"],
            "audit_capture_sha256": artifact_hashes["audit_capture"],
        })

        if contract.get("case") != "GITOPS-02" or contract.get("mode") != "exploratory":
            raise ValueError("contract must identify exploratory GITOPS-02")
        if contract.get("deadline_seconds") is not None or contract.get("deadline_verdict") != "not graded":
            raise ValueError("GITOPS-02 contract must leave its deadline ungraded")
        if original_result.get("case") != "GITOPS-02" or original_result.get("status") != "Blocked":
            raise ValueError("original v1 result must remain Blocked")

        # Reapply the unchanged v1 gates to the original bytes. This collector
        # timed out without writing a restored phase; preserve that result.
        strict_original = _evaluate_core(original_evidence, contract)
        v1_precision_blocker = "post Application sync must start after the drift was observed"
        if strict_original["status"] != "Blocked":
            raise ValueError("original evidence does not reproduce the archived v1 Blocked status")
        if strict_original["blockers"] != ["restored must be an object"]:
            raise ValueError("original v1 evidence must preserve its missing-restoration Blocked reason")
        if original_result.get("blockers") != ["restored must be an object"]:
            raise ValueError("archived v1 result does not preserve the original missing-restoration blocker")
        if "evidence_sha256" in original_result and original_result["evidence_sha256"] != artifact_hashes["original_evidence"]:
            raise ValueError("archived v1 result evidence hash differs from original evidence artifact")

        if not {"deployment", "application", "deployment_captured_utc", "application_captured_utc"} <= set(restoration):
            raise ValueError("restoration_capture is missing a full Deployment/Application read-only capture")
        reassessment_evidence = {
            "pre": original_evidence["pre"],
            "drift": original_evidence["drift"],
            "events": original_evidence["events"],
            "restored": restoration,
        }
        patch_receipt = _object(reassessment_evidence["events"].get("drift_patch_receipt"),
                                "events.drift_patch_receipt")
        _, patch_started, patch_finished = _check_patch_receipt(patch_receipt, contract)
        operation_state = restoration["application"]["status"]["operationState"]
        operation_started = _utc(operation_state["startedAt"], "post Application operationState.startedAt")
        operation_finished = _utc(operation_state["finishedAt"], "post Application operationState.finishedAt")
        _check_original_timeout_observation(original_evidence, restoration, contract,
                                            patch_started, operation_started, operation_finished)
        strict_enriched = _evaluate_core(reassessment_evidence, contract,
                                         allow_capture_zero_offset=True)
        if strict_enriched["status"] != "Blocked" or strict_enriched["blockers"] != [v1_precision_blocker]:
            raise ValueError("enriched evidence does not reproduce only the strict whole-second ordering blocker")
        previous_operation_finished = _previous_operation_finished(
            reassessment_evidence["pre"]["application"], patch_started)
        core = _evaluate_core(reassessment_evidence, contract,
                              allow_same_second=True,
                              patch_finished=patch_finished,
                              previous_operation_finished=previous_operation_finished)
        if core["status"] != "Observed":
            raise ValueError("fresh restoration capture fails unchanged v1 identity/spec/health/sync gates: "
                             + "; ".join(core["blockers"]))

        drift_at = _utc(reassessment_evidence["drift"]["captured_utc"], "drift.captured_utc")
        deployment_capture_at = _utc(restoration["deployment_captured_utc"],
                                     "restoration_capture.deployment_captured_utc",
                                     allow_zero_offset=True)
        application_capture_at = _utc(restoration["application_captured_utc"],
                                      "restoration_capture.application_captured_utc",
                                      allow_zero_offset=True)
        audit_summary = _validate_audit_capture(
            audit_capture, patch_finished=patch_finished,
            operation_started=operation_started, operation_finished=operation_finished,
            operation_finished_raw=operation_state["finishedAt"],
            deployment_capture_at=deployment_capture_at,
            application_capture_at=application_capture_at)

        result.update({key: value for key, value in core.items()
                       if key not in {"status", "outcome", "restoration_elapsed_seconds", "blockers"}})
        result.update({
            "status": "Observed",
            "outcome": "AutomaticRestorationObservedWithAuditCorroboration",
            "blockers": [],
            "original_result_status": "Blocked",
            "original_result_blockers": original_result["blockers"],
            "drift_observed_utc": reassessment_evidence["drift"]["captured_utc"],
            "automated_sync_started_utc": operation_state["startedAt"],
            "automated_sync_finished_utc": operation_state["finishedAt"],
            "restored_utc": restoration["deployment_captured_utc"],
            "audit_corroboration": audit_summary,
            "restoration_observed_upper_bound_utc": restoration["deployment_captured_utc"],
            "restoration_observed_upper_bound_seconds": (deployment_capture_at - drift_at).total_seconds(),
            "restoration_timing_basis": "Fresh full read-only Deployment capture; this is an upper bound, not the exact restore instant.",
            "causal_assessment": "The unchanged Deployment identity/spec/health checks, successful automated Argo CD operation, and one authenticated successful controller patch are consistent with automatic drift restoration. They do not identify the exact writer of generation 3 or prove exhaustive writer attribution.",
            "scope": "Separate versioned exploratory causal-freshness reassessment. Original v1 evidence/result are preserved; no deadline, outage SLA, topology, or overall GITOPS-01 verdict.",
        })
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError, OSError) as exc:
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
    parser.add_argument("--evidence", type=Path, required=True, help="private v2 artifact bundle")
    parser.add_argument("--contract", type=Path, default=Path(__file__).with_name("gitops-02-contract.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        raw_bundle = args.evidence.read_bytes()
        if len(raw_bundle) > MAX_BUNDLE_BYTES:
            raise ValueError("input bundle exceeds the 64 MiB limit")
        bundle = json.loads(raw_bundle)
        contract = json.loads(args.contract.read_text(encoding="utf-8"))
        report = evaluate(bundle, contract, evidence_sha256=hashlib.sha256(raw_bundle).hexdigest())
        _write_new(args.output, report)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        parser.exit(1, f"Cannot write new GITOPS-02 report: {exc}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "Observed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
