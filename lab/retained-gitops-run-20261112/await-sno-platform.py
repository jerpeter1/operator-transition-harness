"""Wait for the installed SNO's remaining rollout, then qualify once."""
import datetime as dt,json,subprocess,sys,time,os
from common import HERE,api,save
os.umask(0o077)
r=json.loads((HERE/'install-wait-result.json').read_text());assert r['exit']==0
assert not (HERE/'first-mutation.json').exists()
end=time.monotonic()+1200;stable=None;last=None
while time.monotonic()<end:
 x=api({'operators':['get','co','-o','json']});save('sno-settling-latest.json',x);row=x['captures']['operators'];pending=[]
 if row['exit']:pending=['Operator read incomplete']
 else:
  for obj in json.loads(row['stdout'])['items']:
   c={v['type']:v['status'] for v in obj.get('status',{}).get('conditions',[])}
   for key,value in [('Available','True'),('Progressing','False'),('Degraded','False')]:
    if c.get(key)!=value:pending.append(obj['metadata']['name']+':'+key)
 now=time.monotonic()
 if pending:stable=None
 elif stable is None:stable=now
 state=tuple(sorted(pending))
 if state!=last:print({'observed_utc':x['observed_utc'],'pending':list(state)},flush=True);last=state
 if not pending and now-stable>=60:break
 time.sleep(20)
else:raise SystemExit('Platform rollout did not settle within20minutes; no repairs or restart applied')
for name,args,timeout in [('capture.py',['fresh-sno-qualified','1'],330),('check-etcd.py',['1'],100)]:
 p=subprocess.run([sys.executable,str(HERE/name),*args],timeout=timeout)
 if p.returncode:raise SystemExit('Platform qualification failed: '+name+'; inspect exact retained result')
save('fresh-sno-ready.json',{'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'status':'Passed','nodes':1,'etcd_voters':1,'scope':'Verified installed SNO platform; no transition or HTTP baseline started'})
print('Fresh SNO and exact single-voter health qualified.',flush=True)
