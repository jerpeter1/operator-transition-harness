import argparse,base64,datetime as dt,json,os
from remote import python,HERE,ROOT
os.umask(0o077)
a=argparse.ArgumentParser();a.add_argument('--index',type=int,choices=(1,2),required=True);args=a.parse_args()
phase='addition-device-master-'+str(args.index)+'-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
names=['collect_lvms_guest_disk.py','lvms_device_inventory.py','check_lvms_devices.py','safe_storage.py']
files={name:base64.b64encode((ROOT/'repos/transition-readiness/lab'/('fresh-retained-run/safe_storage.py' if name=='safe_storage.py' else name)).read_bytes()).decode() for name in names}
payload=base64.b64encode(json.dumps(files).encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,importlib.util,json,os,pathlib,shlex,stat,subprocess,sys,xml.etree.ElementTree as ET
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());index=__INDEX__;n=p['nodes'][index];attachment=json.loads((b/('added-master-'+str(index)+'-disk-attached.json')).read_bytes());binding=json.loads((b/'volume-binding.json').read_bytes())
assert (b/'first-mutation.json').is_file() and (b/('added-master-'+str(index)+'-booted.json')).is_file()
phase='__PHASE__'
staged=b/'addition-device-binding-source-v1';staged.mkdir(mode=0o700,exist_ok=True);assert not staged.is_symlink() and staged.is_dir() and staged.resolve().parent==b.resolve(),'Staged source directory escaped run';hashes={}
for name,encoded in json.loads(base64.b64decode('__FILES__')).items():
 raw=base64.b64decode(encoded);target=staged/name
 assert not target.is_symlink() and target.resolve().parent==staged.resolve(),'Staged source path escaped'
 if target.exists():
  assert target.is_file(),'Staged source is not a regular file'
  fd=os.open(target,os.O_RDONLY|os.O_NOFOLLOW)
  with os.fdopen(fd,'rb') as checked:previous=checked.read()
  assert previous==raw,'Staged source changed; use separate version'
 else:
  with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 hashes[name]=hashlib.sha256(raw).hexdigest()
sys.path.insert(0,str(staged))
from safe_storage import validate_owned_formatted_ebs_device
from lvms_device_inventory import compose,guest_disk_layout,domain_disks
from check_lvms_devices import evaluate
def call(args,timeout=30):
 r=subprocess.run(args,capture_output=True,text=True,timeout=timeout);assert r.returncode==0,'Read-only capture failed: '+args[0];return r.stdout.strip()
assert call(['systemctl','is-active','lab-autostop.timer'])=='active'
assert call(['sudo','virsh','domstate',n['name']])=='running'
names=call(['sudo','virsh','list','--all','--name']).splitlines();assert len(names)==6 and len(set(names))==6 and n['name'] in names
states={name:call(['sudo','virsh','domstate',name]) for name in names}
expected={node['name']:('running' if i<=index else 'shut off') for i,node in enumerate(p['nodes'])};expected.update({old:'shut off' for old in p['old_domains_retained_offline']});assert states==expected
oc=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=20s'];registered=json.loads(call(oc+['get','nodes','-o','json']))['items']
rows=json.loads(call(['sudo','lsblk','--json','--bytes','--output','NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME']))
validate_owned_formatted_ebs_device(binding['volume_id'],rows,binding['root_volume_id'],recorded_fs_uuid=p['pool_filesystem_uuid'],expected_pool_mountpoint=p['pool_root'])
xmls={};attachments=[];sourcepaths=set();volume_maps={}
def resolve_volume(pool,volume):
 path=call(['sudo','virsh','vol-path','--pool',pool,volume]);xml=call(['sudo','virsh','vol-dumpxml','--pool',pool,volume]);root=ET.fromstring(xml);assert root.get('type')=='file' and root.findtext('target/path')==path,'Retained storage volume is not file-backed';volume_maps[pool+':'+volume]={'path':path,'xml':xml};return path
