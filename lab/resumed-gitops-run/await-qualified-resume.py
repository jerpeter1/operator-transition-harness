import time,json,datetime as dt,subprocess,sys
from common import api,save,HERE
end=time.monotonic()+1200;stable=None
while time.monotonic()<end:
 x=api({'nodes':['get','nodes','-o','json'],'operators':['get','co','-o','json'],'pools':['get','mcp','-o','json']});save('resume-stability-latest.json',x);fail=[]
 for k,v in x['captures'].items():
  if v['exit']!=0:fail.append(k+' read incomplete')
 if not fail:
  ns=json.loads(x['captures']['nodes']['stdout'])['items']
  if len(ns)!=1 or ns[0]['metadata']['name']!='master-0':fail.append('Unexpected node membership')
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
else:raise SystemExit('Startup qualification not stable within20minutes; no repairs applied')
for name,args,limit in [('capture.py',['resumed-qualified','1'],330),('check-etcd.py',['1'],100),('start-http.py',[],120),('await-http-baseline.py',[],950),('capture.py',['before-resumed-enrollment','1'],330)]:
 print('Running',name,args,flush=True)
 r=subprocess.run([sys.executable,str(HERE/name),*args],timeout=limit)
 if r.returncode:raise SystemExit(r.returncode)
save('resume-baseline-ready.json',{'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'fresh600accepted':True,'new_added_guest_still_off':True})
print('Current SNO and600-sample baseline qualified; ready for resumed enrollment',flush=True)
