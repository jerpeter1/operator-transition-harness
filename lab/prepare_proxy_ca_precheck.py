#!/usr/bin/env python3
"""Prepare a public API CA and prove it against the fresh SNO before baseline.

This precheck never changes the proxy CA, proxy configuration, cluster state, or
host services. It writes only the candidate public CA on the remote run root and
the final credential-free precheck receipt after direct TLS readiness succeeds.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import datetime as dt
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import ssl
import stat
import sys
import time


OLD_RUN = "gitops-full-20261112"
PRIVATE_ROOT = Path("lab/private")
API_HOST = "api.gobase.test.metalkube.org"
SNO_IP = "192.168.112.80"
PROXY_CA_PATH = "/etc/haproxy/gobase/api-ca.pem"
PROXY_CONFIG_PATH = "/etc/haproxy/gobase/haproxy.cfg"
PRECHECK_INTENT = "proxy-ca-precheck-intent.json"
PRECHECK_RECEIPT = "proxy-ca-precheck.json"
MAX_WAIT_SECONDS = 1800
PARKING_RESERVE_SECONDS = 900
POLL_SECONDS = 10


class ProxyPrecheckError(ValueError):
    """A precheck precondition, evidence, or readiness check failed."""


def _aware(value, label):
    if not isinstance(value, str):
        raise ProxyPrecheckError(label + " must be an aware timestamp")
    try:
        stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProxyPrecheckError(label + " is not valid ISO-8601") from exc
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ProxyPrecheckError(label + " must include a timezone")
    return stamp.astimezone(dt.timezone.utc)


def _read_json(path, label):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ProxyPrecheckError(label + " is missing or unsafe")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ProxyPrecheckError(label + " is malformed") from exc
    if not isinstance(value, dict):
        raise ProxyPrecheckError(label + " must be a JSON object")
    return value


def validate_pem_bundle(pem):
    """Validate a public certificate bundle without returning or logging it."""
    if not isinstance(pem, bytes) or not pem or b"PRIVATE KEY" in pem:
        raise ProxyPrecheckError("Installer CA field is empty or contains private-key material")
    if not pem.endswith(b"\n"):
        pem += b"\n"
    blocks = re.findall(rb"-----BEGIN CERTIFICATE-----\s*.+?\s*-----END CERTIFICATE-----", pem, re.S)
    if not blocks:
        raise ProxyPrecheckError("Installer CA field contains no PEM certificates")
    # OpenSSL's PEM decoder checks the base64 and certificate markers. It does not
    # establish trust; the direct curl check below does that against the API.
    try:
        for block in blocks:
            der = ssl.PEM_cert_to_DER_cert(block.decode("ascii"))
            if not der:
                raise ValueError("empty certificate")
    except (UnicodeError, ValueError) as exc:
        raise ProxyPrecheckError("Installer CA PEM bundle is invalid") from exc
    outside = re.sub(rb"-----BEGIN CERTIFICATE-----\s*.+?\s*-----END CERTIFICATE-----", b"", pem, flags=re.S)
    if outside.strip():
        raise ProxyPrecheckError("Installer CA field contains unexpected non-certificate data")
    return pem


def public_ca_from_oc_view(view):
    """Extract only certificate-authority-data from one minified kubeconfig view."""
    if not isinstance(view, dict):
        raise ProxyPrecheckError("Minified kubeconfig view must be an object")
    clusters = view.get("clusters")
    if not isinstance(clusters, list) or len(clusters) != 1:
        raise ProxyPrecheckError("Minified kubeconfig must contain exactly one cluster")
    cluster = clusters[0].get("cluster") if isinstance(clusters[0], dict) else None
    if not isinstance(cluster, dict):
        raise ProxyPrecheckError("Minified kubeconfig cluster record is invalid")
    encoded = cluster.get("certificate-authority-data")
    if not isinstance(encoded, str) or not encoded:
        raise ProxyPrecheckError("Minified kubeconfig has no public certificate-authority-data")
    try:
        pem = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise ProxyPrecheckError("Kubeconfig certificate-authority-data is invalid base64") from exc
    return validate_pem_bundle(pem)


def _private_state(project_root, state_dir):
    project_root = Path(project_root).resolve(strict=True)
    state_dir = Path(state_dir)
    if state_dir.is_symlink() or not state_dir.is_dir():
        raise ProxyPrecheckError("Run state must be an existing real directory")
    state_dir = state_dir.resolve(strict=True)
    private = (project_root / PRIVATE_ROOT).resolve(strict=True)
    meta = state_dir.stat()
    if (state_dir.parent != private or meta.st_uid != os.getuid()
            or stat.S_IMODE(meta.st_mode) != 0o700):
        raise ProxyPrecheckError("Run state must be an owned mode-0700 direct child of workspace lab/private")
    return project_root, state_dir


@contextlib.contextmanager
def generated_runtime(project_root, state_dir):
    """Verify the generated bundle before importing its common transport module."""
    project_root, state_dir = _private_state(project_root, state_dir)
    previous_env = {key: os.environ.get(key) for key in ("GITOPS_PROJECT_ROOT", "GITOPS_RUN_DIR")}
    old_path = list(sys.path)
    module_names = ("common", "remote", "protocol_binding", "observation_protocol")
    old_modules = {name: sys.modules.pop(name, None) for name in module_names}
    os.environ["GITOPS_PROJECT_ROOT"] = str(project_root)
    os.environ["GITOPS_RUN_DIR"] = str(state_dir)
    sys.path.insert(0, str(state_dir))
    try:
        try:
            binding = importlib.import_module("protocol_binding")
            protocol = binding.verify(state_dir)
        except Exception as exc:
            raise ProxyPrecheckError("Generated declaration/source graph verification failed") from exc
        if (protocol.get("run") == OLD_RUN or protocol.get("run") != state_dir.name
                or protocol.get("duration_seconds") != 10800):
            raise ProxyPrecheckError("Proxy CA precheck requires this new declared 10,800-second run")
        try:
            common = importlib.import_module("common")
        except Exception as exc:
            raise ProxyPrecheckError("Generated common transport could not be imported") from exc
        if Path(common.HERE).resolve() != state_dir or Path(common.ROOT).resolve() != project_root:
            raise ProxyPrecheckError("Generated common transport resolved outside the verified run context")
        yield protocol, common
    finally:
        for name in module_names:
            sys.modules.pop(name, None)
        sys.modules.update({name: module for name, module in old_modules.items() if module is not None})
        sys.path[:] = old_path
        for key, value in previous_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _local_preconditions(project_root, state_dir, protocol):
    for name in ("first-mutation.json", "http-process.json", PRECHECK_INTENT, PRECHECK_RECEIPT):
        path = state_dir / name
        if path.exists() or path.is_symlink():
            raise ProxyPrecheckError("Precheck must be unique and precede baseline: " + name)
    build = _read_json(state_dir / "build-result.json", "Agent image build result")
    if build.get("exit") != 0 or build.get("iso_exists") is not True:
        raise ProxyPrecheckError("Agent image build is incomplete or its ISO is missing")
    window = _read_json(state_dir / "window.json", "Run window")
    host = _read_json(state_dir / "host-binding.json", "Host binding")
    instance_id = host.get("instance_id")
    if not isinstance(instance_id, str) or not instance_id:
        raise ProxyPrecheckError("Host binding has no instance identity")
    parking = _aware(window.get("parking_start_utc"), "window parking_start_utc")
    return window, instance_id, parking


def precheck_deadline(now, parking_start):
    """Return the strict absolute deadline: 30 minutes or 15 minutes before park."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ProxyPrecheckError("Current time must be timezone-aware")
    now = now.astimezone(dt.timezone.utc)
    parking = _aware(parking_start, "parking_start_utc") if isinstance(parking_start, str) else parking_start
    if parking.tzinfo is None or parking.utcoffset() is None:
        raise ProxyPrecheckError("Parking time must be timezone-aware")
    deadline = min(now + dt.timedelta(seconds=MAX_WAIT_SECONDS),
                   parking.astimezone(dt.timezone.utc) - dt.timedelta(seconds=PARKING_RESERVE_SECONDS))
    if deadline <= now:
        raise TimeoutError("Less than 15 minutes remain before automatic parking")
    return deadline


