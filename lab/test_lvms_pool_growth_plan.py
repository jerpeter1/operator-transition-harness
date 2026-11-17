import copy
import json
from pathlib import Path
import unittest
import lvms_pool_growth_plan as subject


class GrowthPlanTests(unittest.TestCase):
    def setUp(self):
        private = Path(__file__).resolve().parents[3]/'lab/private/lvms-full-20261116-policy1'
        self.stop=json.loads((private/'case-window-07/cloud-stopped.json').read_bytes())
        self.capacity=json.loads((private/'case-window-07/stopped-pool-capacity.json').read_bytes())
        self.instance={'InstanceId':subject.INSTANCE,'InstanceType':'r7i.2xlarge','State':{'Name':'stopped'},
                       'BlockDeviceMappings':[{'Ebs':{'VolumeId':v}} for v in subject.VOLUMES]}
        self.volume={'VolumeId':subject.VOLUME,'Size':200,'VolumeType':'gp3','Iops':3000,'Throughput':125,
                     'Encrypted':True,'Attachments':[{'InstanceId':subject.INSTANCE,'State':'attached'}]}

    def plan(self):return subject.build_plan(self.instance,self.volume,self.stop,self.capacity)

    def test_exact_bounded_proposal(self):
        v=self.plan();self.assertEqual(v['target_size_gib'],240);self.assertEqual(v['estimated_extra_storage_usd_per_month'],3.2)
        self.assertEqual(v['cloud_command_after_approval'][-4:],['--volume-id',subject.VOLUME,'--size','240'])
        self.assertEqual(v['filesystem_uuid'],subject.FS_UUID);json.dumps(v)

    def test_running_host_or_missing_disk_refuses(self):
        for field in ('running','missing'):
            original=copy.deepcopy(self.instance)
            if field=='running':self.instance['State']['Name']='running'
            else:self.instance['BlockDeviceMappings'].pop()
            with self.assertRaises(ValueError):self.plan()
            self.instance=original

    def test_wrong_geometry_identity_attachment_or_performance_refuses(self):
        for field,value in [('VolumeId','vol-other'),('Size',240),('VolumeType','gp2'),('Iops',6000),('Throughput',250),('Encrypted',False),('Attachments',[])]:
            original=copy.deepcopy(self.volume);self.volume[field]=value
            with self.assertRaises(ValueError):self.plan()
            self.volume=original

    def test_spliced_stop_or_capacity_refuses(self):
        for record,field,value in [(self.stop,'stop_result_sha256','0'*64),(self.stop,'all_six_guests_previously_verified_off',False),
                                   (self.capacity,'host_boot_id','other'),(self.capacity,'pool_root','/'),
                                   (self.capacity,'pool_available_bytes',80*1024**3)]:
            old=record[field];record[field]=value
            with self.assertRaises(ValueError):self.plan()
            record[field]=old


if __name__=='__main__':unittest.main()
