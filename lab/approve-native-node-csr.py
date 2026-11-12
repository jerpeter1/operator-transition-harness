#!/usr/bin/env python3
"""Verify and optionally approve one current native kubelet CSR.

This separate standard-enrollment path is scoped to the two fresh gobase join
nodes. It loads the private prepared-input plan, refreshes the host-key binding
from the libvirt serial log, then observes the guest identity, kubelet process,
and current journal request over strict SSH. Dry-run is the default;
--approve is live-only and uses UID/resourceVersion guarded raw approval. It
never exports a guest key.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import importlib.util
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parent
APPROVER_PATH = BASE / "approve-node-csrs.py"
if not APPROVER_PATH.is_file():
    for parent in BASE.parents:
        candidate = parent / "repos" / "transition-readiness" / "lab" / "approve-node-csrs.py"
        if candidate.is_file():
            APPROVER_PATH = candidate
            break
_SPEC = importlib.util.spec_from_file_location("strict_node_csr", APPROVER_PATH)
_strict = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(_strict)
CLIENT = "kubernetes.io/kube-apiserver-client-kubelet"
SERVING = "kubernetes.io/kubelet-serving"
SIGNERS = {"client": CLIENT, "serving": SERVING}
NODES = {"master-1", "master-2"}
MAX_AGE = 900


class Refusal(Exception):
    pass


def need(cond: bool, message: str) -> None:
    if not cond:
        raise Refusal(message)


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise Refusal(f"cannot read JSON input {path}") from exc


def utc(value: Any, field: str) -> dt.datetime:
    need(isinstance(value, str), f"{field} must be an RFC3339 timestamp")
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise Refusal(f"{field} is invalid") from exc
    need(parsed.tzinfo is not None, f"{field} must include a timezone")
    return parsed.astimezone(dt.timezone.utc)


def plan_node(plan: Any, node: str) -> tuple[str, dict[str, Any]]:
    need(isinstance(plan, dict), "plan must be a JSON object")
    need(isinstance(plan.get("clusterID"), str) and bool(plan["clusterID"]), "plan clusterID is required")
    nodes = plan.get("nodes")
    if isinstance(nodes, list):
        nodes = {x.get("hostname"): x for x in nodes if isinstance(x, dict) and x.get("hostname") in NODES}
    need(isinstance(nodes, dict) and set(nodes) == NODES, "plan must bind exactly master-1 and master-2")
    source = nodes[node]
    need(isinstance(source, dict) and source.get("hostname") == node and isinstance(source.get("uuid"), str) and isinstance(source.get("ip"), str), f"plan entry for {node} lacks exact hostname/UUID/IP")
    # Stable facts come from the reviewed prepared-inputs plan. Current boot,
    # process, and serial key facts are gathered anew over pinned SSH below.
    rule = {
        "hostname": node, "domainUUID": source["uuid"], "ip": source["ip"],
        "hostKeyAlias": f"gobase-{node}", "baseDomain": plan.get("base_domain"),
        "bootstrapUsername": "system:serviceaccount:openshift-machine-config-operator:node-bootstrapper",
        "bootstrapGroups": ["system:authenticated", "system:serviceaccounts", "system:serviceaccounts:openshift-machine-config-operator"],
        "clientUsages": ["digital signature", "client auth"],
        "servingUsages": ["digital signature", "server auth"],
        "servingSans": None,
    }
    need(plan.get("cluster") == "gobase" and plan.get("base_domain") == "test.metalkube.org", "fresh gobase cluster plan does not match the reviewed cluster/domain")
    return plan["clusterID"], rule


def guest_fields(text: Any) -> dict[str, str]:
    need(isinstance(text, str), "strict SSH guest_identity must be text")
    result = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if k in {"hostname", "uuid", "boot_id"}:
                need(k not in result, "guest identity contains duplicate fields")
                result[k] = v
    need(set(result) == {"hostname", "uuid", "boot_id"}, "guest identity lacks hostname/UUID/boot_id")
    return result


def verify_provenance(node: str, rule: dict[str, Any], evidence: Any, signer: str) -> dict[str, Any]:
    need(isinstance(evidence, dict), "evidence must be a JSON object")
    ident, proc, journal = (evidence.get(k) for k in ("identity", "kubelet_process", "request_journal"))
    need(isinstance(ident, dict) and ident.get("strict_ssh_exit") == 0 and ident.get("private_key_exported") is False and ident.get("ssh_policy_weakened") is False, "strict SSH provenance is absent or unsafe")
    binding = ident.get("public_key_binding")
    need(isinstance(binding, dict), "trusted serial SSH host-key binding is missing")
    need(binding.get("alias") == rule["hostKeyAlias"] and isinstance(binding.get("domain_uuid"), str) and binding["domain_uuid"].lower() == rule["domainUUID"].lower(), "serial host-key provenance is for a different alias or domain UUID")
    need(binding.get("hostname") == node, "serial host-key provenance hostname mismatch")
    keys = binding.get("keys")
    need(isinstance(keys, list) and bool(keys) and all(isinstance(k, dict) and isinstance(k.get("fingerprint"), str) for k in keys), "trusted serial SSH host-key fingerprints are missing")
    if rule.get("hostKeyFingerprint"):
        need(any(k["fingerprint"] == rule["hostKeyFingerprint"] for k in keys), "pinned serial SSH host-key fingerprint mismatch")
    guest = guest_fields(ident.get("guest_identity"))
    need(guest["hostname"] == node and guest["uuid"].lower() == rule["domainUUID"].lower() and guest["boot_id"] == binding.get("boot_id"), "strict SSH guest identity differs from serial provenance")
    need(isinstance(proc, dict), "current kubelet process evidence is missing")
    need(type(proc.get("pid")) is int and proc["pid"] > 1 and str(proc.get("start_ticks", "")).isdigit() and re.fullmatch(r"[0-9a-f]{64}", str(proc.get("cmdline_sha256", ""))) and proc.get("boot_id") == binding.get("boot_id"), "current kubelet PID/start/cmdline/boot evidence is invalid")
    need(isinstance(journal, dict), "local kubelet CSR creation journal is missing")
    need(isinstance(journal.get("boot_id"), str) and journal["boot_id"].replace("-", "").lower() == binding.get("boot_id", "").replace("-", "").lower() and str(journal.get("pid")) == str(proc["pid"]), "CSR journal is not from the current planned kubelet process")
    need(journal.get("signer") == signer, "journal signer differs from requested signer")
    created = utc(journal.get("created_utc"), "request_journal.created_utc")
    now = dt.datetime.now(dt.timezone.utc)
    need(created <= now and (now - created).total_seconds() <= MAX_AGE, "journaled CSR is not fresh for the current boot")
    name = journal.get("csr_name")
    need(isinstance(name, str) and re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", name), "journaled CSR name is invalid")
    return {"name": name, "created": created}


def snapshot_csr(snapshot: Any, name: str) -> dict[str, Any]:
    items = snapshot.get("items") if isinstance(snapshot, dict) else None
    need(isinstance(items, list), "snapshot.items must be a CSR list")
    matches = [x for x in items if isinstance(x, dict) and isinstance(x.get("metadata"), dict) and x["metadata"].get("name") == name]
    need(len(matches) == 1, "journaled CSR must occur exactly once in the current CSR list")
    return matches[0]


def derive_serving_sans(node_obj: Any, node: str, rule: dict[str, Any], guest_addresses: Any) -> dict[str, list[str]]:
    """Mirror pinned kubelet addressesToHostnamesAndIPs for the reviewed Node."""
    need(isinstance(node_obj, dict) and node_obj.get("metadata", {}).get("name") == node, "serving CSR requires the exact live Node object")
    system_uuid = node_obj.get("status", {}).get("nodeInfo", {}).get("systemUUID")
    need(isinstance(system_uuid, str) and system_uuid.lower() == rule["domainUUID"].lower(), "Node.systemUUID differs from the planned guest UUID")
    addresses = node_obj.get("status", {}).get("addresses")
    need(isinstance(addresses, list) and len(addresses) == 2, "serving SANs refuse unknown or unconfirmed Node addresses")
    normalized = {(a.get("type"), a.get("address")) for a in addresses if isinstance(a, dict)}
    expected = {("Hostname", node), ("InternalIP", rule["ip"])}
    need(normalized == expected and len(normalized) == len(addresses), "Node addresses are not exactly the planned hostname and InternalIP")
    need(isinstance(guest_addresses, list) and rule["ip"] in set(guest_addresses), "trusted guest does not own the planned Node InternalIP")
    # The cached source maps NodeHostName to DNS unless it parses as an IP,
    # and InternalIP/ExternalIP to IP. This exact Node check rejects other
    # address types until a trusted guest observation confirms them.
    return {"dns": [node], "ip": [rule["ip"]]}


def csr_key_family(pem: bytes) -> str:
    """Return RSA vs other from OpenSSL's signed CSR public-key algorithm."""
    with tempfile.TemporaryDirectory(prefix="native-csr-keytype-") as temp:
        path = Path(temp) / "request.pem"
        path.write_bytes(pem)
        try:
            result = subprocess.run(["openssl", "req", "-in", str(path), "-noout", "-text"], capture_output=True, text=True, timeout=15, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise Refusal("cannot inspect native CSR public-key algorithm") from exc
    need(result.returncode == 0, "cannot inspect native CSR public-key algorithm")
    match = re.search(r"^\s*Public Key Algorithm:\s*(\S+)\s*$", result.stdout, re.MULTILINE)
    need(match is not None, "CSR public-key algorithm is unavailable")
    algorithm = match.group(1)
    if algorithm in {"rsaEncryption", "rsassaPss"}:
        return "rsa"
    if algorithm in {"id-ecPublicKey", "ED25519", "ED448", "X25519", "X448"}:
        return "other"
    raise Refusal("native CSR uses an unsupported public-key algorithm")


def verify_csr(csr: dict[str, Any], node: str, rule: dict[str, Any], journal: dict[str, Any], signer: str, now: dt.datetime) -> dict[str, Any]:
    name, uid, rv = _strict.check_pending_and_metadata(csr)
    need(name == journal["name"], "CSR name differs from local creation journal")
    metadata = csr["metadata"]
    created = _strict.parse_utc(metadata.get("creationTimestamp"), f"{name}.creationTimestamp")
    need(abs((journal["created"] - created).total_seconds()) <= 5 and created <= now and (now-created).total_seconds() <= MAX_AGE, "API CSR timestamp does not match a fresh current-boot journal entry")
    spec = csr.get("spec")
    need(isinstance(spec, dict), "CSR spec is missing")
    expected_signer = SIGNERS[signer]
    need(spec.get("signerName") == expected_signer, "CSR signerName differs from requested native signer")
    expected_username = rule["bootstrapUsername"] if signer == "client" else f"system:node:{node}"
    expected_groups = rule["bootstrapGroups"] if signer == "client" else ["system:nodes", "system:authenticated"]
    need(spec.get("username") == expected_username, "CSR username differs from the native bootstrap/node requester")
    groups = spec.get("groups")
    need(isinstance(groups, list) and len(groups) == len(set(groups)) and set(groups) == set(expected_groups), "CSR groups differ from exact native requester groups")
    subject, extensions, sans, key_hash = _strict.openssl_csr_info(_strict.csr_request(csr))
    if signer == "serving":
        need(isinstance(rule.get("servingSans"), dict), "serving SAN policy has not been derived from the live Node and trusted guest")
        # Pinned DefaultKubeletServingGetUsages adds keyEncipherment only for RSA.
        usages = ["digital signature", "server auth"]
        if csr_key_family(_strict.csr_request(csr)) == "rsa":
            usages.append("key encipherment")
    else:
        usages = rule["clientUsages"]
    actual_usages = spec.get("usages")
    need(isinstance(actual_usages, list) and len(actual_usages) == len(set(actual_usages)) and set(actual_usages) == set(usages), "CSR usages differ from exact native signer usages")
    need(subject == {"O=system:nodes", f"CN=system:node:{node}"}, "CSR subject does not identify the intended node")
    if signer == "client":
        need(not extensions and not sans, "client CSR must not contain extensions or SANs")
    else:
        san_policy = rule["servingSans"]
        expected_sans = {"DNS:" + x for x in san_policy["dns"]}
        expected_sans |= {"IP:" + str(ipaddress.ip_address(x)) for x in san_policy["ip"]}
        need(extensions == {"X509v3 Subject Alternative Name"} and sans == expected_sans, "serving CSR SANs differ from exact plan")
    return {"name": name, "uid": uid, "resourceVersion": rv, "creationTimestamp": metadata["creationTimestamp"], "journalCreatedUtc": journal["created"].isoformat().replace("+00:00", "Z"), "spec": spec, "spkiSha256": key_hash, "signer": expected_signer, "node": node}


def observe_guest(common: Any, node: str, index: int, rule: dict[str, Any], signer: str) -> dict[str, Any]:
    """Fetch current guest identity/process/journal through host-pinned SSH."""
    identity_path = common.HERE / f"node-{index}-ssh-identity.json"
    ident = read_json(identity_path)
    binding = ident.get("public_key_binding", {})
    need(ident.get("strict_ssh_exit") == 0 and binding.get("alias") == rule["hostKeyAlias"] and binding.get("domain_uuid", "").lower() == rule["domainUUID"].lower(), "fresh serial-bound SSH identity receipt is missing or wrong")
    keys = binding.get("keys")
    need(isinstance(keys, list) and bool(keys), "serial-bound guest host-key evidence is missing")
    payload = base64.b64encode(json.dumps({"node": node, "ip": rule["ip"], "alias": rule["hostKeyAlias"], "signer": SIGNERS[signer]}).encode()).decode()
    host_script = r'''import base64,json,pathlib,subprocess,datetime
c=json.loads(base64.b64decode("PAYLOAD")); b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111'); i=int(c['node'].split('-')[1]); known=str(b/('known_hosts.master-'+str(i)))
guest=r"""import pathlib,subprocess,json,hashlib,datetime,re,base64
def out(a):return subprocess.check_output(a,text=True,timeout=12).strip()
boot=out(['cat','/proc/sys/kernel/random/boot_id']);host=out(['hostname']);uuid=out(['cat','/sys/class/dmi/id/product_uuid'])
pid=int(out(['systemctl','show','kubelet','--property=MainPID','--value']));proc=pathlib.Path('/proc')/str(pid);st=(proc/'stat').read_text().split();cmd=(proc/'cmdline').read_bytes();assert st[2]!='Z'
ips=[]
for line in out(['ip','-o','-4','addr','show','scope','global']).splitlines():
 fields=line.split();
 if 'inet' in fields:ips.append(fields[fields.index('inet')+1].split('/')[0])
j=subprocess.run(['journalctl','-u','kubelet','--since','-15 minutes','--no-pager','-o','json'],text=True,capture_output=True,timeout=20);assert j.returncode==0
events=[]
for line in j.stdout.splitlines():
 try:x=json.loads(line)
 except json.JSONDecodeError:continue
 msg=x.get('MESSAGE','')
 if 'Certificate signing request created' in msg:events.append({'boot_id':x.get('_BOOT_ID'),'pid':x.get('_PID'),'unit':x.get('_SYSTEMD_UNIT'),'time_us':x.get('__REALTIME_TIMESTAMP'),'message':msg})
client_chain=[]
if 'CSIGNER'=='kubernetes.io/kubelet-serving':
 certdir=pathlib.Path('/var/lib/kubelet/pki').resolve(strict=True);current=certdir/'kubelet-client-current.pem';assert current.is_symlink(),'client current cert is not the native current symlink'
 resolved=current.resolve(strict=True);assert resolved.is_relative_to(certdir),'current client cert target escaped cert directory'
 inside=False;block=[]
 with resolved.open('rb') as f:
  for line in f:
   if not inside:
    if line.startswith(b'-----BEGIN CERTIFICATE-----'):inside=True;block=[line]
    elif line.startswith(b'-----BEGIN ') and client_chain:break
    elif line.strip() and not client_chain:raise RuntimeError('client certificate file does not begin with a leaf certificate')
   else:
    block.append(line)
    if line.startswith(b'-----END CERTIFICATE-----'):
     der=base64.b64decode(b''.join(x.strip() for x in block if not x.startswith(b'-----')),validate=True);client_chain.append(hashlib.sha256(der).hexdigest());inside=False;block=[]
 assert client_chain and not inside,'no complete native client certificate chain found'
print(json.dumps({'hostname':host,'uuid':uuid,'boot_id':boot,'addresses':sorted(set(ips)),'kubelet':{'pid':pid,'start_ticks':st[21],'cmdline_sha256':hashlib.sha256(cmd).hexdigest(),'boot_id':boot},'journal':events,'client_chain_sha256':client_chain}))""".replace('CSIGNER',c['signer'])
argv=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+known,'-o','HostKeyAlias='+c['alias'],'-o','ConnectTimeout=10','core@'+c['ip'],'sudo python3 -']
r=subprocess.run(argv,input=guest,text=True,capture_output=True,timeout=35);assert r.returncode==0,'Strict current guest observation failed'
print(json.dumps(json.loads(r.stdout)))'''.replace("PAYLOAD", payload)
    raw = common.host_python(host_script, 60)
    need(raw.get("hostname") == node and isinstance(raw.get("uuid"), str) and raw["uuid"].lower() == rule["domainUUID"].lower(), "strict SSH current guest hostname/UUID differs from plan")
    need(raw.get("boot_id") == binding.get("boot_id"), "current guest boot ID differs from current trusted serial host-key block")
    process = raw.get("kubelet")
    need(isinstance(process, dict) and process.get("boot_id") == raw["boot_id"], "current kubelet process is not bound to current guest boot")
    pattern = re.compile(r'logger="' + re.escape(SIGNERS[signer]) + r'".*?csr="([a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?)"')
    candidates = []
    for event in raw.get("journal", []):
        if not isinstance(event, dict) or event.get("unit") != "kubelet.service" or str(event.get("pid")) != str(process.get("pid")) or str(event.get("boot_id", "")).replace("-", "").lower() != str(raw["boot_id"]).replace("-", "").lower():
            continue
        match = pattern.search(event.get("message", ""))
        if not match:
            continue
        stamp = dt.datetime.fromtimestamp(int(event["time_us"]) / 1_000_000, dt.timezone.utc)
        if 0 <= (dt.datetime.now(dt.timezone.utc) - stamp).total_seconds() <= MAX_AGE:
            candidates.append((stamp, match.group(1)))
    need(candidates, f"no current kubelet journal event created a {signer} CSR under this boot/PID")
    stamp, csr_name = max(candidates)
    return {"identity": ident, "guest_addresses": raw.get("addresses"), "guest_client_chain_sha256": raw.get("client_chain_sha256", []), "kubelet_process": process, "request_journal": {"csr_name": csr_name, "boot_id": raw["boot_id"], "pid": process["pid"], "start_ticks": process["start_ticks"], "signer": signer, "created_utc": stamp.isoformat().replace("+00:00", "Z")}}


def fetch_live(common: Any) -> tuple[str, list[dict[str, Any]]]:
    capture = common.api({"cluster": ["get", "clusterversion", "version", "-o", "json"], "csrs": ["get", "csr", "-o", "json"]})["captures"]
    need(capture["cluster"]["exit"] == 0 and capture["csrs"]["exit"] == 0, "live cluster identity/CSR reads failed")
    cluster = json.loads(capture["cluster"]["stdout"])
    csr_list = json.loads(capture["csrs"]["stdout"])
    need(isinstance(csr_list, dict) and isinstance(csr_list.get("items"), list), "live CSR list is malformed")
    return _strict.cluster_id_from_snapshot(cluster), csr_list["items"]


def fetch_serving_context(common: Any, node: str) -> tuple[dict[str, Any], str]:
    captured = common.api({
        "node": ["get", "node", node, "-o", "json"],
        "client_ca": ["-n", "openshift-kube-apiserver", "get", "configmap", "client-ca", "-o", r"jsonpath={.data.ca-bundle\.crt}"],
    })["captures"]
    need(captured["node"]["exit"] == 0 and captured["client_ca"]["exit"] == 0, "live Node or public API client-CA read failed")
    node_obj = json.loads(captured["node"]["stdout"])
    ca_bundle = captured["client_ca"]["stdout"]
    need(isinstance(ca_bundle, str) and "BEGIN CERTIFICATE" in ca_bundle, "live client-CA bundle is empty")
    return node_obj, ca_bundle


def pem_chain_der_hashes(pem: bytes) -> list[str]:
    blocks = re.findall(rb"-----BEGIN CERTIFICATE-----\s*.*?-----END CERTIFICATE-----\s*", pem, re.S)
    need(blocks and pem.startswith(blocks[0]) and pem[len(b"".join(blocks)):].strip() == b"", "certificate chain must contain only ordered PEM certificate blocks")
    hashes = []
    for block in blocks:
        try:
            der = base64.b64decode(b"".join(block.splitlines()[1:-1]), validate=True)
        except (ValueError, base64.binascii.Error) as exc:
            raise Refusal("certificate chain contains invalid PEM base64") from exc
        need(bool(der), "certificate chain contains an empty certificate")
        hashes.append(hashlib.sha256(der).hexdigest())
    return hashes


def confirm_issued_client_identity(csr: dict[str, Any], node: str, name: str, uid: str, ca_bundle: str, guest_chain_sha256: Any) -> dict[str, Any]:
    actual_name, actual_uid, _ = _strict.check_metadata(csr)
    need((actual_name, actual_uid) == (name, uid), "serving CSR client identity name/UID changed")
    need(csr.get("spec", {}).get("signerName") == CLIENT, "serving verification's client CSR uses a different signer")
    client_spec = csr.get("spec", {})
    need(client_spec.get("username") == "system:serviceaccount:openshift-machine-config-operator:node-bootstrapper", "prior client CSR requester is not the expected node bootstrapper")
    client_groups = client_spec.get("groups")
    need(isinstance(client_groups, list) and len(client_groups) == len(set(client_groups)) and set(client_groups) == {"system:serviceaccounts", "system:serviceaccounts:openshift-machine-config-operator", "system:authenticated"}, "prior client CSR groups differ from native bootstrap identity")
    client_usages = client_spec.get("usages")
    need(isinstance(client_usages, list) and len(client_usages) == len(set(client_usages)) and set(client_usages) == {"digital signature", "client auth"}, "prior client CSR usages differ from observed native request")
    conditions = csr.get("status", {}).get("conditions", [])
    need(isinstance(conditions, list) and any(isinstance(c, dict) and c.get("type") == "Approved" and c.get("status") == "True" for c in conditions) and not any(isinstance(c, dict) and c.get("type") in {"Denied", "Failed"} and c.get("status") == "True" for c in conditions), "serving verification requires a non-denied approved client CSR")
    cert = csr.get("status", {}).get("certificate")
    need(isinstance(cert, str) and cert, "serving verification requires an issued client certificate")
    try:
        cert_bytes = base64.b64decode(cert, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise Refusal("issued client certificate is not valid API base64") from exc
    chain_hashes = pem_chain_der_hashes(cert_bytes)
    need(isinstance(ca_bundle, str) and "-----BEGIN CERTIFICATE-----" in ca_bundle, "trusted API client CA bundle is missing")
    need(guest_chain_sha256 == chain_hashes, "guest kubelet-client-current.pem leaf/chain differs from the issued API client certificate")
    req_subject, _, _, req_key = _strict.openssl_csr_info(_strict.csr_request(csr))
    need(req_subject == {"O=system:nodes", f"CN=system:node:{node}"}, "previous issued client CSR subject is not this node")
    try:
        with tempfile.TemporaryDirectory(prefix="issued-kubelet-client-") as temp:
            directory = Path(temp)
            leaf_path = directory / "leaf.pem"
            ca_path = directory / "client-ca.pem"
            leaf_path.write_bytes(re.findall(rb"-----BEGIN CERTIFICATE-----\s*.*?-----END CERTIFICATE-----\s*", cert_bytes, re.S)[0])
            ca_path.write_text(ca_bundle, encoding="ascii")
            intermediates = re.findall(rb"-----BEGIN CERTIFICATE-----\s*.*?-----END CERTIFICATE-----\s*", cert_bytes, re.S)[1:]
            verify_argv = ["openssl", "verify", "-show_chain", "-purpose", "sslclient", "-CAfile", str(ca_path)]
            if intermediates:
                intermediate_path = directory / "intermediates.pem"
                intermediate_path.write_bytes(b"\n".join(intermediates) + b"\n")
                verify_argv += ["-untrusted", str(intermediate_path)]
            verify_argv.append(str(leaf_path))
            verified = subprocess.run(verify_argv, capture_output=True, text=True, timeout=15, check=False)
            need(verified.returncode == 0, "issued client certificate chain is not trusted for sslclient by the live API client CA")
            parsed = subprocess.run(["openssl", "x509", "-in", str(leaf_path), "-noout", "-checkend", "0", "-subject", "-nameopt", "RFC2253", "-pubkey"], capture_output=True, timeout=15, check=False)
        need(parsed.returncode == 0, "issued client certificate cannot be parsed")
        text = parsed.stdout.decode("ascii", "replace")
        subject = re.search(r"^subject=(.*)$", text, re.MULTILINE)
        need(subject is not None and set(subject.group(1).split(",")) == {"O=system:nodes", f"CN=system:node:{node}"}, "issued client certificate subject is not this node")
        pub = text[text.find("-----BEGIN PUBLIC KEY-----"):]
        der = subprocess.run(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pub.encode(), capture_output=True, timeout=15, check=False)
        need(der.returncode == 0 and hashlib.sha256(der.stdout).hexdigest() == req_key, "issued client certificate key differs from its approved CSR")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refusal("issued client certificate verification failed") from exc
    return {"leafSha256": chain_hashes[0], "chainSha256": chain_hashes}


def approve_live(common: Any, item: dict[str, Any], cluster_id: str, node: str, index: int, rule: dict[str, Any], signer: str, evidence: dict[str, Any], client_csr_name: str | None = None, client_csr_uid: str | None = None) -> None:
    latest = observe_guest(common, node, index, rule, signer)
    need(latest["kubelet_process"] == evidence["kubelet_process"] and latest["request_journal"]["csr_name"] == evidence["request_journal"]["csr_name"] and latest["request_journal"]["boot_id"] == evidence["request_journal"]["boot_id"], "guest boot/PID/CSR journal changed immediately before approval")
    now = dt.datetime.now(dt.timezone.utc)
    api_created = _strict.parse_utc(item["creationTimestamp"], "CSR.creationTimestamp")
    journal_created = utc(latest["request_journal"]["created_utc"], "current request journal timestamp")
    need((now-api_created).total_seconds() <= MAX_AGE and (now-journal_created).total_seconds() <= MAX_AGE and abs((api_created-journal_created).total_seconds()) <= 5, "CSR/journal freshness or timestamp binding expired immediately before approval")
    if signer == "serving":
        need(client_csr_name and client_csr_uid, "serving approval requires the issued client CSR name and UID")
        current_cluster, csrs = fetch_live(common)
        need(current_cluster == cluster_id, "cluster identity changed immediately before serving approval")
        current_target = snapshot_csr({"items": csrs}, item["name"])
        current_item = verify_csr(current_target, node, rule, verify_provenance(node, rule, latest, signer), signer, dt.datetime.now(dt.timezone.utc))
        need(current_item["uid"] == item["uid"] and current_item["resourceVersion"] == item["resourceVersion"] and current_item["spec"] == item["spec"], "serving CSR changed before final write validation")
        node_obj, ca_bundle = fetch_serving_context(common, node)
        need(derive_serving_sans(node_obj, node, rule, latest.get("guest_addresses")) == rule["servingSans"], "Node/guest address set changed before serving approval")
        client_csr = snapshot_csr({"items": csrs}, client_csr_name)
        confirm_issued_client_identity(client_csr, node, client_csr_name, client_csr_uid, ca_bundle, latest.get("guest_client_chain_sha256"))
    payload = base64.b64encode(json.dumps({"cluster_id": cluster_id, "item": item}).encode()).decode()
    script = r'''import base64,json,subprocess,datetime
c=json.loads(base64.b64decode("PAYLOAD"));base=['/usr/local/bin/oc','--kubeconfig=/home/ec2-user/gitops-fresh-gobase-20261111/install/auth/kubeconfig','--request-timeout=15s']
def get(args):
 r=subprocess.run(base+args,text=True,capture_output=True,timeout=20);assert r.returncode==0,'live API pre-write read failed';return json.loads(r.stdout)
cv=get(['get','clusterversion','version','-o','json']);assert cv.get('spec',{}).get('clusterID')==c['cluster_id'],'cluster identity changed'
x=get(['get','csr',c['item']['name'],'-o','json']);m=x.get('metadata',{});assert m.get('uid')==c['item']['uid'] and m.get('resourceVersion')==c['item']['resourceVersion'],'CSR UID/resourceVersion changed';assert x.get('spec')==c['item']['spec'],'CSR spec changed';assert not x.get('status',{}).get('conditions',[]),'CSR is no longer pending'
created=datetime.datetime.fromisoformat(x['metadata']['creationTimestamp'].replace('Z','+00:00'));journal=datetime.datetime.fromisoformat(c['item']['journalCreatedUtc'].replace('Z','+00:00'));now=datetime.datetime.now(datetime.timezone.utc);assert 0<=(now-created).total_seconds()<=900 and 0<=(now-journal).total_seconds()<=900 and abs((created-journal).total_seconds())<=5,'CSR/journal freshness changed'
b={'apiVersion':'certificates.k8s.io/v1','kind':'CertificateSigningRequest','metadata':{'name':c['item']['name'],'uid':c['item']['uid'],'resourceVersion':c['item']['resourceVersion']},'spec':c['item']['spec'],'status':{'conditions':[{'type':'Approved','status':'True','reason':'IdentityVerified','message':'Approved after current native guest identity, kubelet journal, CSR subject and signature verification','lastUpdateTime':datetime.datetime.now(datetime.timezone.utc).isoformat().replace('+00:00','Z')}]}}
r=subprocess.run(base+['replace','--raw','/apis/certificates.k8s.io/v1/certificatesigningrequests/'+c['item']['name']+'/approval','-f','-'],input=json.dumps(b),text=True,capture_output=True,timeout=20);assert r.returncode==0,'protected CSR approval write failed'
print(json.dumps({'name':c['item']['name'],'uid':c['item']['uid'],'resourceVersion':c['item']['resourceVersion'],'approval_written':True}))'''.replace("PAYLOAD", payload)
    result = common.host_python(script, 60)
    need(result.get("approval_written") is True and result.get("uid") == item["uid"], "protected approval result did not match reviewed CSR")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--index", required=True, type=int, choices=(1, 2))
    p.add_argument("--signer", required=True, choices=sorted(SIGNERS))
    p.add_argument("--approve", action="store_true", help="approve the single verified live CSR")
    p.add_argument("--client-csr-name", help="for serving enrollment, name of the prior issued client CSR")
    p.add_argument("--client-csr-uid", help="for serving enrollment, UID of the prior issued client CSR")
    args = p.parse_args(argv)
    try:
        need(args.signer != "serving" or bool(args.client_csr_name and args.client_csr_uid), "serving verification requires the previously issued client CSR name and UID")
        from common import HERE, api, host_python, save
        index = args.index
        node = f"master-{index}"
        prepared = read_json(HERE / "prepared-inputs.json")
        plan = prepared.get("plan") if isinstance(prepared, dict) else None
        fresh_identity = read_json(HERE / "fresh-identity.json")
        need(isinstance(plan, dict) and isinstance(fresh_identity.get("cluster_id"), str), "fresh prepared plan/cluster identity receipt is missing")
        plan["clusterID"] = fresh_identity["cluster_id"]
        cluster_id, rule = plan_node(plan, node)
        runtime = type("Runtime", (), {"HERE": HERE, "host_python": staticmethod(host_python), "api": staticmethod(api)})()
        binder = HERE / "bind-node-key.py"
        need(binder.is_file(), "private strict bind-node-key.py adapter is missing")
        subprocess.run([sys.executable, str(binder), str(index)], check=True, cwd=HERE, timeout=150, capture_output=True, text=True)
        evidence = observe_guest(runtime, node, index, rule, args.signer)
        journal = verify_provenance(node, rule, evidence, args.signer)
        observed_cluster, csrs = fetch_live(runtime)
        need(observed_cluster == cluster_id, "observed clusterID differs from reviewed plan")
        csr = snapshot_csr({"items": csrs}, journal["name"])
        client_identity = None
        if args.signer == "serving":
            node_obj, ca_bundle = fetch_serving_context(runtime, node)
            rule["servingSans"] = derive_serving_sans(node_obj, node, rule, evidence.get("guest_addresses"))
            prior = snapshot_csr({"items": csrs}, args.client_csr_name)
            client_identity = confirm_issued_client_identity(prior, node, args.client_csr_name, args.client_csr_uid, ca_bundle, evidence.get("guest_client_chain_sha256"))
        item = verify_csr(csr, node, rule, journal, args.signer, dt.datetime.now(dt.timezone.utc))
        if args.approve:
            approve_live(runtime, item, cluster_id, node, index, rule, args.signer, evidence, args.client_csr_name, args.client_csr_uid)
            mode = "approved"
        else:
            mode = "dry-run"
        report = {"mode": mode, "node": node, "signer": item["signer"], "name": item["name"], "uid": item["uid"], "resourceVersion": item["resourceVersion"], "spkiSha256": item["spkiSha256"], "bootId": evidence["request_journal"]["boot_id"], "kubeletPid": evidence["kubelet_process"]["pid"], "hostKeyFingerprints": [x["fingerprint"] for x in evidence["identity"]["public_key_binding"]["keys"]], "clientIdentity": client_identity, "servingSans": rule.get("servingSans"), "writes": [item["name"]] if args.approve else []}
        import uuid
        report_path = f"native-csr-review-master-{index}-{args.signer}-{uuid.uuid4().hex}.json"
        save(report_path, report)
        print(json.dumps(report, sort_keys=True))
        return 0
    except (Refusal, _strict.Refusal, json.JSONDecodeError, KeyError, ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
