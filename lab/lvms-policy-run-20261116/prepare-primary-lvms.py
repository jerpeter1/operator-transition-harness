import argparse,base64,json,os
from remote import python,HERE,ROOT
os.umask(0o077)
a=argparse.ArgumentParser();a.add_argument('phase',choices=['admit','create','inspect']);a.add_argument('--device-receipt');a.add_argument('--operator-receipt');args=a.parse_args()
names=['render_lvms_primary.py','render_lvms_fixture.py','lvms_node_admission.py','lvms_data_probe.py','lvms_io_server.py','lvms_record_archive.py','check_lvms_devices.py','collect_lvms_guest_disk.py','safe_storage.py']
files={n:base64.b64encode((ROOT/'repos/transition-readiness/lab'/('fresh-retained-run/safe_storage.py' if n=='safe_storage.py' else n)).read_bytes()).decode() for n in names};payload=base64.b64encode(json.dumps(files).encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,re,shlex,stat,subprocess,sys,time,xml.etree.ElementTree as ET
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());phase='__PHASE__';device_receipt=__DEVICE__;operator_receipt=__OPERATOR__
staged=b/'primary-source-v1';staged.mkdir(mode=0o700,exist_ok=True);assert not staged.is_symlink() and staged.resolve().parent==b.resolve();hashes={}
for name,encoded in json.loads(base64.b64decode('__FILES__')).items():
 raw=base64.b64decode(encoded);target=staged/name;assert not target.is_symlink() and target.resolve().parent==staged.resolve()
 if target.exists():assert target.is_file() and target.read_bytes()==raw,'Staged primary source changed'
 else:
  with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 hashes[name]=hashlib.sha256(raw).hexdigest()
