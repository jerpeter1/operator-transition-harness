#!/usr/bin/env python3
"""Offline behavioral rehearsal helpers for the LVMS cleanup controller.

The helpers deliberately have no network, cloud, SSH, or subprocess side
effects.  External command execution is injectable so tests can exercise the
preview/apply behavior against recorded fixtures.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any, Callable

LAB = Path(__file__).resolve().parent


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _import_controller() -> Any:
    path = LAB / "lvms_negative_case_window03_v3.py"
    spec = importlib.util.spec_from_file_location("_lvms_negative_case_window03_v3", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_controller = _import_controller()
cleanup_patch = _controller.cleanup_patch
canonical_class = _controller.canonical_class

FAKE_UID = "61321bd3-0fb3-430b-acb6-f814f5be8189"
FAKE_RV = "12345"
FAKE_NAME = "operator-lab"
OWNED_CLASS_NAME = "lvms03-missing"
OWNED_PATH = "/dev/disk/by-id/lvms03-intentionally-absent"


def _base_spec() -> dict[str, Any]:
    return {
        "storage": {
            "deviceClasses": [
                {
                    "name": "labvg",
                    "deviceSelector": {
                        "paths": ["/dev/vda"],
                        "forceWipeDevicesAndDestroyAllData": False,
                    },
                    "fstype": "xfs",
                    "default": False,
                    "storageClassOptions": {
                        "reclaimPolicy": "Delete",
                        "volumeBindingMode": "WaitForFirstConsumer",
                        "additionalParameters": {},
                    },
                }
            ]
        }
    }


def _owned_class() -> dict[str, Any]:
    return {
        "name": OWNED_CLASS_NAME,
        "deviceSelector": {"paths": [OWNED_PATH], "forceWipeDevicesAndDestroyAllData": False},
        "fstype": "xfs",
        "default": False,
        "nodeSelector": {
            "nodeSelectorTerms": [
                {
                    "matchExpressions": [
                        {
                            "key": "kubernetes.io/hostname",
                            "operator": "In",
                            "values": ["master-2"],
                        }
                    ]
                }
            ]
        },
        "storageClassOptions": {
            "reclaimPolicy": "Delete",
            "volumeBindingMode": "WaitForFirstConsumer",
            "additionalParameters": {},
        },
    }


def make_cluster(
    uid: str = FAKE_UID,
    rv: str = FAKE_RV,
    name: str = FAKE_NAME,
    with_owned: bool = False,
) -> dict[str, Any]:
    spec = _base_spec()
    if with_owned:
        spec["storage"]["deviceClasses"].append(_owned_class())
    return {
        "apiVersion": "lvm.topolvm.io/v1alpha1",
        "kind": "LVMCluster",
        "metadata": {
            "uid": uid,
            "name": name,
            "namespace": "openshift-lvm-storage",
            "resourceVersion": rv,
        },
        "spec": spec,
        "status": {"ready": True, "state": "Ready"},
    }


def make_initial_spec() -> dict[str, Any]:
    return _base_spec()


def build_stable_patch(
    cluster_with_owned: dict[str, Any],
    initial_spec: dict[str, Any],
    expected_class: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build the Window18-style UID/name/spec patch from the real frozen helper.

    The frozen helper initially emits a resourceVersion test.  As in Window18,
    that harmless churn-sensitive operation is replaced by an exact name test;
    UID, full spec, and the exact remove operation remain unchanged.
    """
    patch = copy.deepcopy(
        cleanup_patch(cluster_with_owned, initial_spec, expected_class)
    )
    patch[1] = {
        "op": "test",
        "path": "/metadata/name",
        "value": cluster_with_owned["metadata"]["name"],
    }
    validate_stable_patch_shape(patch)
    return patch


def validate_stable_patch_shape(patch: list[dict[str, Any]]) -> None:
    if not (
        isinstance(patch, list)
        and len(patch) == 4
        and patch[0].get("op") == "test"
        and patch[0].get("path") == "/metadata/uid"
        and patch[1].get("op") == "test"
        and patch[1].get("path") == "/metadata/name"
        and patch[2].get("op") == "test"
        and patch[2].get("path") == "/spec"
        and patch[3].get("op") == "remove"
        and patch[3].get("path", "").startswith("/spec/storage/deviceClasses/")
    ):
        raise ValueError("stable cleanup patch lacks UID/name/spec/remove guards")


