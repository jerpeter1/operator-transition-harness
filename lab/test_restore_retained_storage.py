import datetime as dt
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from restore_retained_storage import (GUESTS, OLD_RUN, OUTPUT_NAME, POOL, RestoreError,
                                      restore_storage, validate_records)


OLD_VOLUME = "vol-0123456789abcdef0"
ROOT_VOLUME = "vol-aaaaaaaaaaaaaaaaa"
NEW_VOLUME = "vol-1123456789abcdef0"
FS_UUID = "7d9f82b0-36f1-4b04-8932-691f424f9c57"


def state_records():
    binding = {"volume_id": OLD_VOLUME, "root_volume_id": ROOT_VOLUME,
               "cloud_attachment_verified": True, "encrypted": True,
               "size_gib": 200, "type": "gp3"}
    intent = {"volume_id": OLD_VOLUME, "pool": str(POOL), "filesystem_uuid": FS_UUID}
    storage = {"volume_id": OLD_VOLUME, "pool": str(POOL),
               "filesystem_uuid": FS_UUID, "mounted_and_verified": True}
    retained = {"prior_run": OLD_RUN, "binding": binding,
                "format_intent": intent, "storage": storage}
    current = {"volume_id": NEW_VOLUME, "root_volume_id": ROOT_VOLUME,
               "cloud_attachment_verified": True, "encrypted": True,
               "size_gib": 200, "type": "gp3"}
    return retained, current


class RestoreRetainedStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/private/tmp")
        self.state_dir = Path(self.temp.name) / "state"
        self.state_dir.mkdir()
        self.pool = Path(self.temp.name) / "old-pool"
        self.pool.mkdir()
        retained, current = state_records()
        # Test pool path differs from the production constant and is injected
        # only into this unit-tested operation.
        retained["format_intent"]["pool"] = str(self.pool)
        retained["storage"]["pool"] = str(self.pool)
        (self.state_dir / "retained-storage.json").write_text(json.dumps(retained))
        (self.state_dir / "volume-binding.json").write_text(json.dumps(current))
        self.mounted = []
        self.commands = []
        self.find_output = ""
        self.mount_source = "/dev/nvme1n1"
        self.fs_uuid = FS_UUID
        self.expected_pool = str(self.pool)
        self.guest_states = {name: "shut off" for name in GUESTS}
        self.autostarts = {name: "disable" for name in GUESTS}

    def tearDown(self):
        self.temp.cleanup()

    def fake_call(self, args, timeout=30):
        self.commands.append(list(args))
        if args[:3] == ["sudo", "virsh", "domstate"]:
            return subprocess.CompletedProcess(args, 0, self.guest_states[args[3]] + "\n", "")
        if args[:3] == ["sudo", "virsh", "dominfo"]:
            return subprocess.CompletedProcess(args, 0, f"Autostart: {self.autostarts[args[3]]}\n", "")
        if args == ["systemctl", "is-active", "lab-autostop.timer"]:
            return subprocess.CompletedProcess(args, 0, "active\n", "")
        if args[:2] == ["sudo", "find"]:
            return subprocess.CompletedProcess(args, 0, self.find_output, "")
        if args[:4] == ["sudo", "mount", "-t", "xfs"]:
            self.mounted[:] = [{"source": args[4], "target": args[5],
                                "fstype": "xfs", "uuid": self.fs_uuid}]
            return subprocess.CompletedProcess(args, 0, "", "")
        raise AssertionError(f"unexpected host command: {args}")

    def fake_validator(self, volume, rows, root, *, recorded_fs_uuid, expected_pool_mountpoint):
        self.assertEqual(volume, OLD_VOLUME)
        self.assertEqual(root, ROOT_VOLUME)
        self.assertEqual(recorded_fs_uuid, self.fs_uuid)
        self.assertEqual(expected_pool_mountpoint, self.expected_pool)
        return {"path": self.mount_source, "fstype": "xfs", "uuid": self.fs_uuid,
                "mountpoints": [str(self.pool)] if self.mounted else []}

    def restore(self):
        return restore_storage(
            self.state_dir, call=self.fake_call,
            lsblk_records=lambda: {"blockdevices": []},
            find_mounts=lambda _path: list(self.mounted),
            validate_owned_device=self.fake_validator,
            device_stat=lambda _path: SimpleNamespace(st_mode=stat.S_IFBLK | 0o600),
            now_utc=dt.datetime(2026, 11, 12, 20, 0, tzinfo=dt.timezone.utc),
            pool=self.pool)

    def test_unmounted_old_volume_only_mounts_and_writes_receipt(self):
        receipt = self.restore()
        mounts = [command for command in self.commands if command[:3] == ["sudo", "mount", "-t"]]
        self.assertEqual(mounts, [["sudo", "mount", "-t", "xfs", "/dev/nvme1n1", str(self.pool)]])
        self.assertTrue(receipt["mounted_and_verified"])
        self.assertTrue(receipt["mounted_by_helper"])
        self.assertFalse(receipt["format_performed"])
        self.assertEqual(receipt["guest_actions"], [])
        self.assertTrue((self.state_dir / OUTPUT_NAME).is_file())
        self.assertFalse(any("mkfs" in command or "wipefs" in command for command in self.commands))

    def test_exact_existing_mount_is_a_noop(self):
        self.mounted[:] = [{"source": "/dev/nvme1n1", "target": str(self.pool),
                            "fstype": "xfs", "uuid": FS_UUID}]
        receipt = self.restore()
        self.assertFalse(receipt["mounted_by_helper"])
        self.assertFalse(any(command[:3] == ["sudo", "mount", "-t"] for command in self.commands))

    def test_refuses_wrong_prior_root_volume_uuid_and_new_volume_alias(self):
        mutations = [
            lambda r, n: r["binding"].update(root_volume_id="vol-bbbbbbbbbbbbbbbbb"),
            lambda r, n: n.update(root_volume_id="vol-bbbbbbbbbbbbbbbbb"),
            lambda r, n: n.update(volume_id=OLD_VOLUME),
            lambda r, n: r["storage"].update(filesystem_uuid="00000000-0000-4000-8000-000000000000"),
            lambda r, n: r["format_intent"].update(pool="/wrong/pool"),
        ]
        for mutate in mutations:
            retained, current = state_records()
            retained["format_intent"]["pool"] = str(self.pool)
            retained["storage"]["pool"] = str(self.pool)
            mutate(retained, current)
            with self.subTest(mutate=mutate), self.assertRaises(RestoreError):
                validate_records(retained, current, pool=str(self.pool))

    def test_rejects_non_object_record_types_cleanly(self):
        retained, current = state_records()
        for bad_retained, bad_current in ((None, current), (retained, None),
                                          ({**retained, "binding": None}, current),
                                          ({**retained, "format_intent": []}, current),
                                          ({**retained, "storage": "bad"}, current)):
            with self.subTest(retained=bad_retained, current=bad_current), self.assertRaises(RestoreError):
                validate_records(bad_retained, bad_current)

    def test_refuses_live_guest_on_or_autostart_enabled_before_storage_actions(self):
        self.guest_states[GUESTS[2]] = "running"
        with self.assertRaisesRegex(RestoreError, "not shut off"):
            self.restore()
        self.assertFalse(any(command[:3] == ["sudo", "mount", "-t"] for command in self.commands))

        self.guest_states[GUESTS[2]] = "shut off"
        self.autostarts[GUESTS[1]] = "enable"
        with self.assertRaisesRegex(RestoreError, "autostart is not disabled"):
            self.restore()
        self.assertFalse(any(command[:3] == ["sudo", "mount", "-t"] for command in self.commands))

    def test_refuses_mount_from_wrong_source_or_uuid(self):
        self.mounted[:] = [{"source": "/dev/wrong", "target": str(self.pool),
                            "fstype": "xfs", "uuid": FS_UUID}]
        with self.assertRaisesRegex(RestoreError, "prior UUID and serial-bound device"):
            self.restore()
        (self.state_dir / OUTPUT_NAME).unlink(missing_ok=True)
        self.mounted[:] = [{"source": "/dev/nvme1n1", "target": str(self.pool),
                            "fstype": "xfs", "uuid": "wrong-uuid"}]
        with self.assertRaisesRegex(RestoreError, "UUID and serial-bound device"):
            self.restore()

    def test_refuses_symlink_mountpoint_or_parent_and_nonempty_mountpoint(self):
        link = Path(self.temp.name) / "link"
        link.symlink_to(self.pool, target_is_directory=True)
        with self.assertRaisesRegex(RestoreError, "symlink"):
            self.restore_with_pool(link)

        real_parent = Path(self.temp.name) / "real-parent"
        real_parent.mkdir()
        child = real_parent / "child"
        child.mkdir()
        parent_link = Path(self.temp.name) / "parent-link"
        parent_link.symlink_to(real_parent, target_is_directory=True)
        with self.assertRaisesRegex(RestoreError, "symlink"):
            self.restore_with_pool(parent_link / "child")

        retained, _ = state_records()
        retained["format_intent"]["pool"] = str(self.pool)
        retained["storage"]["pool"] = str(self.pool)
        (self.state_dir / "retained-storage.json").write_text(json.dumps(retained))
        self.expected_pool = str(self.pool)
        self.find_output = "unexpected-entry\n"
        with self.assertRaisesRegex(RestoreError, "must be empty"):
            self.restore()

    def restore_with_pool(self, pool):
        # Bind the saved expected mountpoint to this isolated test location.
        retained_path = self.state_dir / "retained-storage.json"
        retained = json.loads(retained_path.read_text())
        retained["format_intent"]["pool"] = str(pool)
        retained["storage"]["pool"] = str(pool)
        retained_path.write_text(json.dumps(retained))
        self.expected_pool = str(pool)
        return restore_storage(self.state_dir, call=self.fake_call,
            lsblk_records=lambda: {"blockdevices": []}, find_mounts=lambda _path: list(self.mounted),
            validate_owned_device=self.fake_validator,
            device_stat=lambda _path: SimpleNamespace(st_mode=stat.S_IFBLK | 0o600),
            now_utc=dt.datetime(2026, 11, 12, 20, 0, tzinfo=dt.timezone.utc), pool=pool)

    def test_receipt_is_exclusive_and_timer_must_be_active(self):
        self.restore()
        self.mounted.clear()
        with self.assertRaisesRegex(RestoreError, "receipt already exists"):
            self.restore()

        (self.state_dir / OUTPUT_NAME).unlink()
        original_call = self.fake_call
        def inactive(args, timeout=30):
            if args == ["systemctl", "is-active", "lab-autostop.timer"]:
                return subprocess.CompletedProcess(args, 0, "inactive\n", "")
            return original_call(args, timeout)
        with patch.object(self, "fake_call", side_effect=inactive):
            with self.assertRaisesRegex(RestoreError, "auto-stop timer"):
                self.restore()


if __name__ == "__main__":
    unittest.main()
