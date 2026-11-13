"""Read-only continuation after original wait failure; unchanged health gates."""
import time,json,datetime as dt,subprocess,sys
from common import api,save,HERE
end=time.monotonic()+max(0,(dt.datetime.fromisoformat('2026-11-12T18:43:00+00:00')-dt.datetime.now(dt.timezone.utc)).total_seconds());stable=None
assert (HERE/'two-node-first-wait-result.json').exists(), 'Original wait must be terminal and recorded first'
assert json.loads((HERE/'two-node-first-wait-result.json').read_text())['exit_code'] != 0
while time.monotonic()<end:
 x=api({'nodes':['get','nodes','-o','json'],'operators':['get','co','-o','json'],'pools':['get','mcp','-o','json']});save('two-node-stability-latest.json',x);fail=[]
 for k,v in x['captures'].items():
  if v['exit']!=0:fail.append(k+' read incomplete')
 if not fail:
  ns=json.loads(x['captures']['nodes']['stdout'])['items']
  if len(ns)!=2 or {n['metadata']['name'] for n in ns}!={'master-0','master-1'}:fail.append('Unexpected node membership')
  for n in ns:
   cs={c['type']:c['status'] for c in n['status']['conditions']}
   if cs.get('Ready')!='True' or any(cs.get(k)!='False' for k in ['MemoryPressure','DiskPressure','PIDPressure']):fail.append('Node readiness/pressure')
  for o in json.loads(x['captures']['operators']['stdout'])['items']:
   cs={c['type']:c['status'] for c in o.get('status',{}).get('conditions',[])}
   if cs.get('Available')!='True' or cs.get('Degraded')!='False' or cs.get('Progressing')!='False':fail.append('Operator '+o['metadata']['name'])
  for m in json.loads(x['captures']['pools']['stdout'])['items']:
   cs={c['type']:c['status'] for c in m.get('status',{}).get('conditions',[])}
   if cs.get('Degraded')!='False' or cs.get('Updated')!='True':fail.append('Pool '+m['metadata']['name'])
 print(dt.datetime.now(dt.timezone.utc).isoformat(),'startup outstanding',fail,flush=True)
 if not fail:
  if stable is None:stable=time.monotonic()
  if time.monotonic()-stable>=60:break
 else:stable=None
 time.sleep(30)
else:raise SystemExit('Extended read-only qualification did not settle by fixed18:43UTC; no repairs applied')
for name,args,limit in [('capture.py',['before-second-node','2'],330),('check-etcd.py',['2'],100)]:
 print('Running',name,args,flush=True)
 r=subprocess.run([sys.executable,str(HERE/name),*args],timeout=limit)
 if r.returncode:raise SystemExit(r.returncode)
save('two-node-health-ready.json',{'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'status':'Passed','nodes':2,'etcd_voters':2,'no_force_uncordon':True})
print('Two-node platform and exact etcd voter health qualified',flush=True)
