"""Complete pinned GitOps setup after installed SNO qualification; no case start."""
import datetime as dt,json,os,subprocess,sys
from common import HERE,save
os.umask(0o077)
assert json.loads((HERE/'install-wait-result.json').read_text())['exit']==0
q=json.loads((HERE/'fresh-sno-ready.json').read_text());assert q['status']=='Passed' and q['nodes']==q['etcd_voters']==1
assert not (HERE/'first-mutation.json').exists() and not (HERE/'http-start-receipt.json').exists()
intent=HERE/'gitops-preparation-intent.json';fd=os.open(intent,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:json.dump({'started_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'scope':'Pinned GitOps/application setup only; full transition not started'},f);f.flush();os.fsync(f.fileno())
for name,args,timeout in [('install-gitops.py',[],1900),('setup-fixture.py',[],1900),('capture.py',['sno-with-gitops','1'],330),('check-etcd.py',['1'],100),('verify-fixture.py',[],150)]:
 print('Running '+name,flush=True);r=subprocess.run([sys.executable,str(HERE/name),*args],timeout=timeout)
 if r.returncode:raise SystemExit('Setup step failed: '+name+'; retain original receipts and diagnose before retry')
save('gitops-setup-ready.json',{'status':'Pinned fixture ready; full case not started','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'reason':'Setup completed after original test-start budget; park before additions and resume with complete window'})
print('Pinned GitOps fixture qualified. No HTTP baseline or added-node mutation started.',flush=True)
