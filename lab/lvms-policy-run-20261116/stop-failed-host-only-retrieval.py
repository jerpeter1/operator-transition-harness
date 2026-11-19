"""Verify all guests off, then stop the held host-only retrieval without replay."""
from pathlib import Path
import ast,base64,datetime as dt,hashlib,importlib.util,json,os,subprocess,time
P=Path(__file__).resolve().parent;D=P/'source-retrieval-20261117-v1';IID='i-05679c215e5176bbb';os.umask(0o077);sha=lambda raw:hashlib.sha256(raw).hexdigest();now=lambda:dt.datetime.now(dt.timezone.utc)
review_raw=(P/'cleanup06-source-review.json').read_bytes();assert sha(review_raw)=='1fe11a9d66606d6218b2bf128d2afaa12ceb3e57cf92f752155e2e6ce946d488';review=json.loads(review_raw)
for path in (P/'remote.py',P/'start-ha-followon-window.py',P.parents[2]/'repos/transition-readiness/lab/serial_ssh_transport.py'):assert sha(path.read_bytes())==review['files_sha256'][str(path)]
source=(P/'retrieve-workload-inputs-host-only.py').read_bytes();assert sha(source)=='85454c0c0503ab978c630046542ea49080d98bd5c5167aebe9e1746e41bc57db'
intent=json.loads((D/'intent.json').read_bytes());deadline=dt.datetime.fromisoformat(intent['deadline_utc']);closed=P/'closed-window06-combined';w=closed/'case-window-06';old=json.loads((w/'final-ha-offline-host-raw-v3.json').read_bytes());binding_raw=(closed/'lvms-workload-image-binding.json').read_bytes();binding=json.loads(binding_raw);park_sha=json.loads((w/'ha-source-v1/source-manifest.json').read_bytes())['files_sha256']['lvms_park_setup.py']
spec=importlib.util.spec_from_file_location('held_retrieval_cloud',P/'start-ha-followon-window.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
instance=m.aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0];vols=lambda i:sorted(x['Ebs']['VolumeId'] for x in i['BlockDeviceMappings'])
assert instance['InstanceId']==IID and instance['InstanceType']=='r7i.2xlarge' and instance['State']['Name']=='running' and vols(instance)==intent['retained_volume_ids'];ssh=json.loads((P/'ssh-binding.json').read_bytes());assert ssh['host']==instance['PublicIpAddress']
import remote
assert remote.module.binding==ssh
for node in ast.parse(source).body:
 if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ('payload','guard','basic') for t in node.targets):exec(compile(ast.Module(body=[node],type_ignores=[]),'<reviewed-readonly-guard>','exec'),globals())
proof=remote.python(basic,60);assert proof['all_six_guests_off'];m.save(D/'held-final-basic-all-off.json',proof)
try:
 full=remote.python(guard,75);assert full['host_boot_id']==proof['host_boot_id'];m.save(D/'held-final-extended-guard.json',full)
except Exception as exc:m.save(D/'held-final-extended-guard-error.json',{'error':str(exc),'all_six_guests_off':True})
assert not(D/'original-inputs').exists() and not(D/'retrieval-result.json').exists()
m.save(D/'held-outcome.json',{'schema':'lvms-host-only-source-retrieval-held-v1','assessment':'Blocked','original_files_copied':0,'reason':'Initial transport cached prior address; separate continuation held at protected work reserve before any connection/copy','all_six_guests_off':True,'host_boot_id':proof['host_boot_id'],'deadline_utc':deadline.isoformat(),'source_program_sha256':sha(Path(__file__).read_bytes()),'no_qualification_or_guest_start':True})
m.save(D/'cloud-stop-intent.json',{'at':now().isoformat(),'all_six_guests_off':True,'host_boot_id':proof['host_boot_id'],'retained_volume_ids':vols(instance),'deadline_utc':deadline.isoformat()});m.save(D/'cloud-stop-result.json',m.aws(['stop-instances','--instance-ids',IID]))
while now()<deadline:
 remaining=max(1,int((deadline-now()).total_seconds()));r=subprocess.run(m.PREFIX+['describe-instances','--instance-ids',IID,'--output','json'],capture_output=True,text=True,timeout=min(35,remaining));assert r.returncode==0;instance=json.loads(r.stdout)['Reservations'][0]['Instances'][0];assert instance['InstanceId']==IID and instance['InstanceType']=='r7i.2xlarge' and vols(instance)==intent['retained_volume_ids']
 if instance['State']['Name']=='stopped':
  at=now();record={'state':'stopped','observed_utc':at.isoformat(),'before_fixed_deadline':at<deadline,'deadline_utc':deadline.isoformat(),'retained_volume_ids':vols(instance),'all_six_guests_remained_off':True,'host_boot_id':proof['host_boot_id'],'original_files_copied':0,'intervention':'Host-only retrieval held; no guest start or pool mount'};m.save(D/('cloud-stopped.json' if at<deadline else 'cloud-stopped-deadline-missed.json'),record);print(json.dumps(record));assert at<deadline;break
 time.sleep(min(3,max(0,(deadline-now()).total_seconds())))
else:raise RuntimeError('Stop requested; verify current state without replay; deadline unconfirmed')
