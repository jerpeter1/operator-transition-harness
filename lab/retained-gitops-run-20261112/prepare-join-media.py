#!/usr/bin/env python3
"""Stage isolated offline RHCOS join ISOs after all fresh-run gates.

Explicit --stage required. This stages media only; it never creates disks,
defines domains, or boots guests. Do not run until the original transition
baseline and continuous HTTP observation are proven healthy.
"""
import base64
import datetime as dt
import hashlib
import json
import os
import re
import sys
import uuid
from pathlib import Path
from common import HERE, host_python

# Design references: coreos-help.json captures the host's supported `iso
# customize` flags. Reviewed source: sources/two-node-toolbox/deploy/openshift-
# clusters/roles/mutable-topology/sno-to-3node/{tasks/ignition.yml,
# templates/master.ign.j2,templates/auto-install.ign.j2,tasks/boot-nodes.yml}.
# This uses strict MCS CA verification and offline installation only; it does
# not reuse the old role's insecure commands or shared VM paths.

MAX_AGE = dt.timedelta(seconds=600)
REVISION = "96585cb6460c3f85142197a808fe51c577525e97"
BODY_SHA = "caca1e3d4ec63e9e388b25784ad9af21e7ce341bbb0054b86f8b7cb3daf1d34c"
HOST_ROOT = "/home/ec2-user/gitops-full-gobase-20261112"
CACHE_ISO = "/home/ec2-user/.cache/agent/image_cache/coreos10-x86_64.iso"
HOST_PROOF = HOST_ROOT + "/http-process.json"
OUTPUT_DIR = HOST_ROOT + "/join"
KUBECONFIG = HOST_ROOT + "/install/auth/kubeconfig"


def read(name):
    value = json.loads((HERE / name).read_text())
    if not isinstance(value, dict):
        raise ValueError("Invalid receipt object: " + name)
    return value


def check_fresh(value, now, label):
    stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None or not dt.timedelta(0) <= now - stamp <= MAX_AGE:
        raise ValueError(label + " receipt is outside its 600-second freshness window")


def timestamp(value):
    stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Receipt timestamps must include a timezone")
    return stamp.astimezone(dt.timezone.utc)


def gates():
    now = dt.datetime.now(dt.timezone.utc)
    baseline = read("baseline-http-first600.json")
    if not (baseline.get("accepted") is True and baseline.get("complete") is True and
            [baseline.get(k) for k in ("window_seconds","expected_slots","recorded_samples","failed_samples","missing_slots","duplicate_slots")] == [600,600,600,0,0,0]):
        raise ValueError("Full healthy first-600 baseline must precede media preparation")
    q = read("latest-platform-qualification.json")
    if (q.get("snapshot_prerequisites_pass") is not True or q.get("failures") != []
            or q.get("expected_nodes") != 1):
        raise ValueError("Fresh single-node SNO qualification is not passing")
    check_fresh(q["observed_utc"], now, "SNO qualification")
    f = read("current-fixture-ready.json")
    if (f.get("ready") is not True or f.get("application_revision") != REVISION
            or f.get("expected_body_sha256") != BODY_SHA or f.get("ha_enabled") is not False
            or not str(f.get("url", "")).startswith("https://")):
        raise ValueError("Fresh non-HA GitOps fixture does not match the pinned baseline")
    check_fresh(f["observed_utc"], now, "GitOps fixture")
    build = read("latest-build.json")
    if "/home/ec2-user/.cache/agent/image_cache/coreos10-x86_64.iso" not in build.get("log_tail", ""):
        raise ValueError("Initial build receipt does not bind the expected cached RHCOS ISO")
    start = read("http-start-receipt.json")
    if start.get("exit") != 0:
        raise ValueError("Continuous HTTP probe did not start successfully")
    p = read("prepared-inputs.json").get("plan", {})
    if (p.get("cluster") != "gobase" or p.get("machine_cidr") != "192.168.112.0/24"
            or p.get("gateway") != "192.168.112.1"):
        raise ValueError("Fresh cluster plan/network binding is unexpected")
    ns = p.get("nodes", [])
    if len(ns) != 3 or ns[0].get("hostname") != "master-0":
        raise ValueError("Expected SNO plus two planned control-plane nodes")
    for i, n in enumerate(ns[1:], 1):
        if (n.get("name") != f"gobase_master_{i}" or n.get("hostname") != f"master-{i}"
                or n.get("ip") != f"192.168.112.{80+i}" or n.get("disk_gib") != 120
                or n.get("memory_mib") != 16384 or n.get("vcpus") != 4):
            raise ValueError("Control-plane plan differs from reviewed 16/4/120 profile")
        uuid.UUID(n["uuid"])
        if not re.fullmatch(r"[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}", n.get("mac", "")):
            raise ValueError("Invalid planned NIC MAC")
    return q, f, p


