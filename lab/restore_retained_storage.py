#!/usr/bin/env python3
"""Safely remount the prior owned XFS pool after a host restart.

This helper never formats storage, changes ownership or permissions, edits
fstab, or starts guests. Its only possible host mutation is mounting the
already-owned, UUID-verified XFS device at its original empty mountpoint.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import stat
import subprocess
import uuid
from collections.abc import Mapping


OLD_RUN = "gitops-full-20261112"
POOL = Path("/var/lib/libvirt/images/gitops-full-20261112")
GUESTS = ("ostest_master_0", "ostest_master_1", "ostest_master_2",
          "gobase_master_0", "gobase_master_1", "gobase_master_2")
OUTPUT_NAME = "retained-storage-restored.json"


class RestoreError(ValueError):
    """Raised when prior-storage provenance or live mount facts are unsafe."""


def require(value: bool, message: str) -> None:
    if not value:
        raise RestoreError(message)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise RestoreError(f"cannot read valid JSON from {path.name}") from exc
    require(isinstance(value, dict), f"{path.name} must contain a JSON object")
    return value


def validate_records(retained: Mapping, new_binding: Mapping,
                     *, pool: str = str(POOL)) -> tuple[dict, dict, dict, str]:
    """Check saved prior-run records and the current isolated-volume record."""
    require(isinstance(retained, Mapping), "retained-storage record must be an object")
    require(isinstance(new_binding, Mapping), "current volume binding must be an object")
    require(retained.get("prior_run") == OLD_RUN, "retained-storage record is not from the expected prior run")
    binding = retained.get("binding")
    intent = retained.get("format_intent")
    storage = retained.get("storage")
    require(all(isinstance(item, Mapping) for item in (binding, intent, storage)),
            "retained storage records must be objects")
    require(binding.get("cloud_attachment_verified") is True and binding.get("encrypted") is True
            and type(binding.get("size_gib")) is int and binding.get("size_gib") == 200
            and binding.get("type") == "gp3", "prior encrypted gp3 attachment record is invalid")
    old_volume = binding.get("volume_id")
    root_volume = binding.get("root_volume_id")
    current_volume = new_binding.get("volume_id")
    require(isinstance(old_volume, str) and old_volume.startswith("vol-") and
            isinstance(root_volume, str) and root_volume.startswith("vol-") and
            old_volume != root_volume, "prior owned-volume IDs are invalid")
    require(new_binding.get("cloud_attachment_verified") is True and
            new_binding.get("encrypted") is True and
            type(new_binding.get("size_gib")) is int and new_binding.get("size_gib") == 200 and
            new_binding.get("type") == "gp3", "current encrypted gp3 attachment record is invalid")
    require(new_binding.get("root_volume_id") == root_volume,
            "prior and current records disagree on the original root volume")
    require(isinstance(current_volume, str) and current_volume.startswith("vol-") and
            current_volume != root_volume and current_volume != old_volume,
            "prior pool volume must differ from the root and current-run volume")
    require(intent.get("volume_id") == old_volume and intent.get("pool") == pool and
            storage.get("volume_id") == old_volume and storage.get("pool") == pool and
            storage.get("mounted_and_verified") is True,
            "prior format intent and storage receipt do not bind to the original pool")
    filesystem_uuid = intent.get("filesystem_uuid")
    require(isinstance(filesystem_uuid, str), "prior filesystem UUID is missing")
    try:
        filesystem_uuid = str(uuid.UUID(filesystem_uuid))
    except (ValueError, AttributeError) as exc:
        raise RestoreError("prior filesystem UUID is invalid") from exc
    require(storage.get("filesystem_uuid") == filesystem_uuid,
            "prior filesystem UUID copies disagree")
    if binding.get("filesystem_uuid") is not None:
        require(binding.get("filesystem_uuid") == filesystem_uuid,
                "prior binding filesystem UUID differs from the format records")
    for field in ("filesystem_uuid", "prior_filesystem_uuid"):
        if retained.get(field) is not None:
            require(retained[field] == filesystem_uuid,
                    "prior retained-storage UUID differs from the format records")
    return dict(binding), dict(intent), dict(storage), filesystem_uuid


def _check_mountpoint_path(path: Path) -> None:
    require(path.is_absolute(), "mountpoint must be absolute")
    cursor = Path(path.anchor)
    for part in path.parts[1:]:
        cursor = cursor / part
        require(not cursor.is_symlink(), "mountpoint or one of its parents is a symlink")
    require(path.exists() and path.is_dir() and not path.is_symlink(),
            "original pool mountpoint must already be a real directory")


def _parse_mounts(result, *, mountpoint: str) -> list[dict]:
    if result.returncode == 1:
        return []
    require(result.returncode == 0, "findmnt failed while checking the prior pool")
    try:
        filesystems = json.loads(result.stdout).get("filesystems")
    except (json.JSONDecodeError, AttributeError) as exc:
        raise RestoreError("findmnt returned invalid JSON") from exc
    require(isinstance(filesystems, list), "findmnt filesystems must be a list")
    require(all(isinstance(item, dict) and item.get("target") == mountpoint
                for item in filesystems), "findmnt returned an unexpected mount target")
    require(len(filesystems) <= 1, "prior pool has duplicate mount records")
    return filesystems


def _device_matches(device: Mapping, filesystem_uuid: str) -> None:
    require(device.get("fstype") == "xfs" and device.get("uuid") == filesystem_uuid,
            "serial-bound prior volume has the wrong filesystem or UUID")
    require(isinstance(device.get("path"), str) and device["path"].startswith("/dev/"),
            "serial-bound prior volume has no usable device path")


def _verify_mounted(mounts: list[dict], device: Mapping, filesystem_uuid: str,
                    *, mountpoint: str, realpath=os.path.realpath) -> None:
    require(len(mounts) == 1, "prior pool is not mounted exactly once")
    found = mounts[0]
    require(found.get("target") == mountpoint and found.get("fstype") == "xfs" and
            found.get("uuid") == filesystem_uuid and
            isinstance(found.get("source"), str) and
            realpath(found["source"]) == realpath(device["path"]),
            "mounted pool does not match the prior UUID and serial-bound device")


def _write_receipt(path: Path, value: dict) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def restore_storage(state_dir: Path, *, call, lsblk_records, find_mounts,
                    validate_owned_device, device_stat=os.stat,
                    now_utc: dt.datetime | None = None,
                    pool: Path = POOL) -> dict:
    """Validate state, optionally mount the known old XFS volume, and receipt it.

    External calls are injected to make every branch testable. The standalone
    CLI supplies real command wrappers and the existing safe_storage guard.
    ``pool`` is injectable for isolated tests; the production CLI uses ``POOL``.
    """
    state_dir = Path(state_dir)
    require(state_dir.is_dir() and not state_dir.is_symlink(), "state directory must be a real directory")
    output_path = state_dir / OUTPUT_NAME
    require(not output_path.exists() and not output_path.is_symlink(),
            "restore receipt already exists; inspect it before retrying")
    pool_text = str(pool)
    require(pool_text == str(POOL) or pool.is_absolute(), "pool path must be absolute")
    retained = read_json(state_dir / "retained-storage.json")
    current_binding = read_json(state_dir / "volume-binding.json")
    prior_binding, intent, storage, fs_uuid = validate_records(retained, current_binding, pool=pool_text)

    for guest in GUESTS:
        state = call(["sudo", "virsh", "domstate", guest]).stdout.strip()
        require(state == "shut off", f"known guest {guest} is not shut off")
        autostart = call(["sudo", "virsh", "dominfo", guest]).stdout
        lines = [line.split(":", 1)[1].strip().lower() for line in autostart.splitlines()
                 if line.split(":", 1)[0].strip().lower() == "autostart"]
        require(lines == ["disable"], f"known guest {guest} autostart is not disabled")
    require(call(["systemctl", "is-active", "lab-autostop.timer"]).stdout.strip() == "active",
            "auto-stop timer must be active")

    rows = lsblk_records()
    device = validate_owned_device(prior_binding["volume_id"], rows,
                                   prior_binding["root_volume_id"],
                                   recorded_fs_uuid=fs_uuid,
                                   expected_pool_mountpoint=pool_text)
    _device_matches(device, fs_uuid)
    mode = device_stat(device["path"]).st_mode
    require(stat.S_ISBLK(mode),
            "selected serial-bound path is not a block device")
    _check_mountpoint_path(pool)
    before_mounts = find_mounts(pool_text)
    if before_mounts:
        _verify_mounted(before_mounts, device, fs_uuid, mountpoint=pool_text)
        mounted_by_helper = False
    else:
        empty_check = call(["sudo", "find", pool_text, "-mindepth", "1", "-maxdepth", "1",
                            "-print", "-quit"], timeout=30)
        require(not empty_check.stdout.strip(), "unmounted prior pool mountpoint must be empty")
        call(["sudo", "mount", "-t", "xfs", device["path"], pool_text], timeout=30)
        mounted_by_helper = True

    # Re-read the serial/UUID binding and mount table after any mount action.
    after_device = validate_owned_device(prior_binding["volume_id"], lsblk_records(),
                                         prior_binding["root_volume_id"],
                                         recorded_fs_uuid=fs_uuid,
                                         expected_pool_mountpoint=pool_text)
    _device_matches(after_device, fs_uuid)
    require(isinstance(after_device.get("mountpoints"), list) and
            after_device["mountpoints"].count(pool_text) == 1,
            "lsblk does not show the prior volume mounted exactly at the pool")
    after_mounts = find_mounts(pool_text)
    _verify_mounted(after_mounts, after_device, fs_uuid, mountpoint=pool_text)
    require(os.path.realpath(after_device["path"]) == os.path.realpath(device["path"]),
            "serial-bound device path changed during remount")

    now_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    require(now_utc.tzinfo is not None and now_utc.utcoffset() == dt.timedelta(0),
            "receipt time must be timezone-aware UTC")
    receipt = {"schema": "retained-storage-restore-v1",
               "restored_utc": now_utc.isoformat().replace("+00:00", "Z"),
               "prior_run": OLD_RUN, "volume_id": prior_binding["volume_id"],
               "root_volume_id": prior_binding["root_volume_id"],
               "filesystem_uuid": fs_uuid, "pool": pool_text,
               "mounted_and_verified": True, "mounted_by_helper": mounted_by_helper,
               "format_performed": False, "guest_actions": [],
               "all_six_guests_off": True, "autostop_timer_active": True,
               "prior_disks_modified": False}
    _write_receipt(output_path, receipt)
    return receipt


def _call(args, timeout=30):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RestoreError("Host verification command failed: " + args[0])
    return result


def _lsblk():
    return json.loads(_call(["sudo", "lsblk", "--json", "--bytes", "--output",
                             "NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME"]).stdout)


def _find_mounts(mountpoint: str):
    result = subprocess.run(["findmnt", "--json", "--mountpoint", mountpoint,
                             "--output", "SOURCE,TARGET,FSTYPE,UUID"],
                            capture_output=True, text=True, timeout=30)
    if result.returncode not in (0, 1):
        raise RestoreError("findmnt failed while checking the prior pool")
    return _parse_mounts(result, mountpoint=mountpoint)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    state_dir = args.state_dir.resolve()
    # Generated protocol binding is environment-specific, so load it only
    # after parsing and immediately before reading or changing host state.
    from protocol_binding import verify
    verify(state_dir)
    from safe_storage import validate_owned_formatted_ebs_device

    receipt = restore_storage(state_dir, call=_call, lsblk_records=_lsblk,
                              find_mounts=_find_mounts,
                              validate_owned_device=validate_owned_formatted_ebs_device)
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
