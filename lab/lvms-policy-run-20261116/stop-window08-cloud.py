"""Stop only the same idle lab host after verified graceful all-guest parking."""
from pathlib import Path
import datetime as dt,importlib.util,json,os,time,hashlib
import remote
BASE=Path(__file__).resolve().parent;w=BASE/'case-window-08';IID='i-05679c215e5176bbb'
spec=importlib.util.spec_from_file_location('owned_cloud_helpers',BASE/'start-ha-followon-window.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
os.umask(0o077)
sha=lambda raw:hashlib.sha256(raw).hexdigest()
window=json.loads((w/'window.json').read_bytes());deadline=dt.datetime.fromisoformat(window['deadline_utc'])
check=remote.python('''import pathlib,json,subprocess,hashlib
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-08';p=w/'lvms-final-ha-stop-window08-v3-result.json';raw=p.read_bytes();result=json.loads(raw)
assert result['all_six_domains_off'] is True and result['destroy_or_force_performed'] is False and result['auto_stop_timer_unchanged'] is True
for name,uuid in result['domain_uuid'].items():
 assert subprocess.check_output(['sudo','virsh','domuuid',name],text=True).strip()==uuid
 assert subprocess.check_output(['sudo','virsh','domstate',name],text=True).strip()=='shut off'
assert len(result['domain_uuid'])==6
assert pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()==json.loads((w/'window.json').read_bytes())['host_boot_id']
print(json.dumps({'stop_result_sha256':hashlib.sha256(raw).hexdigest(),'all_six_domains_off':True,'host_boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()}))
''',45)
m.require(check['host_boot_id']==window['host_boot_id'] and check['all_six_domains_off'] is True,'Current boot/all-off proof differs')
instance=m.aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0]
original=json.loads((w/'cloud-running.json').read_bytes());volumes=lambda x:{v['Ebs']['VolumeId'] for v in x['BlockDeviceMappings']}
m.require(instance['InstanceId']==IID and instance['InstanceType']=='r7i.2xlarge' and instance['State']['Name']=='running' and volumes(instance)==volumes(original),'Same running smaller host and all retained volume attachments are required')
m.save(w/'cloud-before-stop.json',instance)
# Always stop verified idle compute; a missed deadline is an explicit failed outcome.
remaining=(deadline-dt.datetime.now(dt.timezone.utc)).total_seconds()
m.save(w/'cloud-stop-intent.json',{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'instance_id':IID,'host_boot_id':check['host_boot_id'],'stop_result_sha256':check['stop_result_sha256'],'all_six_domains_off':True,'retained_volume_ids':sorted(volumes(instance)),'deadline_utc':deadline.isoformat(),'remaining_seconds_at_intent':remaining,'normal_stop_reserve_available':remaining>=360})
m.save(w/'cloud-stop-result.json',m.aws(['stop-instances','--instance-ids',IID]))
for _ in range(60):
 instance=m.aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0]
 m.require(instance['InstanceId']==IID and instance['InstanceType']=='r7i.2xlarge' and volumes(instance)==volumes(original),'Stopped host identity or retained volume attachments differ')
 if instance['State']['Name']=='stopped':
  now=dt.datetime.now(dt.timezone.utc);record={'instance_id':IID,'state':'stopped','observed_utc':now.isoformat(),'before_fixed_deadline':now<deadline,'fixed_deadline_utc':deadline.isoformat(),'same_smaller_instance':True,'retained_volume_ids':sorted(volumes(instance)),'all_six_guests_previously_verified_off':True,'stop_result_sha256':check['stop_result_sha256']}
  m.save(w/('cloud-stopped.json' if now<deadline else 'cloud-stopped-deadline-missed.json'),record);print(json.dumps(record))
  m.require(now<deadline,'Compute is stopped, but the fixed deadline was missed; preserve failed timing outcome')
  break
 time.sleep(5)
else:raise RuntimeError('Stop requested; preserve one-shot receipt and inspect AWS state without replay')