def verify_http(fixture):
    code = '''import datetime,json,pathlib,hashlib
d=json.loads(pathlib.Path(%r).read_text());pid=int(d["pid"]);proc=pathlib.Path("/proc")/str(pid)
stat=(proc/"stat").read_text().split();cmd=(proc/"cmdline").read_bytes();argv=[x.decode() for x in cmd.split(bytes([0])) if x]
assert stat[2] != "Z" and stat[21] == str(d["proc_start_ticks"]), "HTTP PID/start ticks changed"
assert hashlib.sha256(cmd).hexdigest() == d["proc_cmdline_sha256"] and any(x.endswith("/probe-http.py") for x in argv)
script_sha=hashlib.sha256((pathlib.Path(%r).parent/"probe-http.py").read_bytes()).hexdigest()
assert script_sha == d["probe_script_sha256"], "HTTP probe script changed"
assert d["expected_sha256"] == %r and d["url"] == %r, "HTTP proof does not bind current fixture"
args={};[args.__setitem__(argv[i],argv[i+1]) for i in range(len(argv)-1) if argv[i].startswith("--")]
assert args.get("--url") == d["url"] and args.get("--expected-sha256") == d["expected_sha256"]
assert args.get("--output") == %r
assert (args.get("--duration"),args.get("--interval"),args.get("--timeout")) == ("7200","1","5")
assert args.get("--max-in-flight") == "6" and d["model"] == "fixed-cadence-bounded" and d["max_in_flight"] == 6
assert int(d["duration_seconds"]) == 7200, "HTTP duration is not the planned 7200 seconds"
s=datetime.datetime.fromisoformat(d["started_utc"].replace("Z","+00:00"));now=datetime.datetime.now(datetime.timezone.utc)
assert s.tzinfo and datetime.timedelta(0) <= now-s <= datetime.timedelta(seconds=7200)
print(json.dumps({"valid":True,"started_utc":d["started_utc"],"duration_seconds":d["duration_seconds"],"pid":pid,"proc_start_ticks":stat[21],"proc_cmdline_sha256":d["proc_cmdline_sha256"],"probe_script_sha256":d["probe_script_sha256"],"url":d["url"],"expected_sha256":d["expected_sha256"]}))
''' % (HOST_PROOF, HOST_PROOF, BODY_SHA, fixture["url"], HOST_ROOT + "/http-continuous.jsonl")
    proof = host_python(code, 35)
    if proof.get("valid") is not True:
        raise ValueError("Continuous HTTP process proof failed")
    return proof