sys.path.insert(0,str(staged));from render_lvms_primary import render
from lvms_node_admission import render as admission
from render_lvms_fixture import ADMISSION_LABEL
from check_lvms_devices import evaluate as assess_devices
from safe_storage import validate_owned_formatted_ebs_device
manifest=render(p['run'],[n['hostname'] for n in p['nodes']],['/dev/disk/by-id/virtio-lvms-master-'+str(i)+'-data' for i in range(3)],(staged/'lvms_data_probe.py').read_text(),(staged/'lvms_io_server.py').read_text(),(staged/'lvms_record_archive.py').read_text())
for obj in manifest['items']:obj['metadata'].setdefault('labels',{})['operator-lab/run']=p['run']
base=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=20s']
def call(args,data=None):
 r=subprocess.run(base+args,input=None if data is None else json.dumps(data),capture_output=True,text=True,timeout=35);return {'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
def get(kind,name=None,namespace=None,missing=False,allns=False):
 args=['get',kind]+([name] if name else [])+(['-n',namespace] if namespace else [])+(['-A'] if allns else [])+['-o','json']+(['--ignore-not-found'] if missing else []);r=call(args);assert r['exit']==0,'Prerequisite API read failed: '+kind;return json.loads(r['stdout']) if r['stdout'].strip() else None
def save(name,value):
 with (b/name).open('x') as f:json.dump(value,f,indent=2);f.flush();os.fsync(f.fileno())
def condition(obj,expected):
 actual={c['type']:c['status'] for c in obj['status']['conditions']};assert all(actual.get(k)==v for k,v in expected.items()),'Fresh platform gate failed'
def receipt(name,pattern):
 assert isinstance(name,str) and re.fullmatch(pattern,name);path=b/name;assert not path.is_symlink() and path.is_file();value=json.loads(path.read_bytes());stamp=dt.datetime.fromisoformat(value.get('observed_at',value.get('observed_utc','')));assert 0<=(dt.datetime.now(dt.timezone.utc)-stamp).total_seconds()<=300,'Evidence is stale';return value,hashlib.sha256(path.read_bytes()).hexdigest()
def timer_proof():
 path='/org/freedesktop/systemd1/unit/lab_2dautostop_2etimer';values={}
 for prop in ['TimersMonotonic','NextElapseUSecMonotonic','AccuracyUSec','Unit']:
  result=subprocess.run(['busctl','get-property','org.freedesktop.systemd1',path,'org.freedesktop.systemd1.Timer',prop],capture_output=True,text=True,timeout=10);assert result.returncode==0,'Native timer metadata unavailable';values[prop]=result.stdout.strip()
 assert shlex.split(values['Unit'])==['s','lab-autostop.service'],'Timer no longer triggers the native stop service'
 entries=shlex.split(values['TimersMonotonic']);next_parts=shlex.split(values['NextElapseUSecMonotonic']);accuracy=shlex.split(values['AccuracyUSec'])
 assert entries==['a(stt)','1','OnBootUSec','14400000000','14400000000'] and next_parts==['t','14400000000'] and accuracy[0]=='t' and 0<int(accuracy[1])<=60000000,'Original native four-hour timer contract changed'
 now=dt.datetime.now(dt.timezone.utc);deadline=now+dt.timedelta(seconds=14400-time.monotonic());window=json.loads((b/'window.json').read_bytes());assert deadline>=dt.datetime.fromisoformat(window['deadline_utc'])+dt.timedelta(minutes=10),'Native stop deadline does not protect declared parking window'
 return {'at':now.isoformat(),'native_stop_utc':deadline.isoformat(),'host_boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'raw':values}
def bind_device_receipt(devices,node):
 expected=p['nodes'][0];inventory=devices['inventory'];assert assess_devices(inventory,dt.datetime.now(dt.timezone.utc),300,'sno')['assessment']=='Eligible snapshot'
 assert len(inventory['nodes'])==1;item=inventory['nodes'][0];assert item['node']==expected['hostname'] and item['guest_uuid'].lower()==expected['uuid'].lower() and item['role']=='initial' and len(item['devices'])==1
 normalized=item['devices'][0];serial='lvms-master-0-data';byid='/dev/disk/by-id/virtio-'+serial;path=str(pathlib.Path(p['pool_root'])/'master-0-lvms-data.qcow2');guest=devices['guest'];host=devices['host'];candidate=host['candidate'];attachment=json.loads((b/'sno-data-disk-attached.json').read_bytes());volume=json.loads((b/'volume-binding.json').read_bytes())
 assert normalized['path']==byid and guest['device']['by_id_path']==byid and guest['device']['serial']==serial and guest['device']['size_bytes']==10737418240
 assert guest['identity']['hostname']==expected['hostname'] and guest['identity']['guest_uuid'].lower()==expected['uuid'].lower() and host['guest_uuid'].lower()==expected['uuid'].lower()
 assert guest['identity']['boot_id']==host['guest_boot_id']==node['status']['nodeInfo']['bootID']
 assert candidate['path']==candidate['realpath']==attachment['path']==path and attachment['guest_uuid'].lower()==expected['uuid'].lower() and attachment['serial']==serial
 assert candidate['filesystem_uuid']==p['pool_filesystem_uuid'] and candidate['pool_mountpoint']==p['pool_root'] and candidate['volume_id']==host['bound_volume_id']==volume['volume_id']
 assert normalized['backing_id']=='file:'+p['pool_filesystem_uuid']+':'+str(candidate['device'])+':'+str(candidate['inode'])
 return byid,path,serial
def live_data(devices,node,label):
 byid,path,serial=bind_device_receipt(devices,node);candidate=devices['host']['candidate'];expected=p['nodes'][0]
 rows=json.loads(subprocess.check_output(['sudo','lsblk','--json','--bytes','--output','NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME'],text=True));volume=json.loads((b/'volume-binding.json').read_bytes());validate_owned_formatted_ebs_device(volume['volume_id'],rows,volume['root_volume_id'],recorded_fs_uuid=p['pool_filesystem_uuid'],expected_pool_mountpoint=p['pool_root'])
 meta=json.loads(subprocess.check_output(['sudo','python3','-c','import json,os,stat,sys;s=os.stat(sys.argv[1]);print(json.dumps({"regular_file":stat.S_ISREG(s.st_mode),"realpath":os.path.realpath(sys.argv[1]),"inode":s.st_ino,"device":s.st_dev}))',path],text=True));assert meta['regular_file'] and meta['realpath']==path and meta['inode']==candidate['inode'] and meta['device']==candidate['device'],'Host disk identity changed before consumption'
 for flags in [[],['--inactive']]:
  xml=ET.fromstring(subprocess.check_output(['sudo','virsh','dumpxml',expected['name']]+flags,text=True));assert xml.findtext('uuid')==expected['uuid'];disks=[d for d in xml.findall('./devices/disk') if d.get('device')=='disk'];assert len(disks)==2 and {d.find('source').get('file') for d in disks}=={path,expected['disk_path']}
  selected=[d for d in disks if d.find('source').get('file')==path];assert len(selected)==1 and selected[0].findtext('serial')==serial and selected[0].find('readonly') is None
 raw=(staged/'collect_lvms_guest_disk.py').read_bytes();assert hashlib.sha256(raw).hexdigest()==devices['host']['source_sha256']['collect_lvms_guest_disk.py']
 code="import base64,json,pathlib;scope={'__name__':'lvms_live_blank'};exec(base64.b64decode("+repr(base64.b64encode(raw).decode())+"),scope)\n"
 code+="r=scope['collect'](by_id="+repr(byid)+",expected_serial="+repr(serial)+",expected_hostname="+repr(expected['hostname'])+",expected_guest_uuid="+repr(expected['uuid'])+")\n"
 code+="paths=['/dev/disk/by-id/virtio-lvms-master-'+str(i)+'-data' for i in range(3)];aliases={v:{'exists':pathlib.Path(v).exists() or pathlib.Path(v).is_symlink(),'resolved':str(pathlib.Path(v).resolve())} for v in paths};print(json.dumps({'capture':r,'aliases':aliases,'boot_after':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()}))"
 ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/'known_hosts.master-0'),'-o','HostKeyAlias='+p['run']+'-master-0','-o','ConnectTimeout=10','core@'+expected['ip']]
 argv=['sudo','python3','-c','import base64;exec(base64.b64decode('+repr(base64.b64encode(code.encode()).decode())+'))'];result=subprocess.run(ssh+[shlex.join(argv)],capture_output=True,text=True,timeout=120);assert result.returncode==0,'Live guest blankness query failed';value=json.loads(result.stdout)
 save('primary-live-disk-'+label+'.json',{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'capture':value,'host_device':meta['device'],'host_inode':meta['inode'],'timer':timer_proof()})
 capture=value['capture'];assert capture['assessment']=='Eligible snapshot' and capture['identity']['boot_id']==value['boot_after']==node['status']['nodeInfo']['bootID'] and capture['device']['resolved_path']==devices['guest']['device']['resolved_path'],'Live blank disk no longer matches qualified inventory'
 assert value['aliases'][byid]['exists'] and value['aliases'][byid]['resolved']==capture['device']['resolved_path']
 for i in (1,2):assert not value['aliases']['/dev/disk/by-id/virtio-lvms-master-'+str(i)+'-data']['exists'],'Future-node path unexpectedly resolves on initial node'
 after=get('node',expected['hostname']);assert after['metadata']['uid']==node['metadata']['uid'] and after['status']['nodeInfo']['bootID']==node['status']['nodeInfo']['bootID'],'Node identity changed during final blankness check'
 return after

