#!/usr/bin/env python3
"""Validate narrowly bound SNO node CSRs; read-only by default.

The identity plan pins ClusterVersion.spec.clusterID, exactly master-1/master-2, per-signer
requester/groups/usages, and out-of-band SPKI SHA-256 values. A pending CSR must
have been created after eligibilityStartUtc and within maxAgeSeconds. The
example plan intentionally has null pins and cannot pass validation.

Live read-only: python3 lab/approve-node-csrs.py --plan plan.json
Offline:       python3 lab/approve-node-csrs.py --plan plan.json --snapshot snapshot.json
Write:         python3 lab/approve-node-csrs.py --plan plan.json --approve --report new-report.json

Snapshot JSON has `clusterversion` (the ClusterVersion/version JSON object)
and `items` (the CSR list). The plan's `clusterID` binds the exact
`ClusterVersion.spec.clusterID` field, not Infrastructure.status.infrastructureName.
--approve is live-only and uses the existing
KUBECONFIG environment; no kubeconfig or credential is created or changed.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import datetime as dt
import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


TIMEOUT_SECONDS = 15
EXPECTED_NODES = ("master-1", "master-2")
SIGNERS = {
    "kubernetes.io/kube-apiserver-client-kubelet",
    "kubernetes.io/kubelet-serving",
}
SAFE_DNS_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


class Refusal(Exception):
    pass


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def run(argv: list[str], *, input_text: str | None = None) -> str:
    try:
        result = subprocess.run(
            argv, input=input_text, text=True, capture_output=True,
            timeout=TIMEOUT_SECONDS, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refusal(f"command failed or timed out: {argv[0]}") from exc
    if result.returncode:
        raise Refusal(f"command failed ({argv[0]}): {result.stderr.strip()[:300]}")
    return result.stdout


def load_json(path: Path) -> Any:
    try:
        with path.open(encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise Refusal(f"cannot read JSON file {path}") from exc


def parse_utc(value: Any, field: str) -> dt.datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise Refusal(f"{field} must be an RFC3339 UTC timestamp ending in Z")
    try:
        parsed = dt.datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise Refusal(f"invalid {field}") from exc
    return parsed.astimezone(dt.timezone.utc)


def require_str(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise Refusal(f"{field} is missing or invalid")
    return value


def safe_dns_subdomain(value: Any) -> bool:
    return (
        isinstance(value, str) and len(value) <= 253 and
        all(SAFE_DNS_LABEL.fullmatch(label) for label in value.split("."))
    )


def validate_plan(plan: Any) -> dict[str, Any]:
    if not isinstance(plan, dict):
        raise Refusal("identity plan must be a JSON object")
    cluster_id = require_str(plan.get("clusterID"), "clusterID")
    if cluster_id.lower() in {"null", "unbound", "example", "changeme"}:
        raise Refusal("clusterID is an unbound placeholder")
    start = parse_utc(plan.get("eligibilityStartUtc"), "eligibilityStartUtc")
    max_age = plan.get("maxAgeSeconds")
    if type(max_age) is not int or not (60 <= max_age <= 86400):
        raise Refusal("maxAgeSeconds must be an integer from 60 to 86400")
    nodes = plan.get("nodes")
    if not isinstance(nodes, dict) or set(nodes) != set(EXPECTED_NODES):
        raise Refusal("plan must bind exactly master-1 and master-2")
    for node_name in EXPECTED_NODES:
        node = nodes[node_name]
        if not isinstance(node, dict) or node.get("nodeName") != node_name:
            raise Refusal(f"{node_name} nodeName must exactly match its intended node")
        signer_rules = node.get("signers")
        if not isinstance(signer_rules, dict) or set(signer_rules) != SIGNERS:
            raise Refusal(f"{node_name} must bind both permitted signer policies")
        for signer, rule in signer_rules.items():
            if not isinstance(rule, dict):
                raise Refusal(f"invalid signer policy for {node_name}")
            pin = rule.get("spkiSha256")
            if not isinstance(pin, str) or not re.fullmatch(r"[0-9a-f]{64}", pin):
                raise Refusal(f"{node_name}/{signer} has no valid out-of-band SPKI pin")
            for field in ("permittedRequesters", "permittedGroups", "requiredGroups", "usages"):
                values = rule.get(field)
                if not isinstance(values, list) or not values or any(
                    not isinstance(item, str) or not item for item in values
                ):
                    raise Refusal(f"{node_name}/{signer}/{field} must be a non-empty string list")
                if len(values) != len(set(values)):
                    raise Refusal(f"duplicate value in {node_name}/{signer}/{field}")
            if not set(rule["requiredGroups"]).issubset(rule["permittedGroups"]):
                raise Refusal(f"required groups must be permitted for {node_name}/{signer}")
            sans = rule.get("sans")
            if signer.endswith("kubelet-serving"):
                if not isinstance(sans, dict) or set(sans) != {"dns", "ip"}:
                    raise Refusal(f"{node_name} serving policy needs exact dns and ip SAN lists")
                if any(not isinstance(sans[k], list) or not sans[k] for k in ("dns", "ip")):
                    raise Refusal(f"{node_name} serving SAN allowlists must be non-empty")
                for address in sans["ip"]:
                    try:
                        ipaddress.ip_address(address)
                    except (ValueError, TypeError) as exc:
                        raise Refusal(f"invalid IP SAN in {node_name} plan") from exc
                if any(not safe_dns_subdomain(name) for name in sans["dns"]):
                    raise Refusal(f"invalid DNS SAN in {node_name} plan")
                if len(sans["dns"]) != len(set(sans["dns"])) or len(sans["ip"]) != len(set(sans["ip"])):
                    raise Refusal(f"duplicate SAN in {node_name} plan")
            elif sans not in (None, {}):
                raise Refusal(f"client signer must not allow SANs for {node_name}")
    return {"clusterID": cluster_id, "start": start, "maxAge": max_age, "nodes": nodes}


def cluster_id_from_snapshot(obj: Any) -> str:
    if not isinstance(obj, dict):
        raise Refusal("ClusterVersion snapshot is not an object")
    value = obj.get("spec", {}).get("clusterID") if isinstance(obj.get("spec"), dict) else None
    value = require_str(value, "ClusterVersion.spec.clusterID")
    if value.lower() in {"null", "unbound", "example", "changeme"}:
        raise Refusal("observed ClusterVersion.spec.clusterID is invalid")
    return value


def get_cluster_id() -> str:
    data = json.loads(run(["oc", "get", "clusterversion", "version", "-o", "json"]))
    return cluster_id_from_snapshot(data)


def fetch_csrs() -> list[dict[str, Any]]:
    data = json.loads(run(["oc", "get", "csr", "-o", "json"]))
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise Refusal("CSR API response is malformed")
    return data["items"]


def csr_request(csr: dict[str, Any]) -> bytes:
    spec = csr.get("spec")
    if not isinstance(spec, dict):
        raise Refusal("CSR spec is missing")
    request = require_str(spec.get("request"), "spec.request")
    try:
        decoded = base64.b64decode(request, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise Refusal("CSR request is not valid base64") from exc
    if len(decoded) > 65536:
        raise Refusal("CSR request exceeds the size limit")
    return decoded


def openssl_csr_info(pem: bytes) -> tuple[set[str], set[str], set[str], str]:
    with tempfile.TemporaryDirectory(prefix="csr-check-") as tmp:
        csr_path = Path(tmp) / "request.pem"
        csr_path.write_bytes(pem)
        text = run(["openssl", "req", "-in", str(csr_path), "-noout", "-verify", "-subject", "-nameopt", "RFC2253", "-text"])
        subject_match = re.search(r"^subject=(.*)$", text, re.MULTILINE)
        if not subject_match:
            raise Refusal("OpenSSL did not return a CSR subject")
        parts = subject_match.group(1).split(",")
        attrs: dict[str, list[str]] = {}
        for part in parts:
            if "=" not in part:
                raise Refusal("CSR subject contains an unsupported attribute")
            key, value = part.split("=", 1)
            attrs.setdefault(key, []).append(value)
        if set(attrs) != {"CN", "O"} or any(len(v) != 1 for v in attrs.values()):
            raise Refusal("CSR subject must contain exactly one CN and one O")
        ext = parse_extensions(text)
        pubkey = run(["openssl", "req", "-in", str(csr_path), "-pubkey", "-noout"])
        try:
            der = subprocess.run(
                ["openssl", "pkey", "-pubin", "-outform", "DER"], input=pubkey.encode(),
                capture_output=True, timeout=TIMEOUT_SECONDS, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Refusal("cannot extract CSR public key") from exc
        if der.returncode:
            raise Refusal("cannot extract CSR public key")
        pin = hashlib.sha256(der.stdout).hexdigest()
        return set(f"{key}={value}" for key, values in attrs.items() for value in values), ext[0], ext[1], pin


def parse_extensions(text: str) -> tuple[set[str], set[str]]:
    marker = "Requested Extensions:"
    if marker not in text:
        return set(), set()
    section = text.split(marker, 1)[1].split("Signature Algorithm:", 1)[0]
    names: set[str] = set()
    sans: set[str] = set()
    current = ""
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if (stripped.startswith("X509v3 ") or stripped.startswith("Netscape ") or
                re.match(r"^\d+(?:\.\d+)+:", stripped)):
            name = stripped.split(":", 1)[0]
            if name.endswith(" critical"):
                name = name[:-9]
            names.add(name)
            current = name
            if ":" in stripped and stripped.rsplit(":", 1)[1].strip() and name.endswith("Subject Alternative Name"):
                stripped = stripped.rsplit(":", 1)[1].strip()
            else:
                continue
        elif current != "X509v3 Subject Alternative Name":
            continue
        if current == "X509v3 Subject Alternative Name":
            for value in stripped.split(","):
                value = value.strip()
                if value.startswith("DNS:"):
                    dns_name = value[4:]
                    if not safe_dns_subdomain(dns_name) or "DNS:" + dns_name in sans:
                        raise Refusal("invalid or duplicate DNS SAN in CSR")
                    sans.add("DNS:" + dns_name)
                elif value.startswith("IP Address:"):
                    try:
                        ip_san = "IP:" + str(ipaddress.ip_address(value[len("IP Address:"):]))
                        if ip_san in sans:
                            raise Refusal("duplicate IP SAN in CSR")
                        sans.add(ip_san)
                    except ValueError as exc:
                        raise Refusal("invalid IP SAN in CSR") from exc
                else:
                    raise Refusal("CSR contains a forbidden SAN type")
    return names, sans


def check_metadata(csr: Any) -> tuple[str, str, str]:
    if not isinstance(csr, dict):
        raise Refusal("CSR item is not an object")
    metadata = csr.get("metadata")
    if not isinstance(metadata, dict):
        raise Refusal("CSR metadata is missing")
    name = metadata.get("name")
    uid = metadata.get("uid")
    rv = metadata.get("resourceVersion")
    if not safe_dns_subdomain(name):
        raise Refusal("CSR metadata.name is unsafe or malformed")
    if not isinstance(uid, str) or not uid or not isinstance(rv, str) or not rv:
        raise Refusal(f"{name} is missing UID or resourceVersion")
    return name, uid, rv


def classify_pending(csr: Any) -> tuple[bool, str]:
    name, _, _ = check_metadata(csr)
    status = csr.get("status", {})
    if not isinstance(status, dict):
        raise Refusal(f"{name} status is malformed")
    conditions = status.get("conditions", [])
    if not isinstance(conditions, list):
        raise Refusal(f"{name} conditions are malformed")
    if not conditions:
        return True, name
    if len(conditions) == 1 and isinstance(conditions[0], dict):
        condition = conditions[0]
        if isinstance(condition.get("type"), str) and condition.get("type") in {"Approved", "Denied", "Failed"} and condition.get("status") == "True":
            return False, name
    raise Refusal(f"{name} has ambiguous or malformed CSR conditions")


def check_pending_and_metadata(csr: Any) -> tuple[str, str, str]:
    name, uid, rv = check_metadata(csr)
    pending, _ = classify_pending(csr)
    if not pending:
        raise Refusal(f"{name} is already decided")
    return name, uid, rv


def check_csr(csr: Any, policy: dict[str, Any], now: dt.datetime) -> dict[str, Any]:
    name, uid, rv = check_pending_and_metadata(csr)
    metadata = csr["metadata"]
    created = parse_utc(metadata.get("creationTimestamp"), f"{name}.creationTimestamp")
    if created < policy["start"] or created > now or (now - created).total_seconds() > policy["maxAge"]:
        raise Refusal(f"{name} is outside the configured creation-time window")
    spec = csr.get("spec")
    if not isinstance(spec, dict):
        raise Refusal(f"{name} has no spec")
    signer = require_str(spec.get("signerName"), f"{name}.signerName")
    if signer not in SIGNERS:
        raise Refusal(f"{name} uses a forbidden signer")
    subject, extensions, sans, key_pin = openssl_csr_info(csr_request(csr))
    matching: list[tuple[str, dict[str, Any]]] = []
    for node_name in EXPECTED_NODES:
        rule = policy["nodes"][node_name]["signers"][signer]
        expected_subject = {"O=system:nodes", f"CN=system:node:{node_name}"}
        if subject == expected_subject and key_pin == rule["spkiSha256"]:
            matching.append((node_name, rule))
    if len(matching) != 1:
        raise Refusal(f"{name} subject/key does not uniquely match a pinned intended node")
    node_name, rule = matching[0]
    if spec.get("username") not in rule["permittedRequesters"]:
        raise Refusal(f"{name} requester is not permitted for {node_name}")
    groups = spec.get("groups")
    if not isinstance(groups, list) or any(not isinstance(g, str) for g in groups) or len(groups) != len(set(groups)):
        raise Refusal(f"{name} requester groups are malformed")
    if not set(groups).issubset(rule["permittedGroups"]) or not set(rule["requiredGroups"]).issubset(groups):
        raise Refusal(f"{name} requester groups do not match policy for {node_name}")
    usages = spec.get("usages")
    if not isinstance(usages, list) or any(not isinstance(value, str) for value in usages) or sorted(usages) != sorted(rule["usages"]):
        raise Refusal(f"{name} usages do not exactly match policy")
    expected_ext = set()
    expected_sans: set[str] = set()
    if signer.endswith("kubelet-serving"):
        expected_ext = {"X509v3 Subject Alternative Name"}
        expected_sans = {"DNS:" + value for value in rule["sans"]["dns"]}
        expected_sans |= {"IP:" + str(ipaddress.ip_address(value)) for value in rule["sans"]["ip"]}
    if extensions != expected_ext or sans != expected_sans:
        raise Refusal(f"{name} CSR extensions or SANs do not exactly match policy")
    return {"name": name, "uid": uid, "resourceVersion": rv, "node": node_name, "signer": signer}


def approve_one(item: dict[str, Any], cluster_id: str) -> None:
    if get_cluster_id() != cluster_id:
        raise Refusal("cluster identity changed immediately before approval")
    current = None
    for candidate in fetch_csrs():
        if not isinstance(candidate, dict) or not isinstance(candidate.get("metadata"), dict):
            raise Refusal("CSR list became malformed immediately before approval")
        if candidate["metadata"].get("name") == item["name"]:
            if current is not None:
                raise Refusal("duplicate target CSR in immediate pre-write read")
            current = candidate
    if current is None:
        raise Refusal(f"{item['name']} disappeared immediately before approval")
    name, uid, rv = check_pending_and_metadata(current)
    if name != item["name"] or uid != item["uid"] or rv != item["resourceVersion"] or current.get("spec") != item["spec"]:
        raise Refusal(f"{name} changed immediately before approval; no write issued")
    body = {
        "apiVersion": "certificates.k8s.io/v1",
        "kind": "CertificateSigningRequest",
        "metadata": {"name": name, "uid": uid, "resourceVersion": rv},
        "spec": item["spec"],
        "status": {"conditions": [{
            "type": "Approved", "status": "True", "reason": "IdentityVerified",
            "message": "Approved by the pinned transition readiness identity policy",
            "lastUpdateTime": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        }]},
    }
    url = f"/apis/certificates.k8s.io/v1/certificatesigningrequests/{name}/approval"
    run(["oc", "replace", "--raw", url, "-f", "-"], input_text=json.dumps(body))


def persist_report(stream: Any, report: dict[str, Any]) -> None:
    stream.seek(0)
    stream.truncate()
    json.dump(report, stream, indent=2, sort_keys=True)
    stream.write("\n")
    stream.flush()
    os.fsync(stream.fileno())


def reserve_report(path: Path, report: dict[str, Any]):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    stream = os.fdopen(descriptor, "w+", encoding="utf-8")
    persist_report(stream, report)
    return stream


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--snapshot", type=Path, help="offline ClusterVersion JSON + CSR list snapshot")
    parser.add_argument("--approve", action="store_true", help="approve fully validated live CSRs (writes to cluster)")
    parser.add_argument("--allow-empty", action="store_true", help="allow a valid empty CSR list in a bounded join poll; never implies node readiness")
    parser.add_argument("--validate-plan-only", action="store_true", help="validate local bindings without API access or writes")
    parser.add_argument("--report", type=Path, help="reserve a new mode-0600 JSON report (existing files are refused)")
    args = parser.parse_args(argv)
    report = None
    report_stream = None
    try:
        if args.validate_plan_only and (args.approve or args.snapshot or args.report):
            raise Refusal("plan-only validation cannot approve, read snapshots or write reports")
        if args.snapshot and args.approve:
            raise Refusal("--approve is forbidden with --snapshot")
        if args.approve and not os.environ.get("KUBECONFIG"):
            raise Refusal("--approve requires the existing KUBECONFIG environment setting")
        if args.approve and not args.report:
            raise Refusal("--approve requires a new --report path reserved before any approval write")
        plan = validate_plan(load_json(args.plan))
        if args.validate_plan_only:
            print(json.dumps({"mode": "plan-validation-only", "writes": []}))
            return 0
        now = utc_now()
        if args.snapshot:
            snapshot = load_json(args.snapshot)
            if not isinstance(snapshot, dict):
                raise Refusal("snapshot must be an object")
            cluster_id = cluster_id_from_snapshot(snapshot.get("clusterversion"))
            csrs = snapshot.get("items")
        else:
            cluster_id = get_cluster_id()
            csrs = fetch_csrs()
        if cluster_id != plan["clusterID"]:
            raise Refusal("observed clusterID does not match the pinned plan")
        if not isinstance(csrs, list) or (not csrs and not args.allow_empty):
            raise Refusal("no CSR candidates were returned")
        reviewed = []
        terminal = []
        names: set[str] = set()
        for csr in csrs:
            pending, csr_name = classify_pending(csr)
            if not pending:
                terminal.append(csr_name)
                continue
            item = check_csr(csr, plan, now)
            if item["name"] in names:
                raise Refusal("duplicate CSR name in candidate batch")
            names.add(item["name"])
            item["spec"] = csr["spec"]
            reviewed.append(item)
        report = {"clusterID": cluster_id, "mode": "approve" if args.approve else ("snapshot" if args.snapshot else "live-read-only"),
                  "reviewed": [{k: v for k, v in item.items() if k != "spec"} for item in reviewed],
                  "alreadyDecided": terminal,
                  "writes": []}
        if args.report:
            try:
                report_stream = reserve_report(args.report, report)
            except OSError as exc:
                raise Refusal(f"cannot reserve new mode-0600 report before approval: {exc}") from exc
        if args.approve:
            for item in reviewed:
                approve_one(item, cluster_id)
                report["writes"].append({"name": item["name"], "uid": item["uid"], "resourceVersion": item["resourceVersion"]})
                persist_report(report_stream, report)
        output = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if report_stream:
            persist_report(report_stream, report)
        else:
            sys.stdout.write(output)
        return 0
    except (Refusal, json.JSONDecodeError) as exc:
        if args.approve and report is not None:
            report["refusal"] = str(exc)
            if report_stream:
                persist_report(report_stream, report)
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    finally:
        if report_stream:
            report_stream.close()


if __name__ == "__main__":
    raise SystemExit(main())
