import base64,datetime as dt,hashlib,json,os,subprocess,time
from pathlib import Path
os.umask(0o077)
ROOT=Path('/Volumes/Projects/Layered Operators Topology Testing');HERE=Path(__file__).resolve().parent
RUN=HERE.name;REMOTE='/home/ec2-user/'+RUN
binding=json.loads((HERE/'host-binding.json').read_bytes());volume=json.loads((HERE/'volume-binding.json').read_bytes());IID=binding['instance_id']
def save(name,value):
 fd=os.open(HERE/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:json.dump(value,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
def aws(args):
 r=subprocess.run(['aws','--profile','microshift-dev','--region','us-west-2','ec2']+args+['--output','json','--no-cli-pager'],capture_output=True,text=True,timeout=45)
 if r.returncode:raise RuntimeError('AWS operation failed: '+r.stderr[:200])
 return json.loads(r.stdout)
def instance():return aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0]
x=instance();assert x['State']['Name']=='stopped' and x['InstanceType']=='r7i.2xlarge' and x['Placement']['AvailabilityZone']==binding['availability_zone']
assert next(d['Ebs']['VolumeId'] for d in x['BlockDeviceMappings'] if d['DeviceName']==x['RootDeviceName'])==volume['root_volume_id']
assert any(d['DeviceName']==volume['device_hint'] and d['Ebs']['VolumeId']==volume['volume_id'] for d in x['BlockDeviceMappings'])
authorization=json.loads((HERE/'image-policy-authorization.json').read_bytes());assert authorization['authorized'] is True and authorization['image_count']==197 and authorization['applied'] is False
now=dt.datetime.now(dt.timezone.utc)
save('start-intent.json',{'started_utc':now.isoformat(),'scope':'Approved LVMS clean successor preparation; all guests off until actual policy artifact gates pass','instance_id':IID})
save('window.json',{'instance_id':IID,'started_utc':now.isoformat(),'parking_start_utc':(now+dt.timedelta(minutes=210)).isoformat(),'deadline_utc':(now+dt.timedelta(minutes=225)).isoformat(),'native_timer_unchanged':True})
aws(['start-instances','--instance-ids',IID]);print('Clean successor host start requested.',flush=True)
for _ in range(48):
 x=instance()
 if x['State']['Name']=='running' and x.get('PublicIpAddress'):break
 time.sleep(5)
else:raise SystemExit('Same startup unresolved; inspect it, do not restart')
save('aws-running.json',{k:x[k] for k in ('InstanceId','InstanceType','PublicIpAddress','State')})
oldssh=json.loads((ROOT/'lab/private/lvms-full-20261116/ssh-binding.json').read_bytes());oldssh['host']=x['PublicIpAddress'];save('ssh-binding.json',oldssh)
from remote import python
for _ in range(36):
 try:
  assert python("import json;print(json.dumps({'connected':True}))",20)['connected'];break
 except RuntimeError as e:
  if 'Host key verification' in str(e) or 'IDENTIFICATION HAS CHANGED' in str(e):raise
  time.sleep(5)
else:raise SystemExit('Same host SSH unresolved; do not restart or change trust')
manifest=json.loads((HERE/'setup-source-manifest.json').read_bytes())
names=list(manifest['files'])+['setup-source-manifest.json','volume-binding.json','window.json','prior-storage.json','failed-setup-storage.json','execution-authorization.json','image-policy-authorization.json','approved-proposal.json']
for name,digest in manifest['files'].items():assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==digest
files={name:base64.b64encode((HERE/name).read_bytes()).decode() for name in names}
payload=base64.b64encode(json.dumps(files).encode()).decode()
script=r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess,sys,xml.etree.ElementTree as ET
os.umask(0o077);b=pathlib.Path('__REMOTE__');assert not b.exists(),'Existing successor; inspect original attempt'
def call(args,timeout=30):return subprocess.check_output(args,text=True,timeout=timeout).strip()
assert not call(['sudo','virsh','list','--name']),'Guests must all remain off'
assert call(['systemctl','is-active','lab-autostop.timer'])=='active'
timer=call(['systemctl','cat','lab-autostop.timer']);assert 'OnBootSec=4h' in timer,'Original four-hour timer changed'
b.mkdir(mode=0o700)
for name,encoded in json.loads(base64.b64decode('__PAYLOAD__')).items():
 raw=base64.b64decode(encoded);fd=os.open(b/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
sys.path.insert(0,str(b))
import lvms_host_preparation as prep
from safe_storage import validate_owned_formatted_ebs_device
preserved_gitops=prep.preserve_prior_pool(b)
f=json.loads((b/'failed-setup-storage.json').read_bytes());binding,intent=f['binding'],f['format_intent'];pool=pathlib.Path(intent['pool'])
assert pool==pathlib.Path('/var/lib/libvirt/images/lvms-full-20261116') and binding['volume_id']==intent['volume_id']
rows=json.loads(call(['sudo','lsblk','--json','--bytes','--output','NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME']))
dev=validate_owned_formatted_ebs_device(binding['volume_id'],rows,binding['root_volume_id'],recorded_fs_uuid=intent['filesystem_uuid'],expected_pool_mountpoint=str(pool))
r=subprocess.run(['findmnt','--json','--mountpoint',str(pool),'--output','SOURCE,TARGET,FSTYPE,UUID,OPTIONS'],capture_output=True,text=True,timeout=15)
if r.returncode==1:
 assert pool.is_dir() and not pool.is_symlink() and not call(['sudo','find',str(pool),'-mindepth','1','-maxdepth','1','-print','-quit'])
 call(['sudo','mount','-t','xfs','-o','ro,norecovery',dev['path'],str(pool)])
 r=subprocess.run(['findmnt','--json','--mountpoint',str(pool),'--output','SOURCE,TARGET,FSTYPE,UUID,OPTIONS'],capture_output=True,text=True,timeout=15)
assert r.returncode==0
mount=json.loads(r.stdout)['filesystems'];assert len(mount)==1 and mount[0]['uuid']==intent['filesystem_uuid'] and 'ro' in mount[0]['options'].split(',') and mount[0]['target']==str(pool)
old=pathlib.Path('/home/ec2-user/lvms-full-20261116');prior=json.loads((old/'prior-plan.json').read_bytes());snapshots={};disks={}
for node in prior['nodes']:
 assert call(['sudo','virsh','domstate',node['name']])=='shut off'
 xml=call(['sudo','virsh','dumpxml',node['name'],'--inactive']);tree=ET.fromstring(xml)
 assert tree.findtext('name')==node['name'] and tree.findtext('uuid')==node['uuid']
 writable=[d for d in tree.findall('./devices/disk') if d.get('device')=='disk' and d.find('readonly') is None];assert len(writable)==1
 node['disk_path']=writable[0].find('source').get('file');node['nvram_path']=tree.findtext('os/nvram')
 media=tree.findall("./devices/disk[@device='cdrom']");assert len(media)==1 and media[0].find('readonly') is not None
 node['media_path']=media[0].find('source').get('file')
 logs=tree.findall('./devices/serial/log')+tree.findall('./devices/console/log');assert logs and len({x.get('file') for x in logs})==1
 node['serial_log']=logs[0].get('file');snapshots[node['hostname']]=xml
 disks[node['hostname']]={'root':json.loads(call(['sudo','qemu-img','info','--output=json',node['disk_path']])), 'nvram_sha256':call(['sudo','sha256sum',node['nvram_path']]).split()[0]}
assert prior['nodes'][0]['disk_path'].startswith(str(pool)+'/')
assert all(n['disk_path'].startswith('/var/lib/libvirt/images/gitops-full-20261112-serial3h/') for n in prior['nodes'][1:])
network=call(['sudo','virsh','net-dumpxml','gobasebm','--inactive'])
if call(['sudo','virsh','net-info','gobasebm']).split('Active:')[1].splitlines()[0].strip()!='yes':call(['sudo','virsh','net-start','gobasebm'])
assert call(['sudo','virsh','net-dumpxml','gobasebm','--inactive'])==network
if subprocess.run(['systemctl','is-active','gobase-proxy.service'],capture_output=True,text=True).stdout.strip()!='active':call(['sudo','systemctl','start','gobase-proxy.service'])
result={'observed_at':dt.datetime.now(dt.timezone.utc).isoformat(),'all_guests_off':True,'guest_states':{n:call(['sudo','virsh','domstate',n]) for n in ['ostest_master_0','ostest_master_1','ostest_master_2','gobase_master_0','gobase_master_1','gobase_master_2']},'native_timer':timer,'preserved_gitops':preserved_gitops,'failed_pool':mount[0],'prior_plan':prior,'prior_xml':snapshots,'disk_evidence':disks,'resources':{'meminfo':pathlib.Path('/proc/meminfo').read_text(),'root_df':call(['df','-Pk','/']),'failed_pool_df':call(['df','-Pk',str(pool)])},'policy_activated':False,'successor_guests_booted':False}
with (b/'host-inspection.json').open('x') as f:json.dump(result,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(result))
'''.replace('__REMOTE__',REMOTE).replace('__PAYLOAD__',payload)
result=python(script,210);save('host-inspection.json',result);save('prior-plan.json',result['prior_plan']);(HERE/'prior-xml').mkdir(mode=0o700)
for name,xml in result['prior_xml'].items():
 p=HERE/'prior-xml'/(name+'.xml');p.write_text(xml+'\n');p.chmod(0o600)
print('Host ready; all six guests off; failed LVMS and prior GitOps pools verified read-only; hardware and retained disks bound. No successor boot.',flush=True)
