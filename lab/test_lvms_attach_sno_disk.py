from pathlib import Path
import hashlib
import json
import tempfile
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(1, str(Path(__file__).parent / 'fresh-retained-run'))
from lvms_attach_sno_disk import (disk_xml, validate_initial_domain,
                                  validate_install_wait_receipt)


class TestDiskAttachmentGuards(unittest.TestCase):
    def setUp(self):
        self.node = {'hostname': 'master-0', 'name': 'gobase_master_0', 'uuid': 'exact-uuid',
                     'disk_path': '/owned/pool/master-0.qcow2', 'nvram_path': '/owned/pool/master-0-VARS.fd'}
        self.xml = '''<domain type="kvm"><name>gobase_master_0</name><uuid>exact-uuid</uuid>
          <os><nvram>/owned/pool/master-0-VARS.fd</nvram></os><devices>
          <disk type="file" device="disk"><source file="/owned/pool/master-0.qcow2"/>
          <target dev="sda" bus="scsi"/></disk></devices></domain>'''

    def test_new_data_disk_is_distinct_and_stably_identified(self):
        validate_initial_domain(self.node, self.xml)
        path, spec = disk_xml(self.node, '/owned/pool')
        self.assertNotEqual(path, self.node['disk_path'])
        self.assertIn('<serial>lvms-master-0-data</serial>', spec)
        self.assertIn('dev="vdb"', spec)

    def test_changed_root_identity_or_existing_disk_slot_is_refused(self):
        for text in (self.xml.replace('exact-uuid', 'other'),
                     self.xml.replace('master-0.qcow2', 'retained-old.qcow2'),
                     self.xml.replace('dev="sda"', 'dev="vdb"'),
                     self.xml.replace('</devices>', '<hostdev/></devices>')):
            with self.subTest(xml=text), self.assertRaises(ValueError):
                validate_initial_domain(self.node, text)

    def test_added_node_or_wrong_pool_cannot_use_sno_setup_helper(self):
        with self.assertRaises(ValueError):
            disk_xml(dict(self.node, hostname='master-1'), '/owned/pool')
        with self.assertRaises(ValueError):
            disk_xml(self.node, '/unrelated/pool')


class TestInstallWaitReceipt(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name)
        self.command = [
            '/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install',
            'agent', 'wait-for', 'install-complete', '--dir', str(self.state.resolve() / 'install'),
            '--log-level', 'debug']
        self.original_bytes = b'{"exit": 6, "scope": "original native wait"}\n'
        (self.state / 'install-wait-result.json').write_bytes(self.original_bytes)

    def tearDown(self):
        self.temp.cleanup()

    def write_alternate(self, *, exit_code=0, command=None):
        data = {'exit': exit_code, 'command': self.command if command is None else command}
        raw = json.dumps(data, sort_keys=True).encode() + b'\n'
        (self.state / 'install-followup-01-result.json').write_bytes(raw)
        return raw

    def test_valid_alternate_native_success_is_bound_and_original_unchanged(self):
        raw = self.write_alternate()
        result = validate_install_wait_receipt(self.state, 'install-followup-01-result.json')
        self.assertEqual(result, {'file': 'install-followup-01-result.json',
                                  'sha256': hashlib.sha256(raw).hexdigest()})
        self.assertEqual((self.state / 'install-wait-result.json').read_bytes(), self.original_bytes)

    def test_failed_alternate_is_denied(self):
        self.write_alternate(exit_code=1)
        with self.assertRaisesRegex(ValueError, 'has not succeeded'):
            validate_install_wait_receipt(self.state, 'install-followup-01-result.json')

    def test_wrong_command_or_nested_receipt_is_denied(self):
        self.write_alternate(command=self.command[:-1] + ['--log-level', 'info'])
        with self.assertRaisesRegex(ValueError, 'exact native'):
            validate_install_wait_receipt(self.state, 'install-followup-01-result.json')
        nested = self.state / 'nested'
        nested.mkdir()
        (nested / 'wait.json').write_text('{"exit": 0}')
        with self.assertRaisesRegex(ValueError, 'filename directly'):
            validate_install_wait_receipt(self.state, 'nested/wait.json')

    def test_symlink_and_path_escape_are_denied(self):
        outside = self.state.parent / 'outside-install-wait.json'
        outside.write_text('{"exit": 0}')
        try:
            (self.state / 'linked-wait.json').symlink_to(outside)
            with self.assertRaisesRegex(ValueError, 'symlink'):
                validate_install_wait_receipt(self.state, 'linked-wait.json')
        finally:
            outside.unlink(missing_ok=True)
        with self.assertRaisesRegex(ValueError, 'filename directly'):
            validate_install_wait_receipt(self.state, '../outside-install-wait.json')

    def test_default_receipt_behavior_stays_exit_zero(self):
        (self.state / 'install-wait-result.json').write_text('{"exit": 0}')
        selected = validate_install_wait_receipt(self.state)
        self.assertEqual(selected['file'], 'install-wait-result.json')
        self.assertEqual(selected['sha256'], hashlib.sha256(b'{"exit": 0}').hexdigest())


if __name__ == '__main__':
    unittest.main()
