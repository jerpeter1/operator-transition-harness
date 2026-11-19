import copy
import unittest
from unittest.mock import patch
import lvms_negative_case_window03_v3 as case

class FrozenProvisioningComparisonTests(unittest.TestCase):
    def fixture(self):
        return {'assessment':'Observed','nodes':{name:{'data_verification':{'verified_at':'2026-11-17T02:41:59+00:00','acknowledged_records':30,'bad_records':0}} for name in ('master-1','master-2')}}

    def test_only_fresh_verifier_clock_is_ignored(self):
        stored=self.fixture();fresh=copy.deepcopy(stored)
        fresh['nodes']['master-1']['data_verification']['verified_at']='2026-11-17T02:44:27+00:00'
        self.assertEqual(case.stable_provisioning_assessment(stored),case.stable_provisioning_assessment(fresh))
        self.assertIn('verified_at',stored['nodes']['master-1']['data_verification'])

    def test_changed_data_verdict_remains_different(self):
        stored=self.fixture();fresh=copy.deepcopy(stored);fresh['nodes']['master-1']['data_verification']['bad_records']=1
        self.assertNotEqual(case.stable_provisioning_assessment(stored),case.stable_provisioning_assessment(fresh))

    def test_missing_or_naive_verifier_clock_is_rejected(self):
        for value in (None,'2026-11-17T02:41:59'):
            result=self.fixture();result['nodes']['master-1']['data_verification']['verified_at']=value
            with self.assertRaises(ValueError):case.stable_provisioning_assessment(result)

    def test_start_intent_preserves_revalidated_original_audit_binding(self):
        gates={'primary_archive':{},'platform':{'receipt_sha256':'platform'},'lvms02':{'assessment_sha256':'two','capture_sha256':{}},'original':{'identity':{}},'lvms01_audit':{'assessment_sha256':'frozen-one','auditor_source_dir':'case-post-v5'}}
        with patch.object(case,'source_hashes',return_value={}), patch.object(case.fixture,'render',return_value=[]), patch.object(case,'file_hash',return_value='sha'), patch.object(case.added,'identity_binding',return_value={}):
            result=case.start_intent(__import__('pathlib').Path('/tmp'),{'run':'run'},2,'archive','platform',{'metadata':{'uid':'cluster'},'spec':{}},{'metadata':{'name':'master-2','uid':'node'}},{},{'guest_uuid':'uuid','boot_id':'boot'},gates,{})
        self.assertEqual(result['lvms01_audit_binding'],gates['lvms01_audit'])
