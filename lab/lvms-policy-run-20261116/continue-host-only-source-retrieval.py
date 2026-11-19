"""Continue an early connection refusal; never replay AWS start or guest actions."""
from pathlib import Path
import ast,base64,datetime as dt,hashlib,importlib.util,json,os,subprocess,time
P=Path(__file__).resolve().parent;D=P/'source-retrieval-20261117-v1';IID='i-05679c215e5176bbb';os.umask(0o077)
sha=lambda raw:hashlib.sha256(raw).hexdigest();now=lambda:dt.datetime.now(dt.timezone.utc)
source=P/'retrieve-workload-inputs-host-only.py';raw=source.read_bytes();assert sha(raw)=='85454c0c0503ab978c630046542ea49080d98bd5c5167aebe9e1746e41bc57db'
review_raw=(P/'cleanup06-source-review.json').read_bytes();assert sha(review_raw)=='1fe11a9d66606d6218b2bf128d2afaa12ceb3e57cf92f752155e2e6ce946d488';review=json.loads(review_raw)
for path in (P/'remote.py',P/'start-ha-followon-window.py',P.parents[2]/'repos/transition-readiness/lab/serial_ssh_transport.py'):assert not path.is_symlink() and sha(path.read_bytes())==review['files_sha256'][str(path)]
intent=json.loads((D/'intent.json').read_bytes());assert intent['program_sha256']==sha(raw) and intent['instance_id']==IID
failure=json.loads((D/'initial-worker-failed.json').read_bytes());assert failure['program_sha256']==sha(raw) and failure['exit_code']!=0 and failure['no_basic_all_off_proof_or_file_copy'] is True
assert not (D/'basic-all-off-before.json').exists() and not (D/'retrieval-result.json').exists() and not (D/'cloud-stop-intent.json').exists()
start=dt.datetime.fromisoformat(intent['started_utc']);deadline=dt.datetime.fromisoformat(intent['deadline_utc']);work_cutoff=start+dt.timedelta(minutes=9);assert deadline==start+dt.timedelta(minutes=15) and now()+dt.timedelta(minutes=2)<work_cutoff
connect_cutoff=min(now()+dt.timedelta(seconds=30),work_cutoff-dt.timedelta(minutes=2))
closed=P/'closed-window06-combined';w=closed/'case-window-06';old_raw=(w/'final-ha-offline-host-raw-v3.json').read_bytes();assert sha(old_raw)=='091abfd536b062dfd1a984ae799742e436df2aa460e818dc68ae8a63311d1618';old=json.loads(old_raw)
binding_raw=(closed/'lvms-workload-image-binding.json').read_bytes();binding=json.loads(binding_raw);ha_raw=(w/'ha-source-v1/source-manifest.json').read_bytes();assert sha(ha_raw)=='2fb247787221874f128ecc09712e755d89d248d415a8228fcdfa079d7fb2b9ee';park_sha=json.loads(ha_raw)['files_sha256']['lvms_park_setup.py'];prior=json.loads((P/'case-window-06/cloud-stopped.json').read_bytes())
spec=importlib.util.spec_from_file_location('retrieval_continuation_cloud',P/'start-ha-followon-window.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
vols=lambda i:sorted(x['Ebs']['VolumeId'] for x in i['BlockDeviceMappings'])
def exact(i,state):assert i['InstanceId']==IID and i['InstanceType']=='r7i.2xlarge' and i['State']['Name']==state and vols(i)==intent['retained_volume_ids']
def budget(cutoff,maximum):
 remaining=int((cutoff-now()).total_seconds());assert remaining>0,'Original bounded work reserve reached';return min(maximum,remaining)
def aws(args,cutoff):
 r=subprocess.run(m.PREFIX+args+['--output','json'],capture_output=True,text=True,timeout=budget(cutoff,35));assert r.returncode==0,r.stderr[-600:];return json.loads(r.stdout)
instance=aws(['describe-instances','--instance-ids',IID],work_cutoff)['Reservations'][0]['Instances'][0];exact(instance,'running');ssh=json.loads((P/'ssh-binding.json').read_bytes());assert ssh['host']==instance['PublicIpAddress']
pins=json.loads((P/'case-window-06/ssh-address-refreshed.json').read_bytes());assert ssh['host_key_alias']==pins['host_key_alias']
for name,h in pins['pinned_file_sha256'].items():assert sha(Path(ssh[name]).read_bytes())==h
# Import after the saved address update; the transport intentionally caches it.
import remote
assert remote.module.binding['host']==instance['PublicIpAddress'] and remote.module.binding==ssh
cont=D/'continuation-v1';cont.mkdir(mode=0o700);m.save(cont/'intent.json',{'schema':'lvms-host-only-retrieval-continuation-v1','at':now().isoformat(),'program_sha256':sha(Path(__file__).read_bytes()),'reviewed_original_program_sha256':sha(raw),'original_intent_sha256':sha((D/'intent.json').read_bytes()),'initial_failure_sha256':sha((D/'initial-worker-failed.json').read_bytes()),'original_deadline_utc':deadline.isoformat(),'original_work_cutoff_utc':work_cutoff.isoformat(),'scope':'Fresh pinned connection only; exact original reviewed guard/copy/stop body; no AWS start, guest start, pool mount or deadline extension'})
tree=ast.parse(raw);indices=[i for i,n in enumerate(tree.body) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='payload' for t in n.targets)];assert len(indices)==1
body=ast.Module(body=tree.body[indices[0]:],type_ignores=[]);exec(compile(body,str(source)+':reviewed-continuation-body','exec'),globals())
