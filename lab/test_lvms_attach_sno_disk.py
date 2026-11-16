from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parent / 'fresh-retained-run'))
from lvms_attach_sno_disk import disk_xml, validate_initial_domain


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


if __name__ == '__main__':
    unittest.main()
