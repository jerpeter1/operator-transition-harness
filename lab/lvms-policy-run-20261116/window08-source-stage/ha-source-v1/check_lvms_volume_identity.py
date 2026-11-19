#!/usr/bin/env python3
"""Offline consistency check for LVMS PVC/PV/StorageClass/consumer identity.

Input captures are normalized Kubernetes API dictionaries. The pinned LVMS
source uses topology.topolvm.io/node, whose value is the Kubernetes node name. This checker only
assesses volume identity and placement evidence; it does not attest capture
provenance, data durability, a transition, or an LVMS case result.

Contract schema ``lvms-volume-identity-contract-v1`` pins
``pvc_namespace``, ``pvc_name``, ``pv_name``, ``storage_class_name``, and
``initial_node``. Capture schema ``lvms-volume-identity-capture-v1`` contains
``pvc``, ``pv``, ``storage_class``, and ``pod`` objects shaped like Kubernetes
API resources. See ``capture_example`` below for the normalized subset.
"""
import argparse
import datetime as dt
import json
from pathlib import Path
import sys


CONTRACT_SCHEMA = "lvms-volume-identity-contract-v1"
CAPTURE_SCHEMA = "lvms-volume-identity-capture-v1"
TOPOLOGY_KEY = "topology.topolvm.io/node"
MISSING = object()


def capture_example():
    """Return a deliberately incomplete shape example for module consumers."""
    return {
        "schema": CAPTURE_SCHEMA,
        "captured_at": "timezone-aware timestamp retained by the caller",
        "pvc": {"metadata": {"namespace": "ns", "name": "claim", "uid": "..."},
                "status": {"phase": "Bound"},
                "spec": {"volumeName": "pv", "storageClassName": "sc",
                         "accessModes": ["ReadWriteOnce"], "volumeMode": "Filesystem"}},
        "pv": {"metadata": {"name": "pv", "uid": "..."}, "status": {"phase": "Bound"},
               "spec": {"storageClassName": "sc", "accessModes": ["ReadWriteOnce"],
                        "volumeMode": "Filesystem",
                        "claimRef": {"namespace": "ns", "name": "claim", "uid": "..."},
                        "csi": {"driver": "topolvm.io", "volumeHandle": "..."},
                        "nodeAffinity": {"required": {"nodeSelectorTerms": [
                            {"matchExpressions": [{"key": TOPOLOGY_KEY, "operator": "In",
                                                   "values": ["sno"]}]}]}}}},
        "storage_class": {"metadata": {"name": "sc", "uid": "..."},
                          "spec": {"provisioner": "topolvm.io"}},
        "pod": {"metadata": {"namespace": "ns", "name": "consumer", "uid": "..."},
                "status": {"phase": "Running", "conditions": [
                    {"type": "Ready", "status": "True"}]},
                "spec": {"nodeName": "sno", "volumes": [{"name": "store",
                    "persistentVolumeClaim": {"claimName": "claim"}}],
                    "containers": [{"name": "reader", "volumeMounts": [
                        {"name": "store", "mountPath": "/mnt/data"}]}]}}
    }


def get(value, *path):
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return MISSING
        value = value[key]
    return value


def missing(value):
    return value is MISSING or value is None or value == ""


def json_safe(value):
    if value is MISSING:
        return None
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


def canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class Evidence:
    def __init__(self):
        self.problems = []
        self.failed = False
        self.blocked = False

    def block(self, message):
        self.blocked = True
        self.problems.append({"classification": "Blocked", "problem": message})

    def fail(self, message):
        self.failed = True
        self.problems.append({"classification": "Failed", "problem": message})

    def require(self, value, label):
        if missing(value):
            self.block(f"{label}: missing evidence")
            return False
        return True

    def exact(self, actual, expected, label):
        if missing(expected):
            self.block(f"{label}: expected pinned value is missing")
            return
        if not self.require(actual, label):
            return
        if actual != expected:
            self.fail(f"{label}: expected {expected!r}, observed {actual!r}")


