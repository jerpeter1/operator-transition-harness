import importlib.util
from pathlib import Path
import sys,unittest
LAB=Path(__file__).parent;sys.path[:0]=[str(LAB),str(LAB/'lvms-policy-run-20261116')]
spec=importlib.util.spec_from_file_location('park03v3',LAB/'lvms-policy-run-20261116/park-final-ha-window03-v3.py');park=importlib.util.module_from_spec(spec);spec.loader.exec_module(park)
class ActualTimerRecordTests(unittest.TestCase):
 def fixture(self):
  timer={'active':True,'unit_sha256':'unit','on_boot_interval_us':14400000000,'target_service':'lab-autostop.service'}
  pre={k:v for k,v in timer.items() if k!='active'}
  return timer,{'prior_stop_result':{'auto_stop_timer':dict(timer)},'prestart':{'timer_definition':pre}}
 def test_definition_only_prestart_record_binds_live_active_timer(self):
  timer,binding=self.fixture();self.assertTrue(park.validate_native_timer(timer,binding))
 def test_live_inactive_timer_is_rejected(self):
  timer,binding=self.fixture();timer['active']=False
  with self.assertRaises(ValueError):park.validate_native_timer(timer,binding)
 def test_changed_prestart_definition_is_rejected(self):
  timer,binding=self.fixture();binding['prestart']['timer_definition']['unit_sha256']='changed'
  with self.assertRaises(ValueError):park.validate_native_timer(timer,binding)
