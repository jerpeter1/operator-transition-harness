#!/usr/bin/env python3
"""Stage added control-plane domain XML only; no libvirt or disk mutations."""
import argparse
import base64
import datetime as dt
import json
import os
import sys
from pathlib import Path
from common import HERE, host_python

MAX_AGE = dt.timedelta(seconds=600)
HOST_ROOT = "/home/ec2-user/gitops-fresh-gobase-20261111"
OLD_TEMPLATE = "ostest_master_0"
OLD_DOMAINS = ["ostest_master_0", "ostest_master_1", "ostest_master_2"]


def read(name):
    data = json.loads((HERE / name).read_text())
    if not isinstance(data, dict):
        raise ValueError("Invalid receipt: " + name)
    return data


def receipt_time(value):
    stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Receipt timestamp must include timezone")
    return stamp.astimezone(dt.timezone.utc)


def require_fresh(value, now, label):
    age = now - receipt_time(value)
    if age < dt.timedelta(0) or age > MAX_AGE:
        raise ValueError(label + " is not current within the 600-second window")


def gates(index):
    now = dt.datetime.now(dt.timezone.utc)
    baseline = read("baseline-http-status.json")
    if (baseline.get("accepted") is not True or baseline.get("complete") is not True
            or baseline.get("window_seconds") != 600 or baseline.get("expected_slots") != 600
            or baseline.get("recorded_samples") != 600 or baseline.get("failed_samples") != 0
            or baseline.get("missing_slots") != 0 or baseline.get("duplicate_slots") != 0):
        raise ValueError("First 600-sample baseline-plus-HTTP gate is not accepted")
    qualification = read("latest-platform-qualification.json")
    if (qualification.get("snapshot_prerequisites_pass") is not True
            or qualification.get("failures") != [] or qualification.get("expected_nodes") != index):
        raise ValueError("Latest platform qualification does not match the pre-add node count")
    require_fresh(qualification["observed_utc"], now, "Platform qualification")
    if receipt_time(baseline["observed_utc"]) > receipt_time(qualification["observed_utc"]):
        raise ValueError("Accepted first HTTP baseline must precede the current pre-add qualification")

    media = read("join-media-preparation.json")
    if (media.get("staged_count") != 2 or media.get("live_http_pid_start_ticks_verified") is not True
            or not isinstance(media.get("output_sha256"), list) or len(media["output_sha256"]) != 2):
        raise ValueError("Expected two staged join ISOs with live HTTP process proof")
    plan = read("prepared-inputs.json").get("plan", {})
    nodes = plan.get("nodes", [])
    if (plan.get("cluster") != "gobase" or plan.get("base_domain") != "test.metalkube.org"
            or plan.get("old_domains_retained_offline") != OLD_DOMAINS
            or len(nodes) != 3 or nodes[0].get("hostname") != "master-0"):
        raise ValueError("Fresh gobase plan is not the reviewed three-control-plane plan")
    node = nodes[index]
    if (node.get("name") != f"gobase_master_{index}" or node.get("hostname") != f"master-{index}"
            or node.get("memory_mib") != 16384 or node.get("vcpus") != 4
            or node.get("disk_gib") != 120 or node.get("ip") != f"192.168.112.{80+index}"):
        raise ValueError("Requested node does not match the 16/4/120GiB plan")
    if node.get("disk_path") != f"/var/lib/libvirt/images/gobase-20261111/master-{index}.qcow2":
        raise ValueError("Root disk path differs from the fresh namespace plan")
    if node.get("nvram_path") != f"/var/lib/libvirt/qemu/nvram/gobase_master_{index}_VARS.fd":
        raise ValueError("NVRAM path differs from the fresh namespace plan")
    return plan, node, qualification, baseline, media