def gate():
 assert not (b/'first-mutation.json').exists(),'Initial setup cannot edit an active transition'
 assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
 window=json.loads((b/'window.json').read_bytes());assert (dt.datetime.fromisoformat(window['parking_start_utc'])-dt.datetime.now(dt.timezone.utc)).total_seconds()>1200,'Insufficient setup window'
 for name in filter(None,subprocess.check_output(['sudo','virsh','list','--all','--name'],text=True).splitlines()):
  if name!=p['nodes'][0]['name']:assert subprocess.check_output(['sudo','virsh','domstate',name],text=True).strip()=='shut off'
 cv=get('clusterversion','version');condition(cv,{'Available':'True','Progressing':'False','Failing':'False'});assert cv['status']['history'][0]['state']=='Completed' and cv['status']['desired']['image'].endswith('@sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c')
 for op in get('clusteroperators')['items']:condition(op,{'Available':'True','Progressing':'False','Degraded':'False'})
 nodes=get('nodes')['items'];assert len(nodes)==1;node=nodes[0];assert node['metadata']['name']==p['nodes'][0]['hostname'] and node['status']['nodeInfo']['systemUUID'].lower()==p['nodes'][0]['uuid'].lower();condition(node,{'Ready':'True','MemoryPressure':'False','DiskPressure':'False','PIDPressure':'False'})
 devices,dh=receipt(device_receipt,r'initial-device-[0-9TZ]+-qualified\.json');assert devices['assessment']['assessment']=='Eligible snapshot' and devices['host']['guest_boot_id']==node['status']['nodeInfo']['bootID']
 runtime,rh=receipt(operator_receipt,r'operator-runtime-[0-9TZ]+-qualified\.json');assert runtime['assessment']=='Operator snapshot qualified' and runtime['node_uid']==node['metadata']['uid'] and runtime['node_boot_id']==node['status']['nodeInfo']['bootID']
 csv=get('clusterserviceversion','lvms-operator.v5.0.0','openshift-lvm-storage');assert csv['metadata']['uid']==runtime['csv_uid'] and csv['status']['phase']=='Succeeded'
 assert get('lvmclusters',allns=True)['items']==[],'An LVMCluster already exists; inspect it before any setup action'
 bind_device_receipt(devices,node);native_timer=timer_proof()
 node=live_data(devices,node,phase+'-gate')
 return node,{'native_timer':native_timer,'at':dt.datetime.now(dt.timezone.utc).isoformat(),'node_uid':node['metadata']['uid'],'boot_id':node['status']['nodeInfo']['bootID'],'device_receipt':device_receipt,'device_sha256':dh,'operator_receipt':operator_receipt,'operator_sha256':rh,'source_sha256':hashes},devices
