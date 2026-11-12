"""Prepare pinned GitOps after verified SNO completion; never add a node."""
import datetime as dt,json,os,subprocess,sys,time
from common import HERE,save
os.umask(0o077)
window=json.loads((HERE/'window.json').read_text());parking=dt.datetime.fromisoformat(window['parking_start_utc'])
while dt.datetime.now(dt.timezone.utc)<parking-dt.timedelta(seconds=8100):
 ready=HERE/'fresh-sno-ready.json'
 if ready.exists():
  result=json.loads(ready.read_text());assert result['status']=='Passed' and result['nodes']==result['etcd_voters']==1
  break
 time.sleep(15)
else:raise SystemExit('No qualified SNO within setup budget; no operator or node-addition action started')
assert not (HERE/'gitops-preparation-intent.json').exists(),'Observe original operator setup; no duplicate installer'
save('gitops-preparation-intent.json',{'started_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'scope':'Pinned GitOps/application setup and optional first baseline; no added-node mutations'})
def step(name,args=(),timeout=1800):
 print('Running '+name,flush=True)
 result=subprocess.run([sys.executable,str(HERE/name),*args],timeout=timeout)
 if result.returncode:raise SystemExit('Step did not complete: '+name+'; inspect original receipts before any retry')
step('install-gitops.py',timeout=1900)
step('setup-fixture.py',timeout=1900)
step('capture.py',['sno-with-gitops','1'],330)
step('check-etcd.py',['1'],100)
step('verify-fixture.py',timeout=150)
# Reserve first600 + fresh gate recaptures + complete7200 observation beforeparking.
if (parking-dt.datetime.now(dt.timezone.utc)).total_seconds()<=8100:
 save('gitops-setup-ready.json',{'status':'Pinned fixture ready; full case not started','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'reason':'Insufficient uninterrupted baseline/full-case budget in preserved window'})
 raise SystemExit('Pinned fixture prepared; no HTTP baseline or added-node mutation started due remaining budget')
assert not (HERE/'http-start-receipt.json').exists(),'Retain original observer; do not reset baseline'
step('start-http.py',timeout=120)
step('await-http-baseline.py',timeout=1000)
save('gitops-setup-ready.json',{'status':'First600 accepted; added-node mutations not started','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'scope':'Refresh platform/etcd/fixture and review immutable first-mutation gates before proceeding'})
print('Pinned GitOps fixture and first600 baseline ready; no added-node action performed.',flush=True)
