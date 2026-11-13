"""Finish existing SNO/GitOps setup after the uninterrupted-test budget closes.

No HTTP baseline or added-node mutation starts here. Keep original install and
its terminal result; setup must be parked before a later full test window.
"""
import datetime as dt,json,os,subprocess,sys,time
from common import HERE,save
os.umask(0o077)
window=json.loads((HERE/'window.json').read_text());deadline=dt.datetime.fromisoformat(window['deadline_utc']);limit=min(deadline-dt.timedelta(minutes=100),dt.datetime.fromisoformat('2026-11-12T17:50:00+00:00'))
assert not (HERE/'first-mutation.json').exists() and not (HERE/'http-start-receipt.json').exists()
while dt.datetime.now(dt.timezone.utc)<limit:
 x=json.loads((HERE/'latest-install.json').read_text());stamp=dt.datetime.fromisoformat(x['observed_utc'])
 if (dt.datetime.now(dt.timezone.utc)-stamp).total_seconds()>75:
  r=subprocess.run([sys.executable,str(HERE/'observe-install.py')],capture_output=True,text=True,timeout=110)
  if r.returncode:time.sleep(30);continue
  x=json.loads((HERE/'latest-install.json').read_text())
 if 'result' in x:
  result=x['result'];save('install-wait-result.json',result)
  if result['exit']!=0:raise SystemExit('Original installation wait failed; inspect exact result and platform before any next step')
  break
 if x.get('same_process') is not True or x.get('process_state')=='Z':raise SystemExit('Original installation waiter no longer live without result; inspect, do not restart')
 time.sleep(20)
else:raise SystemExit('Setup-only observation ended; original installation untouched')
print('Original installer completed; qualifying and preparing pinned GitOps without starting a timed test.',flush=True)
def step(name,args=(),timeout=1800):
 print('Running '+name,flush=True);r=subprocess.run([sys.executable,str(HERE/name),*args],timeout=timeout)
 if r.returncode:raise SystemExit('Setup step did not pass: '+name+'; inspect retained evidence before any retry')
step('capture.py',['fresh-sno','1'],330)
step('check-etcd.py',['1'],100)
save('fresh-sno-ready.json',{'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'status':'Passed','nodes':1,'etcd_voters':1,'scope':'Platform setup only; full transition not started'})
assert not (HERE/'gitops-preparation-intent.json').exists(),'Inspect original GitOps setup; do not duplicate'
save('gitops-preparation-intent.json',{'started_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'scope':'Setup only; no HTTP baseline or added-node actions in this window'})
step('install-gitops.py',timeout=1900)
step('setup-fixture.py',timeout=1900)
step('capture.py',['sno-with-gitops','1'],330)
step('check-etcd.py',['1'],100)
step('verify-fixture.py',timeout=150)
save('gitops-setup-ready.json',{'status':'Pinned fixture ready; full case not started','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'reason':'Setup completed after uninterrupted-test budget; park before additions and resume in a full window'})
print('Fresh SNO and pinned GitOps setup ready. No HTTP or added-node mutation started; park before the next window.',flush=True)
