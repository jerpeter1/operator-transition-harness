import copy
import datetime as dt
import unittest
from lvms_device_inventory import compose, guest_disk_layout, domain_disks
from check_lvms_devices import evaluate


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 11, 16, 19, tzinfo=dt.timezone.utc)
        stamp = self.now.isoformat();uuid = '8b78ef9d-3ed7-49b1-be1c-afad7148dcba'
        self.plan = {'nodes': [{'hostname': 'master-0', 'uuid': uuid, 'disk_path': '/pool/master-0.qcow2'}], 'pool_root': '/pool', 'pool_filesystem_uuid': 'fs1'}
        self.attachment = {'path': '/pool/master-0-lvms-data.qcow2', 'serial': 'lvms-master-0-data', 'guest_uuid': uuid}
        self.guest = {'assessment': 'Eligible snapshot', 'problems': [], 'observed_at': stamp, 'identity': {'hostname': 'master-0', 'guest_uuid': uuid, 'boot_id': 'boot1'}, 'device': {'serial': 'lvms-master-0-data', 'by_id_path': '/dev/disk/by-id/virtio-lvms-master-0-data', 'resolved_path': '/dev/vdb', 'whole_disk': True, 'read_only': False, 'size_bytes': 10 * 1024**3, 'mountpoints': [None], 'signatures': [], 'holders': [], 'partitions': []}}
        self.host = {'observed_at': stamp, 'guest_uuid': uuid, 'guest_boot_id': 'boot1', 'bound_volume_id': 'vol1', 'candidate': {'path': self.attachment['path'], 'realpath': self.attachment['path'], 'filesystem_uuid': 'fs1', 'pool_mountpoint': '/pool', 'volume_id': 'vol1', 'format': 'qcow2', 'virtual_size': 10 * 1024**3, 'backing_filename': None, 'regular_file': True, 'inode': 200, 'device': 8}, 'candidate_stat_before': {'inode': 200, 'device': 8}, 'candidate_stat_after': {'inode': 200, 'device': 8}, 'other_guests_off': True, 'all_domains_captured': True, 'candidate_attachments': [{'view': v, 'guest_uuid': uuid, 'serial': 'lvms-master-0-data', 'target': 'vdb', 'read_only': False, 'path': self.attachment['path'], 'inode': 200, 'device': 8} for v in ['live', 'inactive']], 'protected_backings': [{'backing_id': 'file:fs1:8:100', 'path': '/pool/master-0.qcow2', 'inode': 100, 'device': 8}], 'protected_guest_device_ids': ['/dev/vda', '/dev/vda4', uuid + ':serial:os-root'], 'guest_all_disk_paths': ['/dev/vda', '/dev/vdb'], 'guest_root_disk_paths': ['/dev/vda']}

    def bound(self):
        return compose(self.plan, 0, self.attachment, self.guest, self.host, self.now)

    def refuse_changes(self, mutations):
        for mutate in mutations:
            old = copy.deepcopy(self.host)
            with self.subTest(mutate=mutate):
                mutate(self.host)
                with self.assertRaises(ValueError):self.bound()
            self.host = old

    def test_independent_binding_qualifies_and_protects_os(self):
        result = self.bound()
        self.assertEqual(evaluate(result, self.now, 300, 'sno')['assessment'], 'Eligible snapshot')
        self.assertEqual(result['nodes'][0]['devices'][0]['backing_id'], 'file:fs1:8:200')
        self.assertIn('file:fs1:8:100', result['protected_backing_ids'])

    def test_shared_backing_and_root_alias_refused(self):
        self.refuse_changes([lambda h: h['protected_backings'].append({'backing_id': 'alias', 'path': '/old/alias', 'inode': 200, 'device': 8}), lambda h: h['candidate_attachments'].append(copy.deepcopy(h['candidate_attachments'][0])), lambda h: h.update(guest_root_disk_paths=['/dev/vdb'])])

    def test_replaced_file_wrong_volume_and_missing_protection_refused(self):
        self.refuse_changes([lambda h: h['candidate_stat_after'].update(inode=201), lambda h: h['candidate'].update(volume_id='old-volume'), lambda h: h.update(protected_backings=[]), lambda h: h['candidate'].update(backing_filename='/old/os.qcow2'), lambda h: h.update(protected_guest_device_ids=[])])

    def test_stale_capture_and_guest_reboot_refused(self):
        self.refuse_changes([lambda h: h.update(observed_at=(self.now-dt.timedelta(seconds=301)).isoformat()), lambda h: h.update(guest_boot_id='other')])

    def test_guest_blankness_failure_and_ownership_mismatch_refused(self):
        self.guest['assessment'] = 'Blocked'
        with self.assertRaises(ValueError):self.bound()
        self.guest['assessment'] = 'Eligible snapshot';self.attachment['path'] = '/old/data.qcow2'
        with self.assertRaises(ValueError):self.bound()

    def test_offsets_use_actual_earliest_time_and_bad_index_refuses(self):
        self.guest['observed_at'] = '2026-11-16T14:59:00-04:00'
        self.assertEqual(self.bound()['captured_at'], '2026-11-16T18:59:00+00:00')
        for index in [-1, 3, True]:
            with self.assertRaises(ValueError):compose(self.plan, index, self.attachment, self.guest, self.host, self.now)


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.blocks = [{'type': 'disk', 'path': '/dev/vda', 'children': [
            {'type': 'part', 'path': '/dev/vda3', 'mountpoints': ['/boot']},
            {'type': 'part', 'path': '/dev/vda4', 'mountpoints': ['/sysroot']} ]},
            {'type': 'disk', 'path': '/dev/vdb'}, {'type': 'rom', 'path': '/dev/sr0'}]

    def test_rom_allowed_and_actual_root_binds(self):
        disks, roots = guest_disk_layout(self.blocks, '/dev/vda', '/dev/vdb', '/dev/vda4')
        self.assertEqual(len(disks), 2)
        self.assertEqual(len(roots), 3)

    def test_composefs_root_binds_only_through_actual_xfs_sysroot(self):
        guest_disk_layout(self.blocks, '/dev/vda', '/dev/vdb', 'composefs', 'overlay', '/dev/vda4', 'xfs')
        for source, fstype in [('/dev/vdb', 'xfs'), ('/dev/vda4', 'overlay')]:
            with self.assertRaises(ValueError):guest_disk_layout(self.blocks, '/dev/vda', '/dev/vdb', 'composefs', 'overlay', source, fstype)

    def test_third_disk_boot_only_or_wrong_root_source_refused(self):
        original = copy.deepcopy(self.blocks)
        self.blocks.append({'type': 'disk', 'path': '/dev/vdc'})
        with self.assertRaises(ValueError):guest_disk_layout(self.blocks, '/dev/vda', '/dev/vdb', '/dev/vda4')
        self.blocks = original
        self.blocks[0]['children'][1]['mountpoints'] = []
        with self.assertRaises(ValueError):guest_disk_layout(self.blocks, '/dev/vda', '/dev/vdb', '/dev/vda4')
        self.blocks[0]['children'][1]['mountpoints'] = ['/sysroot']
        with self.assertRaises(ValueError):guest_disk_layout(self.blocks, '/dev/vda', '/dev/vdb', '/dev/vdb')


