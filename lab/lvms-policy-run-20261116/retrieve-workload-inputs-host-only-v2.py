"""One bounded host-only retrieval; never mount pools or start a guest."""
from pathlib import Path
import base64,datetime as dt,hashlib,importlib.util,json,os,re,subprocess,time
P=Path(__file__).resolve().parent;IID='i-05679c215e5176bbb';D=P/'source-retrieval-20261117-v2';os.umask(0o077)
sha=lambda raw:hashlib.sha256(raw).hexdigest();now=lambda:dt.datetime.now(dt.timezone.utc)
prior_review_raw=(P/'cleanup06-source-review.json').read_bytes();assert sha(prior_review_raw)=='1fe11a9d66606d6218b2bf128d2afaa12ceb3e57cf92f752155e2e6ce946d488';prior_review=json.loads(prior_review_raw)
dependencies=[P/'remote.py',P/'start-ha-followon-window.py',P.parents[2]/'repos/transition-readiness/lab/serial_ssh_transport.py']
for path in dependencies:assert not path.is_symlink() and sha(path.read_bytes())==prior_review['files_sha256'][str(path)]
review=json.loads((P/'host-only-retrieval-v2-source-review.json').read_bytes());assert review['review_complete'] is True and review['program_sha256']==sha(Path(__file__).read_bytes())
spec=importlib.util.spec_from_file_location('retrieval_cloud',P/'start-ha-followon-window.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
prior=json.loads((P/'source-retrieval-20261117-v1/cloud-stopped.json').read_bytes());window=json.loads((P/'source-retrieval-20261117-v1/intent.json').read_bytes());assert prior['state']=='stopped' and prior['before_fixed_deadline'] is True and now()>dt.datetime.fromisoformat(window['deadline_utc'])
closed=P/'closed-window06-combined';w=closed/'case-window-06';old=json.loads((w/'final-ha-offline-host-raw-v3.json').read_bytes());assert sha((w/'final-ha-offline-host-raw-v3.json').read_bytes())=='091abfd536b062dfd1a984ae799742e436df2aa460e818dc68ae8a63311d1618'
binding_raw=(closed/'lvms-workload-image-binding.json').read_bytes();binding=json.loads(binding_raw);ha_manifest=json.loads((w/'ha-source-v1/source-manifest.json').read_bytes());park_sha=ha_manifest['files_sha256']['lvms_park_setup.py']
instance=m.aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0]
vols=lambda i:sorted(x['Ebs']['VolumeId'] for x in i['BlockDeviceMappings'])
def exact(i,state):m.require(i['InstanceId']==IID and i['InstanceType']=='r7i.2xlarge' and i['State']['Name']==state and vols(i)==sorted(prior['retained_volume_ids']),'Same small instance/five disks/state required')
exact(instance,'stopped');assert len(vols(instance))==5
behavior=m.aws(['describe-instance-attribute','--instance-id',IID,'--attribute','instanceInitiatedShutdownBehavior']);assert behavior['InstanceInitiatedShutdownBehavior']['Value']=='stop'
ssh_path=P/'ssh-binding.json';ssh=json.loads(ssh_path.read_bytes());ssh_pins={k:sha(Path(ssh[k]).read_bytes()) for k in ('identity_file','known_hosts_file')}
D.mkdir(mode=0o700);start=now();deadline=start+dt.timedelta(minutes=15);work_cutoff=start+dt.timedelta(minutes=9);startup_cutoff=start+dt.timedelta(minutes=4);connect_cutoff=start+dt.timedelta(minutes=5)
def budget(cutoff,maximum):
 remaining=int((cutoff-now()).total_seconds());m.require(remaining>0,'Bounded retrieval reserve reached; preserve one-shot intent and inspect');return min(maximum,remaining)
def aws(args,cutoff):
 r=subprocess.run(m.PREFIX+args+['--output','json'],capture_output=True,text=True,timeout=budget(cutoff,35));m.require(r.returncode==0,'AWS operation refused: '+r.stderr[-600:]);return json.loads(r.stdout)
m.save(D/'intent.json',{'schema':'lvms-host-only-source-retrieval-v2','started_utc':start.isoformat(),'deadline_utc':deadline.isoformat(),'instance_id':IID,'program_sha256':sha(Path(__file__).read_bytes()),'prior_cloud_stopped_sha256':sha((P/'source-retrieval-20261117-v1/cloud-stopped.json').read_bytes()),'prior_guest_epoch_host_boot_id':old['host_boot_id'],'previous_host_boot_id':prior['host_boot_id'],'scope':'Original source-file retrieval only; all guests remain off; no storage mount or qualification','retained_volume_ids':vols(instance)})
m.save(D/'cloud-start-result.json',m.aws(['start-instances','--instance-ids',IID]))
while now()<startup_cutoff:
 instance=aws(['describe-instances','--instance-ids',IID],startup_cutoff)['Reservations'][0]['Instances'][0]
 if instance['State']['Name']=='running' and instance.get('PublicIpAddress'):break
 time.sleep(min(3,max(0,(startup_cutoff-now()).total_seconds())))