def stage(q, fixture, plan, proof):
    events = read("gitops-01-events-progress.json")
    if not events.get("first_mutation_utc") or events.get("prior_observation_interrupted"):
        raise ValueError("An uninterrupted first-mutation marker must precede all join-media staging")
    cfg = {
        "nodes": [{k: n[k] for k in ("hostname", "uuid", "mac", "ip")} for n in plan["nodes"][1:]],
        "domain": plan["cluster"] + "." + plan["base_domain"], "gateway": plan["gateway"],
        "cache": CACHE_ISO, "outdir": OUTPUT_DIR, "kubeconfig": KUBECONFIG,
        "q_utc": q["observed_utc"], "fixture_utc": fixture["observed_utc"],
        "http_utc": proof["started_utc"],
        "marker": read("first-mutation.json"),
    }
    encoded = base64.b64encode(json.dumps(cfg).encode()).decode()
    remote = r'''import base64,datetime,hashlib,json,os,pathlib,re,subprocess,tempfile
c=json.loads(base64.b64decode("__CFG__"));cache=pathlib.Path(c["cache"]);outdir=pathlib.Path(c["outdir"])
root=pathlib.Path("/home/ec2-user/gitops-full-gobase-20261112")
marker=json.loads((root/"first-mutation.json").read_text());assert marker==c["marker"] and marker["run"]=="gitops-full-20261112"
assert marker["prior_observation_interrupted"] is False
assert hashlib.sha256((root/"plan.json").read_bytes()).hexdigest()==marker["plan_sha256"]
assert datetime.datetime.fromisoformat(marker["first_mutation_utc"])<=datetime.datetime.now(datetime.timezone.utc)
assert json.loads((root/"http-baseline-600-result.json").read_text())==marker["gates"]["baseline"]
for kind in ("http","resource"):
 proof=marker[kind];proc=pathlib.Path("/proc")/str(proof["pid"]);st=(proc/"stat").read_text().split()
 assert st[2]!="Z" and st[21]==str(proof["proc_start_ticks"])
 assert hashlib.sha256((proc/"cmdline").read_bytes()).hexdigest()==proof["proc_cmdline_sha256"]
assert cache.is_file(),"Cached initial RHCOS ISO missing"
def sha256_file(path):
 h=hashlib.sha256()
 with path.open("rb") as f:
  for block in iter(lambda:f.read(4*1024*1024),b""):h.update(block)
 return h.hexdigest()
base_sha=sha256_file(cache)
if outdir.exists():assert {x.name for x in outdir.iterdir()}=={"mcs-ca.pem"},"Existing media/work outputs; inspect before resume"
cmd=["/usr/local/bin/oc","--kubeconfig="+c["kubeconfig"],"--request-timeout=20s","-n","openshift-machine-config-operator","get","configmap","machine-config-server-ca","-o","json"]
r=subprocess.run(cmd,text=True,capture_output=True,timeout=30,check=True);ca=json.loads(r.stdout).get("data",{}).get("ca-bundle.crt","").strip()
assert ca and "BEGIN CERTIFICATE" in ca,"Public MCS CA is empty or malformed"
cab64=base64.b64encode(ca.encode()).decode();outdir.mkdir(mode=0o700,parents=True,exist_ok=True)
ca_path=outdir/"mcs-ca.pem"
if ca_path.exists():assert ca_path.read_text()==ca+chr(10),"Public MCS CA changed since staged health check"
else:ca_path.write_text(ca+chr(10));os.chmod(ca_path,0o600)
health=subprocess.run(["/usr/bin/curl","--fail","--silent","--show-error","--max-time","10","--cacert",str(ca_path),"-o","/dev/null","-w","%{http_code}","https://api-int.gobase.test.metalkube.org:22623/healthz"],text=True,capture_output=True,timeout=15)
assert health.returncode == 0 and health.stdout.strip()=="200","Strict TLS MCS health check failed"
receipt={"created_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"base_iso_sha256":base_sha,"mcs_ca_sha256":hashlib.sha256(ca.encode()).hexdigest(),"qualification_utc":c["q_utc"],"fixture_utc":c["fixture_utc"],"http_started_utc":c["http_utc"],"outputs":[]}
for n in c["nodes"]:
 name=n["hostname"];ip=n["ip"];mac=n["mac"];node_uuid=n["uuid"];assert ip in ("192.168.112.81","192.168.112.82")
 target=outdir/(name+".iso");assert not target.exists(),"ISO output already exists"
 work=pathlib.Path(tempfile.mkdtemp(prefix="join-",dir=str(outdir)));key=work/"network.nmconnection";ign=work/"master.ign";guard=work/"pre-install.sh";config=work/"installer.json"
 (work/"mcs-ca.pem").write_bytes(ca.encode()+bytes([10]));os.chmod(work/"mcs-ca.pem",0o600)
 key.write_text(chr(10).join(["[connection]","id=gobase-"+name,"type=ethernet","autoconnect=true","","[ethernet]","mac-address="+mac.upper(),"","[ipv4]","method=manual","address1="+ip+"/24,"+c["gateway"],"dns="+c["gateway"]+";","","[ipv6]","method=disabled"])+chr(10));os.chmod(key,0o600)
 ign_obj={"ignition":{"version":"3.2.0","security":{"tls":{"certificateAuthorities":[{"source":"data:text/plain;charset=utf-8;base64,"+cab64}]}},"config":{"merge":[{"source":"https://api-int."+c["domain"]+":22623/config/master"}]}},"storage":{"files":[{"path":"/etc/hostname","mode":420,"overwrite":True,"contents":{"source":"data:text/plain;charset=utf-8;base64,"+base64.b64encode((name+chr(10)).encode()).decode()}}]}}
 ign.write_text(json.dumps(ign_obj,separators=(",",":")));os.chmod(ign,0o600)
 config.write_text(json.dumps({"offline":True}));os.chmod(config,0o600)
 guard_lines=["#!/bin/bash","set -euo pipefail","test \"$(tr '[:upper:]' '[:lower:]' </sys/class/dmi/id/product_uuid)\" = \""+node_uuid.lower()+"\"","test -b /dev/sda","test \"$(lsblk -dn -o SERIAL /dev/sda | tr -d '[:space:]')\" = \"gobase-"+name+"-root\"","test \"$(blockdev --getsize64 /dev/sda)\" = \"128849018880\"","test \"$(lsblk -dn -o TYPE | grep -cx disk)\" = \"1\""]
 guard.write_text(chr(10).join(guard_lines)+chr(10));os.chmod(guard,0o700)
 args=["/usr/bin/coreos-installer","iso","customize","--dest-device","/dev/sda","--dest-console","ttyS0,115200n8","--dest-console","tty0","--dest-ignition",str(ign),"--network-keyfile",str(key),"--pre-install",str(guard),"--installer-config",str(config),"--output",str(target),str(cache)]
 r=subprocess.run(args,text=True,capture_output=True,timeout=900)
 (work/"coreos-installer.stdout").write_text(r.stdout);os.chmod(work/"coreos-installer.stdout",0o600)
 (work/"coreos-installer.stderr").write_text(r.stderr);os.chmod(work/"coreos-installer.stderr",0o600)
 if r.returncode:raise RuntimeError("ISO customization failed; private workdir retains inputs and installer output")
 assert target.is_file() and target.stat().st_size>0
 receipt["outputs"].append({"hostname":name,"path":str(target),"sha256":sha256_file(target),"disk":"/dev/sda","disk_serial":"gobase-"+name+"-root","disk_bytes":128849018880,"mac_sha256":hashlib.sha256(mac.lower().encode()).hexdigest(),"ip":ip,"ignition_sha256":sha256_file(ign),"preinstall_sha256":sha256_file(guard),"private_workdir":str(work)})
for out in receipt["outputs"]:
 binding={"run":marker["run"],"plan_sha256":marker["plan_sha256"],"first_mutation_sha256":hashlib.sha256((root/"first-mutation.json").read_bytes()).hexdigest(),"hostname":out["hostname"],"source_path":out["path"],"sha256":out["sha256"],"observed_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"first_mutation_utc":marker["first_mutation_utc"]}
 fd=os.open(outdir/("join-media-"+out["hostname"]+".json"),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,"w") as f:json.dump(binding,f,indent=2);f.flush();os.fsync(f.fileno())
assert sha256_file(cache)==base_sha,"Initial cached ISO changed"
tmp=outdir/".join-media-receipt.tmp";tmp.write_text(json.dumps(receipt,indent=2)+chr(10));os.chmod(tmp,0o600);os.replace(tmp,outdir/"join-media-receipt.json")
print(json.dumps({"staged":len(receipt["outputs"]),"base_iso_sha256":base_sha,"output_sha256":[x["sha256"] for x in receipt["outputs"]],"receipt":"private join-media receipt"}))
'''
    remote = remote.replace("__CFG__", encoded)
    assert "__CFG__" not in remote
    return host_python(remote, 1100)


