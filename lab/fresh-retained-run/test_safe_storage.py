import unittest
import xml.etree.ElementTree as ET

from safe_storage import (GuardError, transform_retained_domain_xml,
                          validate_new_ebs_device, validate_owned_formatted_ebs_device)


VOL = "vol-0123456789abcdef0"
ROOT_VOL = "vol-aaaaaaaaaaaaaaaaa"
SIZE = "200G"


def record(name, serial, *, size=SIZE, fstype=None, uuid=None, mounts=None, kind="disk", pkname=None, children=None):
    return {
        "name": name, "path": "/dev/" + name, "serial": serial,
        "fstype": fstype, "uuid": uuid, "mountpoints": mounts, "size": size,
        "type": kind, "pkname": pkname, "children": children or [],
    }


def lsblk(target=None):
    root = record("nvme0n1", "volaaaaaaaaaaaaaaaaa", size="100G")
    target = target or record("nvme1n1", "vol0123456789abcdef0")
    return {"blockdevices": [root, target]}


XML = """<domain type='kvm'>
  <name>retained-node-1</name><uuid>11111111-2222-3333-4444-555555555555</uuid>
  <memory unit='KiB'>16777216</memory><vcpu placement='static'>8</vcpu>
  <os><type arch='x86_64'>hvm</type><nvram>/var/lib/libvirt/qemu/nvram/old.fd</nvram></os>
  <devices>
    <disk type='file' device='disk'><driver name='qemu' type='qcow2'/>
      <source file='/var/lib/libvirt/images/old-root.qcow2'/><target dev='vda' bus='virtio'/>
      <serial>gobase-master-1-root</serial><boot order='1'/></disk>
    <disk type='file' device='cdrom'><driver name='qemu' type='raw'/>
      <source file='/var/lib/libvirt/images/old-cluster.iso'/><target dev='sda' bus='sata'/>
      <readonly/><boot order='2'/></disk>
    <interface type='network'><mac address='52:54:00:aa:bb:cc'/>
      <source network='labnet'/><model type='virtio'/>
      <address type='pci' domain='0x0000' bus='0x01' slot='0x00' function='0x0'/></interface>
    <serial type='file'><source path='/var/log/libvirt/qemu/old-serial.log'/><target type='isa-serial' port='0'/></serial>
    <console type='file'><source path='/var/log/libvirt/qemu/old-serial.log'/><target type='serial' port='0'/></console>
    <graphics type='vnc' autoport='yes'/>
  </devices>
</domain>"""


def binding():
    return {"old_root_disk": "/var/lib/libvirt/images/old-root.qcow2",
            "old_nvram": "/var/lib/libvirt/qemu/nvram/old.fd",
            "old_media": "/var/lib/libvirt/images/old-cluster.iso",
            "old_serial_log": "/var/log/libvirt/qemu/old-serial.log",
            "guest_disk_serial": "gobase-master-1-root",
            "new_pool_root": "/mnt/fresh-pool",
            "identity": {"name": "retained-node-1",
                         "uuid": "11111111-2222-3333-4444-555555555555",
                         "memory": "16777216", "memory_attributes": [["unit", "KiB"]],
                         "vcpu": "8", "vcpu_attributes": [["placement", "static"]],
                         "interfaces": [ET.tostring(ET.fromstring(XML).find("devices/interface"),
                                                      encoding="unicode")]}}


