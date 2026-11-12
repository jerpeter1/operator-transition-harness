import copy
import datetime as dt
import unittest

from retained_inventory import DISK_SIZE_BYTES, InventoryError, build_inventory, canonical_sha256


def sample_inputs():
    initial_nodes, current_nodes, bindings, observations = [], [], [], {}
    for index in range(3):
        name = f"gobase_master_{index}"
        hostname = f"master-{index}"
        mac = f"52:54:00:00:00:{index + 1:02x}"
        identity = {"name": name, "uuid": f"uuid-{index}", "hostname": hostname,
                    "mac": mac, "ip": f"192.168.112.{80 + index}",
                    "vcpus": 8 if index == 0 else 4,
                    "memory_mib": 24576 if index == 0 else 16384,
                    "disk_gib": 120}
        old = {"disk_path": f"/old/{hostname}.qcow2",
               "nvram_path": f"/old/{hostname}-VARS.fd",
               "serial_log": f"/old/{hostname}-serial.log",
               "media_path": f"/old/{hostname}.iso"}
        new = {"disk_path": f"/new/{hostname}.qcow2",
               "nvram_path": f"/new/{hostname}-VARS.fd",
               "serial_log": f"/new/{hostname}-serial.log",
               "media_path": f"/new/{hostname}.iso"}
        serial = None if index == 0 else f"gobase-{hostname}-root"
        cpu_profile = f"<cpu mode='host-model' node='{index}'/>"
        initial_nodes.append({**identity, **old})
        current_nodes.append({**identity, **new, "disk_serial": serial})
        bindings.append({"old_root_disk": old["disk_path"], "old_nvram": old["nvram_path"],
                         "old_serial_log": old["serial_log"], "old_media": old["media_path"],
                         "guest_disk_serial": serial, "old_nvram_sha256": f"{index + 1:064x}"})
        actual_paths = new if index < 2 else old
        observations[index] = {
            **{key: identity[key] for key in
               ("name", "uuid", "hostname", "mac", "ip", "vcpus", "memory_mib")},
            "cpu_profile": cpu_profile,
            "bridge": "gobasebm", "state": "shut off", "autostart_enabled": False,
            "paths": copy.deepcopy(actual_paths),
            "disk": {"format": "qcow2", "virtual_size_bytes": DISK_SIZE_BYTES,
                     "actual_size_bytes": index * 1024, "serial": serial},
            "nvram_sha256": f"{index + 1:064x}", "xml_sha256": f"{index + 11:064x}"}
    initial = {"cluster": "gobase", "gateway": "192.168.112.1", "bridge": "gobasebm",
               "base_domain": "example.test", "machine_cidr": "192.168.112.0/24",
               "cluster_cidr": "10.128.0.0/14", "service_cidr": "172.30.0.0/16",
               "network": "gobasebm", "nodes": initial_nodes,
               "pullSecret": "must not be copied", "sshKey": "secret"}
    current = {"cluster": "gobase", "bridge": "gobasebm", "nodes": current_nodes,
               "retained_bindings": bindings, "pullSecret": "also secret"}
    observations.update({"all_off": True,
                         "offline_guests": {f"ostest_master_{i}": True for i in range(3)}})
    receipts = {index: {"booted": index < 2,
                        "current_plan_sha256": canonical_sha256(current)} for index in range(3)}
    now = dt.datetime(2026, 11, 12, 19, 0, tzinfo=dt.timezone.utc)
    return initial, current, observations, receipts, now


