"""Minimal host-side guard, embedded verbatim in approved preflight/stop programs."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import xml.etree.ElementTree as ET


VIRSH = ("/usr/bin/virsh", "--connect", "qemu:///system")
TIMER = "lab-autostop.timer"
SERVICE = "lab-autostop.service"
TIMER_PATH = "/org/freedesktop/systemd1/unit/lab_2dautostop_2etimer"
BOOT_ID = "/proc/sys/kernel/random/boot_id"
ASSET_TAG = "/sys/devices/virtual/dmi/id/board_asset_tag"
UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\Z")
HEX = re.compile(r"[a-f0-9]{64}\Z")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def disk_sources(xml, volume_path):
    """Match the retained lab parser's normalized file/volume disk inventory."""
    domain = ET.fromstring(xml)
    rows = []
    for disk in domain.findall("./devices/disk"):
        source = disk.find("source")
        if source is None:
            continue
        kind, serial = disk.get("type"), disk.findtext("serial")
        row = {"type": kind, "serial": serial}
        if kind == "volume":
            pool, volume = source.get("pool"), source.get("volume")
            require(bool(pool and volume), "libvirt volume identity missing")
            row.update(pool=pool, volume=volume, path=volume_path(pool, volume))
        elif kind in {"file", "block"}:
            row["path"] = source.get("file" if kind == "file" else "dev")
        else:
            raise ValueError("unqualified disk source type")
        require(isinstance(row["path"], str) and Path(row["path"]).is_absolute(), "disk source is not an absolute retained path")
        rows.append(row)
    require(bool(rows), "retained domain has no bound disk sources")
    return sorted(rows, key=lambda row: (row["path"], row["serial"] or ""))