else:raise RuntimeError('Preserve one-shot intent; host start not confirmed within startup budget')
exact(instance,'running');m.save(D/'cloud-running.json',instance)
assert json.loads(ssh_path.read_bytes())==ssh
for k,h in ssh_pins.items():assert sha(Path(ssh[k]).read_bytes())==h
updated=dict(ssh,host=instance['PublicIpAddress']);tmp=P/'ssh-binding.source-retrieval.tmp';m.save(tmp,updated);os.replace(tmp,ssh_path)
# The transport caches its address at import; load it only after the update.
import remote
assert remote.module.binding==updated
payload={'domain':{name:{'uuid':v['uuid'],'xml':{k:x['sha256'] for k,x in v['xml'].items()}} for name,v in old['domains'].items()},'timer_sha':old['auto_stop_timer']['unit_sha256'],'old_boot':prior['host_boot_id'],'park_sha':park_sha,'deadline':deadline.isoformat(),'binding_sha':sha(binding_raw),'binding':binding,'additional_files':{'lvms01-pre-marker-platform-qualified.json':'f224791a756289dedafea990521a93252670226bc31c296800eb1a41338309a8'}}
guard=r'''from pathlib import Path
import base64,datetime as dt,hashlib,importlib.util,json,re,subprocess,sys
p=json.loads(base64.b64decode('__PAYLOAD__'));b=Path('/home/ec2-user/lvms-full-20261116-policy1');now=dt.datetime.now(dt.timezone.utc);assert now<dt.datetime.fromisoformat(p['deadline'])
boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip();assert boot!=p['old_boot']
def cmd(args):return subprocess.check_output(args,text=True,timeout=15)
names=[x for x in cmd(['sudo','virsh','list','--all','--name']).splitlines() if x.strip()];assert set(names)==set(p['domain']) and len(names)==6
for name,expected in p['domain'].items():
 assert cmd(['sudo','virsh','domstate',name]).strip()=='shut off'
 assert cmd(['sudo','virsh','domuuid',name]).strip().lower()==expected['uuid'].lower()
 assert re.search(r'^Autostart:\s*disable\s*$',cmd(['sudo','virsh','dominfo',name]),re.M)
 for view,suffix in [('live',[]),('inactive',['--inactive'])]:assert hashlib.sha256(cmd(['sudo','virsh','dumpxml',name]+suffix).encode()).hexdigest()==expected['xml'][view]
mounts=json.loads(cmd(['findmnt','--json','--output','TARGET,UUID,FSTYPE,OPTIONS,SOURCE']))
def walk(rows):
 for row in rows:
  yield row
  yield from walk(row.get('children',[]))
mounted={r['target'] for r in walk(mounts['filesystems'])};assert not ({'/var/lib/libvirt/images/lvms-full-20261116-policy1','/var/lib/libvirt/images/lvms-full-20261116','/var/lib/libvirt/images/gitops-full-20261112-serial3h'}&mounted),'Retained pools must remain unmounted'
s=b/'case-window-06/ha-source-v1';path=s/'lvms_park_setup.py';assert hashlib.sha256(path.read_bytes()).hexdigest()==p['park_sha'];sys.path.insert(0,str(s));import lvms_park_setup as park
timer=park.capture_timer(now,required_remaining=1800);assert timer['unit_sha256']==p['timer_sha']
print(json.dumps({'all_six_guests_off':True,'all_six_uuids_and_xml_unchanged':True,'autostart_disabled':True,'pool_mounts_absent':True,'host_boot_id':boot,'captured_utc':now.isoformat(),'native_timer':timer,'no_guest_or_mount_action':True}))
'''.replace('__PAYLOAD__',base64.b64encode(json.dumps(payload).encode()).decode())
basic=r'''from pathlib import Path
import base64,datetime as dt,json,subprocess
p=json.loads(base64.b64decode('__PAYLOAD__'));boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip();assert boot!=p['old_boot'];names=[x for x in subprocess.check_output(['sudo','virsh','list','--all','--name'],text=True,timeout=15).splitlines() if x.strip()];assert set(names)==set(p['domain']) and len(names)==6
for name,v in p['domain'].items():
 assert subprocess.check_output(['sudo','virsh','domstate',name],text=True,timeout=15).strip()=='shut off'
 assert subprocess.check_output(['sudo','virsh','domuuid',name],text=True,timeout=15).strip().lower()==v['uuid'].lower()
print(json.dumps({'all_six_guests_off':True,'host_boot_id':boot,'captured_utc':dt.datetime.now(dt.timezone.utc).isoformat()}))
'''.replace('__PAYLOAD__',base64.b64encode(json.dumps(payload).encode()).decode())
connected=False
while now()<connect_cutoff:
 try:
  remote.python('import json;print(json.dumps({"connected":True}))',budget(connect_cutoff,15));connected=True;break
 except Exception:time.sleep(min(3,max(0,(connect_cutoff-now()).total_seconds())))
