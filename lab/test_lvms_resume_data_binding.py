import copy
import unittest
import lvms_resume_data_binding as binding


class ResumeDataBindingTests(unittest.TestCase):
    def setUp(self):
        self.prior={'path':'/pool/master-2-lvms-data.qcow2','realpath':'/pool/master-2-lvms-data.qcow2','inode':141,'mode':384,'regular_file':True,'symlink':False,'device':66308}
        self.candidate=copy.deepcopy(self.prior)
        self.prestart=dict(self.prior,device=66306)
        self.current=dict(self.prestart,size=12345,mtime_ns=500)

    def test_only_device_number_translates_without_mutating_receipt(self):
        result=binding.translate_candidate(self.candidate,self.prior,self.prestart,self.current)
        self.assertEqual(result['device'],66306)
        self.assertEqual(self.candidate['device'],66308)

    def test_changed_inode_is_rejected(self):
        self.current['inode']=142
        with self.assertRaisesRegex(ValueError,'identity differs'):
            binding.translate_candidate(self.candidate,self.prior,self.prestart,self.current)

    def test_unqualified_current_device_is_rejected(self):
        self.current['device']=999
        with self.assertRaisesRegex(ValueError,'not the qualified'):
            binding.translate_candidate(self.candidate,self.prior,self.prestart,self.current)

    def test_receipt_not_bound_to_prior_device_is_rejected(self):
        self.candidate['device']=888
        with self.assertRaisesRegex(ValueError,'not the qualified'):
            binding.translate_candidate(self.candidate,self.prior,self.prestart,self.current)

    def test_symlink_is_rejected(self):
        self.current['symlink']=True
        with self.assertRaises(ValueError):
            binding.translate_candidate(self.candidate,self.prior,self.prestart,self.current)
