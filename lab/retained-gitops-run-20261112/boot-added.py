"""Run the guarded retained-hardware addition helper once for a qualified node."""
import argparse,base64,hashlib,json,os
from common import HERE,ROOT,host_python,save
os.umask(0o077)
p=argparse.ArgumentParser();p.add_argument('--index',type=int,choices=(1,2),required=True);args=p.parse_args();index=args.index
assert not (HERE/f'boot-added-master-{index}.json').exists(),'Observe original addition; do not repeat its boot'
marker=json.loads((HERE/'first-mutation.json').read_text());assert marker['run']=='gitops-full-20261112'
q=json.loads((HERE/'latest-platform-qualification.json').read_text());etcd=json.loads((HERE/'latest-etcd-health.json').read_text())
assert q['expected_nodes']==index and q['snapshot_prerequisites_pass'] is True and q['failures']==[]
assert etcd['status']=='Passed' and etcd['voters']==etcd['members']==etcd['healthy_endpoints']==index and etcd['learners']==0
for row in [q,etcd]:row.update(run=marker['run'],plan_sha256=marker['plan_sha256'])
source=ROOT/'repos/transition-readiness/lab/fresh-retained-run'
files={name:base64.b64encode((source/name).read_bytes()).decode() for name in ['boot_added.py']}
bindings={name:hashlib.sha256((source/name).read_bytes()).hexdigest() for name in ['safe_storage.py','boot_sno.py']}
cfg=base64.b64encode(json.dumps({'index':index,'marker':marker,'platform':q,'etcd':etcd,'files':files,'bindings':bindings}).encode()).decode()
s=r'''import pathlib,base64,json,hashlib,os,subprocess
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');c=json.loads(base64.b64decode('PAYLOAD'))
assert json.loads((b/'first-mutation.json').read_text())==c['marker']
assert hashlib.sha256((b/'plan.json').read_bytes()).hexdigest()==c['marker']['plan_sha256']
for name,digest in c['bindings'].items():assert hashlib.sha256((b/name).read_bytes()).hexdigest()==digest,'Retained guard source changed'
for name,encoded in c['files'].items():
 data=base64.b64decode(encoded);target=b/name
 if target.exists():assert target.read_bytes()==data,'Existing added-node guard differs; inspect before changing source'
 else:
  fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
for name,key in [('pre-add-platform.json','platform'),('pre-add-etcd.json','etcd')]:
 target=b/name;tmp=b/('.'+name+'.tmp');fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:json.dump(c[key],f,indent=2);f.flush();os.fsync(f.fileno())
 os.replace(tmp,target)
r=subprocess.run(['python3',str(b/'boot_added.py'),'--index',str(c['index'])],capture_output=True,text=True,timeout=600)
(b/('boot-added-master-'+str(c['index'])+'.stdout')).write_text(r.stdout);(b/('boot-added-master-'+str(c['index'])+'.stderr')).write_text(r.stderr)
assert r.returncode==0,'Guarded addition did not complete; inspect intent/domain/receipt, never blind retry'
print(r.stdout)
'''.replace('PAYLOAD',cfg)
x=host_python(s,640);save(f'boot-added-master-{index}.json',x)
print({k:x[k] for k in ['hostname','booted_utc','domain_running','node_installation_complete','node_registered']})