class RetainedInventoryTests(unittest.TestCase):
    def build(self, values=None):
        values = values or sample_inputs()
        initial, current, observations, receipts, now = values
        return build_inventory(initial_plan=initial, current_plan=current,
                               domain_observations=observations,
                               current_boot_receipts=receipts,
                               trusted_cpu_profiles={i: f"<cpu mode='host-model' node='{i}'/>"
                                                     for i in range(3)}, now_utc=now)

    def test_mixed_boot_generation_paths_and_receipt(self):
        plan, receipt = self.build()
        self.assertEqual([node["disk_path"] for node in plan["nodes"]],
                         ["/new/master-0.qcow2", "/new/master-1.qcow2", "/old/master-2.qcow2"])
        self.assertEqual([node["media_path"] for node in plan["nodes"]],
                         ["/new/master-0.iso", "/new/master-1.iso", "/old/master-2.iso"])
        self.assertEqual(plan["retained_inventory"]["all_six_guests_off"], True)
        self.assertEqual(receipt["inventory_sha256"], canonical_sha256(plan["retained_inventory"]))
        self.assertEqual(receipt["output_plan_sha256"], canonical_sha256(plan))
        self.assertNotIn("pullSecret", plan)
        self.assertNotIn("sshKey", plan)
        self.assertEqual(plan["machine_cidr"], "192.168.112.0/24")
        self.assertEqual(plan["nodes"][0]["cpu_profile"], "<cpu mode='host-model' node='0'/>")

    def test_input_objects_are_not_mutated(self):
        values = sample_inputs()
        before = copy.deepcopy(values)
        self.build(values)
        self.assertEqual(values, before)

    def test_requires_all_six_guests_off(self):
        for field, value in (("all_off", False), ("old", False)):
            values = sample_inputs()
            if field == "all_off":
                values[2]["all_off"] = value
            else:
                values[2]["offline_guests"]["ostest_master_1"] = value
            with self.subTest(field=field), self.assertRaises(InventoryError):
                self.build(values)

    def test_rejects_identity_path_and_evidence_hash_mismatch(self):
        mutations = [
            lambda v: v[2][1]["paths"].update(disk_path="/other-generation/disk.qcow2"),
            lambda v: v[2][0].update(uuid="other-uuid"),
            lambda v: v[2][0].update(autostart_enabled=True),
            lambda v: v[2][2].update(xml_sha256="not-a-hash"),
            lambda v: v[2][2].update(nvram_sha256="0" * 64),
        ]
        for mutate in mutations:
            values = sample_inputs()
            mutate(values)
            with self.subTest(mutate=mutate), self.assertRaises(InventoryError):
                self.build(values)

    def test_rejects_bad_disk_geometry_or_size(self):
        for field, value in (("format", "raw"), ("virtual_size_bytes", DISK_SIZE_BYTES - 1),
                             ("actual_size_bytes", -1)):
            values = sample_inputs()
            values[2][0]["disk"][field] = value
            with self.subTest(field=field), self.assertRaises(InventoryError):
                self.build(values)

    def test_rejects_unknown_or_missing_receipt_indices_and_bool_normalization(self):
        cases = []
        values = sample_inputs(); values[3]["3"] = values[3].pop(2); cases.append(values)
        values = sample_inputs(); del values[3][2]; cases.append(values)
        values = sample_inputs(); values[3][1]["booted"] = 1; cases.append(values)
        values = sample_inputs(); values[3][2]["current_plan_sha256"] = "0" * 64; cases.append(values)
        for values in cases:
            with self.subTest(receipts=values[3]), self.assertRaises(InventoryError):
                self.build(values)

    def test_requires_same_uuid_and_hardware_in_initial_and_current_plans(self):
        values = sample_inputs()
        values[1]["nodes"][2]["uuid"] = "different-uuid"
        with self.assertRaisesRegex(InventoryError, "trusted identity"):
            self.build(values)

    def test_rejects_current_or_observed_ip_and_shared_network_changes(self):
        values = sample_inputs()
        values[1]["nodes"][1]["ip"] = "192.168.112.99"
        with self.assertRaisesRegex(InventoryError, "trusted identity"):
            self.build(values)

        values = sample_inputs()
        values[2][1]["ip"] = "192.168.112.99"
        with self.assertRaisesRegex(InventoryError, "observed identity"):
            self.build(values)

        values = sample_inputs()
        values[1]["gateway"] = "192.168.112.254"
        with self.assertRaisesRegex(InventoryError, "shared network binding gateway"):
            self.build(values)

    def test_actual_producer_plans_use_separate_trusted_cpu_profiles(self):
        values = sample_inputs()
        self.assertNotIn("cpu_profile", values[0]["nodes"][0])
        self.assertNotIn("cpu_profile", values[1]["nodes"][0])
        self.build(values)

        values = sample_inputs()
        values[2][1]["cpu_profile"] = "untrusted-cpu"
        with self.assertRaisesRegex(InventoryError, "observed CPU profile"):
            self.build(values)

        values = sample_inputs()
        values[0]["nodes"][1]["cpu_profile"] = "different-cpu"
        with self.assertRaisesRegex(InventoryError, "plan CPU profile"):
            self.build(values)

        initial, current, observations, receipts, now = sample_inputs()
        with self.assertRaisesRegex(InventoryError, "trusted_cpu_profiles"):
            build_inventory(initial_plan=initial, current_plan=current,
                            domain_observations=observations, current_boot_receipts=receipts,
                            trusted_cpu_profiles={0: "cpu0", 1: "cpu1"}, now_utc=now)
        with self.assertRaisesRegex(InventoryError, "observed CPU profile"):
            build_inventory(initial_plan=initial, current_plan=current,
                            domain_observations=observations, current_boot_receipts=receipts,
                            trusted_cpu_profiles={0: "<cpu wrong='yes'/>",
                                                  1: "<cpu mode='host-model' node='1'/>",
                                                  2: "<cpu mode='host-model' node='2'/>"},
                            now_utc=now)
        values = sample_inputs()
        values[1]["nodes"][1]["memory_mib"] += 1
        with self.assertRaisesRegex(InventoryError, "trusted identity"):
            self.build(values)

    def test_rejects_non_utc_timestamp(self):
        values = sample_inputs()
        values = values[:4] + (dt.datetime(2026, 11, 12, 19, 0,
                                           tzinfo=dt.timezone(dt.timedelta(hours=-5))),)
        with self.assertRaisesRegex(InventoryError, "UTC"):
            self.build(values)


if __name__ == "__main__":
    unittest.main()