def node_term_accepts(term, node):
    """Return True only when a required term constrains hostname to this node."""
    expressions = term.get("matchExpressions", []) if isinstance(term, dict) else []
    if not isinstance(expressions, list):
        return None
    if any(not isinstance(expression, dict) for expression in expressions):
        return None
    constraints = [e for e in expressions if isinstance(e, dict) and e.get("key") == TOPOLOGY_KEY]
    if not constraints:
        return False
    # Require every alternative selector term to narrow the hostname to this
    # one node. In/NotIn combinations that happen to include the node are not
    # enough if they still permit another node.
    in_sets = []
    for expression in constraints:
        operator = expression.get("operator")
        values = expression.get("values", [])
        if operator == "In":
            if (not isinstance(values, list) or
                    not values or any(not isinstance(value, str) for value in values)):
                return None
            if node not in values:
                return False
            in_sets.append(set(values))
        elif operator == "NotIn":
            if (not isinstance(values, list) or
                    not values or any(not isinstance(value, str) for value in values)):
                return None
            if node in values:
                return False
        elif operator == "Exists":
            continue
        elif operator == "DoesNotExist":
            return False
        else:
            # Gt/Lt do not meaningfully pin a Kubernetes hostname string.
            return False
    if not in_sets:
        return False
    allowed = set.intersection(*in_sets)
    return allowed == {node}


def validate_affinity(evidence, affinity, initial_node, label):
    if not evidence.require(affinity, f"{label} nodeAffinity"):
        return False
    required = get(affinity, "required")
    terms = get(required, "nodeSelectorTerms")
    if not isinstance(terms, list) or not terms:
        evidence.block(f"{label} nodeAffinity: required nodeSelectorTerms missing or empty")
        return False
    if missing(initial_node):
        evidence.block(f"{label} nodeAffinity: pinned initial hostname missing")
        return False
    if not isinstance(initial_node, str):
        evidence.block(f"{label} nodeAffinity: pinned initial hostname is malformed")
        return False
    if not all(isinstance(term, dict) for term in terms):
        evidence.block(f"{label} nodeAffinity: malformed nodeSelectorTerm")
        return False
    # Terms are ORed by Kubernetes. Requiring every term to constrain hostname
    # prevents a broad alternative term from allowing the local volume elsewhere.
    well_formed = True
    for index, term in enumerate(terms):
        accepted = node_term_accepts(term, initial_node)
        if accepted is None:
            evidence.block(f"{label} nodeAffinity term {index}: malformed hostname constraint")
            well_formed = False
        elif not accepted:
            evidence.fail(f"{label} nodeAffinity term {index}: does not select only the pinned initial hostname")
    return well_formed


