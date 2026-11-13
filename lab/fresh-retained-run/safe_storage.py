"""Pure guards for selecting a new EBS disk and editing retained guest XML.

This module intentionally performs no host, libvirt, AWS, or filesystem actions.
"""

from __future__ import annotations

import copy
import re
from pathlib import PurePosixPath
import xml.etree.ElementTree as ET
from typing import Any

EXPECTED_SIZE_BYTES = 200 * 1024**3
_VOLUME_ID = re.compile(r"^vol-?([0-9a-fA-F]{8}|[0-9a-fA-F]{17})$")
_SIZE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([KMGTPE]?)(?:i?B)?\s*$", re.I)
_MULTIPLIERS = {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3,
                "T": 1024**4, "P": 1024**5, "E": 1024**6}


class GuardError(ValueError):
    """An input does not satisfy a safety invariant."""


def _volume_serial(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    match = _VOLUME_ID.fullmatch(value.strip())
    return "vol-" + match.group(1).lower() if match else None


def _size_bytes(value: Any) -> int:
    if isinstance(value, bool):
        raise GuardError("Invalid block-device size")
    if isinstance(value, (int, float)):
        return int(value)
    if not isinstance(value, str):
        raise GuardError("Missing block-device size")
    match = _SIZE.fullmatch(value)
    if not match:
        raise GuardError(f"Unrecognized block-device size: {value!r}")
    return int(float(match.group(1)) * _MULTIPLIERS[match.group(2).upper()])


def _flatten_lsblk(records: Any) -> list[dict[str, Any]]:
    if isinstance(records, dict):
        devices = records.get("blockdevices")
    else:
        devices = records
    if not isinstance(devices, list):
        raise GuardError("lsblk input must contain a blockdevices list")
    found: list[dict[str, Any]] = []

    def visit(row: Any) -> None:
        if not isinstance(row, dict):
            raise GuardError("Invalid lsblk device record")
        found.append(row)
        children = row.get("children") or []
        if not isinstance(children, list):
            raise GuardError("Invalid lsblk children list")
        for child in children:
            visit(child)

    for device in devices:
        visit(device)
    return found


def _identify_ebs_whole_disk(trusted_volume_id: str, lsblk_records: Any,
                             root_device: str) -> tuple[dict[str, Any], str, str]:
    """Apply shared serial, size, disk-type, and root-ancestry guards."""
    target_serial = _volume_serial(trusted_volume_id)
    if target_serial is None:
        raise GuardError("Trusted volume ID is not a valid EBS volume ID")
    if not isinstance(root_device, str) or not root_device.strip():
        raise GuardError("A trusted root-device identifier is required")
    root_token = root_device.strip()

    devices = _flatten_lsblk(lsblk_records)
    matches = [row for row in devices if _volume_serial(row.get("serial")) == target_serial]
    if len(matches) != 1:
        raise GuardError(f"Expected exactly one device with trusted serial {target_serial}; found {len(matches)}")
    target = matches[0]
    name = target.get("name")
    if not isinstance(name, str) or not name:
        raise GuardError("Matched device has no kernel name")

    by_name: dict[str, dict[str, Any]] = {}
    for row in devices:
        row_name = row.get("name")
        if isinstance(row_name, str) and row_name:
            by_name[row_name] = row

    def token_matches(row: dict[str, Any], token: str) -> bool:
        return token in {row.get("name"), row.get("path"), "/dev/" + str(row.get("name", "")), row.get("serial")}

    roots = [row for row in devices if token_matches(row, root_token)]
    if len(roots) != 1:
        # Accept canonical root EBS serial formatting, still requiring a unique root row.
        root_serial = _volume_serial(root_token)
        roots = [row for row in devices if root_serial and _volume_serial(row.get("serial")) == root_serial]
    if len(roots) != 1:
        raise GuardError("Root device must identify exactly one lsblk record")
    root_name = roots[0].get("name")

    def lineage(row: dict[str, Any]) -> set[str]:
        names: set[str] = set()
        current = row
        while isinstance(current.get("name"), str) and current["name"] not in names:
            names.add(current["name"])
            parent = current.get("pkname")
            if not parent:
                break
            parent_name = str(parent).removeprefix("/dev/")
            if parent_name not in by_name:
                # Some lsblk shapes omit a parent from the provided subtree.
                names.add(parent_name)
                break
            current = by_name[parent_name]
        return names

    if not isinstance(target.get("type"), str) or target["type"].lower() != "disk":
        raise GuardError("Trusted target must be a whole block disk")
    if root_name in lineage(target) or name in lineage(roots[0]):
        raise GuardError("Trusted target overlaps the root-device ancestry")
    if _size_bytes(target.get("size")) != EXPECTED_SIZE_BYTES:
        raise GuardError("Trusted target is not exactly 200 GiB")
    return target, target_serial, name


def validate_new_ebs_device(
    trusted_volume_id: str,
    lsblk_records: Any,
    root_device: str,
) -> dict[str, Any]:
    """Return the unique verified blank 200-GiB whole-disk lsblk record.

    ``root_device`` may be a /dev path, kernel name, or root EBS volume serial.
    EBS volume IDs are compared canonically because NVMe serials omit the ID
    hyphen on Linux (``vol0123`` versus ``vol-0123``); no other normalization
    or substring matching is accepted.
    """
    target, target_serial, name = _identify_ebs_whole_disk(trusted_volume_id, lsblk_records, root_device)
    if target.get("fstype") not in (None, ""):
        raise GuardError("Trusted target already has a filesystem")
    mounts = target.get("mountpoints")
    if mounts not in (None, "", []):
        if not isinstance(mounts, list) or any(mount not in (None, "") for mount in mounts):
            raise GuardError("Trusted target has a mounted filesystem")
    if target.get("children"):
        raise GuardError("Trusted target contains partitions or child devices")
    return {
        "name": name,
        "path": target.get("path") or "/dev/" + name,
        "serial": target_serial,
        "trustedtargetserial": target_serial,
        "size_bytes": EXPECTED_SIZE_BYTES,
        "type": "disk",
    }


def validate_owned_formatted_ebs_device(
    trusted_volume_id: str,
    lsblk_records: Any,
    root_device: str,
    *,
    recorded_fs_uuid: str,
    expected_pool_mountpoint: str,
) -> dict[str, Any]:
    """Verify an owned formatted XFS disk for safe remount, without formatting.

    The UUID is compared with the durable storage binding. Mountpoints may be
    absent or may contain only the expected pool path; existing input fields
    are inspected as supplied and are never cleared to bypass blank-disk checks.
    """
    if not isinstance(recorded_fs_uuid, str) or not recorded_fs_uuid.strip():
        raise GuardError("A recorded filesystem UUID is required")
    expected_pool_mountpoint = str(_normalized_absolute_path(expected_pool_mountpoint, "Expected pool mountpoint"))
    target, target_serial, name = _identify_ebs_whole_disk(trusted_volume_id, lsblk_records, root_device)
    if target.get("fstype") != "xfs":
        raise GuardError("Owned formatted target must contain XFS")
    if target.get("uuid") != recorded_fs_uuid:
        raise GuardError("Filesystem UUID does not match the recorded owned-volume binding")
    if target.get("children"):
        raise GuardError("Owned formatted target contains partitions or child devices")
    mounts = target.get("mountpoints")
    if mounts is None:
        normalized_mounts = []
    elif isinstance(mounts, list):
        normalized_mounts = mounts
    else:
        raise GuardError("Formatted target mountpoints must use lsblk JSON list form")
    if any(mount not in (None, "", expected_pool_mountpoint) for mount in normalized_mounts):
        raise GuardError("Formatted target is mounted outside the expected pool")
    if sum(1 for mount in normalized_mounts if mount == expected_pool_mountpoint) > 1:
        raise GuardError("Formatted target has duplicate expected-pool mount records")
    return {
        "name": name,
        "path": target.get("path") or "/dev/" + name,
        "serial": target_serial,
        "trustedtargetserial": target_serial,
        "size_bytes": EXPECTED_SIZE_BYTES,
        "type": "disk",
        "fstype": "xfs",
        "uuid": recorded_fs_uuid,
        "mountpoints": normalized_mounts,
        "mount_ready": True,
    }


def _local_name(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _find_one(root: ET.Element, path: str, label: str) -> ET.Element:
    items = root.findall(path)
    if len(items) != 1:
        raise GuardError(f"Expected exactly one {label}; found {len(items)}")
    return items[0]


def _interface_signature(root: ET.Element) -> tuple[bytes, ...]:
    devices = _find_one(root, "devices", "devices element")
    return tuple(ET.tostring(node, encoding="utf-8") for node in devices.findall("interface"))


def _identity_signature(root: ET.Element) -> tuple[Any, ...]:
    name = _find_one(root, "name", "domain name").text
    uuid = _find_one(root, "uuid", "domain UUID").text
    memory = _find_one(root, "memory", "memory setting")
    vcpu = _find_one(root, "vcpu", "vCPU setting")
    return (name, uuid, memory.text, tuple(sorted(memory.attrib.items())),
            vcpu.text, tuple(sorted(vcpu.attrib.items())), _interface_signature(root))


def _normalized_absolute_path(value: Any, label: str) -> PurePosixPath:
    if not isinstance(value, str):
        raise GuardError(f"{label} must be a path string")
    path = PurePosixPath(value)
    if not path.is_absolute() or ".." in path.parts:
        raise GuardError(f"{label} must be a normalized absolute path")
    return path


def _under_root(path: PurePosixPath, root: PurePosixPath, label: str) -> None:
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise GuardError(f"{label} escapes the trusted new storage pool") from exc


def transform_retained_domain_xml(
    xml_text: str,
    *,
    guest_off: bool,
    trusted_binding: dict[str, Any],
    new_disk_path: str,
    new_nvram_path: str,
    new_media_path: str,
    new_serial_log_path: str,
) -> str:
    """Replace retained storage/media/log paths while preserving identity.

    The host EBS serial is validated only by :func:`validate_new_ebs_device`.
    The guest-visible disk serial is checked against ``guest_disk_serial`` and
    preserved exactly; that binding may explicitly be ``None``.
    """
    if guest_off is not True:
        raise GuardError("Retained guest must be verified off by the caller")
    required = {"old_root_disk", "old_nvram", "old_media", "old_serial_log",
                "guest_disk_serial", "new_pool_root", "identity"}
    if not isinstance(trusted_binding, dict) or not required <= trusted_binding.keys():
        raise GuardError("Trusted binding is incomplete")
    pool_root = _normalized_absolute_path(trusted_binding["new_pool_root"], "Trusted pool root")
    old_paths = {key: _normalized_absolute_path(trusted_binding[key], key)
                 for key in ("old_root_disk", "old_nvram", "old_media", "old_serial_log")}
    new_paths = {
        "new root disk": _normalized_absolute_path(new_disk_path, "New disk path"),
        "new NVRAM": _normalized_absolute_path(new_nvram_path, "New NVRAM path"),
        "new media": _normalized_absolute_path(new_media_path, "New media path"),
        "new serial log": _normalized_absolute_path(new_serial_log_path, "New serial-log path"),
    }
    if len(set(new_paths.values())) != len(new_paths):
        raise GuardError("All new storage, media, and log paths must be distinct")
    if set(new_paths.values()) & set(old_paths.values()):
        raise GuardError("New paths must differ from all retained storage, media, and log paths")
    for label, path in new_paths.items():
        _under_root(path, pool_root, label)

    try:
        original = ET.fromstring(xml_text)
    except (ET.ParseError, TypeError) as exc:
        raise GuardError("Invalid domain XML") from exc
    if _local_name(original) != "domain":
        raise GuardError("XML root must be a libvirt domain")
    if original.findall(".//hostdev"):
        raise GuardError("Retained domain XML must not contain host devices")
    before_identity = _identity_signature(original)
    before_network = _interface_signature(original)
    expected = trusted_binding["identity"]
    if not isinstance(expected, dict):
        raise GuardError("Trusted domain identity binding is invalid")
    expected_keys = {"name", "uuid", "memory", "memory_attributes", "vcpu",
                     "vcpu_attributes", "interfaces"}
    if not expected_keys <= expected.keys():
        raise GuardError("Trusted domain identity binding is incomplete")
    if (before_identity[0] != expected["name"] or before_identity[1] != expected["uuid"]
            or before_identity[2] != expected["memory"] or dict(before_identity[3]) != dict(expected["memory_attributes"])
            or before_identity[4] != expected["vcpu"] or dict(before_identity[5]) != dict(expected["vcpu_attributes"])
            or [item.decode("utf-8") for item in before_network] != expected["interfaces"]):
        raise GuardError("Domain identity, resources, network, or address bindings do not match trusted binding")
    devices = _find_one(original, "devices", "devices element")
    disks = devices.findall("disk")
    writable = [disk for disk in disks if disk.get("device") == "disk" and disk.find("readonly") is None]
    if len(writable) != 1:
        raise GuardError("Expected exactly one writable disk in retained domain")
    root_disk = writable[0]
    if root_disk.get("type") != "file":
        raise GuardError("Retained root disk must use a file-backed qcow2 source")
    if _find_one(root_disk, "driver", "root-disk driver").get("type") != "qcow2":
        raise GuardError("Retained root disk must be qcow2")
    source = _find_one(root_disk, "source", "root-disk source")
    old_path = source.get("file")
    if old_path != str(old_paths["old_root_disk"]):
        raise GuardError("Existing root disk does not match trusted binding")
    nvram = _find_one(original, "os/nvram", "NVRAM path")
    if (nvram.text or "").strip() != str(old_paths["old_nvram"]):
        raise GuardError("Existing NVRAM path does not match trusted binding")

    media = [disk for disk in disks if disk.get("device") == "cdrom"]
    if len(media) != 1:
        raise GuardError(f"Expected exactly one retained CDROM; found {len(media)}")
    media_source = _find_one(media[0], "source", "CDROM source")
    if media_source.get("file") != str(old_paths["old_media"]):
        raise GuardError("Existing CDROM media does not match trusted binding")

    log_bindings = []
    for kind in ("serial", "console"):
        for index, endpoint in enumerate(devices.findall(kind)):
            endpoint_type = endpoint.get("type")
            if endpoint_type == "pty":
                logs = endpoint.findall("log")
                if len(logs) != 1 or logs[0].get("file") != str(old_paths["old_serial_log"]):
                    raise GuardError("Existing serial/console log path does not match trusted binding")
                log_bindings.append((kind, index, "log"))
            elif endpoint_type == "file":
                sources = [source for source in endpoint.findall("source") if "path" in source.attrib]
                if (len(sources) != 1 or len(endpoint.findall("source")) != 1 or endpoint.findall("log")
                        or sources[0].get("path") != str(old_paths["old_serial_log"])):
                    raise GuardError("Existing serial/console log path does not match trusted binding")
                log_bindings.append((kind, index, "source"))
            else:
                raise GuardError("Unsupported serial/console log endpoint schema")
    if not log_bindings:
        raise GuardError("Existing serial/console log path does not match trusted binding")
    expected_guest_serial = trusted_binding["guest_disk_serial"]
    if [disk.findtext("serial") for disk in writable] != [expected_guest_serial]:
        raise GuardError("Existing guest disk serial does not match trusted binding")

    result = copy.deepcopy(original)
    result_devices = _find_one(result, "devices", "devices element")
    result_disk = [disk for disk in result_devices.findall("disk")
                   if disk.get("device") == "disk" and disk.find("readonly") is None][0]
    result_source = _find_one(result_disk, "source", "root-disk source")
    result_source.set("file", str(new_paths["new root disk"]))
    _find_one(result, "os/nvram", "NVRAM path").text = str(new_paths["new NVRAM"])
    result_media = [disk for disk in result_devices.findall("disk") if disk.get("device") == "cdrom"][0]
    _find_one(result_media, "source", "CDROM source").set("file", str(new_paths["new media"]))
    for kind, index, target_kind in log_bindings:
        # PTY endpoints keep their runtime source (if present); only the
        # configured log file moves.
        result_endpoint = result_devices.findall(kind)[index]
        if target_kind == "log":
            result_endpoint.find("log").set("file", str(new_paths["new serial log"]))
        else:
            result_endpoint.find("source").set("path", str(new_paths["new serial log"]))

    after_writable = [disk for disk in result_devices.findall("disk")
                      if disk.get("device") == "disk" and disk.find("readonly") is None]
    if len(after_writable) != 1:
        raise GuardError("Transformation did not leave exactly one writable disk")
    if [disk.findtext("serial") for disk in after_writable] != [expected_guest_serial]:
        raise GuardError("Transformation changed guest-visible disk serial")
    if _identity_signature(result) != before_identity:
        raise GuardError("Transformation changed retained guest identity or resources")
    if _interface_signature(result) != before_network:
        raise GuardError("Transformation changed guest networking or address bindings")
    return ET.tostring(result, encoding="unicode")
