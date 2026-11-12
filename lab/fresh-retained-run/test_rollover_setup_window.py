import copy,datetime as dt,unittest
from rollover_setup_window import validate_receipts,RUN
class RolloverTests(unittest.TestCase):
 def setUp(self):
  self.window={'started_utc':'2026-11-12T15:45:00Z'}
  self.parked={'run':RUN,'no_addition_mutation':True,'no_http_probe':True,'all_guests_off':True,'window':self.window,'observed_utc':'2026-11-12T17:30:00Z'}
  self.final={'host_state':'stopped','forced_shutdown':False,'observed_utc':'2026-11-12T17:31:00Z'}
  self.retired={'run':RUN,'old_window_sha256':'a'*64,'guard_session_id':32951,'guard_exit_code':0,'observed_utc':'2026-11-12T17:32:00Z','parked_snapshot_sha256':'b'*64,'compute_final_sha256':'c'*64}
  self.now=dt.datetime.fromisoformat('2026-11-12T17:33:00+00:00')
 def check(self):validate_receipts(self.window,self.retired,self.parked,self.final,window_sha='a'*64,now=self.now)
 def test_clean_prebaseline_retirement(self):self.check()
 def test_started_case_or_missing_actual_guard_exit_refused(self):
  for obj,key,value in [(self.parked,'no_addition_mutation',False),(self.parked,'no_http_probe',False),(self.parked,'all_guests_off',False),(self.retired,'guard_exit_code',None),(self.retired,'guard_exit_code',False),(self.retired,'old_window_sha256','d'*64),(self.final,'forced_shutdown',True)]:
   old=obj[key];obj[key]=value
   with self.assertRaises(ValueError):self.check()
   obj[key]=old
 def test_snapshot_or_clock_from_another_window_refused(self):
  self.parked['window']={'started_utc':'2026-11-11T15:45:00Z'}
  with self.assertRaises(ValueError):self.check()
  self.parked['window']=self.window;self.retired['observed_utc']='2026-11-12T17:34:00Z'
  with self.assertRaises(ValueError):self.check()
if __name__=='__main__':unittest.main()