def stable_patch_preview(
    patch: list[dict[str, Any]],
    run_capture: Callable[[list[str], int], dict[str, Any]],
) -> dict[str, Any]:
    """Execute the real preview contract through an injected command runner."""
    validate_stable_patch_shape(patch)
    command = [
        "oc",
        "patch",
        "lvmcluster",
        "operator-lab",
        "-n",
        "openshift-lvm-storage",
        "--type=json",
        "-p",
        json.dumps(patch, separators=(",", ":")),
        "-o",
        "json",
        "--dry-run=server",
    ]
    result = run_capture(command, 90)
    if result.get("exit") != 0:
        raise ValueError("server dry-run refused the stable patch")
    try:
        dry = json.loads(result["stdout"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("server dry-run returned malformed JSON") from exc
    if dry.get("metadata", {}).get("uid") != patch[0]["value"]:
        raise ValueError("server dry-run UID does not match the preview")
    if dry.get("metadata", {}).get("name") != patch[1]["value"]:
        raise ValueError("server dry-run name does not match the preview")
    expected_spec = copy.deepcopy(patch[2]["value"])
    parts = patch[3]["path"].split("/")
    if len(parts) != 5 or not parts[4].isdigit():
        raise ValueError("server dry-run remove path is malformed")
    del expected_spec["storage"]["deviceClasses"][int(parts[4])]
    if dry.get("spec") != expected_spec:
        raise ValueError("server dry-run spec differs from the exact removal")
    return {
        "command": command,
        "exit": result["exit"],
        "stdout": result["stdout"],
        "stderr": result.get("stderr", ""),
        "dry_run_object": dry,
    }


def preview_matches_current(
    preview_patch: list[dict[str, Any]],
    current_cluster: dict[str, Any],
    initial_spec: dict[str, Any],
    expected_class: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return a fresh patch if semantic identity is unchanged.

    ResourceVersion is intentionally absent from the stable patch.  UID, name,
    full spec, and the exact owned-class removal must still match.
    """
    validate_stable_patch_shape(preview_patch)
    metadata = current_cluster.get("metadata", {})
    if (
        metadata.get("uid") != preview_patch[0]["value"]
        or metadata.get("name") != preview_patch[1]["value"]
        or current_cluster.get("spec") != preview_patch[2]["value"]
    ):
        raise ValueError("live UID/name/spec/class changed since preview")
    current_patch = build_stable_patch(current_cluster, initial_spec, expected_class)
    if preview_patch != current_patch:
        raise ValueError("live UID/name/spec/class changed since preview")
    return current_patch


def apply_stable_patch(
    cluster_with_owned: dict[str, Any],
    patch: list[dict[str, Any]],
    initial_spec: dict[str, Any],
    expected_class: dict[str, Any],
) -> dict[str, Any]:
    """Apply the stable JSON Patch offline after evaluating every test op."""
    validate_stable_patch_shape(patch)
    fresh_patch = build_stable_patch(cluster_with_owned, initial_spec, expected_class)
    if patch != fresh_patch:
        raise ValueError("patch does not bind the current UID/name/spec/class")
    metadata = cluster_with_owned["metadata"]
    if metadata["uid"] != patch[0]["value"]:
        raise ValueError("UID test failed")
    if metadata["name"] != patch[1]["value"]:
        raise ValueError("name test failed")
    if cluster_with_owned["spec"] != patch[2]["value"]:
        raise ValueError("spec test failed")
    parts = patch[3]["path"].split("/")
    if len(parts) != 5 or not parts[4].isdigit():
        raise ValueError("remove path is malformed")
    index = int(parts[4])
    classes = cluster_with_owned["spec"]["storage"]["deviceClasses"]
    if index != len(classes) - 1 or canonical_class(classes[index]) != canonical_class(expected_class):
        raise ValueError("owned class test failed")
    result = copy.deepcopy(cluster_with_owned)
    del result["spec"]["storage"]["deviceClasses"][index]
    if result["spec"] != initial_spec:
        raise ValueError("cleanup did not restore the exact initial spec")
    rv = metadata.get("resourceVersion")
    result["metadata"]["resourceVersion"] = (
        str(int(rv) + 1) if isinstance(rv, str) and rv.isdigit() else "99999"
    )
    return result


def validate_historical_join(recorded_chain: dict[str, Any]) -> bool:
    """Validate the required original/window/prestart/boot receipt joins."""
    required = [
        "original_receipt_sha",
        "admission_sha",
        "window_sha",
        "prestart_sha",
        "boot_sha",
        "prior_host_raw_sha",
        "window_prior_raw_sha",
        "prestart_capture_sha",
        "rebind_prestart_sha",
        "boot_result_sha",
        "rebind_boot_sha",
        "prestart_window_sha",
    ]
    for key in required:
        value = recorded_chain.get(key)
        if not isinstance(value, str) or not value:
            raise ValueError(f"historical join missing {key}")
    if recorded_chain["prior_host_raw_sha"] != recorded_chain["window_prior_raw_sha"]:
        raise ValueError("historical join prior raw mismatch")
    if recorded_chain["prestart_capture_sha"] != recorded_chain["rebind_prestart_sha"]:
        raise ValueError("historical join prestart mismatch")
    if recorded_chain["boot_result_sha"] != recorded_chain["rebind_boot_sha"]:
        raise ValueError("historical join boot result mismatch")
    if recorded_chain["window_sha"] != recorded_chain["prestart_window_sha"]:
        raise ValueError("historical join window-to-prestart link broken")
    return True


def parking_preview(base_state: dict[str, Any]) -> dict[str, Any]:
    if base_state.get("guests_running") is not False:
        raise ValueError("parking blocked: guests still running")
    if base_state.get("timer_remaining_seconds", 0) < 1800:
        raise ValueError("parking blocked: timer budget insufficient")
    if base_state.get("intent_exists"):
        raise ValueError("parking blocked: intent already exists")
    return {
        "park_preview": "ok",
        "run": base_state.get("run", "lvms-full-20261116-policy1"),
    }


def parking_apply(
    preview: dict[str, Any], base_state: dict[str, Any]
) -> dict[str, Any]:
    if preview.get("park_preview") != "ok":
        raise ValueError("invalid parking preview")
    parking_preview(base_state)
    return {"parked": True, "snapshot": "lvms-setup-parked-snapshot.json"}


def failure_path_for_breach(breach_reason: str) -> dict[str, str]:
    allowed = {
        "resource_breach",
        "timer_exhausted",
        "certificate_expired",
        "cni_not_ready",
    }
    if breach_reason not in allowed:
        raise ValueError("unknown breach reason")
    return {
        "assessment": "Blocked",
        "reason": breach_reason,
        "retry_requires": "new_window",
    }


def validate_attempt_reference(root: Path, ref: dict[str, Any]) -> Path:
    """Resolve one immutable reference beneath an approved rehearsal root."""
    relative = ref.get("relative_path")
    expected = ref.get("sha256")
    if not isinstance(relative, str) or not relative:
        raise ValueError("attempt reference has no relative path")
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("attempt reference escapes the rehearsal root")
    path = (root / candidate).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("attempt reference escapes the rehearsal root")
    if path.is_symlink() or not path.is_file():
        raise ValueError("attempt reference is not a regular file")
    if not isinstance(expected, str) or len(expected) != 64:
        raise ValueError("attempt reference has no SHA-256")
    if sha(path.read_bytes()) != expected:
        raise ValueError("attempt reference hash mismatch")
    return path


def validate_attempt_config(config: dict[str, Any], root: Path) -> dict[str, Any]:
    """Validate the immutable offline-attempt contract before rehearsal."""
    if config.get("schema") != "lvms-attempt-v1":
        raise ValueError("unexpected attempt schema")
    if config.get("mode") != "offline_rehearsal":
        raise ValueError("offline rehearsal configuration cannot select live mode")
    identity = config.get("identity", {})
    if not all(identity.get(key) for key in ("run_id", "window_id", "attempt_id")):
        raise ValueError("attempt identity is incomplete")
    controller = config.get("controller", {})
    refs = [controller.get("release_manifest")]
    refs.extend(controller.get("entrypoints", {}).values())
    inputs = config.get("inputs", {})
    refs.append(inputs.get("plan"))
    refs.append(inputs.get("historical_graph"))
    baseline = inputs.get("baseline", {})
    refs.extend([baseline.get("result"), baseline.get("raw")])
    refs.extend(inputs.get("authorization_receipts", []))
    limits = config.get("limits", {})
    refs.extend([limits.get("schedule"), limits.get("operation_timeouts_and_reserves")])
    for ref in refs:
        if not isinstance(ref, dict):
            raise ValueError("attempt configuration contains a missing reference")
        validate_attempt_reference(root, ref)
    if not inputs.get("authorization_receipts"):
        raise ValueError("offline rehearsal still requires explicit authorization provenance")
    return {
        "attempt_id": identity["attempt_id"],
        "mode": config["mode"],
        "reference_count": len(refs),
    }
