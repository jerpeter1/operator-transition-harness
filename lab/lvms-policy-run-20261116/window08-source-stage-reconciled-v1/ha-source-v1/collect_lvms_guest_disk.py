#!/usr/bin/env python3
"""Read-only pre-LVMS guest disk blankness/identity capture.

This runs inside the expected guest before the LVMS operator consumes the
device. It never writes to a disk. Save the output under private host-side
evidence storage; normalized fields intentionally omit owner/backing identity,
which must be bound by the independent host-side map.
"""
import argparse
import datetime as dt
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import uuid


BY_ID_PATTERN = re.compile(r"^/dev/disk/by-id/virtio-lvms-master-[012]-data$")
SIZE_10_GIB = 10 * 1024 * 1024 * 1024
LSBLK_COLUMNS = "NAME,PATH,TYPE,SIZE,SERIAL,RO,FSTYPE,MOUNTPOINTS,PKNAME"
MISSING = object()


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _safe_device_path(path):
    if not isinstance(path, str) or not path.startswith("/dev/"):
        return False
    pure = PurePosixPath(path)
    return (pure.is_absolute() and ".." not in pure.parts and pure != PurePosixPath("/dev")
            and bool(pure.name))


def _capture(raw, name, problems):
    value = raw.get(name) if isinstance(raw, dict) else None
    if not isinstance(value, dict):
        problems.append(f"{name}: command capture missing")
        return None
    status = value.get("returncode")
    if type(status) is not int:
        problems.append(f"{name}: command exit status missing")
        return None
    if status != 0:
        problems.append(f"{name}: command failed with exit {status}")
        return None
    stdout = value.get("stdout")
    if not isinstance(stdout, str):
        problems.append(f"{name}: command stdout missing")
        return None
    return stdout


