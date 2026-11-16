import copy
import datetime as dt
from pathlib import Path
import tempfile
import unittest
from lvms_primary_observation import contract_for, validate_launch

class LaunchGates(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)
        self.now = dt.datetime.now(dt.timezone.utc)
        self.plan = {'run': 'lvms-full-20261116-policy1'}
        self.receipt = {'qualification_pass': True, 'run': self.plan['run'], 'observed_utc': self.now.isoformat()}
        self.timer = {'remaining_seconds': 12000}
    def gate(self, **overrides):
        values = dict(base=self.base, plan=self.plan, receipt=self.receipt, timer=self.timer, now=self.now)
        values.update(overrides)
        return validate_launch(**values)
    def test_window_and_qualification(self):
        self.assertTrue(self.gate())
        for seconds in (11999, 10800, 0):
            with self.assertRaises(ValueError): self.gate(timer={'remaining_seconds': seconds})
        for age in (-1, 301):
            receipt = dict(self.receipt, observed_utc=(self.now-dt.timedelta(seconds=age)).isoformat())
            with self.assertRaises(ValueError): self.gate(receipt=receipt)
        for change in ({'run':'other'}, {'qualification_pass':False}):
            with self.assertRaises(ValueError): self.gate(receipt=dict(self.receipt, **change))
    def test_any_existing_main_action_blocks_replay(self):
        for name in ('first-mutation.json', 'primary-observation-launch-intent.json', 'primary-observation.jsonl', 'primary-observation-contract.json'):
            path = self.base / name
            path.write_text('{}')
            with self.assertRaises(ValueError): self.gate()
            path.unlink()
            path.symlink_to(self.base / 'missing')
            with self.assertRaises(ValueError): self.gate()
            path.unlink()
    def test_fixed_clock_and_both_source_hashes(self):
        for name in ('lvms_io_observer.py','lvms_data_probe.py'): (self.base/name).write_text(name)
        contract = contract_for(self.plan['run'], self.base)
        self.assertEqual([contract[k] for k in ('duration_seconds','interval_seconds','timeout_seconds','max_in_flight','sequence_offset')], [10800,1,5,6,0])
        original = copy.deepcopy(contract)
        (self.base/'lvms_data_probe.py').write_text('changed')
        self.assertNotEqual(contract_for(self.plan['run'],self.base), original)



class ArchiveBoundaryTests(unittest.TestCase):
    def test_baseline_prefix_is_passed_to_independent_reader(self):
        from unittest.mock import patch
        from lvms_primary_observation import archive
        import json
        pod={'metadata':{'name':'reader','uid':'uid','labels':{'app':'lvms-reader','operator-lab/run':'run'}},
             'spec':{'nodeName':'master-0','containers':[{'name':'reader','volumeMounts':[{'name':'data','mountPath':'/data','readOnly':True}]}]},'status':{'phase':'Running'}}
        for boundary in (None,600):
            with tempfile.TemporaryDirectory() as directory:
                calls=[]
                def capture(args,timeout=90):
                    calls.append(args)
                    value=int(args[args.index('--through-sequence')+1]) if '--through-sequence' in args else None
                    return json.dumps({'through_sequence':value})+'\n'
                with patch('lvms_primary_observation.park.json_command',side_effect=[{'items':[pod]},{'readonly':True,'uid':1001}]),patch('lvms_primary_observation.park.command',side_effect=capture):
                    raw=archive(Path(directory),{'run':'run'},Path(directory)/'archive.jsonl',boundary)
                self.assertEqual(json.loads(raw)['through_sequence'],boundary)
                self.assertIn('/probe/lvms_record_archive.py',calls[0])

if __name__ == '__main__': unittest.main()