def validate_capture(contract, capture, label, ev):
    if not isinstance(capture, dict):
        ev.block(f"{label} capture missing or not an object")
        return {}
    schema = capture.get("schema")
    if schema != CAPTURE_SCHEMA:
        ev.block(f"{label} capture schema missing or unsupported")
    captured_at = capture.get("captured_at", MISSING)
    if ev.require(captured_at, f"{label} capture timestamp"):
        try:
            parsed = dt.datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                ev.block(f"{label} capture timestamp must include a timezone")
        except (AttributeError, TypeError, ValueError):
            ev.block(f"{label} capture timestamp is invalid")

    expected_ns = contract.get("pvc_namespace")
    expected_claim = contract.get("pvc_name")
    expected_pv = contract.get("pv_name")
    expected_sc = contract.get("storage_class_name")
    initial_node = contract.get("initial_node")

    pvc_uid = get(capture, "pvc", "metadata", "uid")
    pv_uid = get(capture, "pv", "metadata", "uid")
    sc_uid = get(capture, "storage_class", "metadata", "uid")
    pod_uid = get(capture, "pod", "metadata", "uid")
    for value, name in ((pvc_uid, "PVC UID"), (pv_uid, "PV UID"),
                        (sc_uid, "StorageClass UID"), (pod_uid, "consumer Pod UID")):
        ev.require(value, f"{label} {name}")

    ev.exact(get(capture, "pvc", "metadata", "namespace"), expected_ns, f"{label} PVC namespace")
    ev.exact(get(capture, "pvc", "metadata", "name"), expected_claim, f"{label} PVC name")
    ev.exact(get(capture, "pvc", "status", "phase"), "Bound", f"{label} PVC phase")
    ev.exact(get(capture, "pvc", "spec", "volumeName"), expected_pv, f"{label} PVC volumeName")
    ev.exact(get(capture, "pvc", "spec", "storageClassName"), expected_sc, f"{label} PVC StorageClass")
    ev.exact(get(capture, "pvc", "spec", "volumeMode"), "Filesystem", f"{label} PVC volumeMode")
    if ev.require(get(capture, "pvc", "spec", "accessModes"), f"{label} PVC accessModes"):
        modes = get(capture, "pvc", "spec", "accessModes")
        if not isinstance(modes, list) or "ReadWriteOnce" not in modes:
            ev.fail(f"{label} PVC accessModes: ReadWriteOnce is absent")

    ev.exact(get(capture, "pv", "metadata", "name"), expected_pv, f"{label} PV name")
    ev.exact(get(capture, "pv", "status", "phase"), "Bound", f"{label} PV phase")
    ev.exact(get(capture, "pv", "spec", "storageClassName"), expected_sc, f"{label} PV StorageClass")
    ev.exact(get(capture, "pv", "spec", "volumeMode"), "Filesystem", f"{label} PV volumeMode")
    if ev.require(get(capture, "pv", "spec", "accessModes"), f"{label} PV accessModes"):
        modes = get(capture, "pv", "spec", "accessModes")
        if not isinstance(modes, list) or "ReadWriteOnce" not in modes:
            ev.fail(f"{label} PV accessModes: ReadWriteOnce is absent")
    claim_ref = get(capture, "pv", "spec", "claimRef")
    ev.exact(get(claim_ref, "namespace"), expected_ns, f"{label} PV claimRef namespace")
    ev.exact(get(claim_ref, "name"), expected_claim, f"{label} PV claimRef name")
    if missing(pvc_uid):
        ev.block(f"{label} PV claimRef PVC UID: cannot check reciprocal UID without PVC UID")
    else:
        ev.exact(get(claim_ref, "uid"), pvc_uid, f"{label} PV claimRef PVC UID")
    csi = get(capture, "pv", "spec", "csi")
    driver = get(csi, "driver")
    handle = get(csi, "volumeHandle")
    ev.exact(driver, "topolvm.io", f"{label} CSI driver")
    ev.require(handle, f"{label} CSI volumeHandle")
    affinity = get(capture, "pv", "spec", "nodeAffinity")
    affinity_well_formed = validate_affinity(ev, affinity, initial_node, label)

    ev.exact(get(capture, "storage_class", "metadata", "name"), expected_sc,
             f"{label} StorageClass name")
    ev.require(get(capture, "storage_class", "spec", "provisioner") if
               get(capture, "storage_class", "spec", "provisioner") is not MISSING else
               get(capture, "storage_class", "provisioner"), f"{label} StorageClass provisioner")

    ev.exact(get(capture, "pod", "metadata", "namespace"), expected_ns, f"{label} consumer namespace")
    pod_phase = get(capture, "pod", "status", "phase")
    ev.exact(pod_phase, "Running", f"{label} consumer phase")
    conditions = get(capture, "pod", "status", "conditions")
    ready = False
    if not isinstance(conditions, list):
        ev.block(f"{label} consumer Ready condition missing")
    else:
        ready = any(isinstance(c, dict) and c.get("type") == "Ready" and c.get("status") == "True"
                    for c in conditions)
        if not ready:
            ev.fail(f"{label} consumer Pod is not Ready")
    node = get(capture, "pod", "spec", "nodeName")
    ev.exact(node, initial_node, f"{label} consumer scheduled hostname")
    volumes = get(capture, "pod", "spec", "volumes")
    claim_volume_names = []
    if not isinstance(volumes, list):
        ev.block(f"{label} consumer volumes missing")
    else:
        for volume in volumes:
            claim = get(volume, "persistentVolumeClaim", "claimName")
            if claim == expected_claim:
                name = get(volume, "name")
                if not missing(name):
                    claim_volume_names.append(name)
        if not claim_volume_names:
            ev.fail(f"{label} consumer Pod does not mount the pinned PVC")
    mount_paths = []
    containers = get(capture, "pod", "spec", "containers")
    if not isinstance(containers, list):
        ev.block(f"{label} consumer containers/mounts missing")
    else:
        for container in containers:
            mounts = get(container, "volumeMounts")
            if isinstance(mounts, list):
                for mount in mounts:
                    if get(mount, "name") in claim_volume_names:
                        path = get(mount, "mountPath")
                        if isinstance(path, str) and path.startswith("/"):
                            mount_paths.append(path)
        if claim_volume_names and not mount_paths:
            ev.block(f"{label} consumer PVC mountPath missing")

    provisioner = get(capture, "storage_class", "spec", "provisioner")
    if provisioner is MISSING:
        provisioner = get(capture, "storage_class", "provisioner")
    if not missing(driver) and not missing(provisioner) and driver != provisioner:
        ev.fail(f"{label} StorageClass provisioner differs from PV CSI driver")
    return {"pvc_uid": pvc_uid, "pv_uid": pv_uid, "storage_class_uid": sc_uid,
            "pod_uid": pod_uid, "csi_driver": driver, "volume_handle": handle,
            "storage_class_provisioner": provisioner,
            "node_affinity": affinity, "affinity_well_formed": affinity_well_formed,
            "pod_node": node, "mount_paths": sorted(set(mount_paths)),
            "pod_ready": ready, "pod_phase": pod_phase}


