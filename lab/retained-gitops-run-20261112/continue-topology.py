"""Follow actual three-node qualification into one supported topology invocation."""
import datetime as dt,json,os,subprocess,sys,time
from common import HERE,save
os.umask(0o077)
marker=json.loads((HERE/'first-mutation.json').read_text())
assert marker['run']=='gitops-full-20261112' and marker['prior_observation_interrupted'] is False
start=json.loads((HERE/'http-start-receipt.json').read_text());assert start['exit']==0
proofs=[]
for line in start['stdout'].splitlines():
 try:item=json.loads(line)
 except ValueError:continue
 if isinstance(item,dict) and 'http_process' in item:proofs.append(item['http_process'])
assert len(proofs)==1 and proofs[0]['duration_seconds']==7200
http_end=dt.datetime.fromisoformat(proofs[0]['started_utc'])+dt.timedelta(seconds=7200)
cutoff=http_end-dt.timedelta(seconds=2400)
ready=HERE/'three-node-health-ready.json'
print('Waiting for actual three-node platform and voter qualification.',flush=True)
while dt.datetime.now(dt.timezone.utc)<cutoff:
 if ready.exists():
  r=json.loads(ready.read_text());assert r['status']=='Passed' and r['nodes']==r['etcd_voters']==3 and r['no_force_uncordon'] is True
  assert dt.datetime.fromisoformat(marker['first_mutation_utc'])<=dt.datetime.fromisoformat(r['observed_utc'])<=dt.datetime.now(dt.timezone.utc)
  break
 time.sleep(10)
else:raise SystemExit('Insufficient original HTTP observation time; no topology confirmation attempted')
intent=HERE/'topology-pipeline-start.json'
with intent.open('x') as f:
 json.dump({'started_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'first_mutation_utc':marker['first_mutation_utc'],'http_end_utc':http_end.isoformat()},f);f.flush();os.fsync(f.fileno())
def step(name,args=(),limit=300):
 print('Running',name,list(args),flush=True)
 r=subprocess.run([sys.executable,str(HERE/name),*args],timeout=limit)
 if r.returncode:raise SystemExit('Step did not complete: '+name+'; inspect original intent and evidence before further action')
step('verify-fixture.py',limit=180)
r=json.loads((HERE/'resumed-fixture-qualification.json').read_text());assert r['status']=='Passed'
save('gitops-post-enrollment.json',r)
step('capture.py',['pre-topology','3'],330)
step('check-etcd.py',['3'],100)
step('qualify-routing.py',limit=240)
step('preview-topology.py',limit=240)
assert dt.datetime.now(dt.timezone.utc)<cutoff,'Original observation budget exhausted before confirmation'
step('confirm-topology.py',limit=360)
step('watch-topology.py',limit=2100)
step('capture.py',['post-topology','3'],330)
step('check-etcd.py',['3'],100)
step('verify-fixture.py',limit=180)
step('verify-topology-completion.py',limit=180)
print('Topology final verification completed; full observation and separate GitOps cases remain pending.',flush=True)