for name in names:
 for view,args in [('inactive',['--inactive'])]+([('live',[])] if states[name]=='running' else []):
  xml=call(['sudo','virsh','dumpxml',name]+args);xmls[name+':'+view]=xml;root=ET.fromstring(xml)
  resolved=domain_disks(xml,view,resolve_volume);attachments.extend(resolved);sourcepaths.update(v['path'] for v in resolved)
assert ET.fromstring(xmls[n['name']+':live']).findtext('uuid')==n['uuid']
# Enumerate metadata only, including diagnostic copies and retained/LSO files.
metadata_code="""import glob,json,os,stat,sys
paths=set(json.loads(sys.argv[1]));paths.update(glob.glob('/var/lib/libvirt/images/**/*.qcow2',recursive=True));assert len(paths)<200
out=[]
for path in sorted(paths):
 s=os.stat(path);out.append({'path':path,'realpath':os.path.realpath(path),'inode':s.st_ino,'device':s.st_dev,'regular_file':stat.S_ISREG(s.st_mode)})
print(json.dumps(out))"""
metadata=json.loads(call(['sudo','python3','-c',metadata_code,json.dumps(sorted(sourcepaths))]));by_path={v['path']:v for v in metadata};candidate=dict(by_path[attachment['path']]);before={k:candidate[k] for k in ['inode','device']}
for item in attachments:item.update({k:by_path[item['path']][k] for k in ['inode','device']})
info=json.loads(call(['sudo','qemu-img','info','--force-share','--output=json',candidate['path']]))
candidate.update({'filesystem_uuid':p['pool_filesystem_uuid'],'pool_mountpoint':p['pool_root'],'volume_id':binding['volume_id'],'format':info['format'],'virtual_size':info['virtual-size'],'backing_filename':info.get('backing-filename')})
ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/('known_hosts.master-'+str(index))),'-o','HostKeyAlias='+p['run']+'-master-'+str(index),'-o','ConnectTimeout=10','core@'+n['ip']]
guestcode="""import base64,json,pathlib,subprocess
scope={'__name__':'lvms_guest_capture'};exec(base64.b64decode('GUESTSOURCE'),scope)
boot=pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()
r=scope['collect'](by_id='/dev/disk/by-id/virtio-lvms-master-0-data',expected_serial='lvms-master-0-data',expected_hostname='master-0',expected_guest_uuid='GUESTUUID')
allblocks=subprocess.check_output(['lsblk','--json','--bytes','--tree','--paths','--output','NAME,PATH,TYPE,SIZE,SERIAL,MOUNTPOINTS,PKNAME'],text=True,timeout=30)
aliases={str(x):str(x.resolve()) for x in pathlib.Path('/dev/disk/by-id').glob('*')}
mounts={target:json.loads(subprocess.check_output(['findmnt','--json','--evaluate','--output','SOURCE,FSTYPE,TARGET','--target',target],text=True,timeout=30))['filesystems'][0] for target in ['/', '/sysroot']}
for mount in mounts.values():
 source=mount['source'].split('[',1)[0];mount['canonical_source']=str(pathlib.Path(source).resolve()) if source.startswith('/dev/') else source
assert pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()==boot
print(json.dumps({'capture':r,'allblocks':json.loads(allblocks),'aliases':aliases,'boot_id':boot,'mounts':mounts}))""".replace('GUESTSOURCE',base64.b64encode((staged/'collect_lvms_guest_disk.py').read_bytes()).decode()).replace('GUESTUUID',n['uuid']).replace('master-0','master-'+str(index))
command=['sudo','python3','-c','import base64;exec(base64.b64decode('+repr(base64.b64encode(guestcode.encode()).decode())+'))']
raw=call(ssh+[shlex.join(command)],120);guest=json.loads(raw);capture=guest['capture']
rootxml=ET.fromstring(xmls[n['name']+':live']);rootdisks=[d for d in rootxml.findall('./devices/disk') if d.get('device')=='disk' and d.find('source').get('file')==n['disk_path']];assert len(rootdisks)==1
rootpath='/dev/'+rootdisks[0].find('target').get('dev')
protected_guest=[]
raw_path=b/(phase+'-raw.json')
with raw_path.open('x') as f:json.dump({'at':dt.datetime.now(dt.timezone.utc).isoformat(),'guest':guest,'domain_xml':xmls,'metadata':metadata,'candidate':candidate,'source_sha256':hashes,'resolved_storage_volumes':volume_maps},f,indent=2);f.flush();os.fsync(f.fileno())
rootmount=guest['mounts']['/'];sysroot=guest['mounts']['/sysroot'];assert rootmount['target']=='/' and sysroot['target']=='/sysroot'
disks,rootrows=guest_disk_layout(guest['allblocks']['blockdevices'],rootpath,capture['device']['resolved_path'],rootmount['canonical_source'],rootmount['fstype'],sysroot['canonical_source'],sysroot['fstype'])
for row in rootrows:
 protected_guest.append(row['path'])
 if row.get('serial'):protected_guest.append(n['uuid'].lower()+':serial:'+row['serial'])