def evaluate(contract, before, after):
    ev = Evidence()
    if not isinstance(contract, dict) or contract.get("schema") != CONTRACT_SCHEMA:
        ev.block("contract schema missing or unsupported")
        contract = contract if isinstance(contract, dict) else {}
    for field in ("pvc_namespace", "pvc_name", "pv_name", "storage_class_name", "initial_node"):
        value = contract.get(field, MISSING)
        if not ev.require(value, f"contract {field}"):
            continue
        if not isinstance(value, str):
            ev.block(f"contract {field}: expected a string")
    before_state = validate_capture(contract, before, "before", ev)
    after_state = validate_capture(contract, after, "after", ev)
    if before_state and after_state:
        differences = []
        for key, label in (("pvc_uid", "PVC UID"), ("pv_uid", "PV UID"),
                           ("storage_class_uid", "StorageClass UID"),
                           ("csi_driver", "CSI driver"), ("volume_handle", "CSI volumeHandle"),
                           ("storage_class_provisioner", "StorageClass provisioner"),
                           ("node_affinity", "PV nodeAffinity")):
            if (key == "node_affinity" and
                    (not before_state.get("affinity_well_formed") or
                     not after_state.get("affinity_well_formed"))):
                continue
            left, right = before_state.get(key), after_state.get(key)
            if missing(left) or missing(right):
                ev.block(f"pre/post {label}: comparison evidence missing")
            elif left != right:
                ev.fail(f"pre/post {label} changed")
                differences.append({"field": key, "before": left, "after": right})
        if (not missing(before_state.get("pod_uid")) and not missing(after_state.get("pod_uid"))
                and before_state.get("pod_uid") != after_state.get("pod_uid")):
            # A replacement is retained for review but is allowed if the new pod
            # remains bound to the pinned PVC and scheduled on the pinned node.
            differences.append({"field": "pod_uid", "before": before_state.get("pod_uid"),
                                "after": after_state.get("pod_uid"), "allowed_replacement": True})
    else:
        differences = []
    verdict = "Failed" if ev.failed else ("Blocked" if ev.blocked else "Observed")
    result = {"schema": "lvms-volume-identity-evaluation-v1", "verdict": verdict,
            "scope": "PVC/PV/StorageClass/consumer identity and placement only",
            "contract": contract, "before": before_state, "after": after_state,
            "differences": differences,
            "pod_uid_changed": bool(before_state and after_state and
                                     not missing(before_state.get("pod_uid")) and
                                     not missing(after_state.get("pod_uid")) and
                                     before_state.get("pod_uid") != after_state.get("pod_uid")),
            "problems": ev.problems}
    return json_safe(result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", help="pinned contract JSON")
    parser.add_argument("before", help="baseline normalized capture JSON")
    parser.add_argument("after", help="post-transition normalized capture JSON")
    args = parser.parse_args(argv)
    try:
        values = [json.loads(Path(path).read_text()) for path in (args.contract, args.before, args.after)]
        result = evaluate(*values)
        print(json.dumps(result, sort_keys=True, indent=2))
        return {"Observed": 0, "Failed": 1, "Blocked": 2}[result["verdict"]]
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"schema": "lvms-volume-identity-evaluation-v1", "verdict": "Blocked",
                          "problems": [{"classification": "Blocked", "problem": str(exc)}]}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
