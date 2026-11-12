"""Park qualified setup before any transition case starts; preserve resume proof."""
import base64,datetime as dt,hashlib,json,os,subprocess,sys,time
from common import HERE,ROOT,host_python,save
os.umask(0o077)
ready=json.loads((HERE/'gitops-setup-ready.json').read_text());assert ready['status']=='Pinned fixture ready; full case not started'
assert not (HERE/'first-mutation.json').exists() and not (HERE/'http-start-receipt.json').exists()
q=json.loads((HERE/'latest-platform-qualification.json').read_text());assert q['snapshot_prerequisites_pass'] is True and q['expected_nodes']==1
assert (dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(q['observed_utc'])).total_seconds()<600
folder=ROOT/'repos/transition-readiness/lab/fresh-retained-run'
files={n:base64.b64encode((folder/n).read_bytes()).decode() for n in ['resume_sno.py','boot_added.py']}
trusted={n:hashlib.sha256((folder/n).read_bytes()).hexdigest() for n in ['safe_storage.py','boot_sno.py']}
cfg=base64.b64encode(json.dumps({'files':files,'trusted':trusted}).encode()).decode()
# This remains setup, before any HTTP baseline or added-node operation.
s=r'''import base64,json,pathlib,hashlib,os,subprocess
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');c=json.loads(base64.b64decode('PAYLOAD'))
for name in ['first-mutation.json','http-process.json','http-continuous.jsonl','join']:assert not (b/name).exists(),'A case has started; do not park it as setup'
for name,digest in c['trusted'].items():assert hashlib.sha256((b/name).read_bytes()).hexdigest()==digest,'Bound guard source changed'
for name,encoded in c['files'].items():
 data=base64.b64decode(encoded);p=b/name
 if p.exists():assert p.read_bytes()==data,'Existing resume helper differs; inspect before changing it'
 else:
  fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
print(json.dumps({'source_staged':True,'case_not_started':True}))
'''.replace('PAYLOAD',cfg)
assert host_python(s,60)['source_staged'] is True
subprocess.run([sys.executable,str(HERE/'finish-observation.py')],check=True,timeout=160)
s=r'''import subprocess,json,time,pathlib,base64
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112')
def state(n):return subprocess.check_output(['sudo','virsh','domstate',n],text=True,timeout=10).strip()
others=['gobase_master_1','gobase_master_2','ostest_master_0','ostest_master_1','ostest_master_2']
assert all(state(n)=='shut off' for n in others)
assert state('gobase_master_0')=='running'
subprocess.run(['sudo','virsh','shutdown','gobase_master_0'],check=True,capture_output=True,timeout=20)
end=time.monotonic()+480
while time.monotonic()<end:
 if state('gobase_master_0')=='shut off':break
 time.sleep(5)
else:raise SystemExit('Graceful SNO shutdown remains pending; no force or host stop used')
assert all(state(n)=='shut off' for n in others)
r=subprocess.run(['python3',str(b/'resume_sno.py'),'--snapshot'],capture_output=True,text=True,timeout=180)
(b/'prebaseline-snapshot.stdout').write_text(r.stdout);(b/'prebaseline-snapshot.stderr').write_text(r.stderr)
assert r.returncode==0,'Parked snapshot guard did not pass; host not stopped'
raw=(b/'prebaseline-parked.json').read_bytes();print(json.dumps({'all_guests_off':True,'parked_snapshot_base64':base64.b64encode(raw).decode()}))
'''
x=host_python(s,720);raw=base64.b64decode(x['parked_snapshot_base64']);parked=json.loads(raw)
assert parked['no_addition_mutation'] is True and parked['no_http_probe'] is True and parked['all_guests_off'] is True
fd=os.open(HERE/'prebaseline-parked.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
iid=json.loads((HERE/'window.json').read_text())['instance_id']
def aws(args):return subprocess.run(['aws','--profile','microshift-dev','--region','us-west-2']+args+['--output','json','--no-cli-pager'],capture_output=True,text=True,check=True,timeout=35)
instance=json.loads(aws(['ec2','describe-instances','--instance-ids',iid]).stdout)['Reservations'][0]['Instances'][0];assert instance['InstanceType']=='r7i.2xlarge' and instance['State']['Name']=='running'
stop=aws(['ec2','stop-instances','--instance-ids',iid]);save('aws-stop.json',json.loads(stop.stdout))
for _ in range(30):
 instance=json.loads(aws(['ec2','describe-instances','--instance-ids',iid]).stdout)['Reservations'][0]['Instances'][0]
 if instance['State']['Name']=='stopped':break
 time.sleep(5)
else:raise SystemExit('Stop requested but not verified; observe same instance without a second stop/start')
save('compute-final.json',{'host_state':'stopped','forced_shutdown':False,'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'guests':'All six off; same qualified SNO disk retained','scope':'Setup parked before first mutation; no transition test interrupted'})
print('AWS stopped; all six guests off, old disks preserved, pre-baseline resume snapshot captured.',flush=True)