for alias,target in guest['aliases'].items():
 if target in protected_guest:protected_guest.append(alias)
after=json.loads(call(['sudo','python3','-c','import json,os,sys;s=os.stat(sys.argv[1]);print(json.dumps({"inode":s.st_ino,"device":s.st_dev}))',candidate['path']]))
for key,xml in xmls.items():
 name,view=key.split(':');assert call(['sudo','virsh','dumpxml',name]+(['--inactive'] if view=='inactive' else []))==xml,'Domain map changed during capture'
protected=[dict(v,backing_id='file:host:'+str(v['device'])+':'+str(v['inode'])) for v in metadata if v['path']!=candidate['path']]
host={'observed_at':dt.datetime.now(dt.timezone.utc).isoformat(),'guest_uuid':n['uuid'],'guest_boot_id':guest['boot_id'],'bound_volume_id':binding['volume_id'],'candidate':candidate,'candidate_stat_before':before,'candidate_stat_after':after,'other_guests_off':False,'domain_states':states,'registered_nodes':registered,'all_domains_captured':True,'candidate_attachments':[v for v in attachments if (v['inode'],v['device'])==(candidate['inode'],candidate['device'])],'protected_backings':protected,'protected_guest_device_ids':sorted(set(protected_guest)),'guest_all_disk_paths':sorted(d['path'] for d in disks),'guest_root_disk_paths':[rootpath],'source_sha256':hashes,'domain_xml':xmls,'resolved_storage_volumes':volume_maps,'host_lsblk':rows,'guest_additional_raw':guest}
assert states=={name:call(['sudo','virsh','domstate',name]) for name in names};registered_after=json.loads(call(oc+['get','nodes','-o','json']))['items'];assert {(v['metadata']['name'],v['metadata']['uid'],v['status']['nodeInfo']['bootID'],v['metadata']['labels'].get('operator-lab/lvms-data-admitted')) for v in registered}=={(v['metadata']['name'],v['metadata']['uid'],v['status']['nodeInfo']['bootID'],v['metadata']['labels'].get('operator-lab/lvms-data-admitted')) for v in registered_after},'Node identities or admissions changed during collection'
inventory=compose(p,index,attachment,capture,host,dt.datetime.now(dt.timezone.utc));assessment=evaluate(inventory,dt.datetime.now(dt.timezone.utc),300,'addition');assert assessment['assessment']=='Eligible snapshot',assessment['problems']
record={'observed_at':dt.datetime.now(dt.timezone.utc).isoformat(),'host':host,'guest':capture,'inventory':inventory,'assessment':assessment}
record_path=b/(phase+'-qualified.json')
with record_path.open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps({'receipt':str(record_path),'receipt_sha256':hashlib.sha256(record_path.read_bytes()).hexdigest(),'assessment':assessment['assessment'],'stage':'addition','guest_uuid':n['uuid'],'by_id':capture['device']['by_id_path'],'size_bytes':capture['device']['size_bytes'],'protected_backing_count':len(protected),'case_status':assessment['case_status']}))
'''.replace('__FILES__',payload).replace('__PHASE__',phase).replace('__INDEX__',str(args.index)),260)
with (HERE/(phase+'-summary.json')).open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