class StorageGuardsTest(unittest.TestCase):
    def test_accepts_unique_blank_200g_target_and_returns_explicit_serial(self):
        result = validate_new_ebs_device(VOL, lsblk(), "/dev/nvme0n1")
        self.assertEqual(result["path"], "/dev/nvme1n1")
        self.assertEqual(result["trustedtargetserial"], VOL)

    def test_accepts_exact_target_serial_with_linux_nvme_hyphen_omitted(self):
        data = lsblk(record("nvme1n1", "vol0123456789abcdef0"))
        self.assertEqual(validate_new_ebs_device(VOL, data, "nvme0n1")["serial"], VOL)

    def test_rejects_duplicate_target_serial(self):
        data = lsblk()
        data["blockdevices"].append(record("nvme2n1", "vol0123456789abcdef0"))
        with self.assertRaisesRegex(GuardError, "exactly one"):
            validate_new_ebs_device(VOL, data, "nvme0n1")

    def test_rejects_wrong_serial_and_bad_size(self):
        with self.assertRaisesRegex(GuardError, "found 0"):
            validate_new_ebs_device(VOL, lsblk(record("nvme1n1", "vol-deadbeef00000000")), "nvme0n1")
        with self.assertRaisesRegex(GuardError, "exactly 200"):
            validate_new_ebs_device(VOL, lsblk(record("nvme1n1", "vol0123456789abcdef0", size="199G")), "nvme0n1")

    def test_rejects_target_filesystem_mount_partition_and_root_ancestry(self):
        variants = [
            record("nvme1n1", "vol0123456789abcdef0", fstype="xfs"),
            record("nvme1n1", "vol0123456789abcdef0", mounts=["/mnt/data"]),
            record("nvme1n1", "vol0123456789abcdef0", children=[record("nvme1n1p1", None, kind="part")]),
            record("nvme1n1", "vol0123456789abcdef0", pkname="nvme0n1"),
        ]
        for target in variants:
            with self.subTest(target=target):
                with self.assertRaises(GuardError):
                    validate_new_ebs_device(VOL, lsblk(target), "nvme0n1")

    def test_rejects_root_device_itself_as_target(self):
        data = {"blockdevices": [record("nvme0n1", "vol0123456789abcdef0")]}
        with self.assertRaisesRegex(GuardError, "root-device ancestry"):
            validate_new_ebs_device(VOL, data, "nvme0n1")

    def test_accepts_owned_formatted_xfs_volume_with_recorded_uuid(self):
        target = record("nvme1n1", "vol0123456789abcdef0", fstype="xfs",
                        uuid="7d9f82b0-36f1-4b04-8932-691f424f9c57",
                        mounts=["/mnt/fresh-pool"])
        result = validate_owned_formatted_ebs_device(
            VOL, lsblk(target), "/dev/nvme0n1",
            recorded_fs_uuid="7d9f82b0-36f1-4b04-8932-691f424f9c57",
            expected_pool_mountpoint="/mnt/fresh-pool")
        self.assertEqual(result["trustedtargetserial"], VOL)
        self.assertEqual(result["uuid"], "7d9f82b0-36f1-4b04-8932-691f424f9c57")

    def test_accepts_owned_formatted_xfs_volume_with_no_current_mount(self):
        target = record("nvme1n1", "vol0123456789abcdef0", fstype="xfs",
                        uuid="7d9f82b0-36f1-4b04-8932-691f424f9c57", mounts=None)
        result = validate_owned_formatted_ebs_device(
            VOL, lsblk(target), "nvme0n1",
            recorded_fs_uuid="7d9f82b0-36f1-4b04-8932-691f424f9c57",
            expected_pool_mountpoint="/mnt/fresh-pool")
        self.assertEqual(result["mountpoints"], [])

    def test_rejects_owned_volume_wrong_uuid_or_mount_elsewhere(self):
        expected_uuid = "7d9f82b0-36f1-4b04-8932-691f424f9c57"
        wrong_uuid = record("nvme1n1", "vol0123456789abcdef0", fstype="xfs",
                            uuid="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", mounts=None)
        mounted_elsewhere = record("nvme1n1", "vol0123456789abcdef0", fstype="xfs",
                                   uuid=expected_uuid, mounts=["/mnt/other"])
        for target in (wrong_uuid, mounted_elsewhere):
            with self.subTest(target=target), self.assertRaises(GuardError):
                validate_owned_formatted_ebs_device(
                    VOL, lsblk(target), "nvme0n1", recorded_fs_uuid=expected_uuid,
                    expected_pool_mountpoint="/mnt/fresh-pool")

    def test_formatted_volume_rejects_missing_binding_filesystem_and_child_devices(self):
        expected_uuid = "7d9f82b0-36f1-4b04-8932-691f424f9c57"
        with self.assertRaisesRegex(GuardError, "recorded filesystem UUID"):
            validate_owned_formatted_ebs_device(
                VOL, lsblk(record("nvme1n1", "vol0123456789abcdef0", fstype="xfs", uuid=expected_uuid)),
                "nvme0n1", recorded_fs_uuid="", expected_pool_mountpoint="/mnt/fresh-pool")
        not_xfs = record("nvme1n1", "vol0123456789abcdef0", fstype="ext4", uuid=expected_uuid)
        with self.assertRaisesRegex(GuardError, "must contain XFS"):
            validate_owned_formatted_ebs_device(
                VOL, lsblk(not_xfs), "nvme0n1", recorded_fs_uuid=expected_uuid,
                expected_pool_mountpoint="/mnt/fresh-pool")
        partitioned = record("nvme1n1", "vol0123456789abcdef0", fstype="xfs", uuid=expected_uuid,
                             children=[record("nvme1n1p1", None, kind="part")])
        with self.assertRaisesRegex(GuardError, "partitions"):
            validate_owned_formatted_ebs_device(
                VOL, lsblk(partitioned), "nvme0n1", recorded_fs_uuid=expected_uuid,
                expected_pool_mountpoint="/mnt/fresh-pool")


