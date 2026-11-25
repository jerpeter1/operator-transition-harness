from dataclasses import replace
import base64
import hashlib
import json
import subprocess
import unittest

import ocpedge_host_guard_program as guard
import shared_operator_host_guard as render
import shared_operator_lab_transport as transport


class HostGuardTests(unittest.TestCase):
    INSTANCE = "i-0123456789abcdef0"
    GUEST = "00000000-0000-0000-0000-000000000001"
    OLD = "00000000-0000-0000-0000-000000000002"
    BOOT = "00000000-0000-0000-0000-000000000003"
    UNIT = b"[Timer]\nOnBootSec=4h\nUnit=lab-autostop.service\n"

    def setUp(self):
        self.lab = transport.LabBinding(self.INSTANCE, "us-east-1", "r7i.2xlarge", (self.GUEST,self.OLD),
                                        ("vol-0123456789abcdef0",), hashlib.sha256(self.UNIT).hexdigest())
        pins = {guest: {"xml_sha256": guard.sha(self.xml(guest)),
                        "block_map_sha256": guard.sha(guard.canonical(self.disks(guest)))}
                for guest in self.lab.guest_uuids}
        self.policy = render.HostGuardPolicy(self.lab, (self.GUEST,), pins)
        self.ctx = {"attempt_id": "fixture-001", "target": self.INSTANCE, "plan_sha256": "a" * 64,
                    "disposition": "stop", "remote_seconds": 30}
        self.state = {self.GUEST: "running (booted)", self.OLD: "shut off (shutdown)"}
        self.calls = []
        self.tick = 100.0
        self.shutdown_reason = "shutdown"
        self.timer_unit = self.UNIT

    def xml(self, guest):
        return (f'<domain><name>test-{guest}</name><uuid>{guest}</uuid><devices>'
                f'<disk type="file"><source file="/retained/{guest}.qcow2"/></disk>'
                '</devices></domain>').encode()

    def disks(self, guest):
        return [{"type": "file", "serial": None, "path": f"/retained/{guest}.qcow2"}]

    def clock(self):
        self.tick += 0.02
        return self.tick

    def read(self, path):
        return {guard.ASSET_TAG: self.INSTANCE.encode(), guard.BOOT_ID: self.BOOT.encode()}[path]

    def command(self, argv, **kwargs):
        self.assertGreater(kwargs["timeout"], 0)
        self.assertLessEqual(kwargs["timeout"], 10)
        self.calls.append(argv)
        if argv[0] == "/usr/bin/systemctl":
            result = {"is-active": b"active\n", "cat": self.timer_unit, "show": b"lab-autostop.service\n"}[argv[1]]
        elif argv[0] == "/usr/bin/busctl":
            result = b"t 14400000000\n"
        else:
            self.assertEqual(tuple(argv[:3]), guard.VIRSH)
            operation, guest = argv[3:5]
            if operation == "list":
                result = "\n".join(self.state).encode()
            elif operation == "domstate":
                result = self.state[guest].encode()
            elif operation == "dominfo":
                result = b"Name: fixture\nAutostart:      disable\n"
            elif operation == "dumpxml":
                result = self.xml(guest)
            elif operation == "shutdown":
                self.assertEqual(argv[-2:], ["--mode", "acpi"])
                self.state[guest] = f"shut off ({self.shutdown_reason})"
                result = b""
            else:
                self.fail(f"unexpected host command {operation}")
        return subprocess.CompletedProcess(argv, 0, result, b"")

    def run_host(self, phase):
        return guard.execute(self.policy.payload(), phase, self.ctx, command=self.command,
                             read=self.read, monotonic=self.clock, sleep=lambda t: None)

    def requests(self):
        return [argv[4] for argv in self.calls if len(argv) > 4 and argv[3] == "shutdown"]

    def test_preflight_uses_pinned_read_only_commands(self):
        receipt = self.run_host("preflight")
        self.assertEqual(receipt["instance_id"], self.INSTANCE)
        self.assertEqual(receipt["timer"]["next_mono_us"], 14_400_000_000)
        self.assertEqual(self.requests(), [])

    def test_graceful_shutdown_and_retained_park_bind_all_guests(self):
        self.ctx["disposition"] = "park"
        receipt = self.run_host("safe_stop")
        self.assertEqual(self.requests(), [self.GUEST])
        self.assertEqual(receipt["domains"][self.OLD]["method"], "already-off")
        self.assertEqual(receipt["domains"][self.GUEST]["method"], "graceful")
        park = base64.b64decode(receipt["park_body_b64"], validate=True)
        self.assertEqual(guard.sha(park), receipt["park_sha256"])
        self.assertEqual(set(json.loads(park)["retained_domains"]), set(self.lab.guest_uuids))

    def test_unplanned_running_domain_never_receives_shutdown(self):
        self.state[self.OLD] = "running (booted)"
        with self.assertRaisesRegex(ValueError, "unexpected active guest"):
            self.run_host("safe_stop")
        self.assertEqual(self.requests(), [])

    def test_ungraceful_reason_fails_stop_receipt(self):
        self.shutdown_reason = "destroyed"
        with self.assertRaisesRegex(ValueError, "without graceful"):
            self.run_host("safe_stop")

    def test_timer_drift_blocks_host_action(self):
        self.timer_unit = self.UNIT.replace(b"4h", b"5h")
        with self.assertRaisesRegex(ValueError, "timer source changed"):
            self.run_host("safe_stop")
        self.assertEqual(self.requests(), [])

    def test_rendered_programs_are_deterministic_and_bind_the_power_allowlist(self):
        bundle = render.build_programs(self.policy)
        self.assertEqual(bundle, render.build_programs(self.policy))
        self.assertEqual(set(bundle), {"preflight", "safe_stop"})
        for raw in bundle.values():
            source = raw.decode().split("\n", 1)[1].rsplit("\nOCPEDGE_HOST_GUARD", 1)[0]
            compile(source, "sealed-host-guard", "exec")
        self.assertNotEqual(bundle, render.build_programs(replace(self.policy, may_run=(self.OLD,))))

    def test_imports_exact_archive_body_and_rejects_changed_disk_map(self):
        archived = {"auto_stop_timer": {"active": True, "unit_sha256": self.lab.timer_sha256}, "domains": {
            f"test-{guest}": {"state": "shut off", "uuid": guest, "disk_sources": self.disks(guest),
                               "xml": {"inactive": {"xml": self.xml(guest).decode(), "sha256": guard.sha(self.xml(guest))}}}
            for guest in self.lab.guest_uuids}}
        body = guard.canonical(archived)
        self.assertEqual(render.pins_from_historical_receipt(body, receipt_sha256=guard.sha(body), lab=self.lab),
                         self.policy.inactive_pins)
        archived["domains"][f"test-{self.GUEST}"]["disk_sources"][0]["path"] = "/unexpected/path"
        changed = guard.canonical(archived)
        with self.assertRaisesRegex(ValueError, "disk map"):
            render.pins_from_historical_receipt(changed, receipt_sha256=guard.sha(changed), lab=self.lab)
