import base64
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest


MODULE_PATH = Path(__file__).with_name('check-ssh-key-handoff.py')
SPEC = importlib.util.spec_from_file_location('check_ssh_key_handoff', MODULE_PATH)
CHECK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECK)


def encoded_ed25519_blob(key_bytes=None, trailing=b''):
    key_bytes = bytes(range(32)) if key_bytes is None else key_bytes
    blob = struct.pack('>I', len(b'ssh-ed25519')) + b'ssh-ed25519'
    blob += struct.pack('>I', len(key_bytes)) + key_bytes + trailing
    return base64.b64encode(blob).decode('ascii')


def fixture_documents():
    expected_nodes = []
    observed_nodes = []
    for index, name in enumerate(('master-1', 'master-2'), start=1):
        identity = {
            'name': name,
            'domain': f'ostest_{name.replace("-", "_")}',
            'uuid': f'00000000-0000-4000-8000-{index:012d}',
            'disk': f'/var/lib/libvirt/images/ostest_{name.replace("-", "_")}.qcow2',
        }
        expected_nodes.append(dict(identity))
        observed_nodes.append({
            **identity,
            'state_before': 'shut off',
            'state_after': 'shut off',
            'read_only': True,
            'mount_options': 'ro,norecovery',
            'capture_exit': 0,
            'disk_stat_before': {'size': 120, 'mtime': 1700000000, 'inode': 100 + index},
            'disk_stat_after': {'size': 120, 'mtime': 1700000000, 'inode': 100 + index},
            'public_key': 'ssh-ed25519 ' + encoded_ed25519_blob(bytes((index + i) % 256 for i in range(32))) + ' fixture-comment',
        })
    return {'nodes': expected_nodes}, {'nodes': observed_nodes}


class CheckSshKeyHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.expected_path = self.root / 'expected.json'
        self.observed_path = self.root / 'observed.json'
        self.output_dir = self.root / 'handoff'
        self.expected, self.observed = fixture_documents()
        self.write_inputs()

    def tearDown(self):
        self.temp.cleanup()

    def write_inputs(self):
        self.expected_path.write_text(json.dumps(self.expected), encoding='utf-8')
        self.observed_path.write_text(json.dumps(self.observed), encoding='utf-8')

    def run_cli(self):
        return CHECK.main([
            '--expected', str(self.expected_path),
            '--observed', str(self.observed_path),
            '--output-dir', str(self.output_dir),
        ])

    def test_valid_capture_writes_two_public_entries_and_private_files(self):
        self.assertEqual(0, self.run_cli())
        known_hosts = (self.output_dir / 'known_hosts').read_text(encoding='utf-8').splitlines()
        self.assertEqual(2, len(known_hosts))
        self.assertTrue(known_hosts[0].startswith('master-1 ssh-ed25519 '))
        self.assertTrue(known_hosts[1].startswith('master-2 ssh-ed25519 '))
        handoff = json.loads((self.output_dir / 'sanitized-handoff.json').read_text(encoding='utf-8'))
        self.assertIn('does not authorize CSR approval', handoff['scope'])
        self.assertEqual({'master-1', 'master-2'}, {node['name'] for node in handoff['nodes']})
        self.assertTrue(all(node['host_key_fingerprint'].startswith('SHA256:') for node in handoff['nodes']))
        self.assertEqual(0o700, self.output_dir.stat().st_mode & 0o777)
        for filename in ('known_hosts', 'sanitized-handoff.json'):
            self.assertEqual(0o600, (self.output_dir / filename).stat().st_mode & 0o777)

    def test_failed_setup_does_not_create_output_directory(self):
        self.expected_path.unlink()
        self.assertEqual(1, self.run_cli())
        self.assertFalse(self.output_dir.exists())

    def test_malformed_key_fails_without_output(self):
        self.observed['nodes'][0]['public_key'] = 'ssh-ed25519 not-base64'
        self.write_inputs()
        self.assertEqual(1, self.run_cli())
        self.assertFalse(self.output_dir.exists())

    def test_malformed_blob_and_private_key_text_fail(self):
        for value in (
            'ssh-ed25519 ' + base64.b64encode(b'bad').decode('ascii'),
            '-----BEGIN OPENSSH PRIVATE KEY-----\nnot-a-key',
        ):
            with self.subTest(value=value[:24]):
                self.observed['nodes'][0]['public_key'] = value
                self.write_inputs()
                with self.assertRaises(CHECK.ValidationError):
                    CHECK.validate(self.expected, self.observed)

    def test_identity_mismatch_fails(self):
        self.observed['nodes'][1]['uuid'] = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
        self.write_inputs()
        self.assertEqual(1, self.run_cli())
        self.assertFalse(self.output_dir.exists())

    def test_running_disk_fails(self):
        self.observed['nodes'][0]['state_before'] = 'running'
        self.write_inputs()
        self.assertEqual(1, self.run_cli())

    def test_failed_capture_fails(self):
        self.observed['nodes'][1]['capture_exit'] = 1
        self.write_inputs()
        self.assertEqual(1, self.run_cli())

    def test_capture_timeout_does_not_emit_handoff(self):
        self.observed['nodes'][1]['capture_exit'] = 124
        self.write_inputs()
        self.assertEqual(1, self.run_cli())
        self.assertFalse(self.output_dir.exists())

    def test_incomplete_capture_does_not_emit_handoff(self):
        del self.observed['nodes'][1]['public_key']
        self.write_inputs()
        self.assertEqual(1, self.run_cli())
        self.assertFalse(self.output_dir.exists())

    def test_changed_disk_metadata_fails(self):
        self.observed['nodes'][0]['disk_stat_after']['mtime'] += 1
        self.write_inputs()
        self.assertEqual(1, self.run_cli())

    def test_invalid_disk_stat_shape_fails(self):
        self.observed['nodes'][0]['disk_stat_before'] = {}
        self.observed['nodes'][0]['disk_stat_after'] = {}
        self.write_inputs()
        self.assertEqual(1, self.run_cli())

    def test_duplicate_json_keys_fail(self):
        self.expected_path.write_text('{"nodes":[],"nodes":[]}', encoding='utf-8')
        self.assertEqual(1, self.run_cli())
        self.assertFalse(self.output_dir.exists())

    def test_extra_key_line_fails(self):
        self.observed['nodes'][0]['public_key'] += '\n' + self.observed['nodes'][1]['public_key']
        self.write_inputs()
        self.assertEqual(1, self.run_cli())

    def test_duplicate_host_key_for_both_guests_fails(self):
        self.observed['nodes'][1]['public_key'] = self.observed['nodes'][0]['public_key']
        self.write_inputs()
        self.assertEqual(1, self.run_cli())

    def test_existing_output_directory_is_never_overwritten(self):
        self.output_dir.mkdir(mode=0o700)
        sentinel = self.output_dir / 'known_hosts'
        sentinel.write_text('preserve\n', encoding='utf-8')
        self.assertEqual(1, self.run_cli())
        self.assertEqual('preserve\n', sentinel.read_text(encoding='utf-8'))

    def test_unknown_observed_fields_are_not_copied_to_output(self):
        self.observed['nodes'][0]['untrusted_extra'] = 'discard-me'
        self.write_inputs()
        self.assertEqual(0, self.run_cli())
        output = (self.output_dir / 'sanitized-handoff.json').read_text(encoding='utf-8')
        self.assertNotIn('untrusted_extra', output)
        self.assertNotIn('discard-me', output)


if __name__ == '__main__':
    unittest.main()