def execute(policy, phase, scope, *, command=subprocess.run, read=None,
            monotonic=time.monotonic, sleep=time.sleep):
    """Run exact read-only preflight or gracefully stop only admitted guests."""
    if read is None:
        read = lambda name: Path(name).read_bytes()
    require(phase in {"preflight", "safe_stop"} and scope["target"] == policy["instance_id"], "host guard scope changed")
    require(scope["disposition"] in {"stop", "park"}, "unrecognized host disposition")
    remaining = scope["remote_seconds"]
    require(type(remaining) is int and 2 <= remaining <= 86_400, "invalid host guard timeout")
    deadline = monotonic() + remaining - 1

    def seconds():
        value = deadline - monotonic()
        if value <= 0:
            raise TimeoutError("host guard budget exhausted")
        return value

    def cmd(*argv):
        result = command(list(argv), capture_output=True, timeout=min(10, seconds()), check=False,
                         env={"LANG": "C", "LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/bin"})
        require(result.returncode == 0 and isinstance(result.stdout, bytes)
                and len(result.stdout) <= 1_048_576, "bounded host command failed")
        return result.stdout

    def timer():
        host = read(ASSET_TAG).decode("ascii").strip()
        boot = read(BOOT_ID).decode("ascii").strip()
        require(host == policy["instance_id"] and UUID.fullmatch(boot), "retained host identity differs")
        require(cmd("/usr/bin/systemctl", "is-active", TIMER).strip() == b"active", "native auto-stop timer not active")
        unit = cmd("/usr/bin/systemctl", "cat", TIMER)
        require(sha(unit) == policy["timer_sha256"], "native timer source changed")
        actions = re.findall(rb"^\s*(On[A-Za-z]+)\s*=([^\r\n]*)$", unit, re.MULTILINE)
        require([(key, value.strip()) for key, value in actions] == [(b"OnBootSec", b"4h")], "timer is not exactly the retained four-hour trigger")
        service = cmd("/usr/bin/systemctl", "show", TIMER, "--property=Unit", "--value").decode().strip()
        require(service == SERVICE, "native timer action differs")
        fields = cmd("/usr/bin/busctl", "--system", "get-property", "org.freedesktop.systemd1",
                     TIMER_PATH, "org.freedesktop.systemd1.Timer", "NextElapseUSecMonotonic").split()
        require(len(fields) == 2 and fields[0] == b"t" and fields[1].isdigit(), "no numeric native timer deadline")
        limit = int(fields[1])
        observed = int(monotonic() * 1_000_000)
        require(observed > 0 and (limit - observed) / 1_000_000 > seconds(), "timer cannot cover the host phase")
        return {"active": True, "unit_sha256": policy["timer_sha256"], "target_service": service,
                "boot_id": boot, "next_mono_us": limit, "observed_mono_us": observed,
                "remaining_seconds": (limit - observed) / 1_000_000}

    def inventory():
        identities = cmd(*VIRSH, "list", "--all", "--uuid").decode("ascii").split()
        require(len(identities) == len(policy["domains"]) and set(identities) == set(policy["domains"]),
                "libvirt domain inventory differs")
        return sorted(identities)

    def state(guest):
        text = cmd(*VIRSH, "domstate", guest, "--reason").decode().strip()
        require(re.fullmatch(r"(?:running|in shutdown|shut off) \([^\r\n]+\)", text) is not None,
                "domain in an unapproved or unrecognized power state")
        return text

    def retained():
        out = {}
        for guest in inventory():
            info = cmd(*VIRSH, "dominfo", guest).decode()
            require(re.findall(r"^Autostart:\s*(\S+)\s*$", info, re.MULTILINE) == ["disable"], "guest autostart enabled or unknown")
            xml = cmd(*VIRSH, "dumpxml", guest, "--inactive")
            domain = ET.fromstring(xml)
            require(domain.findtext("uuid", "").lower() == guest, "inactive XML guest identity differs")
            blocks = disk_sources(xml, lambda pool, vol: cmd(*VIRSH, "vol-path", "--pool", pool, vol).decode().strip())
            pins = {"xml_sha256": sha(xml), "block_map_sha256": sha(canonical(blocks))}
            require(pins == policy["domains"][guest], "retained guest configuration changed")
            out[guest] = pins
        return out

    first = timer()
    pins = retained()
    original = {guest: state(guest) for guest in pins}
    active = {guest for guest, value in original.items() if not value.startswith("shut off ")}
    require(active <= set(policy["may_run"]), "unexpected active guest; no shutdown request")
    base = {"attempt_id": scope["attempt_id"], "target": scope["target"], "plan_sha256": scope["plan_sha256"],
            "phase": phase, "result": "Passed"}
    if phase == "preflight":
        return {**base, "instance_id": policy["instance_id"], "timer": first,
                "retained_domain_sha256": sha(canonical(pins)), "guest_state": original}

    for guest in sorted(active):
        # No destroy, force, restart or timer action exists on this path.
        if original[guest].startswith("running "):
            cmd(*VIRSH, "shutdown", guest, "--mode", "acpi")
    while True:
        states = {guest: state(guest) for guest in inventory()}
        if all(value.startswith("shut off ") for value in states.values()):
            break
        require(all(guest in active or value.startswith("shut off ") for guest, value in states.items()),
                "unapproved guest became active during shutdown")
        sleep(min(2, seconds()))
    require(all(states[guest] == "shut off (shutdown)" for guest in active), "guest stopped without graceful shutdown proof")
    require(retained() == pins and all(state(guest) == states[guest] for guest in pins), "guest state or configuration changed during capture")
    final_timer = timer()
    require((first["boot_id"], first["next_mono_us"]) == (final_timer["boot_id"], final_timer["next_mono_us"]),
            "timer or host boot changed during shutdown")
    result = {**base, "disposition": scope["disposition"], "timer_before": first, "timer_after": final_timer,
              "domains": {guest: {"state": "shut off", "autostart": False,
                                  "method": "graceful" if guest in active else "already-off"} for guest in pins}}
    if scope["disposition"] == "park":
        raw = canonical({"schema": "ocpedge-retained-guest-checkpoint-v1", "attempt_id": scope["attempt_id"],
                         "plan_sha256": scope["plan_sha256"], "host_boot_id": final_timer["boot_id"],
                         "retained_domains": pins, "shutdown_states": states})
        result.update(park_sha256=sha(raw), park_body_b64=base64.b64encode(raw).decode())
    return result


def main(policy, phase):
    import sys
    try:
        binding = {"attempt_id": os.environ["OCPEDGE_ATTEMPT"], "target": os.environ["OCPEDGE_TARGET"],
                   "plan_sha256": os.environ["OCPEDGE_PLAN_SHA256"], "disposition": os.environ["OCPEDGE_DISPOSITION"],
                   "remote_seconds": int(os.environ["OCPEDGE_REMOTE_SECONDS"])}
        require(bool(HEX.fullmatch(binding["plan_sha256"])), "invalid signed plan digest")
        print(json.dumps(execute(policy, phase, binding), sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, ET.ParseError, subprocess.SubprocessError) as error:
        # Never echo host or credential-bearing data to the terminal.
        print(type(error).__name__, file=sys.stderr)
        return 1
