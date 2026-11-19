import unittest
import lvms_resume_guest_map as guest_map

class ResumedGuestMapTests(unittest.TestCase):
    def guest_capture(self):
        return {'hostname': 'master-0', 'system_uuid': 'uuid0', 'boot_id': 'boot-a',
            'policy_sha256': guest_map.POLICY_SHA, 'data_by_id': '/dev/disk/by-id/virtio-lvms-master-0-data',
            'data_realpath': '/dev/vda', 'root_mount': {'source': 'composefs', 'fstype': 'overlay'},
            'sysroot_mount': {'source': '/dev/disk/by-id/virtio-os-part[/sysroot]',
                              'resolved_source': '/dev/sda4', 'maj_min': '8:4', 'fstype': 'xfs'},
            'lsblk': {'blockdevices': [
                {'path': '/dev/sda', 'type': 'disk', 'serial': 'os-serial', 'size': 120*1024**3,
                 'children': [{'path': '/dev/sda4', 'maj:min': '8:4', 'type': 'part', 'mountpoints': ['/sysroot']}]},
                {'path': '/dev/vda', 'type': 'disk', 'serial': 'lvms-master-0-data',
                 'size': 10*1024**3, 'mountpoints': []}]},
            'pvs': {'report': [{'pv': [{'pv_name': '/dev/vda', 'vg_name': 'labvg', 'pv_size': '10.00g'}]}]},
            'vgs': {'report': [{'vg': [{'vg_name': 'labvg', 'pv_count': '1', 'lv_count': '1'}]}]},
            'lvs': {'report': [{'lv': [
                {'lv_name': 'thin-pool-1', 'vg_name': 'labvg', 'segtype': 'thin-pool',
                 'pool_lv': '', 'devices': 'thin-pool-1_tdata(0)'},
                {'lv_name': 'thin-user-volume', 'vg_name': 'labvg', 'segtype': 'thin',
                 'pool_lv': 'thin-pool-1', 'devices': ''},
                {'lv_name': '[thin-pool-1_tdata]', 'vg_name': 'labvg', 'segtype': 'linear',
                 'pool_lv': '', 'devices': '/dev/vda(0)'},
                {'lv_name': '[thin-pool-1_tmeta]', 'vg_name': 'labvg', 'segtype': 'linear',
                 'pool_lv': '', 'devices': '/dev/vda(100)'},
                {'lv_name': '[lvol0_pmspare]', 'vg_name': 'labvg', 'segtype': 'linear',
                 'pool_lv': '', 'devices': '/dev/vda(200)'}]}]}}

    def test_exact_preserved_handle_is_allowed(self):
        self.assertEqual(guest_map.validate_guest_map(self.guest_capture(),{'hostname':'master-0','uuid':'uuid0'},0,['thin-user-volume'])['pv_count'],1)

    def test_unexpected_thin_volume_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'exact preserved CSI'):
            guest_map.validate_guest_map(self.guest_capture(),{'hostname':'master-0','uuid':'uuid0'},0,[])

    def test_missing_known_thin_volume_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'exact preserved CSI'):
            guest_map.validate_guest_map(self.guest_capture(),{'hostname':'master-0','uuid':'uuid0'},0,['other'])
