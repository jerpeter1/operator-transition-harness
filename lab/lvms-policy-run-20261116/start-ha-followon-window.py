"""Start only the same stopped host for a bounded HA follow-on window; no guest boots."""
import datetime as dt
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import time

BASE=Path(__file__).resolve().parent
IID='i-05679c215e5176bbb'
PREFIX=['aws','--profile','microshift-dev','--region','us-west-2','ec2']
os.umask(0o077)
def require(ok,message):
 if not ok:raise ValueError(message)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def save(path,value):
 with path.open('x') as f:json.dump(value,f,indent=2);f.flush();os.fsync(f.fileno())
def aws(args):
 r=subprocess.run(PREFIX+args+['--output','json'],capture_output=True,text=True,timeout=35)
 require(r.returncode==0,'AWS operation refused: '+r.stderr[-600:]);return json.loads(r.stdout)
if __name__=='__main__':
 now=dt.datetime.now(dt.timezone.utc);stopped=json.loads((BASE/'window02-cloud-stopped.json').read_bytes())
 require(stopped['instance_id']==IID and stopped['state']=='stopped' and stopped['before_fixed_deadline'] is True,'Original window must be closed with a verified stopped host')
 require(now>dt.datetime.fromisoformat(stopped['fixed_deadline_utc']),'Old absolute window has not expired')
 stop_raw=(BASE/'lvms-final-ha-stop-result.json').read_bytes();host_raw=(BASE/'lvms-final-ha-host-raw.json').read_bytes();stop=json.loads(stop_raw);host=json.loads(host_raw)
 require(stop['schema']=='lvms-final-ha-stop-recovery-v1' and stop['all_six_domains_off'] is True and stop['destroy_or_force_performed'] is False,'Actual final recovery record is required')
 require(all(x['state']=='shut off' for x in host['domains'].values()) and len(host['domains'])==6 and {n:x['uuid'] for n,x in host['domains'].items()}==stop['domain_uuid'] and host['backing_file_metadata']==stop['final_backing_file_metadata'],'Actual offline host and result identities differ')
 window=BASE/'case-window-03';require(not window.exists(),'An HA follow-on start already exists; inspect it rather than restarting')
 instance=aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0]
 require(instance['InstanceId']==IID and instance['InstanceType']=='r7i.2xlarge' and instance['State']['Name']=='stopped','Same stopped smaller host is required')
 required_volumes={'vol-07d7dd7f0e30e6ec9','vol-0feed281b9c216829'}
 for name in ('prior-storage.json','failed-setup-storage.json'):required_volumes.add(json.loads((BASE/name).read_bytes())['binding']['volume_id'])
 volumes={x['Ebs']['VolumeId'] for x in instance['BlockDeviceMappings']};require(required_volumes<=volumes,'Retained owned EBS attachments differ')
 behavior=aws(['describe-instance-attribute','--instance-id',IID,'--attribute','instanceInitiatedShutdownBehavior'])
 require(behavior.get('InstanceInitiatedShutdownBehavior',{}).get('Value')=='stop','Native shutdown behavior must already be stop; no setting will be changed')
 binding_path=BASE/'ssh-binding.json';binding=json.loads(binding_path.read_bytes());require(set(binding)=={'host','user','host_key_alias','identity_file','known_hosts_file'},'Unexpected SSH binding shape')
 pins={n:sha(Path(binding[n]).read_bytes()) for n in ('identity_file','known_hosts_file')}
 window.mkdir(mode=0o700)
 seed={'schema':'lvms-ha-followon-window-seed-v1','run':'lvms-full-20261116-policy1','window_id':'case-window-03','instance_id':IID,'previous_host_boot_id':'b4af0789-94dc-4053-9907-e1420f41958b','started_utc':now.isoformat(),'preparation_cutoff_utc':(now+dt.timedelta(minutes=45)).isoformat(),'deadline_utc':(now+dt.timedelta(minutes=60)).isoformat(),'prior_stop_result_filename':'lvms-final-ha-stop-result.json','prior_stop_result_sha256':sha(stop_raw),'prior_host_raw_filename':'lvms-final-ha-host-raw.json','prior_host_raw_sha256':sha(host_raw),'scope':'Separate HA continuation for remaining LVMS02/03 only; original natural observation and historical results remain frozen; native four-hour timer configuration unchanged'}
 save(window/'window-seed.json',seed);save(window/'cloud-start-intent.json',{'at':now.isoformat(),'instance_id':IID,'ssh_binding_before':binding,'pinned_file_sha256':pins,'seed_sha256':sha((window/'window-seed.json').read_bytes())})
 save(window/'cloud-start-result.json',aws(['start-instances','--instance-ids',IID]))
 for _ in range(60):
  instance=aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0]
  if instance['State']['Name']=='running' and instance.get('PublicIpAddress'):
   require(instance['InstanceId']==IID and instance['InstanceType']=='r7i.2xlarge' and required_volumes<={x['Ebs']['VolumeId'] for x in instance['BlockDeviceMappings']},'Running host identity or EBS attachments differ')
   ipaddress.IPv4Address(instance['PublicIpAddress']);require(json.loads(binding_path.read_bytes())==binding,'SSH binding changed concurrently')
   for name,digest in pins.items():require(sha(Path(binding[name]).read_bytes())==digest,'Pinned SSH trust or key changed')
   save(window/'cloud-running.json',instance);updated=dict(binding,host=instance['PublicIpAddress']);temporary=BASE/'ssh-binding.case-window-03.tmp';save(temporary,updated);os.replace(temporary,binding_path)
   save(window/'ssh-address-refreshed.json',{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'only_host_address_changed':True,'pinned_file_sha256':pins,'host_key_alias':binding['host_key_alias']})
   print(json.dumps({'instance_id':IID,'state':'running','instance_type':instance['InstanceType'],'window_seed':'case-window-03/window-seed.json','guest_start_performed':False,'ssh_pins_preserved':True}));break
  time.sleep(5)
 else:raise RuntimeError('Start is not yet confirmed; preserve the one-shot intent and inspect cloud state')
