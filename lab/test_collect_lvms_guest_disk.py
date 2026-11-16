import copy
import json
import subprocess
import unittest

from collect_lvms_guest_disk import (LSBLK_COLUMNS, collect, normalize)


class GuestDiskCaptureTests(unittest.TestCase):
    def setUp(self):
        self.by_id = "/dev/disk/by-id/virtio-lvms-master-0-data"
        self.serial = "LVMS-DATA-000"
        self.hostname = "sno-lvms-0"
        self.guest_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        self.raw = {
            "hostname": {"argv": ["hostname"], "returncode": 0,
                         "stdout": self.hostname + "\n", "stderr": ""},
            "dmi_uuid": {"argv": ["cat", "/sys/class/dmi/id/product_uuid"], "returncode": 0,
                         "stdout": self.guest_uuid.upper() + "\n", "stderr": ""},
            "boot_id": {"argv": ["cat", "/proc/sys/kernel/random/boot_id"], "returncode": 0,
                        "stdout": "11111111-2222-3333-4444-555555555555\n", "stderr": ""},
            "resolve_by_id": {"argv": ["readlink", "-f", "--", self.by_id], "returncode": 0,
                              "stdout": "/dev/sdh\n", "stderr": ""},
            "stat_target": {"argv": ["stat", "-Lc", "%F", "--", "/dev/sdh"], "returncode": 0,
                            "stdout": "block special file\n", "stderr": ""},
            "lsblk": {"argv": ["lsblk"], "returncode": 0,
                      "stdout": json.dumps({"blockdevices": [{
                          "name": "sdh", "path": "/dev/sdh", "type": "disk",
                          "size": 10737418240, "serial": self.serial, "ro": False,
                          "fstype": None, "mountpoints": None, "pkname": None,
                          "children": []}]}), "stderr": ""},
            "wipefs": {"argv": ["wipefs"], "returncode": 0,
                       "stdout": json.dumps({"signatures": []}), "stderr": ""},
            "holders": {"argv": ["ls"], "returncode": 0, "stdout": "", "stderr": ""},
        }

    def normalize(self, raw=None):
        return normalize(self.raw if raw is None else raw, by_id=self.by_id,
                         expected_serial=self.serial, expected_hostname=self.hostname,
                         expected_guest_uuid=self.guest_uuid,
                         observed_at="2026-11-16T15:00:00+00:00")

    def test_blank_whole_disk_capture_is_eligible_and_excludes_host_ownership_fields(self):
        result = self.normalize()
        self.assertEqual(result["assessment"], "Eligible snapshot")
        self.assertEqual(result["identity"]["hostname"], self.hostname)
        self.assertEqual(result["identity"]["guest_uuid"], self.guest_uuid)
        self.assertEqual(result["device"]["size_bytes"], 10737418240)
        self.assertTrue(result["device"]["whole_disk"])
        self.assertEqual(result["device"]["partitions"], [])
        self.assertEqual(result["device"]["signatures"], [])
        self.assertEqual(result["device"]["holders"], [])
        self.assertNotIn("owner", result["device"])
        self.assertNotIn("backing_id", result["device"])
        self.assertEqual(result["raw"]["wipefs"]["stdout"], json.dumps({"signatures": []}))

    def test_collect_uses_injected_read_only_commands_and_preserves_raw_receipts(self):
        outputs = {
            "hostname": self.raw["hostname"]["stdout"],
            "cat /sys/class/dmi/id/product_uuid": self.raw["dmi_uuid"]["stdout"],
            "cat /proc/sys/kernel/random/boot_id": self.raw["boot_id"]["stdout"],
            "readlink": self.raw["resolve_by_id"]["stdout"],
            "stat": self.raw["stat_target"]["stdout"],
            "lsblk": json.dumps({"blockdevices": [{
                "name": "sdh", "path": "/dev/sdh", "type": "disk",
                "size": 10737418240, "serial": self.serial, "ro": False,
                "fstype": None, "mountpoints": None, "pkname": None, "children": []}]}),
            "wipefs": json.dumps({"signatures": []}),
            "ls": "",
        }
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            key = (argv[0] if argv[0] in ("hostname", "stat", "lsblk", "wipefs", "ls", "readlink")
                   else " ".join(argv[:2]))
            return subprocess.CompletedProcess(argv, 0, outputs[key], "")

        result = collect(by_id=self.by_id, expected_serial=self.serial,
                         expected_hostname=self.hostname, expected_guest_uuid=self.guest_uuid,
                         runner=runner, observed_at="2026-11-16T15:00:00+00:00")
        self.assertEqual(result["assessment"], "Eligible snapshot")
        self.assertIn(["wipefs", "--no-act", "--json", "--", "/dev/sdh"], calls)
        self.assertIn(["lsblk", "--json", "--bytes", "--tree", "--paths", "--output",
                       LSBLK_COLUMNS, "--", "/dev/sdh"], calls)
        self.assertEqual(result["raw"]["lsblk"]["returncode"], 0)

    def test_partition_or_root_mounted_descendant_blocks(self):
        cases = []
        root_mounted = copy.deepcopy(self.raw)
        block = json.loads(root_mounted["lsblk"]["stdout"])
        block["blockdevices"][0]["mountpoints"] = ["/"]
        root_mounted["lsblk"]["stdout"] = json.dumps(block)
        cases.append(root_mounted)
        partition = copy.deepcopy(self.raw)
        block = json.loads(partition["lsblk"]["stdout"])
        block["blockdevices"][0]["children"] = [{
            "name": "sdh1", "path": "/dev/sdh1", "type": "part", "size": 10737418240,
            "serial": self.serial, "ro": False, "fstype": None, "mountpoints": ["/"],
            "pkname": "sdh", "children": []}]
        partition["lsblk"]["stdout"] = json.dumps(block)
        cases.append(partition)
        partition_type = copy.deepcopy(self.raw)
        block = json.loads(partition_type["lsblk"]["stdout"])
        block["blockdevices"][0]["type"] = "part"
        partition_type["lsblk"]["stdout"] = json.dumps(block)
        cases.append(partition_type)
        for raw in cases:
            with self.subTest(raw=raw["lsblk"]["stdout"]):
                result = self.normalize(raw)
                self.assertEqual(result["assessment"], "Blocked")

    def test_signatures_and_sysfs_holders_block(self):
        signed = copy.deepcopy(self.raw)
        signed["wipefs"]["stdout"] = json.dumps({"signatures": [{"type": "gpt"}]})
        held = copy.deepcopy(self.raw)
        held["holders"]["stdout"] = "dm-0\n"
        for raw in (signed, held):
            self.assertEqual(self.normalize(raw)["assessment"], "Blocked")

    def test_missing_lsblk_signature_or_device_fields_block_as_unknown(self):
        missing_lsblk = copy.deepcopy(self.raw)
        del missing_lsblk["lsblk"]
        missing_signatures = copy.deepcopy(self.raw)
        missing_signatures["wipefs"]["stdout"] = json.dumps({})
        missing_field = copy.deepcopy(self.raw)
        block = json.loads(missing_field["lsblk"]["stdout"])
        del block["blockdevices"][0]["mountpoints"]
        missing_field["lsblk"]["stdout"] = json.dumps(block)
        for raw in (missing_lsblk, missing_signatures, missing_field):
            self.assertEqual(self.normalize(raw)["assessment"], "Blocked")

    def test_read_only_serial_and_guest_uuid_mismatches_block(self):
        read_only = copy.deepcopy(self.raw)
        block = json.loads(read_only["lsblk"]["stdout"])
        block["blockdevices"][0]["ro"] = True
        read_only["lsblk"]["stdout"] = json.dumps(block)
        wrong_serial = copy.deepcopy(self.raw)
        block = json.loads(wrong_serial["lsblk"]["stdout"])
        block["blockdevices"][0]["serial"] = "unexpected"
        wrong_serial["lsblk"]["stdout"] = json.dumps(block)
        wrong_uuid = copy.deepcopy(self.raw)
        wrong_uuid["dmi_uuid"]["stdout"] = "bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee\n"
        wrong_hostname = copy.deepcopy(self.raw)
        wrong_hostname["hostname"]["stdout"] = "unexpected\n"
        for raw in (read_only, wrong_serial, wrong_uuid, wrong_hostname):
            self.assertEqual(self.normalize(raw)["assessment"], "Blocked")

    def test_failed_commands_bad_target_and_bad_json_block(self):
        failed = copy.deepcopy(self.raw)
        failed["wipefs"]["returncode"] = 2
        bad_path = copy.deepcopy(self.raw)
        bad_path["resolve_by_id"]["stdout"] = "/etc/passwd\n"
        bad_json = copy.deepcopy(self.raw)
        bad_json["lsblk"]["stdout"] = "not json"
        for raw in (failed, bad_path, bad_json):
            self.assertEqual(self.normalize(raw)["assessment"], "Blocked")


if __name__ == "__main__":
    unittest.main()
