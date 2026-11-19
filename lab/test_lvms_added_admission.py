import copy
import unittest
from lvms_added_admission import validate_cluster,recheck_host_map
from render_lvms_fixture import render

class AdmissionScopeTests(unittest.TestCase):
    def setUp(self):
        self.plan={'run':'lvms-full-20261116-policy1','nodes':[{'hostname':'master-'+str(i)} for i in range(3)]}
        self.cluster=render(self.plan['run'],[n['hostname'] for n in self.plan['nodes']],
            ['/dev/disk/by-id/virtio-lvms-master-'+str(i)+'-data' for i in range(3)],600,'source')['items'][1]
        self.cluster['metadata']['uid']='61321bd3-0fb3-430b-acb6-f814f5be8189'
    def test_original_admission_and_disk_scope(self):
        validate_cluster(self.plan,self.cluster)
        self.cluster['spec']['storage']['deviceClasses'][0]['thinPoolConfig']['chunkSizeCalculationPolicy']='Static'
        validate_cluster(self.plan,self.cluster)
    def test_changed_singleton_selector_wipe_and_paths_refused(self):
        mutations=[lambda c:c['metadata'].update(uid='other'),
                   lambda c:c['spec']['storage']['deviceClasses'].append({}),
                   lambda c:c['spec']['storage']['deviceClasses'][0]['nodeSelector']['nodeSelectorTerms'][0]['matchExpressions'].pop(),
                   lambda c:c['spec']['storage']['deviceClasses'][0]['deviceSelector'].update(forceWipeDevicesAndDestroyAllData=True),
                   lambda c:c['spec']['storage']['deviceClasses'][0]['deviceSelector'].update(paths=['/dev/sda']),
                   lambda c:c['spec']['storage']['deviceClasses'][0]['deviceSelector']['optionalPaths'].append('/dev/disk/by-id/protected'),
                   lambda c:c['spec']['storage']['deviceClasses'][0]['thinPoolConfig'].update(sizePercent=99)]
        for mutate in mutations:
            changed=copy.deepcopy(self.cluster);mutate(changed)
            with self.assertRaises(ValueError):validate_cluster(self.plan,changed)

    def test_api_omitted_false_default_only(self):
        device_class=self.cluster['spec']['storage']['deviceClasses'][0]
        device_class.pop('default')
        validate_cluster(self.plan,self.cluster)
        for value in (True, None, 0, 'false'):
            device_class['default']=value
            with self.assertRaises(ValueError):validate_cluster(self.plan,self.cluster)


    def test_host_map_recheck_refuses_replaced_backing_and_changed_xml(self):
        from unittest.mock import patch
        node={'name':'gobase_master_1','uuid':'uuid','disk_path':'/pool/master-1.qcow2'}
        candidate={'path':'/pool/data.qcow2','realpath':'/pool/data.qcow2','inode':20,'device':8}
        meta=dict(candidate,regular_file=True,symlink=False)
        xml='<domain><uuid>uuid</uuid><devices><disk device="disk"><source file="/pool/master-1.qcow2"/></disk><disk device="disk"><source file="/pool/data.qcow2"/><serial>data-serial</serial></disk></devices></domain>'
        with patch('lvms_added_admission.park.stat_paths',return_value=[meta]),patch('lvms_added_admission.park.command',return_value=xml):
            recheck_host_map(node,candidate,'data-serial')
        for metadata,text in [(dict(meta,inode=21),xml),(meta,xml.replace('/pool/data.qcow2','/protected/other.qcow2')),(meta,xml.replace('data-serial','other'))]:
            with patch('lvms_added_admission.park.stat_paths',return_value=[metadata]),patch('lvms_added_admission.park.command',return_value=text):
                with self.assertRaises(ValueError):recheck_host_map(node,candidate,'data-serial')
if __name__=='__main__':unittest.main()