def _candidate_writer_source():
    return '''def install_candidate(path, pem):
    if path.is_symlink():
        raise RuntimeError("candidate CA path is a symlink")
    if path.exists():
        if (not path.is_file() or path.read_bytes() != pem
                or stat.S_IMODE(path.stat().st_mode) != 0o600
                or path.stat().st_uid != os.getuid()):
            raise RuntimeError("existing candidate CA differs; preserve and inspect")
        return False
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(pem); stream.flush(); os.fsync(stream.fileno())
    return True
'''


def remote_program(run, phase, expected_ca_sha256=None, instance_id=None):
    """Build a host-only read/check script; only candidate/precheck files are written."""
    if phase not in ("prepare", "poll"):
        raise ValueError("phase must be prepare or poll")
    if not isinstance(instance_id, str) or not instance_id:
        raise ValueError("a bound host instance identity is required")
    root = "/home/ec2-user/" + run
    candidate = root + "/api-ca.pem"
    required_hash = expected_ca_sha256 or ""
    body = f'''import base64,datetime as dt,hashlib,json,os,pathlib,re,ssl,stat,subprocess
b=pathlib.Path({root!r});run={run!r};phase={phase!r};target={PROXY_CA_PATH!r};config={PROXY_CONFIG_PATH!r};instance={instance_id!r}
{_candidate_writer_source()}
def require(ok,msg):
    if not ok: raise RuntimeError(msg)
def cmd(args):
    return subprocess.check_output(args,text=True,stderr=subprocess.DEVNULL,timeout=30).strip()
require(not (b/'first-mutation.json').exists() and not (b/'http-process.json').exists(),'baseline or first mutation already exists')
require(not (b/'proxy-ca-bind-intent.json').exists() and not (b/'proxy-ca-binding.json').exists(),'proxy CA binding already started')
require(cmd(['systemctl','is-active','lab-autostop.timer'])=='active','native auto-stop timer is not active')
build=json.loads((b/'build-result.json').read_text())
iso=b/'install/agent.x86_64.iso'
require(build.get('exit')==0 and build.get('iso_exists') is True and iso.is_file() and not iso.is_symlink(),'agent ISO build is not complete')
plan=json.loads((b/'plan.json').read_text())
require(plan.get('run')==run and len(plan.get('nodes',[]))==3,'current retained plan run or node count differs')
nodes=plan['nodes'];require([n.get('name') for n in nodes]==['gobase_master_0','gobase_master_1','gobase_master_2'],'current plan node identities differ')
def domstate(name): return cmd(['sudo','virsh','domstate',name]).lower()
for old in ('ostest_master_0','ostest_master_1','ostest_master_2'):
    require(domstate(old)=='shut off','a retained original guest is not off')
for i,node in enumerate(nodes):
    uuid=cmd(['sudo','virsh','domuuid',node['name']])
    require(uuid==node.get('uuid'),'current SNO/added-node domain UUID differs from plan')
    state=domstate(node['name'])
    require(state==('running' if i==0 else 'shut off'),'SNO must be the only running current guest')
if phase=='prepare':
    view_raw=subprocess.run(['/usr/local/bin/oc','config','view','--raw','--minify','--kubeconfig',str(b/'install/auth/kubeconfig'),'-o','json'],text=True,capture_output=True,timeout=30,check=False)
    require(view_raw.returncode==0,'installer kubeconfig could not be read')
    view=json.loads(view_raw.stdout);clusters=view.get('clusters')
    require(isinstance(clusters,list) and len(clusters)==1,'minified kubeconfig cluster count differs')
    cluster=clusters[0].get('cluster',{{}});encoded=cluster.get('certificate-authority-data')
    require(isinstance(encoded,str) and encoded,'public API CA data is missing')
    require(cluster.get('server')=='https://{API_HOST}:6443','installer kubeconfig API endpoint differs')
    pem=base64.b64decode(encoded,validate=True)
    require(b'PRIVATE KEY' not in pem,'unexpected private key in public CA field')
    blocks=re.findall(rb'-----BEGIN CERTIFICATE-----\\s*.+?\\s*-----END CERTIFICATE-----',pem,re.S)
    require(bool(blocks) and all(ssl.PEM_cert_to_DER_cert(x.decode('ascii')) for x in blocks),'public CA PEM is invalid')
    outside=re.sub(rb'-----BEGIN CERTIFICATE-----\\s*.+?\\s*-----END CERTIFICATE-----',b'',pem,flags=re.S)
    require(not outside.strip(),'public CA field contains unexpected non-certificate data')
    ca_path=b/'api-ca.pem'
    install_candidate(ca_path,pem)
    ca_sha=hashlib.sha256(pem).hexdigest()
else:
    ca_path=b/'api-ca.pem'
    require(ca_path.is_file() and not ca_path.is_symlink(),'candidate public CA is missing')
    pem=ca_path.read_bytes();ca_sha=hashlib.sha256(pem).hexdigest()
    require(ca_sha=={required_hash!r},'candidate public CA changed between checks')
curl=subprocess.run(['curl','--fail','--silent','--show-error','--max-time','8','--cacert',str(ca_path),'--resolve',{API_HOST+':6443:'+SNO_IP!r},'https://{API_HOST}:6443/readyz'],capture_output=True,text=True,timeout=12,check=False)
ready=curl.returncode==0 and curl.stdout.strip()=='ok'
result={{'run':run,'instance_id':instance,'sno_uuid':nodes[0]['uuid'],'ready':ready,'new_ca_sha256':ca_sha,'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat()}}
if ready:
    def file_hash(path):
        fields=cmd(['sudo','sha256sum',path]).split()
        require(len(fields)>=2 and fields[1]==path and re.fullmatch(r'[0-9a-f]{{64}}',fields[0]) is not None,'proxy hash receipt is invalid')
        return fields[0]
    meta=json.loads(cmd(['sudo','python3','-c','import os,sys,stat,json;s=os.stat(sys.argv[1]);print(json.dumps({{"uid":s.st_uid,"gid":s.st_gid,"mode":stat.S_IMODE(s.st_mode)}}))',target]))
    require(set(meta)=={{'uid','gid','mode'}} and all(type(meta[k]) is int and meta[k]>=0 for k in meta),'proxy CA metadata is invalid')
    result.update({{'old_ca_sha256':file_hash(target),'config_sha256':file_hash(config),'metadata':meta}})
    receipt=b/'proxy-ca-precheck.json'
    fd=os.open(receipt,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as stream:
        json.dump(result,stream,sort_keys=True);stream.flush();os.fsync(stream.fileno())
print(json.dumps(result,sort_keys=True))
'''
    return body