def main():
    if sys.argv[1:] != ["--stage"]:
        raise SystemExit("Blueprint only stages with explicit --stage after all fresh-run gates pass")
    local_receipt = HERE / "join-media-preparation.json"
    if local_receipt.exists():
        raise SystemExit("Existing local receipt; refusing overwrite")
    q, fixture, plan = gates()
    proof = verify_http(fixture)  # remote read-only process verification; no media access yet
    initial = read("fixture-ready.json")
    resumed = read("resumed-prebaseline-ready.json")
    if resumed.get("status") != "Passed" or resumed.get("same_installed_cluster") is not True:
        raise ValueError("Post-resume pre-baseline qualification is missing")
    # The current proof is refreshed after600; it must not be mistaken for the
    # original proof that preceded the existing continuous observer.
    if timestamp(proof["started_utc"]) < timestamp(resumed["observed_utc"]):
        raise ValueError("Continuous HTTP probe predates resumed platform/fixture qualification")
    if timestamp(proof["started_utc"]) < timestamp(initial["observed_utc"]):
        raise ValueError("Continuous HTTP probe predates the initial pinned fixture")
    for key in ("url", "expected_body_sha256", "application_revision", "ha_enabled"):
        if fixture.get(key) != initial.get(key):
            raise ValueError("Current fixture differs from the original pre-observation binding")
    result = stage(q, fixture, plan, proof)
    if result.get("staged") != 2 or len(result.get("output_sha256", [])) != 2:
        raise RuntimeError("Host did not stage exactly two join ISOs")
    data = {
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(), "cluster": "gobase",
        "qualification_utc": q["observed_utc"], "fixture_revision": REVISION,
        "fixture_utc": fixture["observed_utc"], "http_started_utc": proof["started_utc"],
        "live_http_pid_start_ticks_verified": True, "staged_count": 2,
        "base_iso_sha256": result["base_iso_sha256"], "output_sha256": result["output_sha256"],
        "host_receipt": result["receipt"],
        "scope": "Private ISO staging only; no disk/domain creation or guest boot",
    }
    fd = os.open(local_receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"staged_count": 2, "base_iso_sha256": data["base_iso_sha256"],
                      "output_sha256": data["output_sha256"], "http_process": "PID/start ticks verified"}))


if __name__ == "__main__":
    main()
