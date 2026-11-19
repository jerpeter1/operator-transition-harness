import argparse,base64,json,os
from remote import python,HERE,ROOT
os.umask(0o077)
a=argparse.ArgumentParser();a.add_argument('phase',choices=['admit','create','inspect']);a.add_argument('--device-receipt');a.add_argument('--operator-receipt');args=a.parse_args()
names=['render_lvms_primary.py','render_lvms_fixture.py','lvms_node_admission.py','lvms_data_probe.py','lvms_io_server.py','lvms_record_archive.py']
files={n:base64.b64encode((ROOT/'repos/transition-readiness/lab'/n).read_bytes()).decode() for n in names};payload=base64.b64encode(json.dumps(files).encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,re,subprocess,sys,time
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
 return node,{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'node_uid':node['metadata']['uid'],'boot_id':node['status']['nodeInfo']['bootID'],'device_receipt':device_receipt,'device_sha256':dh,'operator_receipt':operator_receipt,'operator_sha256':rh,'source_sha256':hashes}
if phase=='admit':
 assert not (b/'initial-node-admission-intent.json').exists(),'Admission already attempted; inspect existing result'
 node,proof=gate();preview=admission(node,p['run'],p['nodes'][0]['hostname']);args=['patch','node',node['metadata']['name'],'--type=json','-p',json.dumps(preview['patch']),'-o','json'];dry=call(args+['--dry-run=server']);save('initial-node-admission-dry-run.json',dry);assert dry['exit']==0,'Admission preview refused'
 save('initial-node-admission-intent.json',{'node':node,'preview':preview,'gate':proof});actual=call(args);save('initial-node-admission-result.json',actual);assert actual['exit']==0,'Admission failed; inspect actual Node identity before any retry';value=json.loads(actual['stdout']);assert value['metadata']['uid']==node['metadata']['uid'] and value['metadata']['labels'][ADMISSION_LABEL]==p['run'] and all(value['metadata']['labels'].get(k)==v for k,v in node['metadata']['labels'].items())
 print(json.dumps({'admitted_node':value['metadata']['name'],'uid':value['metadata']['uid'],'label':ADMISSION_LABEL,'value':p['run'],'lvmcluster_created':False,'case_status':'Not run'}))
elif phase=='create':
 assert not (b/'primary-create-intent.json').exists(),'Inspect partial resource creation; never replay blindly'
 node,proof=gate();assert node['metadata']['labels'].get(ADMISSION_LABEL)==p['run'] and (b/'initial-node-admission-result.json').exists()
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
 for index,obj in enumerate(manifest['items'][1:],1):
  actual=call(['create','-f','-','-o','json'],obj);save('primary-create-'+str(index)+'-result.json',actual);assert actual['exit']==0,'Partial primary creation; inspect exact recorded resources before resuming';value=json.loads(actual['stdout']);assert value['metadata']['labels']['operator-lab/run']==p['run'];results.append({'kind':value['kind'],'name':value['metadata']['name'],'uid':value['metadata']['uid']})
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