assert connected,'SSH did not become available within protected startup budget; inspect one-shot state'
proof=remote.python(basic,budget(work_cutoff,60));assert proof['all_six_guests_off'];m.save(D/'basic-all-off-before.json',proof)
extended_error=None
try:
 full=remote.python(guard,budget(work_cutoff,75));assert full['host_boot_id']==proof['host_boot_id'];m.save(D/'host-before-retrieval.json',full)
 fetch=r'''from pathlib import Path
import base64,hashlib,json
b=Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads(base64.b64decode('__PAYLOAD__'));raw=(b/'lvms-workload-image-binding.json').read_bytes();assert hashlib.sha256(raw).hexdigest()==p['binding_sha'];value=json.loads(raw);assert value==p['binding'];files={};missing_additional=[]
for role in ('index_manifest','leaf_manifest','config','source_evidence'):
 name=value[role+'_filename'];assert Path(name).name==name;path=b/name;assert path.is_file() and not path.is_symlink();raw=path.read_bytes();assert len(raw)<=4*1024*1024 and hashlib.sha256(raw).hexdigest()==value[role+'_sha256'];files[name]=base64.b64encode(raw).decode()
for name,h in p['additional_files'].items():
 assert Path(name).name==name;path=b/name
 if not path.exists():missing_additional.append({'filename':name,'expected_sha256':h,'status':'Absent on retained host'});continue
 assert path.is_file() and not path.is_symlink();raw=path.read_bytes();assert len(raw)<=4*1024*1024 and hashlib.sha256(raw).hexdigest()==h;files[name]=base64.b64encode(raw).decode()
print(json.dumps({'files':files,'original_hashes_match':True,'missing_additional':missing_additional}))
'''.replace('__PAYLOAD__',base64.b64encode(json.dumps(payload).encode()).decode())
 result=remote.python(fetch,budget(work_cutoff,45));files=result.pop('files');target=D/'original-inputs';target.mkdir(mode=0o700)
 for role in ('index_manifest','leaf_manifest','config','source_evidence'):
  name=binding[role+'_filename'];raw=base64.b64decode(files[name],validate=True);assert sha(raw)==binding[role+'_sha256'];(target/name).write_bytes(raw)
 for name,h in payload['additional_files'].items():
  if name not in files:continue
  raw=base64.b64decode(files[name],validate=True);assert sha(raw)==h;(target/name).write_bytes(raw)
 result.update({'file_count':len(files),'copied_utc':now().isoformat(),'source_binding_sha256':sha(binding_raw),'source_host_boot_id':proof['host_boot_id'],'literal_original_copy':True,'reconstruction_used':False});m.save(D/'retrieval-result.json',result)
finally:
 after=remote.python(basic,60);assert after['host_boot_id']==proof['host_boot_id'];m.save(D/'basic-all-off-after.json',after)
 try:
  final_full=remote.python(guard,budget(work_cutoff,75));m.save(D/'host-after-retrieval.json',final_full)
 except Exception as exc:
  extended_error=str(exc);m.save(D/'final-extended-guard-error.json',{'error':extended_error,'all_six_guests_off':True})
 instance=m.aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0];exact(instance,'running');m.save(D/'cloud-stop-intent.json',{'at':now().isoformat(),'all_six_guests_off':True,'host_boot_id':after['host_boot_id'],'retained_volume_ids':vols(instance),'deadline_utc':deadline.isoformat()});m.save(D/'cloud-stop-result.json',m.aws(['stop-instances','--instance-ids',IID]))
 while now()<deadline:
  try:instance=aws(['describe-instances','--instance-ids',IID],deadline)['Reservations'][0]['Instances'][0]
  except Exception as exc:
   m.save(D/'cloud-stop-deadline-unconfirmed.json',{'stop_requested':True,'deadline_missed':now()>=deadline,'deadline_utc':deadline.isoformat(),'observed_utc':now().isoformat(),'verification_error':str(exc)});raise
  if instance['State']['Name']=='stopped':
   exact(instance,'stopped');at=now();record={'state':'stopped','observed_utc':at.isoformat(),'before_fixed_deadline':at<deadline,'deadline_utc':deadline.isoformat(),'all_six_guests_remained_off':True,'retained_volume_ids':vols(instance),'host_boot_id':after['host_boot_id'],'intervention':'Host-only literal source retrieval; no guest start, pool mount or qualification'};m.save(D/('cloud-stopped.json' if at<deadline else 'cloud-stopped-deadline-missed.json'),record);assert at<deadline;assert extended_error is None,'Compute stopped; final extended guard failed: '+str(extended_error);print(json.dumps({'originals_retrieved':(D/'retrieval-result.json').exists(),**record}));break
  time.sleep(min(3,max(0,(deadline-now()).total_seconds())))
 else:
  m.save(D/'cloud-stop-deadline-unconfirmed.json',{'stop_requested':True,'deadline_missed':True,'deadline_utc':deadline.isoformat(),'observed_utc':now().isoformat()});raise RuntimeError('Stop requested; deadline missed or unconfirmed; inspect one-shot state without replay')