def host_stage(index, plan, node, qualification, baseline, media):
    payload = {
        "index": index, "plan": plan, "node": node,
        "qualification_utc": qualification["observed_utc"],
        "baseline_utc": baseline["observed_utc"],
        "media_receipt": media,
    }
    encoded = base64.b64encode(json.dumps(payload).encode()).decode()
    remote = r'''import base64,datetime,hashlib,json,os,pathlib,subprocess,xml.etree.ElementTree as ET
c=json.loads(base64.b64decode("__PAYLOAD__"));i=c["index"];p=c["plan"];n=c["node"]
root=pathlib.Path(p["host_artifacts"]);xmlpath=root/("master-"+str(i)+".xml")
assert i in (1,2) and not xmlpath.exists(),"XML output exists or index invalid"
assert (c["media_receipt"].get("staged_count")==2 and c["media_receipt"].get("live_http_pid_start_ticks_verified") is True)
for old in p["old_domains_retained_offline"]:
 state=subprocess.check_output(["sudo","virsh","domstate",old],text=True).strip()
 assert state=="shut off","An original guest is not shut off"
qemu=subprocess.run(["/usr/libexec/qemu-kvm","-device","virtio-balloon-pci,help"],text=True,capture_output=True,timeout=20)
assert qemu.returncode==0 and "free-page-reporting" in qemu.stdout+qemu.stderr,"QEMU page reporting unsupported"
names=subprocess.check_output(["sudo","virsh","list","--all","--name"],text=True).splitlines()
uuids=subprocess.check_output(["sudo","virsh","list","--all","--uuid"],text=True).splitlines()
assert n["name"] not in names and n["uuid"].lower() not in [u.strip().lower() for u in uuids],"New domain name/UUID already exists"
for path in (n["disk_path"],n["nvram_path"],n["serial_log"]):
 check=subprocess.run(["sudo","test","!","-e",path],capture_output=True)
 assert check.returncode==0,"Disk/NVRAM/serial-log path collision"
staged_iso=root/"join"/("master-"+str(i)+".iso");dest_iso="/var/lib/libvirt/images/gobase-20261111/master-"+str(i)+".iso"
expected_iso_sha=c["media_receipt"]["output_sha256"][i-1]
def sha256_file(path):
 h=hashlib.sha256()
 with path.open("rb") as f:
  for block in iter(lambda:f.read(4*1024*1024),b""):h.update(block)
 return h.hexdigest()
assert staged_iso.is_file() and sha256_file(staged_iso)==expected_iso_sha,"Private staged join ISO missing or hash mismatch"
assert subprocess.run(["sudo","test","!","-e",dest_iso],capture_output=True).returncode==0,"Future CDROM destination already exists"
template=ET.fromstring(subprocess.check_output(["sudo","virsh","dumpxml",%r,"--inactive"],text=True))
template.find("name").text=n["name"];template.find("uuid").text=n["uuid"]
template.find("memory").text=str(n["memory_mib"]*1024);template.find("currentMemory").text=str(n["memory_mib"]*1024);template.find("vcpu").text=str(n["vcpus"])
nv=template.find("os/nvram");assert nv is not None,"Source template has no UEFI NVRAM element";nv.text=n["nvram_path"]
devices=template.find("devices");assert devices is not None
for cd in devices.findall("disk[@device='cdrom']"):devices.remove(cd)
cd=ET.SubElement(devices,"disk",type="file",device="cdrom");ET.SubElement(cd,"driver",name="qemu",type="raw");ET.SubElement(cd,"source",file=dest_iso);ET.SubElement(cd,"target",dev="sdc",bus="sata");ET.SubElement(cd,"readonly");ET.SubElement(cd,"boot",order="2")
disks=devices.findall("disk[@device='disk']");assert len(disks)==1,"Expected exactly one root disk in source template"
d=disks[0];d.set("type","file");driver=d.find("driver")
if driver is None:driver=ET.SubElement(d,"driver",name="qemu",type="qcow2")
driver.set("name","qemu");driver.set("type","qcow2");driver.set("cache","none")
for source in d.findall("source"):d.remove(source)
ET.SubElement(d,"source",file=n["disk_path"])
target=d.find("target");assert target is not None;target.set("dev","sda");target.set("bus","scsi")
serial_tag=d.find("serial")
if serial_tag is None:serial_tag=ET.SubElement(d,"serial")
serial_tag.text="gobase-master-"+str(i)+"-root"
if not devices.findall("controller[@type='scsi']"):ET.SubElement(devices,"controller",type="scsi",model="virtio-scsi")
for interface in devices.findall("interface"):devices.remove(interface)
iface=ET.SubElement(devices,"interface",type="bridge");ET.SubElement(iface,"mac",address=n["mac"]);ET.SubElement(iface,"source",bridge=p["bridge"]);ET.SubElement(iface,"model",type="virtio")
for tag in ("serial","console"):
 item=devices.find(tag)
 if item is not None:
  log=item.find("log")
  if log is not None:log.set("file",n["serial_log"])
  src=item.find("source")
  if src is not None:item.remove(src)
balloon=devices.find("memballoon");assert balloon is not None,"Source template has no memory balloon"
balloon.set("freePageReporting","on")
graphics=devices.find("graphics");assert graphics is not None,"Source template has no VNC graphics"
assert graphics.get("type")=="vnc","Source template graphics are not VNC"
graphics.set("listen","127.0.0.1");listen=graphics.find("listen")
if listen is None:listen=ET.SubElement(graphics,"listen",type="address")
listen.set("type","address");listen.set("address","127.0.0.1")
rendered=ET.tostring(template,encoding="unicode")
assert "ostest_master_" not in rendered and "/ostest" not in rendered,"Stale old-domain paths/identity remain in XML"
with xmlpath.open("x") as f:f.write(rendered+chr(10));f.flush();os.fsync(f.fileno())
os.chmod(xmlpath,0o600)
check=subprocess.run(["virt-xml-validate",str(xmlpath),"domain"],text=True,capture_output=True,timeout=30)
if check.returncode:
 xmlpath.unlink();raise RuntimeError("Domain XML schema validation failed; output removed")
result={"index":i,"domain_xml_staged":True,"schema_valid":True,"original_domains_off":True,"name_uuid_path_collisions_clear":True,"new_domain_defined":False,"new_disk_created":False,"booted":False,"xml_sha256":hashlib.sha256(xmlpath.read_bytes()).hexdigest(),"profile":{"memory_mib":n["memory_mib"],"vcpus":n["vcpus"],"disk_gib":n["disk_gib"],"freePageReporting":"on","root_serial":"gobase-master-"+str(i)+"-root"}}
print(json.dumps(result))
'''.replace("__PAYLOAD__", encoded)
    return host_python(remote.replace("__PAYLOAD__", encoded).replace("%r", repr(OLD_TEMPLATE)), 90)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True, type=int, choices=(1, 2))
    args = parser.parse_args()
    local_receipt = HERE / f"stage-added-master-{args.index}.json"
    if local_receipt.exists():
        raise SystemExit("Existing local staging receipt; refusing overwrite")
    plan, node, qualification, baseline, media = gates(args.index)
    result = host_stage(args.index, plan, node, qualification, baseline, media)
    if result.get("schema_valid") is not True or result.get("new_domain_defined") is not False:
        raise RuntimeError("Host did not confirm XML-only staging")
    data = {
        "observed_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "index": args.index, "domain_xml_staged": True, "schema_valid": True,
        "baseline_http_utc": baseline["observed_utc"],
        "qualification_utc": qualification["observed_utc"],
        "xml_sha256": result["xml_sha256"],
        "scope": "XML staging only; no domain definition, disk creation, or guest boot",
    }
    fd = os.open(local_receipt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"index": args.index, "schema_valid": True,
                      "xml_sha256": result["xml_sha256"], "scope": "XML staging only"}))


if __name__ == "__main__":
    main()