def validate_class_response(value,requested):
 assert value['kind']=='LVMCluster' and value['metadata']['namespace']=='openshift-lvm-storage' and value['metadata']['name']=='operator-lab'
 actual=value['spec']['storage']['deviceClasses'];wanted=requested['spec']['storage']['deviceClasses'];assert len(actual)==len(wanted)==1;actual=actual[0];wanted=wanted[0]
 for key in ['name','default','fstype','nodeSelector']:assert actual.get(key)==wanted[key],'LVMCluster webhook changed safety-critical '+key
 selector=actual['deviceSelector'];assert selector.get('optionalPaths')==wanted['deviceSelector']['optionalPaths'] and selector.get('forceWipeDevicesAndDestroyAllData') is False and not selector.get('paths') and not selector.get('excludePaths'),'LVMCluster device scope/wipe behavior differs'

if phase=='admit':
 assert not (b/'initial-node-admission-intent.json').exists(),'Admission already attempted; inspect existing result'
 node,proof,devices=gate();preview=admission(node,p['run'],p['nodes'][0]['hostname']);args=['patch','node',node['metadata']['name'],'--type=json','-p',json.dumps(preview['patch']),'-o','json'];dry=call(args+['--dry-run=server']);save('initial-node-admission-dry-run.json',dry);assert dry['exit']==0,'Admission preview refused'
 save('initial-node-admission-intent.json',{'node':node,'preview':preview,'gate':proof});actual=call(args);save('initial-node-admission-result.json',actual);assert actual['exit']==0,'Admission failed; inspect actual Node identity before any retry';value=json.loads(actual['stdout']);assert value['metadata']['uid']==node['metadata']['uid'] and value['metadata']['labels'][ADMISSION_LABEL]==p['run'] and all(value['metadata']['labels'].get(k)==v for k,v in node['metadata']['labels'].items())
 print(json.dumps({'admitted_node':value['metadata']['name'],'uid':value['metadata']['uid'],'label':ADMISSION_LABEL,'value':p['run'],'lvmcluster_created':False,'case_status':'Not run'}))