class RetainedXmlTest(unittest.TestCase):
    def transform(self, xml=XML, **kwargs):
        args = {"guest_off": True, "trusted_binding": binding(),
                "new_disk_path": "/mnt/fresh-pool/node1-root.qcow2",
                "new_nvram_path": "/mnt/fresh-pool/node1-nvram.fd",
                "new_media_path": "/mnt/fresh-pool/node1-install.iso",
                "new_serial_log_path": "/mnt/fresh-pool/node1-serial.log"}
        args.update(kwargs)
        return transform_retained_domain_xml(xml, **args)

    def test_replaces_root_nvram_media_and_log_paths_while_preserving_identity(self):
        result = ET.fromstring(self.transform())
        self.assertEqual(result.findtext("name"), "retained-node-1")
        self.assertEqual(result.findtext("uuid"), "11111111-2222-3333-4444-555555555555")
        self.assertEqual(result.findtext("memory"), "16777216")
        self.assertEqual(result.findtext("vcpu"), "8")
        self.assertEqual(result.findtext("os/nvram"), "/mnt/fresh-pool/node1-nvram.fd")
        disk = result.find("devices/disk")
        self.assertEqual(disk.find("source").get("file"), "/mnt/fresh-pool/node1-root.qcow2")
        self.assertEqual(disk.findtext("serial"), "gobase-master-1-root")
        self.assertEqual(disk.find("boot").get("order"), "1")
        cdrom = result.find("devices/disk[@device='cdrom']")
        self.assertEqual(cdrom.find("source").get("file"), "/mnt/fresh-pool/node1-install.iso")
        self.assertEqual(cdrom.find("boot").get("order"), "2")
        self.assertTrue(all(source.get("path") == "/mnt/fresh-pool/node1-serial.log"
                            for source in result.findall("devices/serial/source") + result.findall("devices/console/source")))
        interfaces = result.findall("devices/interface")
        self.assertEqual(len(interfaces), 1)
        self.assertEqual(interfaces[0].find("mac").get("address"), "52:54:00:aa:bb:cc")
        self.assertEqual(interfaces[0].find("source").get("network"), "labnet")
        self.assertEqual(len(result.findall("devices/disk[@device='disk']")), 1)

    def test_replaces_pty_log_files_and_preserves_runtime_sources_and_guest_bindings(self):
        pty_xml = XML.replace(
            "<serial type='file'><source path='/var/log/libvirt/qemu/old-serial.log'/><target type='isa-serial' port='0'/></serial>",
            "<serial type='pty'><source path='/dev/pts/7'/><target type='isa-serial' port='0'/><log file='/var/log/libvirt/qemu/old-serial.log' append='on'/></serial>")
        pty_xml = pty_xml.replace(
            "<console type='file'><source path='/var/log/libvirt/qemu/old-serial.log'/><target type='serial' port='0'/></console>",
            "<console type='pty'><source path='/dev/pts/8'/><target type='serial' port='0'/><log file='/var/log/libvirt/qemu/old-serial.log' append='on'/></console>")
        result = ET.fromstring(self.transform(pty_xml))

        for kind, pty_path, target_type in (
                ("serial", "/dev/pts/7", "isa-serial"),
                ("console", "/dev/pts/8", "serial")):
            endpoint = result.find("devices/" + kind)
            self.assertEqual(endpoint.get("type"), "pty")
            self.assertEqual(endpoint.find("source").get("path"), pty_path)
            self.assertEqual(endpoint.find("target").get("type"), target_type)
            self.assertEqual(endpoint.find("target").get("port"), "0")
            self.assertEqual(endpoint.find("log").get("file"), "/mnt/fresh-pool/node1-serial.log")
            self.assertEqual(endpoint.find("log").get("append"), "on")
        self.assertEqual(result.find("devices/disk").findtext("serial"), "gobase-master-1-root")
        self.assertEqual(ET.tostring(result.find("devices/interface")),
                         ET.tostring(ET.fromstring(pty_xml).find("devices/interface")))

    def test_rejects_pty_endpoint_with_wrong_log_file(self):
        pty_xml = XML.replace(
            "<serial type='file'><source path='/var/log/libvirt/qemu/old-serial.log'/><target type='isa-serial' port='0'/></serial>",
            "<serial type='pty'><target type='isa-serial' port='0'/><log file='/var/log/libvirt/qemu/wrong.log' append='on'/></serial>")
        with self.assertRaisesRegex(GuardError, "serial/console log path does not match"):
            self.transform(pty_xml)

    def test_rejects_guest_not_off_or_old_path_mismatches(self):
        with self.assertRaisesRegex(GuardError, "must be verified off"):
            self.transform(guest_off=False)
        with self.assertRaisesRegex(GuardError, "root disk does not match"):
            self.transform(XML.replace("old-root.qcow2", "unexpected.qcow2"))
        with self.assertRaisesRegex(GuardError, "NVRAM path does not match"):
            self.transform(XML.replace("old.fd", "unexpected.fd"))
        with self.assertRaisesRegex(GuardError, "CDROM media does not match"):
            self.transform(XML.replace("old-cluster.iso", "unexpected.iso"))
        with self.assertRaisesRegex(GuardError, "serial/console log path does not match"):
            self.transform(XML.replace("old-serial.log", "unexpected.log"))

    def test_rejects_identity_network_and_hostdev_changes_or_multiple_writable_disks(self):
        with self.assertRaisesRegex(GuardError, "exactly one writable"):
            self.transform(XML.replace("</devices>", "<disk device='disk'><source file='/other'/></disk></devices>"))
        with self.assertRaisesRegex(GuardError, "host devices"):
            self.transform(XML.replace("</devices>", "<hostdev mode='subsystem'/></devices>"))
        with self.assertRaisesRegex(GuardError, "network, or address bindings"):
            self.transform(XML.replace("52:54:00:aa:bb:cc", "52:54:00:00:00:01"))
        with self.assertRaisesRegex(GuardError, "Domain identity"):
            self.transform(XML.replace("retained-node-1", "other-node"))
        with self.assertRaisesRegex(GuardError, "Domain identity"):
            self.transform(XML.replace("16777216", "8388608"))

    def test_rejects_path_collisions_pool_escape_and_non_file_root_source(self):
        with self.assertRaisesRegex(GuardError, "must be distinct"):
            self.transform(new_media_path="/mnt/fresh-pool/node1-root.qcow2")
        with self.assertRaisesRegex(GuardError, "escapes"):
            self.transform(new_disk_path="/mnt/fresh-pooler/root.qcow2")
        with self.assertRaisesRegex(GuardError, "normalized absolute"):
            self.transform(new_disk_path="/mnt/fresh-pool/../root.qcow2")
        with self.assertRaisesRegex(GuardError, "escapes"):
            self.transform(new_nvram_path="/var/lib/libvirt/nvram/new.fd")
        dev_xml = XML.replace("type='file' device='disk'", "type='block' device='disk'").replace(
            "source file='/var/lib/libvirt/images/old-root.qcow2'", "source dev='/dev/vda'")
        with self.assertRaisesRegex(GuardError, "file-backed"):
            self.transform(dev_xml)
        with self.assertRaisesRegex(GuardError, "differ from all retained"):
            self.transform(new_serial_log_path=binding()["old_serial_log"])

    def test_preserves_absent_guest_disk_serial_when_trusted_as_none(self):
        xml = XML.replace("<serial>gobase-master-1-root</serial>", "")
        trusted = binding()
        trusted["guest_disk_serial"] = None
        result = ET.fromstring(self.transform(xml, trusted_binding=trusted))
        self.assertIsNone(result.find("devices/disk/serial"))
        mismatched = binding()
        with self.assertRaisesRegex(GuardError, "guest disk serial"):
            self.transform(xml, trusted_binding=mismatched)

    def test_rejects_volume_ids_outside_exact_aws_serial_lengths(self):
        for volume in ("vol-1234567", "vol-1234567890123456", "vol-123456789012345678"):
            with self.subTest(volume=volume), self.assertRaisesRegex(GuardError, "valid EBS"):
                validate_new_ebs_device(volume, lsblk(), "/dev/nvme0n1")


if __name__ == "__main__":
    unittest.main()