def _validate_remote_result(value, *, run, instance_id, now, deadline):
    if not isinstance(value, dict) or value.get("run") != run or value.get("instance_id") != instance_id:
        raise ProxyPrecheckError("Remote precheck identity does not match the declared run/host")
    if not isinstance(value.get("sno_uuid"), str) or not value["sno_uuid"]:
        raise ProxyPrecheckError("Remote precheck did not bind the current SNO UUID")
    ca_sha = value.get("new_ca_sha256")
    if not isinstance(ca_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", ca_sha):
        raise ProxyPrecheckError("Remote precheck candidate CA hash is invalid")
    observed = _aware(value.get("observed_utc"), "remote precheck observation")
    if observed > deadline.astimezone(dt.timezone.utc) or observed < now - dt.timedelta(seconds=2):
        raise ProxyPrecheckError("Remote precheck observation is outside the absolute window")
    if type(value.get("ready")) is not bool:
        raise ProxyPrecheckError("Remote precheck readiness field must be boolean")
    if value["ready"] is not True:
        return None
    for field in ("old_ca_sha256", "config_sha256"):
        if not isinstance(value.get(field), str) or not re.fullmatch(r"[0-9a-f]{64}", value[field]):
            raise ProxyPrecheckError("Remote proxy receipt has an invalid " + field)
    metadata = value.get("metadata")
    if (not isinstance(metadata, dict) or set(metadata) != {"uid", "gid", "mode"}
            or any(type(metadata[key]) is not int or metadata[key] < 0 for key in metadata)):
        raise ProxyPrecheckError("Remote proxy CA metadata is invalid")
    return {
        "old_ca_sha256": value["old_ca_sha256"],
        "new_ca_sha256": ca_sha,
        "config_sha256": value["config_sha256"],
        "metadata": metadata,
        "ready": True,
        "run": run,
        "instance_id": instance_id,
        "sno_uuid": value["sno_uuid"],
        "observed_utc": observed.isoformat(),
    }


def _write_exclusive(path, value):
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise ProxyPrecheckError("Refusing to replace existing precheck output")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(value, stream, sort_keys=True, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def prepare_proxy_ca_precheck(project_root, state_dir, *, clock=None, sleep=None,
                              host_runner=None):
    clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
    sleep = sleep or time.sleep
    project_root = Path(project_root).resolve(strict=True)
    state_dir = Path(state_dir)
    with generated_runtime(project_root, state_dir) as (protocol, common):
        state_dir = Path(common.HERE).resolve(strict=True)
        window, instance_id, parking = _local_preconditions(project_root, state_dir, protocol)
        now = clock().astimezone(dt.timezone.utc)
        deadline = precheck_deadline(now, parking)
        intent_path = state_dir / PRECHECK_INTENT
        intent = {"run": protocol["run"], "instance_id": instance_id,
                  "started_utc": now.isoformat(), "deadline_utc": deadline.isoformat(),
                  "protocol_sha256": common.EXPECTED_SHA256,
                  "scope": "Read-only proxy TLS precheck before baseline; proxy CA and configuration are not modified."}
        _write_exclusive(intent_path, intent)
        run_host = host_runner or common.host_python
        first_script = remote_program(protocol["run"], "prepare", instance_id=instance_id)
        remaining = (deadline - clock().astimezone(dt.timezone.utc)).total_seconds()
        if remaining <= 0:
            raise TimeoutError("Proxy CA readiness precheck reached its absolute deadline")
        result = run_host(first_script, timeout=min(60.0, remaining))
        candidate_sha = result.get("new_ca_sha256") if isinstance(result, dict) else None
        if not isinstance(candidate_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", candidate_sha):
            raise ProxyPrecheckError("Remote candidate CA did not produce a valid digest")
        while True:
            observed_now = clock().astimezone(dt.timezone.utc)
            checked = _validate_remote_result(result, run=protocol["run"], instance_id=instance_id,
                                              now=now, deadline=deadline)
            if result.get("new_ca_sha256") != candidate_sha:
                raise ProxyPrecheckError("Remote candidate CA changed while readiness was pending")
            if checked is not None:
                if observed_now > deadline:
                    raise TimeoutError("Proxy API readiness arrived after the absolute precheck deadline")
                _write_exclusive(state_dir / PRECHECK_RECEIPT, checked)
                return checked
            remaining = (deadline - observed_now).total_seconds()
            if remaining <= 0:
                raise TimeoutError("Fresh SNO API did not become ready before the absolute precheck deadline")
            sleep(min(POLL_SECONDS, remaining))
            observed_now = clock().astimezone(dt.timezone.utc)
            remaining = (deadline - observed_now).total_seconds()
            if remaining <= 0:
                raise TimeoutError("Fresh SNO API did not become ready before the absolute precheck deadline")
            script = remote_program(protocol["run"], "poll", candidate_sha, instance_id)
            try:
                result = run_host(script, timeout=min(30.0, remaining))
            except Exception:
                if clock().astimezone(dt.timezone.utc) >= deadline:
                    raise TimeoutError("Fresh SNO API did not become ready before the absolute precheck deadline")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    result = prepare_proxy_ca_precheck(args.project_root, args.state_dir)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