class DomainTests(unittest.TestCase):
    def test_file_and_file_backed_volume_resolve_and_cdrom_is_excluded(self):
        xml='<domain><uuid>guest</uuid><devices><disk type="file" device="disk"><source file="/pool/root.qcow2"/><target dev="vda"/></disk><disk type="volume" device="disk"><source pool="oldpool" volume="old.qcow2"/><target dev="sda"/><readonly/></disk><disk type="file" device="cdrom"/></devices></domain>'
        calls=[]
        def resolve(pool,volume):
            calls.append((pool,volume));return '/retained/old.qcow2'
        result=domain_disks(xml,'inactive',resolve)
        self.assertEqual(calls,[('oldpool','old.qcow2')])
        self.assertEqual([v['path'] for v in result],['/pool/root.qcow2','/retained/old.qcow2'])
        self.assertTrue(result[1]['read_only'])

    def test_unsupported_block_backend_and_bad_resolved_path_refuse(self):
        for kind,source in [('block','dev="/dev/sda"'),('volume','pool="p" volume="v"')]:
            xml=f'<domain><uuid>guest</uuid><devices><disk type="{kind}" device="disk"><source {source}/><target dev="sda"/></disk></devices></domain>'
            with self.assertRaises(ValueError):domain_disks(xml,'inactive',lambda p,v:'relative/path')



class AdditionActivityTests(unittest.TestCase):
    def setUp(self):
        self.plan = {'run':'lvms-full-20261116-policy1','pool_root':'/pool','nodes':[
            {'name':'gobase_master_'+str(i),'hostname':'master-'+str(i),'uuid':'uuid-'+str(i),'disk_path':'/pool/master-'+str(i)+'.qcow2'} for i in range(3)]}
        self.host = {'domain_states':{n['name']:('running' if i<2 else 'shut off') for i,n in enumerate(self.plan['nodes'])},
                     'registered_nodes':[], 'protected_backings':[]}
        self.host['domain_states'].update({'ostest_master_'+str(i):'shut off' for i in range(3)})
        for i,n in enumerate(self.plan['nodes'][:2]):
            labels = {'operator-lab/lvms-data-admitted':self.plan['run']} if i==0 else {}
            self.host['registered_nodes'].append({'metadata':{'name':n['hostname'],'uid':'uid-'+str(i),'labels':labels},
                'status':{'nodeInfo':{'systemUUID':n['uuid']},'conditions':[{'type':'Ready','status':'True'}]}})
            self.host['protected_backings'].append({'path':n['disk_path']})
        self.host['protected_backings'].append({'path':'/pool/master-0-lvms-data.qcow2'})
    def check(self):
        from lvms_device_inventory import validate_addition_activity
        validate_addition_activity(self.plan,1,self.host)
    def test_running_admitted_prefix_is_accepted(self):
        self.check()
    def test_future_or_old_running_or_missing_prefix_refused(self):
        for key,state in [('gobase_master_2','running'),('ostest_master_0','running'),('gobase_master_0','shut off')]:
            original=copy.deepcopy(self.host)
            self.host['domain_states'][key]=state
            with self.assertRaises(ValueError):self.check()
            self.host=original
    def test_admitted_data_and_node_identity_must_remain_protected(self):
        mutations=[lambda h:h['protected_backings'].pop(),
                   lambda h:h['registered_nodes'][0]['metadata']['labels'].clear(),
                   lambda h:h['registered_nodes'][1]['metadata']['labels'].update({'operator-lab/lvms-data-admitted':self.plan['run']}),
                   lambda h:h['registered_nodes'][0]['status']['nodeInfo'].update(systemUUID='other'),
                   lambda h:h['registered_nodes'][0]['status']['conditions'][0].update(status='False')]
        for mutate in mutations:
            original=copy.deepcopy(self.host);mutate(self.host)
            with self.assertRaises(ValueError):self.check()
            self.host=original

if __name__ == '__main__':unittest.main()
