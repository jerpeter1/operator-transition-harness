#!/usr/bin/env python3
"""Collect read-only evidence for the next retained-hardware installer plan.

The remote payload executes only inventory reads. It never starts/stops guests,
mounts/formats disks, writes host files, or changes cloud state. Local result
files are written only after the complete response passes validation.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
from types import ModuleType
from collections.abc import Mapping

from retained_inventory import InventoryError, build_inventory, canonical_sha256


OLD_RUN = "gitops-full-20261112"
OLD_REMOTE = "/home/ec2-user/gitops-full-gobase-20261112"
OLD_INITIAL_PLAN = "/home/ec2-user/gitops-fresh-gobase-20261111/plan.json"
OUTPUT_FILES = ("retained-input-plan.json", "retained-input-receipt.json",
                "retained-storage.json", "retained-inventory-collection.json")
NODE_COUNT = 3


class CollectionError(ValueError):
    """Raised when the prior-run evidence, protocol, or read-only result is invalid."""


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise CollectionError(message)


def _load_protocol(output_dir: Path) -> dict:
    module_path = Path(__file__).with_name("observation_protocol.py")
    spec = importlib.util.spec_from_file_location("retained_inventory_observation_protocol", module_path)
    _require(spec is not None and spec.loader is not None, "cannot load output protocol validator")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.load_protocol(output_dir / "run-protocol.json")


def _private_dir(path: Path, *, label: str, root: Path) -> Path:
    _require(not path.is_symlink() and path.is_dir(), f"{label} must be an existing real directory")
    resolved = path.resolve(strict=True)
    _require(resolved.is_relative_to(root.resolve(strict=True)), f"{label} must stay under project root")
    metadata = resolved.stat()
    _require(metadata.st_uid == os.getuid() and stat.S_IMODE(metadata.st_mode) == 0o700,
             f"{label} must be owned by this user and mode 0700")
    return resolved


def _load_json(path: Path, label: str) -> dict:
    _require(path.is_file() and not path.is_symlink(), f"{label} is missing or not a regular file")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CollectionError(f"{label} is not valid JSON") from exc
    _require(isinstance(value, dict), f"{label} must contain a JSON object")
    return value


def _normalize_remote_indices(value, label: str) -> dict:
    _require(isinstance(value, Mapping) and set(value) == {"0", "1", "2"},
             f"remote {label} must contain string indices 0, 1, and 2")
    return {index: value[str(index)] for index in range(NODE_COUNT)}


def _validate_retained_storage(value) -> dict:
    _require(isinstance(value, Mapping) and value.get("prior_run") == OLD_RUN,
             "remote retained storage record is not from the original run")
    binding, intent, storage = (value.get("binding"), value.get("format_intent"), value.get("storage"))
    _require(all(isinstance(item, Mapping) for item in (binding, intent, storage)),
             "remote retained storage subrecords must be objects")
    volume, root_volume = binding.get("volume_id"), binding.get("root_volume_id")
    _require(binding.get("cloud_attachment_verified") is True and binding.get("encrypted") is True
             and type(binding.get("size_gib")) is int and binding.get("size_gib") == 200
             and binding.get("type") == "gp3", "current owned storage binding is invalid")
    _require(isinstance(volume, str) and volume.startswith("vol-") and
             isinstance(root_volume, str) and root_volume.startswith("vol-") and volume != root_volume,
             "current owned storage volume IDs are invalid")
    expected_pool = "/var/lib/libvirt/images/" + OLD_RUN
    filesystem_uuid = intent.get("filesystem_uuid")
    _require(intent.get("volume_id") == volume and intent.get("pool") == expected_pool and
             storage.get("volume_id") == volume and storage.get("pool") == expected_pool and
             storage.get("filesystem_uuid") == filesystem_uuid and
             storage.get("mounted_and_verified") is True and
             isinstance(filesystem_uuid, str) and filesystem_uuid,
             "current format intent and storage receipt disagree")
    return {"prior_run": OLD_RUN, "binding": dict(binding),
            "format_intent": dict(intent), "storage": dict(storage)}


def _previous_context(previous_run_dir: Path, output_dir: Path, project_root: Path) -> tuple[dict, str]:
    project_root = project_root.resolve(strict=True)
    expected_previous = project_root / "lab" / "private" / OLD_RUN
    previous = _private_dir(previous_run_dir, label="previous run directory", root=project_root)
    _require(previous == expected_previous.resolve(strict=True),
             "previous run directory must be exactly the completed original run")
    private_root = project_root / "lab" / "private"
    output = _private_dir(output_dir, label="output directory", root=private_root)
    protocol = _load_protocol(output)
    _require(protocol["run"] != OLD_RUN and output.name == protocol["run"],
             "output directory must match a new isolated run protocol")
    _require(protocol["remote_root"] != OLD_REMOTE and
             protocol["remote_root"] == "/home/ec2-user/" + protocol["run"],
             "output protocol must declare a distinct new remote run")
    _require(protocol["storage_root"] == "/var/lib/libvirt/images/" + protocol["run"],
             "output protocol storage path does not match its new run")
    for filename in OUTPUT_FILES:
        _require(not (output / filename).exists() and not (output / filename).is_symlink(),
                 f"refusing to replace existing output {filename}")
    marker = _load_json(previous / "first-mutation.json", "previous first-mutation record")
    _require(marker.get("run") == OLD_RUN and isinstance(marker.get("plan_sha256"), str)
             and len(marker["plan_sha256"]) == 64
             and all(char in "0123456789abcdef" for char in marker["plan_sha256"]),
             "previous first-mutation record does not bind the expected run and plan")
    return protocol, marker["plan_sha256"]


def _remote_code(expected_plan_sha256: str) -> tuple[str, str]:
    module_path = Path(__file__).with_name("retained_inventory.py")
    source = module_path.read_bytes()
    source_sha = hashlib.sha256(source).hexdigest()
    encoded = base64.b64encode(source).decode("ascii")
    expected_json = json.dumps(expected_plan_sha256)
    code = r'''import base64,datetime as dt,hashlib,json,os,re,subprocess,types,xml.etree.ElementTree as ET
from pathlib import Path
SRC=base64.b64decode(__SRC_B64__)
SRC_SHA=hashlib.sha256(SRC).hexdigest()
assert SRC_SHA==__SRC_SHA__,"inventory module source hash mismatch"
mod=types.ModuleType("retained_inventory_remote")
exec(compile(SRC,"retained_inventory.py","exec"),mod.__dict__)
OLD="/home/ec2-user/gitops-full-gobase-20261112"
INITIAL="/home/ec2-user/gitops-fresh-gobase-20261111/plan.json"
EXPECTED_RAW_PLAN_SHA=__EXPECTED_PLAN_SHA__
OLD_GUESTS=["ostest_master_0","ostest_master_1","ostest_master_2"]
def read_json(path):
    return json.loads(Path(path).read_text())
def cmd(args):
    return subprocess.check_output(args,text=True,stderr=subprocess.STDOUT,timeout=45).strip()
def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()
def sha_path(path):
    fields=cmd(["sudo","sha256sum",path]).split()
    assert len(fields)>=2 and fields[1]==path,"sha256sum did not report the exact requested path"
    assert re.fullmatch(r"[0-9a-f]{64}",fields[0]),"sha256sum digest invalid"
    return fields[0]
def off_and_disabled(name):
    state=cmd(["sudo","virsh","domstate",name]).strip().lower()
    info=cmd(["sudo","virsh","dominfo",name])
    autostart=[x.split(":",1)[1].strip().lower() for x in info.splitlines() if x.split(":",1)[0].strip().lower()=="autostart"]
    assert state=="shut off", "a known guest is not shut off"
    assert autostart==["disable"], "a known guest autostart is not disabled"
def parse_dhcp_hosts(text):
    root=ET.fromstring(text)
    hosts={}
    for item in root.findall("./ip/dhcp/host"):
        mac=item.get("mac","").lower(); address=item.get("ip","")
        assert re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}",mac),"static DHCP host MAC invalid"
        import ipaddress
        address=str(ipaddress.IPv4Address(address))
        hosts.setdefault(mac,[]).append(address)
    return hosts
def one(items,label):
    assert len(items)==1,"expected exactly one "+label
    return items[0]
def xml_info(name):
    text=cmd(["sudo","virsh","dumpxml",name,"--inactive"]).strip()
    return text,ET.fromstring(text)
def memory_mib(root):
    item=one(root.findall("memory"),"memory setting")
    value=int(item.text); unit=item.get("unit","KiB").lower()
    factors={"b":1/1024**2,"kb":1/1024,"kib":1/1024,"mb":1,"mib":1,"gb":1024,"gib":1024,"tb":1024**2,"tib":1024**2}
    assert unit in factors,"unsupported memory unit"
    result=value*factors[unit]
    assert result==int(result),"memory does not convert to whole MiB"
    return int(result)
def cpu_digest(root):
    cpu=one(root.findall("cpu"),"CPU profile")
    canonical=ET.tostring(cpu,encoding="utf-8",short_empty_elements=True)
    return hashlib.sha256(canonical).hexdigest()
def disk_paths(root):
    writable=[d for d in root.findall("./devices/disk") if d.get("device")=="disk" and d.find("readonly") is None]
    disk=one(writable,"writable root disk")
    source=one(disk.findall("source"),"writable disk source")
    disk_path=source.get("file")
    assert disk_path,"writable root disk source must be a file"
    media=[d for d in root.findall("./devices/disk") if d.get("device")=="cdrom"]
    cdrom=one(media,"CD-ROM")
    media_path=one(cdrom.findall("source"),"CD-ROM source").get("file")
    assert media_path,"CD-ROM source must be a file"
    logs=[]
    for tag in ("serial","console"):
        for node in root.findall("./devices/"+tag):
            log=node.find("log")
            source_node=node.find("source")
            candidate=log.get("file") if log is not None else (source_node.get("path") if source_node is not None else None)
            if candidate: logs.append(candidate)
    logs=sorted(set(logs))
    serial_log=one(logs,"serial log path")
    serial=disk.findtext("serial")
    return disk_path,media_path,serial_log,serial
def observe(name,node,expected_ip,leases,old_binding,booted,network,cpu_profile):
    text,root=xml_info(name)
    assert root.findtext("name")==node["name"] and root.findtext("uuid")==node["uuid"],"domain identity mismatch"
    assert memory_mib(root)==node["memory_mib"] and int(one(root.findall("vcpu"),"vCPU setting").text)==node["vcpus"],"domain hardware mismatch"
    assert cpu_digest(root)==cpu_profile,"domain CPU profile changed from preserved hardware"
    interfaces=root.findall("./devices/interface")
    interface=one(interfaces,"network interface")
    mac=one(interface.findall("mac"),"interface MAC").get("address").lower()
    source=one(interface.findall("source"),"interface source")
    bridge=source.get("bridge")
    assert bridge==network,"domain bridge changed"
    assert leases.get(mac)==[expected_ip],"static DHCP mapping is not unique for planned MAC/IP"
    disk_path,media_path,serial_log,serial=disk_paths(root)
    nvram=one(root.findall("./os/nvram"),"NVRAM path").text
    assert nvram,"NVRAM path missing"
    expected_paths={"disk_path":node["disk_path"] if booted else old_binding["old_root_disk"],
                    "nvram_path":node["nvram_path"] if booted else old_binding["old_nvram"],
                    "serial_log":node["serial_log"] if booted else old_binding["old_serial_log"],
                    "media_path":node["media_path"] if booted else old_binding["old_media"]}
    assert {"disk_path":disk_path,"nvram_path":nvram,"serial_log":serial_log,"media_path":media_path}==expected_paths,"domain resource path changed"
    info=json.loads(cmd(["sudo","qemu-img","info","--output=json",disk_path]))
    assert info.get("format")=="qcow2" and info.get("virtual-size")==120*1024**3,"root disk is not exact 120-GiB qcow2"
    actual_size=info.get("actual-size")
    assert type(actual_size) is int and actual_size>=0,"actual disk size is invalid"
    assert serial==old_binding.get("guest_disk_serial"),"guest disk serial changed"
    nvram_sha=sha_path(nvram)
    domain={"name":node["name"],"uuid":node["uuid"],"hostname":node["hostname"],"mac":mac,"ip":expected_ip,
            "bridge":bridge,"vcpus":node["vcpus"],"memory_mib":node["memory_mib"],"cpu_profile":cpu_profile,
            "state":"shut off","autostart_enabled":False,"paths":expected_paths,
            "disk":{"format":"qcow2","virtual_size_bytes":120*1024**3,"actual_size_bytes":actual_size,"serial":serial},
            "nvram_sha256":nvram_sha,"xml_sha256":sha(text)}
    return domain,text

base=Path(OLD)
plan_path=base/"plan.json"
raw_plan=plan_path.read_bytes()
assert hashlib.sha256(raw_plan).hexdigest()==EXPECTED_RAW_PLAN_SHA,"current plan differs from immutable first-mutation binding"
current_raw=json.loads(raw_plan)
initial_raw=read_json(INITIAL)
marker=read_json(base/"first-mutation.json")
assert marker.get("run")=="gitops-full-20261112" and marker.get("plan_sha256")==EXPECTED_RAW_PLAN_SHA,"first-mutation record changed"
assert len(current_raw.get("nodes",[]))==3 and len(initial_raw.get("nodes",[]))==3,"plans must contain three nodes"
assert current_raw.get("run")=="gitops-full-20261112","current plan run mismatch"
for guest in OLD_GUESTS+ [n["name"] for n in current_raw["nodes"]]: off_and_disabled(guest)
assert cmd(["systemctl","is-active","lab-autostop.timer"]).strip()=="active","auto-stop timer inactive"
network=current_raw.get("bridge")
assert network,"bridge missing from current plan"
network_xml=cmd(["sudo","virsh","net-dumpxml",network,"--inactive"])
lease_rows=parse_dhcp_hosts(network_xml)
bindings=current_raw.get("retained_bindings")
assert isinstance(bindings,list) and len(bindings)==3,"retained bindings missing"
old_xml_hashes=[]
trusted_cpus={}
for i,node in enumerate(current_raw["nodes"]):
    preserved=base/"preserved"/(node["hostname"]+".xml")
    preserved_text=preserved.read_text().strip()
    preserved_hash=sha(preserved_text)
    assert preserved_hash==bindings[i].get("xml_sha256"),"preserved original XML hash differs from trusted binding"
    trusted_cpus[i]=cpu_digest(ET.fromstring(preserved_text))
    old_xml_hashes.append(preserved_hash)
boot0=read_json(base/"boot-sno.json")
assert boot0.get("new_sno_running") is True and boot0.get("domain_uuid_bound") is True and boot0.get("fresh_os_on_retained_hardware") is True,"fresh SNO receipt does not prove retained-hardware boot"
boot1=read_json(base/"boot-added-master-1.json")
assert boot1.get("run")==current_raw["run"] and boot1.get("plan_sha256")==EXPECTED_RAW_PLAN_SHA and boot1.get("retained_uuid_verified") is True and boot1.get("node_index")==1 and boot1.get("hostname")=="master-1" and boot1.get("domain_running") is True,"node 1 boot receipt is not bound to the retained plan"
assert not (base/"boot-added-master-2-intent.json").exists() and not (base/"boot-added-master-2.json").exists(),"node 2 boot intent/result exists"
current={k:current_raw[k] for k in ("run","cluster","base_domain","machine_cidr","cluster_cidr","service_cidr","network","bridge","gateway") if k in current_raw}
current["nodes"]=[{k:n[k] for k in ("name","uuid","hostname","mac","ip","vcpus","memory_mib","disk_gib","disk_path","nvram_path","serial_log","media_path","disk_serial") if k in n} for n in current_raw["nodes"]]
current["retained_bindings"]=[{k:b[k] for k in ("old_root_disk","old_nvram","old_media","old_serial_log","guest_disk_serial","old_nvram_sha256","xml_sha256","old_disk_actual_size") if k in b} for b in bindings]
initial={k:initial_raw[k] for k in ("cluster","base_domain","machine_cidr","cluster_cidr","service_cidr","network","bridge","gateway") if k in initial_raw}
initial["nodes"]=[{k:n[k] for k in ("name","uuid","hostname","mac","ip","vcpus","memory_mib","disk_gib","disk_serial") if k in n} for n in initial_raw["nodes"]]
assert all(type(node.get("disk_gib")) is int and node["disk_gib"]==120 for node in current["nodes"]+initial["nodes"]),"trusted plans must bind 120-GiB disks"
leases_by_node={}
for n in current["nodes"]:
    matches=lease_rows.get(n["mac"].lower(),[])
    assert len(matches)==1 and matches[0]==n["ip"],"DHCP mapping differs from trusted plan"
    leases_by_node[n["name"]]=matches[0]
observations={"offline_guests":{name:True for name in OLD_GUESTS},"all_off":True}
for i,node in enumerate(current["nodes"]):
    booted=i in (0,1)
    observed,actual_xml=observe(node["name"],node,leases_by_node[node["name"]],lease_rows,bindings[i],booted,network,trusted_cpus[i])
    if i==2: assert sha(actual_xml)==bindings[i].get("xml_sha256"),"unbooted node 2 domain XML changed"
    observations[i]=observed
canonical_current_sha=mod.canonical_sha256(current)
boot_receipts={i:{"booted":i in (0,1),"current_plan_sha256":canonical_current_sha} for i in range(3)}
storage_binding=read_json(base/"volume-binding.json")
format_intent=read_json(base/"format-intent.json")
storage=read_json(base/"storage-mounted.json")
assert storage_binding.get("cloud_attachment_verified") is True and storage_binding.get("encrypted") is True and storage_binding.get("size_gib")==200 and storage_binding.get("type")=="gp3","current owned storage binding invalid"
assert format_intent.get("pool")=="/var/lib/libvirt/images/gitops-full-20261112" and storage.get("pool")==format_intent["pool"] and storage.get("volume_id")==storage_binding["volume_id"] and storage.get("filesystem_uuid")==format_intent.get("filesystem_uuid") and storage.get("mounted_and_verified") is True,"current owned storage receipts disagree"
result={"initial_plan":initial,"current_plan":current,"domain_observations":observations,
        "current_boot_receipts":boot_receipts,"trusted_cpu_profiles":trusted_cpus,
        "retained_storage":{"prior_run":current_raw["run"],"binding":storage_binding,"format_intent":format_intent,"storage":storage},
        "observed_utc":dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00","Z"),
        "source_sha256":SRC_SHA,"original_current_plan_sha256":EXPECTED_RAW_PLAN_SHA}
print(json.dumps(result,separators=(",",":")))
'''
    code = code.replace("__SRC_B64__", repr(encoded)).replace("__SRC_SHA__", repr(source_sha))
    code = code.replace("__EXPECTED_PLAN_SHA__", expected_json)
    return code, source_sha


def host_program(expected_plan_sha256: str | None = None) -> str:
    """Return the read-only remote Python program; tests compile but never execute it."""
    if expected_plan_sha256 is None:
        expected_plan_sha256 = "0" * 64
    _require(isinstance(expected_plan_sha256, str) and len(expected_plan_sha256) == 64,
             "expected current plan hash must be SHA-256 hex")
    _require(all(char in "0123456789abcdef" for char in expected_plan_sha256),
             "expected current plan hash must be lowercase SHA-256 hex")
    return _remote_code(expected_plan_sha256)[0]


def _load_previous_transport(previous_run_dir: Path, project_root: Path) -> ModuleType:
    transport_path = previous_run_dir / "remote.py"
    _require(transport_path.is_file() and not transport_path.is_symlink(),
             "previous private remote transport is missing")
    spec = importlib.util.spec_from_file_location("retained_previous_remote", transport_path)
    _require(spec is not None and spec.loader is not None, "cannot load previous private remote transport")
    module = importlib.util.module_from_spec(spec)
    old_root, old_run = os.environ.get("GITOPS_PROJECT_ROOT"), os.environ.get("GITOPS_RUN_DIR")
    os.environ["GITOPS_PROJECT_ROOT"] = str(project_root)
    os.environ["GITOPS_RUN_DIR"] = str(previous_run_dir)
    try:
        spec.loader.exec_module(module)
    finally:
        if old_root is None:
            os.environ.pop("GITOPS_PROJECT_ROOT", None)
        else:
            os.environ["GITOPS_PROJECT_ROOT"] = old_root
        if old_run is None:
            os.environ.pop("GITOPS_RUN_DIR", None)
        else:
            os.environ["GITOPS_RUN_DIR"] = old_run
    _require(callable(getattr(module, "run", None)), "previous private transport has no run function")
    return module


def _write_exclusive(path: Path, content: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        try:
            path.unlink()
        except OSError:
            pass
        raise


def _commit_outputs(output_dir: Path, values: dict[str, dict]) -> None:
    """Write fully validated JSON documents with exclusive private creation."""
    encoded = {name: (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()
               for name, value in values.items()}
    _require(set(encoded) == set(OUTPUT_FILES), "internal output set is incomplete")
    created = []
    try:
        for name in OUTPUT_FILES:
            path = output_dir / name
            _write_exclusive(path, encoded[name])
            created.append(path)
        directory = os.open(output_dir, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except Exception:
        for path in created:
            try:
                path.unlink()
            except OSError:
                pass
        raise


def collect(*, previous_run_dir: Path, output_dir: Path, project_root: Path,
            transport_run=None, now_utc: dt.datetime | None = None) -> dict:
    """Collect, validate, and persist only the four credential-free inventory outputs."""
    project_root = Path(project_root).resolve(strict=True)
    previous_run_dir = Path(previous_run_dir)
    output_dir = Path(output_dir)
    protocol, expected_plan_sha = _previous_context(previous_run_dir, output_dir, project_root)
    previous_run_dir = previous_run_dir.resolve(strict=True)
    if transport_run is None:
        transport_run = _load_previous_transport(previous_run_dir, project_root).run
    remote_code, module_sha = _remote_code(expected_plan_sha)
    command = "python3 -c " + shlex.quote(remote_code)
    result = transport_run(command, timeout=180)
    _require(getattr(result, "returncode", None) == 0,
             "remote read-only inventory collection failed; inspect preserved private transport logs")
    try:
        remote = json.loads(result.stdout)
    except (TypeError, json.JSONDecodeError) as exc:
        raise CollectionError("remote inventory response is not valid JSON") from exc
    _require(isinstance(remote, dict), "remote inventory response must be an object")
    _require(remote.get("source_sha256") == module_sha,
             "remote inventory module source hash differs from local source")
    _require(remote.get("original_current_plan_sha256") == expected_plan_sha,
             "remote current plan hash differs from first-mutation binding")
    required = {"initial_plan", "current_plan", "domain_observations", "current_boot_receipts",
                "trusted_cpu_profiles", "retained_storage", "observed_utc"}
    _require(required.issubset(remote), "remote inventory response is incomplete")
    _require(set(remote).issubset(required | {"source_sha256", "original_current_plan_sha256"}),
             "remote inventory response contains unexpected data")
    retained_storage = _validate_retained_storage(remote["retained_storage"])
    observations = remote["domain_observations"]
    _require(isinstance(observations, Mapping), "remote domain observations must be an object")
    indexed_observations = {key: value for key, value in observations.items() if key in {"0", "1", "2"}}
    observations = {key: value for key, value in observations.items() if key not in {"0", "1", "2"}}
    observations.update(_normalize_remote_indices(indexed_observations, "domain observations"))
    boot_receipts = _normalize_remote_indices(remote["current_boot_receipts"], "boot receipts")
    cpu_profiles = _normalize_remote_indices(remote["trusted_cpu_profiles"], "trusted CPU profiles")
    now_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    try:
        plan, receipt = build_inventory(initial_plan=remote["initial_plan"],
                                        current_plan=remote["current_plan"],
                                        domain_observations=observations,
                                        current_boot_receipts=boot_receipts,
                                        trusted_cpu_profiles=cpu_profiles,
                                        now_utc=now_utc)
    except InventoryError as exc:
        raise CollectionError(f"retained inventory validation failed: {exc}") from exc
    collection = {"schema": "retained-inventory-collection-v1",
                  "run": protocol["run"], "previous_run": OLD_RUN,
                  "observed_utc": remote["observed_utc"],
                  "collected_utc": now_utc.isoformat().replace("+00:00", "Z"),
                  "original_current_plan_sha256": expected_plan_sha,
                  "current_plan_sha256": receipt["current_plan_sha256"],
                  "inventory_module_sha256": module_sha,
                  "all_six_guests_off": plan["retained_inventory"]["all_six_guests_off"],
                  "node_count": len(plan["nodes"]),
                  "source_plan_credentials_copied": False}
    outputs = {"retained-input-plan.json": plan,
               "retained-input-receipt.json": receipt,
               "retained-storage.json": dict(retained_storage),
               "retained-inventory-collection.json": collection}
    _commit_outputs(output_dir, outputs)
    return collection


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous-run-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    args = parser.parse_args(argv)
    collection = collect(previous_run_dir=args.previous_run_dir,
                         output_dir=args.output_dir,
                         project_root=args.project_root)
    print(json.dumps(collection, sort_keys=True))


if __name__ == "__main__":
    main()
