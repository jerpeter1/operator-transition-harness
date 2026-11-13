import base64
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch


MODULE_PATH = Path(__file__).with_name("bind-serial-ssh-hostkeys.py")
SPEC = importlib.util.spec_from_file_location("bind_serial_ssh_hostkeys", MODULE_PATH)
BIND = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BIND)

DOMAIN_UUID = "01234567-89ab-4def-8123-456789abcdef"
BOOT_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


def ssh_string(value):
    return struct.pack(">I", len(value)) + value


def encoded(blob):
    return base64.b64encode(blob).decode("ascii")


def valid_key_lines():
    ed25519 = ssh_string(b"ssh-ed25519") + ssh_string(bytes(range(32)))
    exponent = b"\x01\x00\x01"
    modulus = b"\x00" + bytes([0x80]) + bytes(range(1, 32))
    rsa = ssh_string(b"ssh-rsa") + ssh_string(exponent) + ssh_string(modulus)
    # NIST P-256 generator point; the validator also verifies the curve equation.
    x = bytes.fromhex("6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296")
    y = bytes.fromhex("4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5")
    point = b"\x04" + x + y
    ecdsa = ssh_string(b"ecdsa-sha2-nistp256") + ssh_string(b"nistp256") + ssh_string(point)
    return [
        "ssh-ed25519 " + encoded(ed25519) + " host-key-comment",
        "ssh-rsa " + encoded(rsa) + " host-key-comment",
        "ecdsa-sha2-nistp256 " + encoded(ecdsa) + " host-key-comment",
    ]


def make_block(domain_uuid=DOMAIN_UUID, boot_id=BOOT_ID, keys=None):
    lines = [
        BIND.BEGIN,
        f"domain_uuid={domain_uuid}",
        f"boot_id={boot_id}",
        "hostname=master-0",
        *(valid_key_lines() if keys is None else keys),
        BIND.END,
    ]
    return "\n".join(lines) + "\n"


class BindSerialHostKeysTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.log_path = self.root / "serial.log"
        self.output_path = self.root / "known_hosts"
        self.log_path.write_text(make_block(), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, alias="gobase-master-0"):
        return BIND.main([
            "--serial-log", str(self.log_path),
            "--expected-domain-uuid", DOMAIN_UUID,
            "--alias", alias,
            "--output-known-hosts", str(self.output_path),
        ])

    def test_latest_complete_matching_block_writes_native_keys_and_receipt(self):
        # When multiple captures are complete, bind only the newest one.
        self.log_path.write_text(
            make_block(boot_id="bbbbbbbb-cccc-4ddd-8eee-ffffffffffff")
            + make_block(domain_uuid=DOMAIN_UUID.upper()),
            encoding="utf-8",
        )
        with patch("sys.stdout") as stdout:
            self.assertEqual(0, self.run_cli())
        entries = self.output_path.read_text(encoding="ascii").splitlines()
        self.assertEqual(3, len(entries))
        self.assertTrue(all(entry.startswith("gobase-master-0 ") for entry in entries))
        self.assertEqual(0o600, self.output_path.stat().st_mode & 0o777)
        receipt = json.loads("".join(call.args[0] for call in stdout.write.call_args_list))
        self.assertEqual("written", receipt["status"])
        self.assertEqual(DOMAIN_UUID, receipt["domain_uuid"])
        self.assertEqual(BOOT_ID, receipt["boot_id"])
        self.assertEqual("master-0", receipt["hostname"])
        self.assertEqual(3, len(receipt["keys"]))
        self.assertTrue(all(item["fingerprint"].startswith("SHA256:") for item in receipt["keys"]))
        receipt_text = json.dumps(receipt)
        for line in valid_key_lines():
            self.assertNotIn(line.split()[1], receipt_text)

    def test_latest_complete_domain_mismatch_rejected_even_if_earlier_matches(self):
        self.log_path.write_text(
            make_block() + make_block(domain_uuid="bbbbbbbb-cccc-4ddd-8eee-ffffffffffff"),
            encoding="utf-8",
        )
        self.assertEqual(1, self.run_cli())
        self.assertFalse(self.output_path.exists())

    def test_no_complete_block_rejected(self):
        self.log_path.write_text(BIND.BEGIN + "\ndomain_uuid=" + DOMAIN_UUID, encoding="utf-8")
        self.assertEqual(1, self.run_cli())
        self.assertFalse(self.output_path.exists())

    def test_invalid_boot_uuid_rejected(self):
        self.log_path.write_text(make_block(boot_id="not-a-uuid"), encoding="utf-8")
        self.assertEqual(1, self.run_cli())
        self.assertFalse(self.output_path.exists())

    def test_incomplete_latest_block_rejected_even_after_a_valid_block(self):
        self.log_path.write_text(
            make_block() + BIND.BEGIN + f"\ndomain_uuid={DOMAIN_UUID}\n",
            encoding="utf-8",
        )
        self.assertEqual(1, self.run_cli())
        self.assertFalse(self.output_path.exists())

    def test_malformed_wire_base64_and_unknown_algorithms_rejected(self):
        bad_keys = (
            ["ssh-ed25519 not-base64"],
            ["ssh-ed25519 " + encoded(ssh_string(b"ssh-rsa") + ssh_string(b"x") + ssh_string(b"y"))],
            ["ssh-dsa " + encoded(b"some-key")],
        )
        for keys in bad_keys:
            with self.subTest(key=keys[0][:20]):
                self.log_path.write_text(make_block(keys=keys), encoding="utf-8")
                self.assertEqual(1, self.run_cli())
                self.assertFalse(self.output_path.exists())

    def test_duplicate_algorithm_and_duplicate_metadata_rejected(self):
        key = valid_key_lines()[0]
        conflicting = "ssh-ed25519 " + encoded(
            ssh_string(b"ssh-ed25519") + ssh_string(bytes([7] * 32))
        )
        self.log_path.write_text(make_block(keys=[key, conflicting]), encoding="utf-8")
        with self.assertRaises(BIND.ValidationError):
            BIND.bind(self.log_path.read_text(encoding="utf-8"), DOMAIN_UUID, "gobase-master-0")
        self.log_path.write_text(make_block().replace(
            f"domain_uuid={DOMAIN_UUID}\n", f"domain_uuid={DOMAIN_UUID}\ndomain_uuid={DOMAIN_UUID}\n"
        ), encoding="utf-8")
        with self.assertRaises(BIND.ValidationError):
            BIND.bind(self.log_path.read_text(encoding="utf-8"), DOMAIN_UUID, "gobase-master-0")

    def test_serial_metadata_line_injection_rejected(self):
        injected = valid_key_lines() + [f"hostname=master-0\ndomain_uuid={DOMAIN_UUID}"]
        self.log_path.write_text(make_block(keys=injected), encoding="utf-8")
        with self.assertRaises(BIND.ValidationError):
            BIND.bind(self.log_path.read_text(encoding="utf-8"), DOMAIN_UUID, "gobase-master-0")

    def test_alias_line_injection_rejected(self):
        with self.assertRaises(BIND.ValidationError):
            BIND.bind(make_block(), DOMAIN_UUID, "gobase-master-0\nattacker")

    def test_existing_identical_file_is_accepted_but_different_file_is_preserved(self):
        self.assertEqual(0, self.run_cli())
        original = self.output_path.read_text(encoding="ascii")
        self.assertEqual("identical", BIND._write_or_match(
            self.output_path, BIND._known_hosts_content("gobase-master-0", BIND.latest_complete_block(make_block())[0])
        ))
        self.output_path.write_text("preserve existing trust\n", encoding="ascii")
        self.output_path.chmod(0o600)
        with self.assertRaises(BIND.ValidationError):
            BIND._write_or_match(
                self.output_path,
                BIND._known_hosts_content("gobase-master-0", BIND.latest_complete_block(make_block())[0]),
            )
        self.assertEqual("preserve existing trust\n", self.output_path.read_text(encoding="ascii"))
        self.assertNotEqual(original, self.output_path.read_text(encoding="ascii"))


if __name__ == "__main__":
    unittest.main()
