from pathlib import Path
import copy
import sys
import unittest
import xml.etree.ElementTree as ET
sys.path.insert(1,str(Path(__file__).parent/'fresh-retained-run'))
from test_safe_storage import XML,binding
from lvms_boot_added import render_xml,validate_media,connectivity_rules

class AddedBootTests(unittest.TestCase):
    def setUp(self):
        self.node={'hostname':'master-1','disk_path':'/mnt/fresh-pool/master-1.qcow2',
                   'nvram_path':'/mnt/fresh-pool/master-1-VARS.fd','media_path':'/mnt/fresh-pool/master-1.iso',
                   'serial_log':'/mnt/fresh-pool/master-1-serial0.log','ip':'192.168.112.81'}
        self.xml=XML.replace("dev='vda' bus='virtio'","dev='sda' bus='scsi'")
    def test_only_owned_data_and_retained_identity(self):
        root=ET.fromstring(render_xml(self.xml,binding(),self.node,'/mnt/fresh-pool/master-1-lvms-data.qcow2'))
        old=ET.fromstring(self.xml)
        for key in ['name','uuid','memory','vcpu']:
            self.assertEqual(root.findtext(key),old.findtext(key))
        self.assertEqual(ET.tostring(root.find('./devices/interface')),ET.tostring(old.find('./devices/interface')))
        disks=[d for d in root.findall('./devices/disk') if d.get('device')=='disk']
        self.assertEqual([d.findtext('serial') for d in disks],['gobase-master-1-root','lvms-master-1-data'])
        self.assertEqual(disks[1].find('source').get('file'),'/mnt/fresh-pool/master-1-lvms-data.qcow2')
        self.assertNotEqual(root.findtext('os/nvram'),old.findtext('os/nvram'))
    def test_wrong_disk_target_or_escaped_candidate_refused(self):
        with self.assertRaises(ValueError):render_xml(XML,binding(),self.node,'/mnt/fresh-pool/master-1-lvms-data.qcow2')
        with self.assertRaises(ValueError):render_xml(self.xml,binding(),self.node,'/protected/old.qcow2')
    def test_new_node_connectivity_is_only_two_private_ports_and_exact_host(self):
        rules=connectivity_rules(self.node,'192.168.112.1')
        self.assertEqual(len(rules),2)
        self.assertTrue(all('source address="192.168.112.81/32"' in rule and 'destination address="192.168.112.1/32"' in rule for rule in rules))
        self.assertIn('port port="6443"',rules[0]);self.assertIn('port port="22623"',rules[1])
        for node,gateway in [(dict(self.node,ip='192.168.112.0/24'),'192.168.112.1'),(self.node,'0.0.0.0'),(dict(self.node,hostname='master-0'),'192.168.112.1')]:
            with self.assertRaises(ValueError):connectivity_rules(node,gateway)
    def test_join_iso_must_bind_exact_node_and_marker(self):
        plan={'run':'lvms-full-20261116-policy1','nodes':[{},self.node]}
        row={'hostname':'master-1','disk_serial':'gobase-master-1-root','disk_bytes':120*1024**3,'ip':self.node['ip']}
        receipt={'run':plan['run'],'first_mutation_sha256':'marker','outputs':[row]}
        self.assertEqual(validate_media(plan,1,receipt,'marker'),row)
        for mutate in [lambda r:r.update(first_mutation_sha256='other'),lambda r:r['outputs'][0].update(ip='other'),lambda r:r['outputs'][0].update(disk_serial='old'),lambda r:r['outputs'].append(copy.deepcopy(row))]:
            changed=copy.deepcopy(receipt);mutate(changed)
            with self.assertRaises(ValueError):validate_media(plan,1,changed,'marker')
if __name__=='__main__':unittest.main()
