"""Add the third control plane only after exact two-node health is proven."""
import datetime as dt,json,os,subprocess,sys,time
from common import HERE
os.umask(0o077)
marker=json.loads((HERE/'first-mutation.json').read_text());start=json.loads((HERE/'http-start-receipt.json').read_text());assert start['exit']==0
proof=None
for line in start['stdout'].splitlines():
 try:item=json.loads(line)
 except ValueError:continue
 if isinstance(item,dict) and 'http_process' in item:proof=item['http_process']
assert proof and proof['duration_seconds']==7200
cutoff=dt.datetime.fromisoformat(proof['started_utc'])+dt.timedelta(seconds=3600)
ready=HERE/'two-node-health-ready.json'
print('Waiting for actual exact two-node platform and voter qualification.',flush=True)
while dt.datetime.now(dt.timezone.utc)<cutoff:
 if ready.exists():
  r=json.loads(ready.read_text());assert r['status']=='Passed' and r['nodes']==r['etcd_voters']==2 and r['no_force_uncordon'] is True
  assert dt.datetime.fromisoformat(r['observed_utc'])>=dt.datetime.fromisoformat(marker['first_mutation_utc']);break
 time.sleep(10)
else:raise SystemExit('Insufficient original HTTP time for a safe third-node boot; no new boot attempted')
for name,args,limit in [('boot-added.py',['--index','2'],700),('enroll-added.py',['--index','2'],1800),('await-three-node-health.py',[],1500)]:
 print('Running '+name,flush=True);r=subprocess.run([sys.executable,str(HERE/name),*args],timeout=limit)
 if r.returncode:raise SystemExit('Step did not complete: '+name+'; inspect actual process/intents without resetting clocks')
print('Exact three-node platform and native enrollment qualified; topology confirmation remains separately gated.',flush=True)
