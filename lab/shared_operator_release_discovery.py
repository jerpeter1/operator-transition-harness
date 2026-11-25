"""Read-only catalog and operator admission survey for the retained cluster.

The trusted launcher supplies a bound, private kubeconfig and approved window.
This module cannot start infrastructure or mutate Kubernetes, and a candidate
record is never release support, hardware qualification, or permission to install.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import time
from typing import Callable
from typing import Callable
from urllib.parse import urlsplit

ISSUE = "OCPEDGE-3187"
CATALOG = "redhat-operators"
CATALOG_NS = "openshift-marketplace"
PACKAGES = {
    "Virtualization": ("kubevirt-hyperconverged", "openshift-cnv"),
    "Local Storage": ("local-storage-operator", "openshift-local-storage"),
    "SR-IOV": ("sriov-network-operator", "openshift-sriov-network-operator"),
}
DIGEST = re.compile(r"sha256:[a-f0-9]{64}\Z")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
CONTEXT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,253}\Z")
PINNED_IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9./:_-]{0,1023}@sha256:[a-f0-9]{64}\Z")
MAX_RESPONSE = 4 * 1024 * 1024


class Unavailable(ValueError):
    """The requested read or evidence did not bind to the approved source."""


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _need(ok: bool, reason: str) -> None:
    if not ok:
        raise Unavailable(reason)


def _named(value: object) -> bool:
    return isinstance(value, str) and bool(NAME.fullmatch(value))


def _digest(value: object) -> str | None:
    if not isinstance(value, str) or "@" not in value or not PINNED_IMAGE.fullmatch(value):
        return None
    return value.rsplit("@", 1)[1]


def _unique(pairs: list[tuple[str, object]]) -> dict:
    obj: dict = {}
    for key, value in pairs:
        _need(key not in obj, "duplicate response field")
        obj[key] = value
    return obj


@dataclass(frozen=True)
class Binding:
    attempt_id: str
    cluster_id: str
    payload_digest: str
    api_server: str
    context: str
    kubeconfig: Path
    kubeconfig_sha256: str
    oc: Path
    oc_sha256: str

    def validate(self) -> None:
        _need(_named(self.attempt_id) and _named(self.cluster_id) and isinstance(self.context, str)
              and bool(CONTEXT.fullmatch(self.context)), "invalid discovery identity")
        _need(isinstance(self.api_server, str) and not any(c.isspace() for c in self.api_server), "invalid API server text")
        url = urlsplit(self.api_server)
        _need(url.scheme == "https" and bool(url.hostname) and not url.username and not url.password
              and url.path in {"", "/"} and not url.query and not url.fragment, "invalid pinned API server")
        _need(bool(DIGEST.fullmatch(self.payload_digest)) and self.kubeconfig.is_absolute() and self.oc.is_absolute(),
              "discovery requires an exact payload and absolute paths")
        _need(all(re.fullmatch(r"[a-f0-9]{64}", val) for val in (self.kubeconfig_sha256, self.oc_sha256)),
              "expected kubeconfig and oc digests must be pinned")


def _file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_files(binding: Binding) -> None:
    _need(binding.kubeconfig.is_file() and not binding.kubeconfig.is_symlink(), "kubeconfig must be a private regular file")
    info = binding.kubeconfig.stat()
    _need(info.st_uid == os.getuid() and not stat.S_IMODE(info.st_mode) & 0o077
          and 0 < info.st_size <= MAX_RESPONSE, "kubeconfig must be bounded and owner-only")
    _need(sha(binding.kubeconfig.read_bytes()) == binding.kubeconfig_sha256, "kubeconfig scope changed")
    _need(_file_sha(binding.oc) == binding.oc_sha256, "discovery client source changed")


def _candidate(row: dict, package: str) -> dict:
    meta, status = row["metadata"], row["status"]
    _need(meta["name"] == package and status["packageName"] == package
          and status["catalogSource"] == CATALOG and status["catalogSourceNamespace"] == CATALOG_NS,
          "package belongs to a different source")
    channel = status["defaultChannel"]
    _need(_named(channel), "catalog default channel absent")
    matches = [candidate for candidate in status["channels"] if candidate["name"] == channel]
    _need(len(matches) == 1 and _named(matches[0]["currentCSV"]), "catalog channel is not unambiguous")
    candidate = matches[0]
    description = candidate["currentCSVDesc"]
    references = description.get("relatedImages", [])
    _need(isinstance(references, list), "candidate image metadata is malformed")
    images = sorted({ref for ref in references if _digest(ref)})
    return {"catalog": CATALOG, "channel": channel, "csv": candidate["currentCSV"],
            "related_digest_images": images, "unresolved_image_reference_count": sum(_digest(ref) is None for ref in references),
            "assessment": "Catalog candidate only; not an installed or supported operator"}


def _installed(subscriptions: dict, get_csv: Callable[[str], dict], package: str) -> dict:
    matches = [item for item in subscriptions["items"] if item.get("spec", {}).get("name") == package]
    _need(len(matches) <= 1, "subscription scope is ambiguous")
    if not matches:
        return {"assessment": "No matching subscription in the expected namespace"}
    item = matches[0]
    csv = item.get("status", {}).get("installedCSV")
    if not _named(csv):
        return {"assessment": "Subscription present but installed CSV not observed"}
    row = get_csv(csv)
    _need(row["metadata"]["name"] == csv, "installed CSV response does not bind to the subscription")
    refs = row["spec"].get("relatedImages", [])
    _need(isinstance(refs, list) and all(isinstance(ref, dict) for ref in refs), "installed operator image metadata is malformed")
    return {"assessment": "Installed CSV observed; runtime operand identity not independently verified", "csv": csv,
            "succeeded": row["status"].get("phase") == "Succeeded",
            "related_digest_images": sorted({ref["image"] for ref in refs if _digest(ref.get("image"))})}


def discover(binding: Binding, *, deadline: float, export: Callable[[str, bytes], None],
             run=subprocess.run, clock=time.monotonic, sleep=time.sleep) -> dict:
    """Collect private GET receipts and a bounded summary from the exact cluster."""
    binding.validate()
    _validate_files(binding)
    scope = [str(binding.oc), f"--kubeconfig={binding.kubeconfig}", f"--context={binding.context}",
             f"--server={binding.api_server}", "--insecure-skip-tls-verify=false", "--request-timeout=12s"]
    artifacts = {}
    issues = {}

    def get(role: str, resource: str, name: str | None = None, namespace: str | None = None, attempt: int = 1) -> dict:
        remaining = deadline - clock()
        if not math.isfinite(remaining) or remaining <= 0:
            raise TimeoutError("discovery phase deadline exhausted")
        argv = [*scope, "get", resource, *([name] if name else []), *(["-n", namespace] if namespace else []), "-o", "json"]
        result = run(argv, capture_output=True, timeout=min(remaining, 15), check=False)
        if result.returncode != 0:
            stderr = result.stderr if isinstance(result.stderr, bytes) else (result.stderr or "").encode()
            export(f"{role}-stderr-{attempt}.txt" if attempt > 1 else f"{role}-stderr.txt", stderr[:MAX_RESPONSE])
        _need(clock() <= deadline and result.returncode == 0 and isinstance(result.stdout, bytes)
              and 0 < len(result.stdout) <= MAX_RESPONSE, "bounded read did not return evidence")
        row = json.loads(result.stdout, object_pairs_hook=_unique)
        _need(isinstance(row, dict), "cluster read response was not an object")
        export(f"{role}.json", result.stdout)
        artifacts[role] = sha(result.stdout)
        return row

    def get_with_retry(role: str, resource: str, name: str, *, attempts: int = 3) -> dict:
        for attempt in range(1, attempts + 1):
            try:
                return get(role, resource, name, attempt=attempt)
            except (Unavailable, subprocess.SubprocessError):
                if attempt == attempts:
                    raise
                remaining = deadline - clock()
                if remaining <= 15:
                    raise
                sleep(min(10, remaining - 1))

    # Inspect the redacted minified config locally; do not export its contents or
    # permit dynamic credential commands/proxy endpoints to launch in this survey.
    budget = deadline - clock()
    _need(math.isfinite(budget) and budget > 0, "no discovery time remains")
    config = run([*scope[:3], "config", "view", "--minify", "-o", "json"],
                 capture_output=True, timeout=min(budget, 10), check=False)
    _need(clock() <= deadline and config.returncode == 0 and isinstance(config.stdout, bytes)
          and 0 < len(config.stdout) <= MAX_RESPONSE, "config scope could not be checked")
    view = json.loads(config.stdout, object_pairs_hook=_unique)
    _need(len(view.get("clusters", [])) == len(view.get("users", [])) == len(view.get("contexts", [])) == 1,
          "expected exactly one minified context")
    cluster = view["clusters"][0]["cluster"]
    user = view["users"][0]["user"]
    context = view["contexts"][0]
    _need(context["name"] == binding.context and context["context"].get("cluster") == view["clusters"][0]["name"]
          and context["context"].get("user") == view["users"][0]["name"] and cluster.get("server") == binding.api_server
          and not cluster.get("insecure-skip-tls-verify") and not cluster.get("proxy-url")
          and not ({"exec", "auth-provider", "tokenFile"} & set(user)), "unapproved API or dynamic credential configuration")

    version = get("platform", "clusterversions.config.openshift.io", "version")
    if version.get("spec", {}).get("clusterID") != binding.cluster_id:
        # The platform receipt remains private; no subsequent reads for a different cluster.
        raise Unavailable("cluster identity does not match the pinned cluster")
    status = version["status"]
    desired = status["desired"]
    anchor = status.get("history", [])
    _need(_digest(desired["image"]) == binding.payload_digest and _named(desired["version"])
          and anchor and anchor[0].get("state") == "Completed" and anchor[0].get("image") == desired["image"],
          "current payload is not the exact completed retained release")

    def checked(role: str, fn: Callable[[], dict]) -> dict:
        try:
            return fn()
        except (KeyError, TypeError, ValueError, TimeoutError, subprocess.SubprocessError):
            issues[role] = "Not observed or did not bind to expected scope"
            return {"assessment": "Unverified"}

    def observed_nodes() -> dict:
        rows = get("nodes", "nodes")["items"]
        _need(isinstance(rows, list) and bool(rows), "no current node inventory")
        resources = [item.get("status", {}).get("allocatable", {}) for item in rows]
        _need(all(isinstance(row, dict) for row in resources), "node allocatable data unknown")
        return {"nodes_observed": len(rows),
                "kvm_advertising_nodes": sum(str(row.get("devices.kubevirt.io/kvm", "0")).isdigit()
                                            and int(row.get("devices.kubevirt.io/kvm", 0)) > 0 for row in resources),
                "assessment": "Inventory only; does not qualify nested guests, hardware or a traffic peer"}

    def observed_catalog() -> dict:
        row = get("redhat-catalog", "catalogsources.operators.coreos.com", CATALOG, CATALOG_NS)
        _need(row["metadata"]["name"] == CATALOG and row["metadata"]["namespace"] == CATALOG_NS,
              "catalog instance did not match scope")
        image = row.get("spec", {}).get("image")
        return {"image_digest": _digest(image),
                "connection_ready": row.get("status", {}).get("connectionState", {}).get("lastObservedState") == "READY",
                "assessment": "Catalog inventory only; any mutable image reference remains unpinned"}

    catalog_source = checked("redhat-catalog", observed_catalog)
    nodes = checked("nodes", observed_nodes)
    operators = {}
    for index, (label, (package, namespace)) in enumerate(PACKAGES.items(), 1):
        catalog = checked(f"package-{index}", lambda: _candidate(
            get_with_retry(f"package-{index}", "packagemanifests.packages.operators.coreos.com", package), package))
        installed = checked(f"installed-{index}", lambda: _installed(
            get(f"subscriptions-{index}", "subscriptions.operators.coreos.com", namespace=namespace),
            lambda name: get(f"installed-{index}", "clusterserviceversions.operators.coreos.com", name, namespace), package))
        operators[label] = {"candidate": catalog, "installed": installed, "transition_qualification": "Not run"}
    result = {"schema": "ocpedge-retained-release-discovery-v1", "issue": ISSUE, "attempt_id": binding.attempt_id,
              "payload_version": desired["version"], "payload_digest": binding.payload_digest,
              "nodes": nodes, "catalog_source": catalog_source, "operators": operators, "issues": issues, "raw_receipt_sha256": artifacts,
              "runtime_mutation_authorized": False, "assessment": "Discovery only; no release, device, or transition qualification"}
    export("discovery-report.json", (json.dumps(result, sort_keys=True, indent=2) + "\n").encode())
    return result


def main() -> int:
    """Operator invocation after explicit discovery authorization; never controls power."""
    import sys
    from shared_operator_lab_transport import PrivateArtifacts

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binding", type=Path, required=True, help="existing private JSON binding")
    parser.add_argument("--evidence-directory", type=Path, required=True, help="existing fresh 0700 directory")
    parser.add_argument("--timeout-seconds", type=int, required=True)
    args = parser.parse_args()
    try:
        path = args.binding
        _need(path.is_absolute() and path.is_file() and not path.is_symlink(), "private binding must be a regular file")
        info = path.stat()
        _need(info.st_uid == os.getuid() and not stat.S_IMODE(info.st_mode) & 0o077
              and 0 < info.st_size <= MAX_RESPONSE, "binding must be bounded and owner-only")
        _need(0 < args.timeout_seconds <= 300 and args.evidence_directory.is_absolute()
              and args.evidence_directory.is_dir() and not any(args.evidence_directory.iterdir()),
              "survey requires a fresh evidence destination and at most five minutes")
        fields = json.loads(path.read_bytes(), object_pairs_hook=_unique)
        binding = Binding(**{**fields, "oc": Path(fields["oc"]), "kubeconfig": Path(fields["kubeconfig"])})
        discover(binding, deadline=time.monotonic() + args.timeout_seconds, export=PrivateArtifacts(args.evidence_directory))
    except (ValueError, KeyError, TypeError, OSError, RecursionError, subprocess.SubprocessError) as exc:
        # Keep the operator-facing reason bounded to one line. Collector checks
        # intentionally avoid echoing raw command output or credential material.
        reason = " ".join(str(exc).split())
        if not reason:
            reason = type(exc).__name__
        print(f"Discovery stopped: {type(exc).__name__}: {reason}; inspect private evidence if present.", file=sys.stderr)
        return 2
    print("Discovery receipts captured privately; no transition qualification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