def _uuid_value(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return str(uuid.UUID(value.strip()))
    except (ValueError, AttributeError):
        return None


def _device_nodes(item, problems, label="lsblk device"):
    if not isinstance(item, dict):
        problems.append(f"{label}: malformed device record")
        return []
    nodes = [item]
    children = item.get("children", [])
    if children is None:
        children = []
    if not isinstance(children, list):
        problems.append(f"{label}: children field is malformed")
        return nodes
    if children:
        problems.append(f"{label}: child devices or partitions are present")
    for child in children:
        nodes.extend(_device_nodes(child, problems, "lsblk child"))
    return nodes


def normalize(raw, *, by_id, expected_serial, expected_hostname,
              expected_guest_uuid, observed_at=None):
    """Validate raw command evidence without issuing commands or filling gaps."""
    problems = []
    if not isinstance(by_id, str) or not BY_ID_PATTERN.fullmatch(by_id):
        problems.append("by-id path must be /dev/disk/by-id/virtio-lvms-master-[012]-data")
    for value, label in ((expected_serial, "expected serial"),
                         (expected_hostname, "expected hostname"),
                         (expected_guest_uuid, "expected guest UUID")):
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{label}: required value missing")
    expected_uuid = _uuid_value(expected_guest_uuid)
    if expected_uuid is None:
        problems.append("expected guest UUID is not a valid UUID")

    hostname_stdout = _capture(raw, "hostname", problems)
    dmi_stdout = _capture(raw, "dmi_uuid", problems)
    boot_stdout = _capture(raw, "boot_id", problems)
    resolved_stdout = _capture(raw, "resolve_by_id", problems)
    observed_hostname = hostname_stdout.strip() if hostname_stdout is not None else None
    observed_uuid = _uuid_value(dmi_stdout.strip()) if dmi_stdout is not None else None
    boot_id = _uuid_value(boot_stdout.strip()) if boot_stdout is not None else None
    resolved = resolved_stdout.strip() if resolved_stdout is not None else None
    if hostname_stdout is not None:
        if not observed_hostname:
            problems.append("hostname: empty value")
        elif expected_hostname and observed_hostname != expected_hostname:
            problems.append("hostname differs from expected guest")
    if dmi_stdout is not None:
        if observed_uuid is None:
            problems.append("DMI product UUID is missing or malformed")
        elif expected_uuid is not None and observed_uuid != expected_uuid:
            problems.append("DMI product UUID differs from expected guest UUID")
    if boot_stdout is not None and boot_id is None:
        problems.append("boot_id is missing or malformed")
    if resolved_stdout is not None and not _safe_device_path(resolved):
        problems.append("resolved by-id target is not a safe /dev device path")

    stat_stdout = _capture(raw, "stat_target", problems)
    if stat_stdout is not None and stat_stdout.strip() != "block special file":
        problems.append("resolved by-id target is not a block device")

    lsblk_stdout = _capture(raw, "lsblk", problems)
    lsblk_root = None
    all_nodes = []
    if lsblk_stdout is not None:
        try:
            lsblk_data = json.loads(lsblk_stdout)
        except (json.JSONDecodeError, TypeError):
            lsblk_data = None
            problems.append("lsblk: successful output is not valid JSON")
        if isinstance(lsblk_data, dict) and isinstance(lsblk_data.get("blockdevices"), list):
            roots = lsblk_data["blockdevices"]
            if not roots:
                problems.append("lsblk: no target device records")
            else:
                for root in roots:
                    all_nodes.extend(_device_nodes(root, problems))
                matches = [node for node in all_nodes if node.get("path") == resolved]
                if len(matches) != 1:
                    problems.append("lsblk: expected exactly one row for the resolved target")
                else:
                    lsblk_root = matches[0]
                if len(all_nodes) != 1:
                    problems.append("lsblk: child devices or partitions are present")
        else:
            problems.append("lsblk: blockdevices field missing or malformed")

    normalized_device = None
    if lsblk_root is not None:
        required = ("name", "path", "type", "size", "serial", "ro", "fstype",
                    "mountpoints", "pkname")
        for field in required:
            if field not in lsblk_root:
                problems.append(f"lsblk: required {field} field missing")
        if all(field in lsblk_root for field in required):
            name = lsblk_root["name"]
            path = lsblk_root["path"]
            device_type = lsblk_root["type"]
            size = lsblk_root["size"]
            serial = lsblk_root["serial"]
            read_only = lsblk_root["ro"]
            fstype = lsblk_root["fstype"]
            mountpoints = lsblk_root["mountpoints"]
            parent_name = lsblk_root["pkname"]
            if not isinstance(name, str) or not name:
                problems.append("lsblk: NAME is missing")
            if not _safe_device_path(path) or path != resolved:
                problems.append("lsblk: PATH differs from resolved by-id target")
            if device_type != "disk":
                problems.append("lsblk: target is not a whole disk")
            if type(size) is not int or size != SIZE_10_GIB:
                problems.append("lsblk: target size is not exactly 10 GiB")
            if not isinstance(serial, str) or not serial:
                problems.append("lsblk: serial is missing")
            elif expected_serial and serial != expected_serial:
                problems.append("lsblk: serial differs from expected device")
            if read_only is False or (type(read_only) is int and read_only == 0):
                normalized_read_only = False
            elif read_only is True or (type(read_only) is int and read_only == 1):
                normalized_read_only = True
            else:
                normalized_read_only = None
            if normalized_read_only is not False:
                problems.append("lsblk: target is read-only or read-only state is invalid")
            if fstype not in (None, ""):
                problems.append("lsblk: target has a filesystem type")
            if not (parent_name is None or parent_name == ""):
                problems.append("lsblk: target has a parent device and is not whole disk")
            if mountpoints is None:
                mountpoints = []
            elif not isinstance(mountpoints, list):
                problems.append("lsblk: MOUNTPOINTS field is malformed")
                mountpoints = []
            if any(value not in (None, "") for value in mountpoints):
                problems.append("lsblk: target or descendant is mounted; root protection refusal")
            for node in all_nodes:
                if node is lsblk_root:
                    continue
                node_mounts = node.get("mountpoints", MISSING)
                if node_mounts is MISSING:
                    problems.append("lsblk child: MOUNTPOINTS field missing")
                elif node_mounts is not None and not isinstance(node_mounts, list):
                    problems.append("lsblk child: MOUNTPOINTS field malformed")
                elif isinstance(node_mounts, list) and any(v not in (None, "") for v in node_mounts):
                    problems.append("lsblk: a descendant is mounted; root protection refusal")
            normalized_device = {"by_id_path": by_id, "resolved_path": resolved,
                                 "name": name, "type": device_type, "size_bytes": size,
                                 "serial": serial, "read_only": normalized_read_only,
                                 "whole_disk": (device_type == "disk" and
                                                parent_name in (None, "") and len(all_nodes) == 1),
                                 "fstype": fstype, "mountpoints": mountpoints,
                                 "parent_name": parent_name,
                                 "partitions": [node.get("path") for node in all_nodes
                                                if node is not lsblk_root and node.get("type") == "part"]}

    wipefs_stdout = _capture(raw, "wipefs", problems)
    signatures = None
    if wipefs_stdout is not None:
        try:
            wipefs_data = json.loads(wipefs_stdout)
        except (json.JSONDecodeError, TypeError):
            wipefs_data = None
            problems.append("wipefs: successful output is not valid JSON")
        if isinstance(wipefs_data, dict) and isinstance(wipefs_data.get("signatures"), list):
            signatures = wipefs_data["signatures"]
            if signatures:
                problems.append("wipefs: disk signatures are present")
        else:
            problems.append("wipefs: signatures field missing or malformed")

    holders_stdout = _capture(raw, "holders", problems)
    holders = None
    if holders_stdout is not None:
        holders = [line for line in holders_stdout.splitlines() if line]
        if holders:
            problems.append("sysfs holders directory is not empty")

    normalized_device = normalized_device or {"by_id_path": by_id, "resolved_path": resolved}
    normalized_device["signatures"] = signatures
    normalized_device["holders"] = holders
    assessment = "Blocked" if problems else "Eligible snapshot"
    return {"schema": "lvms-guest-disk-capture-v1", "assessment": assessment,
            "observed_at": observed_at or utc_now(),
            "scope": "guest blank-device identity only; host ownership/backing binding and case assessment are separate",
            "identity": {"hostname": observed_hostname, "guest_uuid": observed_uuid,
                         "boot_id": boot_id},
            "device": normalized_device,
            "problems": list(dict.fromkeys(problems)), "raw": raw}


def _run_command(argv, runner):
    try:
        result = runner(argv, capture_output=True, text=True, timeout=30, check=False)
        return {"argv": argv, "returncode": result.returncode,
                "stdout": result.stdout, "stderr": result.stderr}
    except (OSError, subprocess.TimeoutExpired) as exc:
        stdout = exc.stdout if isinstance(exc, subprocess.TimeoutExpired) else ""
        stderr = exc.stderr if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        return {"argv": argv, "returncode": None, "stdout": stdout or "",
                "stderr": stderr or str(exc), "error_type": type(exc).__name__}


def collect(*, by_id, expected_serial, expected_hostname, expected_guest_uuid,
            runner=subprocess.run, observed_at=None):
    """Run read-only identity/disk commands through an injectable runner."""
    raw = {
        "hostname": _run_command(["hostname"], runner),
        "dmi_uuid": _run_command(["cat", "/sys/class/dmi/id/product_uuid"], runner),
        "boot_id": _run_command(["cat", "/proc/sys/kernel/random/boot_id"], runner),
        "resolve_by_id": _run_command(["readlink", "-f", "--", by_id], runner),
    }
    resolved_capture = raw["resolve_by_id"]
    resolved = resolved_capture["stdout"].strip() if resolved_capture.get("returncode") == 0 else ""
    safe_target = (BY_ID_PATTERN.fullmatch(by_id or "") is not None and
                   _safe_device_path(resolved))
    if safe_target:
        raw["stat_target"] = _run_command(["stat", "-Lc", "%F", "--", resolved], runner)
        stat_ok = (raw["stat_target"].get("returncode") == 0 and
                   raw["stat_target"].get("stdout", "").strip() == "block special file")
    else:
        raw["stat_target"] = {"argv": [], "returncode": None, "stdout": "", "stderr": "",
                              "skipped": "unsafe or unresolved by-id target"}
        stat_ok = False
    if stat_ok:
        raw["lsblk"] = _run_command([
            "lsblk", "--json", "--bytes", "--tree", "--paths", "--output", LSBLK_COLUMNS,
            "--", resolved], runner)
        raw["wipefs"] = _run_command(["wipefs", "--no-act", "--json", "--", resolved], runner)
        holders_dir = "/sys/class/block/" + Path(resolved).name + "/holders"
        raw["holders"] = _run_command(["ls", "-A1", "--", holders_dir], runner)
    else:
        for name in ("lsblk", "wipefs", "holders"):
            raw[name] = {"argv": [], "returncode": None, "stdout": "", "stderr": "",
                         "skipped": "resolved target was not confirmed as a block device"}
    return normalize(raw, by_id=by_id, expected_serial=expected_serial,
                     expected_hostname=expected_hostname,
                     expected_guest_uuid=expected_guest_uuid, observed_at=observed_at)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--by-id", required=True)
    parser.add_argument("--expected-serial", required=True)
    parser.add_argument("--expected-hostname", required=True)
    parser.add_argument("--expected-guest-uuid", required=True)
    args = parser.parse_args(argv)
    try:
        result = collect(by_id=args.by_id, expected_serial=args.expected_serial,
                         expected_hostname=args.expected_hostname,
                         expected_guest_uuid=args.expected_guest_uuid)
    except (OSError, ValueError) as exc:
        print(json.dumps({"schema": "lvms-guest-disk-capture-v1", "assessment": "Blocked",
                          "observed_at": utc_now(), "problems": [str(exc)]}, sort_keys=True))
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0 if result["assessment"] == "Eligible snapshot" else 2


if __name__ == "__main__":
    raise SystemExit(main())
