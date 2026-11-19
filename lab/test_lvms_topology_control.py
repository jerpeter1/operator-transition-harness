import copy
import unittest
from lvms_topology_control import validate_preview,validate_native_eligibility,validate_class_devices,validate_requested_state

class NativePreviewTests(unittest.TestCase):
    def setUp(self):
        self.infra={'metadata':{'generation':4},'spec':{},'status':{'topologyTransitionStatus':{'conditions':[{'type':'TopologyTransitionsEvaluated','status':'True','observedGeneration':4}]}}}
    def test_native_preview_must_succeed_without_desired_state_mutation(self):
        validate_preview(self.infra,copy.deepcopy(self.infra),0)
        for mutate,exit_code in [(lambda v:None,1),(lambda v:v['spec'].update(controlPlaneTopology='HighlyAvailable'),0),(lambda v:v['metadata'].update(generation=5),0)]:
            changed=copy.deepcopy(self.infra);mutate(changed)
            with self.assertRaises(ValueError):validate_preview(self.infra,changed,exit_code)
    def test_native_eligibility_must_observe_current_generation(self):
        validate_native_eligibility(self.infra)
        for mutate in [lambda v:v['status']['topologyTransitionStatus']['conditions'].clear(),lambda v:v['status']['topologyTransitionStatus']['conditions'][0].update(status='False'),lambda v:v['metadata'].update(generation=5)]:
            changed=copy.deepcopy(self.infra);mutate(changed)
            with self.assertRaises(ValueError):validate_native_eligibility(changed)


    def test_ready_device_names_must_match_admitted_paths(self):
        expected={'master-0':'/dev/vda','master-1':'/dev/vda','master-2':'/dev/vda'}
        rows=[{'node':name,'status':'Ready','devices':[path]} for name,path in expected.items()]
        validate_class_devices(rows,expected)
        changed=copy.deepcopy(rows);changed[1]['devices']=['/dev/sda']
        with self.assertRaises(ValueError):validate_class_devices(changed,expected)
        with self.assertRaises(ValueError):validate_class_devices(rows+[rows[0]],expected)
    def test_accepted_command_must_be_followed_by_observed_desired_state(self):
        before={'metadata':{'generation':4},'spec':{}}
        after={'metadata':{'generation':5},'spec':{'controlPlaneTopology':'HighlyAvailable','infrastructureTopology':'HighlyAvailable'}}
        validate_requested_state(before,after)
        for mutate in [lambda v:v['metadata'].update(generation=4),lambda v:v['spec'].update(infrastructureTopology='SingleReplica')]:
            changed=copy.deepcopy(after);mutate(changed)
            with self.assertRaises(ValueError):validate_requested_state(before,changed)
if __name__=='__main__':unittest.main()
