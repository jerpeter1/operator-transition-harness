#!/usr/bin/env python3
"""Offline LVMS-02 evidence evaluator for independently provisioned added-node PVCs.

Input schema ``lvms-new-node-provisioning-evidence-v1`` has a pinned
``baseline`` (original PV UID, CSI volumeHandle, and StorageClass UID), an
``expected_image`` digest pin, and ``nodes`` keyed by the
added Kubernetes node names ``master-1`` and ``master-2``. Each node contains
``contract`` (``lvms-volume-identity-contract-v1``), a raw Kubernetes
``capture`` (``lvms-volume-identity-capture-v1``), the authored Pod
``desired_pod_spec`` (the Pod ``spec`` before admission/scheduling), a unique
``run_id``, and independent local ``data_path``/``witness_path`` files. An
optional positive ``high_water`` binds the verifier to an independently
captured acknowledged sequence. The evaluator reads supplied files only; it
does not accept precomputed verification booleans.

This component reports new-node provisioning evidence only. It is not a
topology or overall-case pass.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys

import check_lvms_volume_identity as volume_identity
import lvms_data_probe as data_probe


INPUT_SCHEMA = "lvms-new-node-provisioning-evidence-v1"
NODE_NAMES = ("master-1", "master-2")
WFFC = "WaitForFirstConsumer"
IMAGE_DIGEST = re.compile(r"^.+@sha256:[0-9a-f]{64}$")
MISSING = object()


class Result:
    def __init__(self):
        self.failed = False
        self.blocked = False
        self.problems = []

    def fail(self, message):
        self.failed = True
        self.problems.append({"classification": "Failed", "problem": message})

    def block(self, message):
        self.blocked = True
        self.problems.append({"classification": "Blocked", "problem": message})

    def assessment(self):
        return "Failed" if self.failed else ("Blocked" if self.blocked else "Observed")


def get(value, *path):
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return MISSING
        value = value[key]
    return value


def missing(value):
    return value is MISSING or value is None or value == ""


def safe_path(value):
    if not isinstance(value, str) or not value:
        return None
    return os.path.abspath(os.path.expanduser(value))


def _check_expected_node_selector(spec, node, label, result):
    if not isinstance(spec, dict):
        result.block(f"{label}: Pod spec missing or malformed")
        return
    selector = spec.get("nodeSelector", MISSING)
    if selector is MISSING or selector is None:
        result.block(f"{label}: hostname nodeSelector missing")
    elif not isinstance(selector, dict):
        result.block(f"{label}: hostname nodeSelector malformed")
    elif selector.get("kubernetes.io/hostname") != node:
        result.fail(f"{label}: nodeSelector does not pin {node}")


def _argv_for_container(container, label, result):
    if not isinstance(container, dict):
        result.block(f"{label}: writer container capture malformed")
        return None
    command = container.get("command", MISSING)
    args = container.get("args", [])
    if command is MISSING and args == []:
        result.block(f"{label}: writer command is not captured")
        return None
    if command is MISSING:
        command = []
    if not isinstance(command, list) or not all(isinstance(x, str) for x in command):
        result.block(f"{label}: writer command is malformed")
        return None
    if args is None:
        args = []
    if not isinstance(args, list) or not all(isinstance(x, str) for x in args):
        result.block(f"{label}: writer args are malformed")
        return None
    argv = command + args
    if not argv:
        result.block(f"{label}: writer command is empty")
        return None
    return argv


def _writer_container(spec, label, result):
    if not isinstance(spec, dict):
        result.block(f"{label}: Pod spec missing or malformed")
        return None
    containers = spec.get("containers", MISSING)
    if not isinstance(containers, list):
        result.block(f"{label}: containers missing or malformed")
        return None
    named = [item for item in containers if isinstance(item, dict) and item.get("name") == "writer"]
    if len(named) == 1:
        return named[0]
    probe = [item for item in containers if isinstance(item, dict) and
             isinstance(item.get("command"), list) and
             any("lvms_data_probe.py" in token for token in item["command"])]
    if len(probe) == 1:
        return probe[0]
    if len(probe) > 1:
        result.block(f"{label}: multiple probe writer containers are ambiguous")
    elif named:
        result.block(f"{label}: multiple writer containers are ambiguous")
    else:
        result.fail(f"{label}: no writer container is configured")
    return None


def _command_fields(argv, run_id, label, result):
    if not any("lvms_data_probe.py" in token for token in argv):
        result.fail(f"{label}: writer does not invoke lvms_data_probe.py")
    if "write" not in argv:
        result.fail(f"{label}: writer does not select the write subcommand")
    values = {}
    for flag, key in (("--run-id", "run_id"), ("--data", "data_path")):
        positions = [index for index, token in enumerate(argv) if token == flag]
        if len(positions) != 1 or positions[0] + 1 >= len(argv):
            result.fail(f"{label}: writer command must contain exactly one {flag} value")
            continue
        values[key] = argv[positions[0] + 1]
    if missing(run_id):
        result.block(f"{label}: pinned run ID missing")
    elif values.get("run_id") != run_id:
        result.fail(f"{label}: writer command run ID differs from the pinned run")
    return values.get("data_path")


def _verify_writer_spec(spec, node, run_id, desired, mount_paths, expected_image, label, result):
    if not isinstance(spec, dict):
        result.block(f"{label}: Pod spec missing or malformed")
        return {"image": None, "argv": None, "data_path": None}
    if desired and "nodeName" in spec:
        result.fail(f"{label}: authored Pod spec sets nodeName and bypasses scheduler placement")
    _check_expected_node_selector(spec, node, label, result)
    container = _writer_container(spec, label, result)
    if container is None:
        return {"image": None, "argv": None, "data_path": None}
    image = container.get("image", MISSING)
    if missing(image):
        result.block(f"{label}: writer image missing")
    elif not isinstance(image, str) or IMAGE_DIGEST.fullmatch(image) is None:
        result.fail(f"{label}: writer image is not pinned by sha256 digest")
    elif missing(expected_image):
        result.block(f"{label}: expected_image digest pin missing")
    elif image != expected_image:
        result.fail(f"{label}: writer image differs from expected_image digest pin")
    argv = _argv_for_container(container, label, result)
    data_path = None
    if argv is not None:
        data_path = _command_fields(argv, run_id, label, result)
        if data_path is not None:
            if not isinstance(data_path, str) or not data_path.startswith("/"):
                result.fail(f"{label}: writer data path is not absolute")
            else:
                target = os.path.abspath(data_path)
                if not mount_paths:
                    result.block(f"{label}: PVC mount path missing for writer data path check")
                else:
                    below_mount = False
                    for mount in mount_paths:
                        mount_abs = os.path.abspath(mount)
                        try:
                            if os.path.commonpath([target, mount_abs]) == mount_abs and target != mount_abs:
                                below_mount = True
                                break
                        except ValueError:
                            continue
                    if not below_mount:
                        result.fail(f"{label}: writer data path must be strictly below a PVC mount")
    return {"image": image if image is not MISSING else None,
            "argv": argv, "data_path": data_path}


def _node_entry(node, entry, baseline, expected_image, global_run_ids, all_paths):
    result = Result()
    output = {"node": node, "assessment": "Blocked", "problems": [],
              "volume_identity": None, "data_verification": None,
              "writer": None, "pvc_uid": None, "pv_uid": None,
              "pvc_name": None, "volume_handle": None, "storage_class_uid": None}
    if not isinstance(entry, dict):
        result.block(f"{node}: node evidence missing or malformed")
        output.update(assessment=result.assessment(), problems=result.problems)
        return output

    contract = entry.get("contract")
    capture = entry.get("capture")
    run_id = entry.get("run_id", MISSING)
    if not isinstance(contract, dict):
        result.block(f"{node}: pinned volume contract missing")
    else:
        output["pvc_name"] = contract.get("pvc_name")
        if contract.get("initial_node") != node:
            result.fail(f"{node}: contract initial_node does not match node key")
        identity = volume_identity.evaluate(contract, capture, capture)
        output["volume_identity"] = identity
        verdict = identity.get("verdict")
        if verdict == "Failed":
            result.fail(f"{node}: volume identity/placement check failed")
        elif verdict == "Blocked":
            result.block(f"{node}: volume identity/placement evidence is incomplete")
        elif verdict != "Observed":
            result.block(f"{node}: volume identity evaluator returned an unknown verdict")
        state = identity.get("before") if isinstance(identity, dict) else None
        if isinstance(state, dict):
            output["pvc_uid"] = state.get("pvc_uid")
            output["pv_uid"] = state.get("pv_uid")
            output["volume_handle"] = state.get("volume_handle")
            output["storage_class_uid"] = state.get("storage_class_uid")
            if missing(state.get("pv_uid")) or missing(state.get("volume_handle")):
                result.block(f"{node}: PV UID or CSI handle missing")
            else:
                if state["pv_uid"] == baseline.get("pv_uid"):
                    result.fail(f"{node}: reused the baseline PV UID")
                if state["volume_handle"] == baseline.get("volume_handle"):
                    result.fail(f"{node}: reused the baseline CSI volumeHandle")
            if missing(baseline.get("storage_class_uid")):
                result.block("original baseline StorageClass UID missing")
            elif missing(state.get("storage_class_uid")):
                result.block(f"{node}: StorageClass UID missing")
            elif state["storage_class_uid"] != baseline["storage_class_uid"]:
                result.fail(f"{node}: StorageClass UID differs from original baseline")
        storage_class_mode = get(capture, "storage_class", "volumeBindingMode")
        if missing(storage_class_mode):
            result.block(f"{node}: StorageClass volumeBindingMode missing")
        elif storage_class_mode != WFFC:
            result.fail(f"{node}: StorageClass is not WaitForFirstConsumer")
        desired_spec = entry.get("desired_pod_spec", MISSING)
        if desired_spec is MISSING:
            result.block(f"{node}: authored desired_pod_spec missing")
        desired_writer = _verify_writer_spec(
            desired_spec, node, run_id, True,
            state.get("mount_paths", []) if isinstance(state, dict) else [],
            expected_image, f"{node} desired", result)
        actual_spec = get(capture, "pod", "spec")
        actual_writer = _verify_writer_spec(
            actual_spec, node, run_id, False,
            state.get("mount_paths", []) if isinstance(state, dict) else [],
            expected_image, f"{node} captured", result)
        if desired_writer.get("image") is not None and actual_writer.get("image") is not None and \
                desired_writer["image"] != actual_writer["image"]:
            result.fail(f"{node}: captured writer image differs from authored digest pin")
        if desired_writer.get("argv") is not None and actual_writer.get("argv") is not None and \
                desired_writer["argv"] != actual_writer["argv"]:
            result.fail(f"{node}: captured writer command differs from authored command")
        output["writer"] = {"desired": desired_writer, "captured": actual_writer}

    if not isinstance(run_id, str) or not run_id:
        result.block(f"{node}: run_id missing")
    else:
        global_run_ids.append((node, run_id))
    data_path = entry.get("data_path", MISSING)
    witness_path = entry.get("witness_path", MISSING)
    data_abs = safe_path(data_path)
    witness_abs = safe_path(witness_path)
    if data_abs is None:
        result.block(f"{node}: independent data_path missing")
    else:
        all_paths.append((node, "data", data_abs))
    if witness_abs is None:
        result.block(f"{node}: independent witness_path missing")
    else:
        all_paths.append((node, "witness", witness_abs))
    if data_abs is not None and witness_abs is not None:
        if data_abs == witness_abs:
            result.fail(f"{node}: data and witness paths alias")
        else:
            try:
                if os.path.samefile(data_abs, witness_abs):
                    result.fail(f"{node}: data and witness paths refer to the same file")
            except OSError:
                pass  # verifier below records unreadable/missing evidence as Blocked
    high_water = entry.get("high_water")
    if data_abs is not None and witness_abs is not None and isinstance(run_id, str) and run_id:
        try:
            verification = data_probe.verify(data_abs, witness_abs, run_id, high_water)
            output["data_verification"] = verification
            assessment = verification.get("assessment")
            if assessment == "Failed":
                result.fail(f"{node}: acknowledged PVC data verification failed")
            elif assessment == "Blocked":
                result.block(f"{node}: PVC data/witness verification is incomplete")
            elif assessment != "Passed":
                result.block(f"{node}: verifier returned an unknown assessment")
            elif (verification.get("acknowledged_records", 0) <= 0 or
                  verification.get("witness_complete") is not True):
                result.block(f"{node}: no complete positive acknowledged high-water was verified")
        except (OSError, ValueError, TypeError) as exc:
            result.block(f"{node}: cannot verify local data/witness files: {exc}")
    output.update(assessment=result.assessment(), problems=result.problems)
    return output


def evaluate(evidence):
    global_result = Result()
    if not isinstance(evidence, dict):
        return {"schema": "lvms-new-node-provisioning-assessment-v1",
                "assessment": "Blocked", "scope": "LVMS-02 added-node provisioning evidence only",
                "problems": [{"classification": "Blocked", "problem": "input evidence missing or malformed"}],
                "nodes": {node: {"assessment": "Blocked", "problems": [
                    {"classification": "Blocked", "problem": "input evidence missing"}]}
                          for node in NODE_NAMES}}
    if evidence.get("schema") != INPUT_SCHEMA:
        global_result.block("evidence input schema missing or unsupported")
    baseline = evidence.get("baseline")
    if not isinstance(baseline, dict):
        baseline = {}
        global_result.block("original baseline volume identity missing")
    for field in ("pv_uid", "volume_handle", "storage_class_uid"):
        if missing(baseline.get(field, MISSING)):
            global_result.block(f"original baseline {field} missing")
    expected_image = evidence.get("expected_image", MISSING)
    if missing(expected_image):
        global_result.block("expected_image digest pin missing")
    elif not isinstance(expected_image, str) or IMAGE_DIGEST.fullmatch(expected_image) is None:
        global_result.fail("expected_image is not pinned by sha256 digest")
    nodes = evidence.get("nodes")
    if not isinstance(nodes, dict):
        nodes = {}
        global_result.block("per-node evidence map missing or malformed")
    global_run_ids = []
    all_paths = []
    node_results = {}
    for node in NODE_NAMES:
        entry = nodes.get(node, MISSING)
        if entry is MISSING:
            global_result.block(f"{node}: node evidence missing")
            node_results[node] = {"node": node, "assessment": "Blocked",
                                  "problems": [{"classification": "Blocked",
                                                "problem": f"{node}: node evidence missing"}]}
            continue
        node_results[node] = _node_entry(node, entry, baseline, expected_image,
                                         global_run_ids, all_paths)
        if node_results[node]["assessment"] == "Failed":
            global_result.failed = True
        elif node_results[node]["assessment"] == "Blocked":
            global_result.blocked = True
    if len(global_run_ids) == 2 and global_run_ids[0][1] == global_run_ids[1][1]:
        global_result.fail("added nodes must use distinct per-node run IDs")
    for index, (node, role, path) in enumerate(all_paths):
        for other_node, other_role, other_path in all_paths[index + 1:]:
            if path == other_path:
                global_result.fail(f"independent evidence path reused: {node}/{role} and {other_node}/{other_role}")
            else:
                try:
                    if os.path.samefile(path, other_path):
                        global_result.fail(f"independent evidence files alias: {node}/{role} and {other_node}/{other_role}")
                except OSError:
                    pass

    valid_pv_uids = []
    valid_handles = []
    valid_pvc_uids = []
    valid_pvc_names = []
    for node, result in node_results.items():
        if not isinstance(result, dict):
            continue
        pv_uid = result.get("pv_uid")
        handle = result.get("volume_handle")
        pvc_uid = result.get("pvc_uid")
        pvc_name = result.get("pvc_name")
        if not missing(pvc_uid):
            valid_pvc_uids.append((node, pvc_uid))
        if not missing(pvc_name):
            valid_pvc_names.append((node, pvc_name))
        if not missing(pv_uid):
            valid_pv_uids.append((node, pv_uid))
        if not missing(handle):
            valid_handles.append((node, handle))
    for identity, label in ((valid_pvc_uids, "PVC UID"), (valid_pvc_names, "PVC name"),
                            (valid_pv_uids, "PV UID"), (valid_handles, "CSI volumeHandle")):
        seen = {}
        for node, value in identity:
            if value in seen:
                global_result.fail(f"added nodes {seen[value]} and {node} reuse a {label}")
            else:
                seen[value] = node
    assessment = global_result.assessment()
    all_problems = list(global_result.problems)
    for node in NODE_NAMES:
        result = node_results[node]
        for problem in result.get("problems", []):
            all_problems.append({"node": node, **problem})
    return {"schema": "lvms-new-node-provisioning-assessment-v1",
            "assessment": assessment,
            "scope": "LVMS-02 new-node provisioning/data evidence only; no topology or overall case pass",
            "baseline": {"pv_uid": baseline.get("pv_uid"),
                         "volume_handle": baseline.get("volume_handle"),
                         "storage_class_uid": baseline.get("storage_class_uid")},
            "expected_image": expected_image if expected_image is not MISSING else None,
            "nodes": node_results,
            "problems": all_problems}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", help="offline JSON input with raw captures and local data/witness paths")
    args = parser.parse_args(argv)
    try:
        evidence = json.loads(Path(args.evidence).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        result = {"schema": "lvms-new-node-provisioning-assessment-v1",
                  "assessment": "Blocked", "problems": [str(exc)]}
        print(json.dumps(result, sort_keys=True, indent=2))
        return 2
    result = evaluate(evidence)
    print(json.dumps(result, sort_keys=True, indent=2))
    return {"Observed": 0, "Failed": 1, "Blocked": 2}[result["assessment"]]


if __name__ == "__main__":
    raise SystemExit(main())
