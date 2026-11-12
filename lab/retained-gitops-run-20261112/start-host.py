import argparse,datetime as dt,json,os,subprocess,time
from pathlib import Path
os.umask(0o077);p=Path(__file__).resolve().parent
parser=argparse.ArgumentParser();parser.add_argument('--observe-existing-start',action='store_true');args=parser.parse_args()
binding=json.loads((p/'host-binding.json').read_text());volume=json.loads((p/'volume-binding.json').read_text());iid=binding['instance_id']
def aws(a):return json.loads(subprocess.run(['aws','--profile','microshift-dev','--region','us-west-2']+a+['--output','json','--no-cli-pager'],capture_output=True,text=True,check=True,timeout=35).stdout)
x=aws(['ec2','describe-instances','--instance-ids',iid])['Reservations'][0]['Instances'][0]
assert x['InstanceType']=='r7i.2xlarge' and x['Placement']['AvailabilityZone']==binding['availability_zone']
assert any(d['DeviceName']==volume['device_hint'] and d['Ebs']['VolumeId']==volume['volume_id'] for d in x['BlockDeviceMappings'])
assert next(d['Ebs']['VolumeId'] for d in x['BlockDeviceMappings'] if d['DeviceName']==x['RootDeviceName'])==volume['root_volume_id']
intent=p/'start-intent.json'
if args.observe_existing_start:
 assert intent.exists() and (p/'window.json').exists() and x['State']['Name'] in ['pending','running']
else:
 assert x['State']['Name']=='stopped' and not intent.exists() and not (p/'window.json').exists()
 now=dt.datetime.now(dt.timezone.utc)
 with intent.open('x') as f:json.dump({'instance_id':iid,'started_utc':now.isoformat(),'scope':'Fresh OS on retained exact guest hardware; preserve all prior disks'},f);f.flush();os.fsync(f.fileno())
 w={k:(now+dt.timedelta(minutes=m)).isoformat() for k,m in [('started_utc',0),('parking_start_utc',210),('deadline_utc',225)]};w.update(instance_id=iid,fixture='gobase fresh OS on retained hardware; old disks preserved; added definitions untouched until baseline marker')
 with (p/'window.json').open('x') as f:json.dump(w,f,indent=2);f.flush();os.fsync(f.fileno())
 aws(['ec2','start-instances','--instance-ids',iid])
for _ in range(60):
 x=aws(['ec2','describe-instances','--instance-ids',iid])['Reservations'][0]['Instances'][0]
 if x['State']['Name']=='running' and x.get('PublicIpAddress'):
  (p/'aws-running.json').write_text(json.dumps({k:x[k] for k in ['InstanceId','InstanceType','PublicIpAddress','State']},indent=2));print('Smaller host running; isolated storage and preserved-root attachment verified; original timer unchanged.',flush=True);break
 time.sleep(5)
else:raise SystemExit('Same instance startup remains unresolved; inspect it without issuing another start')
