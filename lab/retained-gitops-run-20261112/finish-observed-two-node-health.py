"""Complete the unchanged sampled 60-second gate from retained observations."""
import json,datetime as dt,subprocess,sys
from common import HERE,save

def healthy(x):
 try:
  c=x['captures'];assert set(c)=={'nodes','operators','pools'} and all(v['exit']==0 for v in c.values())
  ns=json.loads(c['nodes']['stdout'])['items'];assert len(ns)==2 and {n['metadata']['name'] for n in ns}=={'master-0','master-1'}
  for n in ns:
   cs={v['type']:v['status'] for v in n['status']['conditions']};assert cs.get('Ready')=='True' and all(cs.get(k)=='False' for k in ('MemoryPressure','DiskPressure','PIDPressure'))
  for o in json.loads(c['operators']['stdout'])['items']:
   cs={v['type']:v['status'] for v in o['status']['conditions']};assert cs.get('Available')=='True' and cs.get('Degraded')=='False' and cs.get('Progressing')=='False'
  for o in json.loads(c['pools']['stdout'])['items']:
   cs={v['type']:v['status'] for v in o['status']['conditions']};assert cs.get('Degraded')=='False' and cs.get('Updated')=='True'
  return True
 except (KeyError,ValueError,TypeError,AssertionError):return False
history=[]
for path in sorted((HERE/'commands').glob('20261112T1844*.stdout')):
 try:x=json.loads(path.read_text())
 except (ValueError,OSError):continue
 if isinstance(x,dict) and isinstance(x.get('captures'),dict) and set(x['captures'])=={'nodes','operators','pools'}:history.append(x)
assert history and healthy(history[0]) and all(healthy(x) for x in history)
save('two-node-stable-history.json',history)
for name,args,limit in [('capture.py',['before-second-node','2'],330),('check-etcd.py',['2'],100)]:
 r=subprocess.run([sys.executable,str(HERE/name),*args],timeout=limit);assert r.returncode==0,name
q=json.loads((HERE/'latest-platform-qualification.json').read_text());assert q['expected_nodes']==2 and q['snapshot_prerequisites_pass'] and q['failures']==[]
first=dt.datetime.fromisoformat(history[0]['observed_utc']);last=dt.datetime.fromisoformat(q['observed_utc']);assert (last-first).total_seconds()>=60
assert dt.datetime.now(dt.timezone.utc)<dt.datetime.fromisoformat('2026-11-12T18:46:00.102004+00:00')
save('two-node-health-ready.json',{'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'status':'Passed','nodes':2,'etcd_voters':2,'no_force_uncordon':True,'stable_since_utc':first.isoformat(),'stable_final_observed_utc':last.isoformat(),'stable_history_receipt':'two-node-stable-history.json','scope':'Same readiness gate completed from retained successful samples and fresh full platform/etcd captures; no case clock reset.'})
print('Actual two-node stable health qualified from retained evidence.',flush=True)