elif phase=='create':
 assert not (b/'primary-create-intent.json').exists(),'Inspect partial resource creation; never replay blindly'
 node,proof,devices=gate();assert node['metadata']['labels'].get(ADMISSION_LABEL)==p['run'] and (b/'initial-node-admission-result.json').exists()
 assert get('storageclass','lvms-labvg',missing=True) is None,'Expected primary StorageClass name is occupied'
 for obj in manifest['items']:assert get(obj['kind'],obj['metadata']['name'],obj['metadata'].get('namespace'),True) is None,'Existing primary resource is not owned by this creation'
 save('primary-create-intent.json',{'manifest':manifest,'gate':proof,'at':dt.datetime.now(dt.timezone.utc).isoformat()})
 namespace=manifest['items'][0];assert namespace['kind']=='Namespace';results=[]
 dry=call(['create','--dry-run=server','-f','-','-o','json'],namespace);save('primary-create-0-dry-run.json',dry);assert dry['exit']==0
 actual=call(['create','-f','-','-o','json'],namespace);save('primary-create-0-result.json',actual);assert actual['exit']==0;created_ns=json.loads(actual['stdout']);results.append({'kind':'Namespace','name':created_ns['metadata']['name'],'uid':created_ns['metadata']['uid']})
 deadline=time.monotonic()+60
 while True:
  current=get('namespace',namespace['metadata']['name']);assert current['metadata']['uid']==created_ns['metadata']['uid']
  if current['metadata'].get('annotations',{}).get('openshift.io/sa.scc.uid-range'):break
  assert time.monotonic()<deadline,'Namespace SCC allocation did not appear; no data class created';time.sleep(2)
 for obj in manifest['items']:
  if obj['kind']!='Deployment':continue
  pod={'apiVersion':'v1','kind':'Pod','metadata':{'name':obj['metadata']['name']+'-security-preview','namespace':obj['metadata']['namespace']},'spec':obj['spec']['template']['spec']};dry=call(['create','--dry-run=server','-f','-','-o','json'],pod);save('primary-security-'+obj['metadata']['name']+'.json',dry);assert dry['exit']==0,'Restricted workload admission refused; no data class created'
  value=json.loads(dry['stdout']);assert value['metadata']['annotations']['openshift.io/scc'] in ('restricted-v2','restricted-v3'),'Expected restricted workload SCC'
 # Resolve all server previews before creating the LVMCluster or starting consumption.
 for index,obj in enumerate(manifest['items'][1:],1):
  dry=call(['create','--dry-run=server','-f','-','-o','json'],obj);save('primary-create-'+str(index)+'-dry-run.json',dry);assert dry['exit']==0,'Primary resource preview refused; no data class created'
  if obj['kind']=='LVMCluster':validate_class_response(json.loads(dry['stdout']),obj)
 live_data(devices,node,'before-consumption')
 assert get('node',p['nodes'][0]['hostname'])['metadata']['labels'].get(ADMISSION_LABEL)==p['run']
 for index,obj in enumerate(manifest['items'][1:],1):
  actual=call(['create','-f','-','-o','json'],obj);save('primary-create-'+str(index)+'-result.json',actual);assert actual['exit']==0,'Partial primary creation; inspect exact recorded resources before resuming';value=json.loads(actual['stdout']);assert value['metadata']['labels']['operator-lab/run']==p['run']
  if obj['kind']=='LVMCluster':validate_class_response(value,obj)
  results.append({'kind':value['kind'],'name':value['metadata']['name'],'uid':value['metadata']['uid']})
 save('primary-create-complete.json',{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'resources':results,'source_sha256':hashes});print(json.dumps({'created':results,'case_status':'Not run','baseline_started':False}))
else:
 out={'at':dt.datetime.now(dt.timezone.utc).isoformat()}
 for key,kind,name,namespace in [('cluster','lvmcluster','operator-lab','openshift-lvm-storage'),('claim','pvc','continuity','operator-lab-lvms'),('class','storageclass','lvms-labvg',None),('service','service','lvms-io','operator-lab-lvms')]:out[key]=get(kind,name,namespace,True)
 out['pods']=get('pods',namespace='operator-lab-lvms')['items'];stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');save('primary-inspect-'+stamp+'.json',out)
 print(json.dumps({'at':out['at'],'lvm_status':None if out['cluster'] is None else out['cluster'].get('status'),'claim_phase':None if out['claim'] is None else out['claim'].get('status',{}).get('phase'),'node_port':None if out['service'] is None else out['service']['spec']['ports'][0].get('nodePort'),'pods':[{'name':v['metadata']['name'],'phase':v.get('status',{}).get('phase'),'node':v['spec'].get('nodeName'),'conditions':[{k:c.get(k) for k in ['type','status','reason']} for c in v.get('status',{}).get('conditions',[]) if c['type']=='Ready']} for v in out['pods']]}))
'''.replace('__PHASE__',args.phase).replace('__DEVICE__',repr(args.device_receipt)).replace('__OPERATOR__',repr(args.operator_receipt)).replace('__FILES__',payload),500)
if args.phase!='inspect':
 with (HERE/('primary-'+args.phase+'-summary.json')).open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
