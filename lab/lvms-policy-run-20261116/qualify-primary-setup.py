import argparse,base64,json,os
from remote import python,HERE,ROOT
os.umask(0o077);a=argparse.ArgumentParser();a.add_argument('--refresh',action='store_true');args=a.parse_args()
names=['lvms_io_observer.py','lvms_data_probe.py','check_lvms_io_observation.py','check_lvms_volume_identity.py'];payload=base64.b64encode(json.dumps({n:base64.b64encode((ROOT/'repos/transition-readiness/lab'/n).read_bytes()).decode() for n in names}).encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess,sys
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());refresh=__REFRESH__;assert not (b/'first-mutation.json').exists();staged=b/'setup-qualification-source-v1';staged.mkdir(mode=0o700,exist_ok=True);assert not staged.is_symlink() and staged.resolve().parent==b.resolve();hashes={}
for name,encoded in json.loads(base64.b64decode('__FILES__')).items():
 raw=base64.b64decode(encoded);target=staged/name;assert not target.is_symlink()
 if target.exists():assert target.read_bytes()==raw,'Setup qualification source changed'
 else:
  with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 hashes[name]=hashlib.sha256(raw).hexdigest()
sys.path.insert(0,str(staged));from check_lvms_volume_identity import evaluate as volume_evaluate
from check_lvms_io_observation import evaluate as io_evaluate
base=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=15s'];ns='operator-lab-lvms';stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');evidence=[]
def save(name,value):
 path=b/name
 with path.open('x') as f:json.dump(value,f,indent=2);f.flush();os.fsync(f.fileno())
 evidence.append(name);return path
def command(args,timeout=22):
 r=subprocess.run(base+args,capture_output=True,text=True,timeout=timeout);assert r.returncode==0,'Read-only setup capture failed: '+args[0];return r.stdout
def get(kind,name=None,namespace=None):return json.loads(command(['get',kind]+([name] if name else [])+(['-n',namespace] if namespace else [])+['-o','json']))
def current():
 claim=get('pvc','continuity',ns);assert claim['metadata']['uid']=='6cf220a7-ba44-49c8-948d-3e9da1617294';pv=get('pv',claim['spec']['volumeName']);sc=get('storageclass','lvms-labvg');cluster=get('lvmcluster','operator-lab','openshift-lvm-storage');assert cluster['metadata']['uid']=='61321bd3-0fb3-430b-acb6-f814f5be8189' and cluster['status']['ready'] is True and cluster['status']['state']=='Ready'
 status=cluster['status']['deviceClassStatuses'];assert len(status)==1 and status[0]['name']=='labvg' and len(status[0]['nodeStatus'])==1 and status[0]['nodeStatus'][0]['node']=='master-0' and status[0]['nodeStatus'][0]['devices']==['/dev/vda'] and status[0]['nodeStatus'][0]['status']=='Ready'
 pods=get('pods',namespace=ns)['items'];selected={}
 for app in ['lvms-io','lvms-reader']:
  rows=[v for v in pods if v['metadata'].get('labels',{}).get('app')==app and v['metadata']['labels'].get('operator-lab/run')==p['run'] and not v['metadata'].get('deletionTimestamp')];assert len(rows)==1;v=rows[0];assert v['status']['phase']=='Running' and v['spec']['nodeName']=='master-0' and any(c['type']=='Ready' and c['status']=='True' for c in v['status']['conditions']),'Both independent workloads must be Ready'
  assert v['metadata']['annotations']['openshift.io/scc'] in ('restricted-v2','restricted-v3') and v['spec']['automountServiceAccountToken'] is False
  assert len(v['spec']['containers'])==1;c=v['spec']['containers'][0];assert c['image']=='registry.access.redhat.com/ubi9/python-312@sha256:b93a97b7a4728f6cf2df2e760837a429290ba77f3d41cb495f5f3f7090a0ea7b' and c['securityContext']['allowPrivilegeEscalation'] is False and c['securityContext']['readOnlyRootFilesystem'] is True and c['securityContext']['capabilities']['drop']==['ALL']
  m=next(m for m in c['volumeMounts'] if m['name']=='data');assert m['mountPath']=='/data' and m.get('readOnly',False)==(app=='lvms-reader');selected[app]=v
 service=get('service','lvms-io',ns);node=get('node','master-0');assert node['status']['nodeInfo']['systemUUID'].lower()==p['nodes'][0]['uuid'].lower()
 return {'schema':'lvms-volume-identity-capture-v1','captured_at':dt.datetime.now(dt.timezone.utc).isoformat(),'pvc':claim,'pv':pv,'storage_class':sc,'pod':selected['lvms-io']},selected,service,cluster,node
before,apps,service,cluster,node=current();contract={'schema':'lvms-volume-identity-contract-v1','pvc_namespace':ns,'pvc_name':'continuity','pv_name':before['pv']['metadata']['name'],'storage_class_name':'lvms-labvg','initial_node':'master-0'}
if not refresh:
 save('primary-initial-volume-contract.json',contract);save('primary-initial-volume-identity.json',before)
else:
 contract=json.loads((b/'primary-initial-volume-contract.json').read_bytes());original=json.loads((b/'primary-initial-volume-identity.json').read_bytes());assert volume_evaluate(contract,original,before)['verdict']=='Observed'
proof={}
program="import json,os;rows=[v.split() for v in open('/proc/self/mountinfo') if v.split()[4]=='/data'];assert len(rows)==1;print(json.dumps({'uid':os.getuid(),'device':os.stat('/data').st_dev,'readonly':bool(os.statvfs('/data').f_flag & os.ST_RDONLY),'mountinfo':rows[0]}))"
for app,pod in apps.items():
 value=json.loads(command(['exec','-n',ns,pod['metadata']['name'],'-c',pod['spec']['containers'][0]['name'],'--','python3','-c',program]));assert value['uid']>0 and value['readonly']==(app=='lvms-reader');proof[app]={'pod_uid':pod['metadata']['uid'],**value}
assert proof['lvms-io']['device']==proof['lvms-reader']['device'],'Independent mounts are not the same filesystem';mountfile='setup-mount-proof-'+stamp+'.json';save(mountfile,proof)
url='http://'+p['nodes'][0]['ip']+':'+str(service['spec']['ports'][0]['nodePort']);io_contract={'run_id':p['run'],'duration_seconds':30,'interval_seconds':1,'sequence_offset':1000000000,'observer_source_sha256':hashes['lvms_io_observer.py']}
if not refresh:
 assert not (b/'setup-io-observation.jsonl').exists();save('setup-io-contract.json',io_contract)
 observer=['python3',str(staged/'lvms_io_observer.py'),'--url',url,'--run-id',p['run'],'--output',str(b/'setup-io-observation.jsonl'),'--duration','30','--interval','1','--timeout','5','--max-in-flight','6','--sequence-offset','1000000000']
 r=subprocess.run(observer,capture_output=True,text=True,timeout=50);save('setup-io-command-result.json',{'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'command':observer});assert r.returncode==0,'Preserve original setup probe; no reset/restart'
else:assert json.loads((b/'setup-io-contract.json').read_bytes())==io_contract and json.loads((b/'setup-io-command-result.json').read_bytes())['exit']==0
reader=apps['lvms-reader'];archive=command(['exec','-n',ns,reader['metadata']['name'],'-c','reader','--','python3','/probe/lvms_record_archive.py','--data-dir','/data','--run-id',p['run']],60);archive_name='setup-record-archive-'+stamp+'.jsonl'
with (b/archive_name).open('xb') as f:f.write(archive.encode());f.flush();os.fsync(f.fileno())
evidence.append(archive_name);io=io_evaluate(io_contract,(b/'setup-io-observation.jsonl').read_bytes(),archive.encode());assert io['assessment']=='Observed' and io['counts']['successful_acknowledgements']==30 and io['counts']['failed_requests']==0 and io['counts']['missed_slots']==0,io
after,apps_after,_,_,_=current();identity=volume_evaluate(contract,json.loads((b/'primary-initial-volume-identity.json').read_bytes()),after);assert identity['verdict']=='Observed',identity
current_name='setup-current-identity-'+stamp+'.json';save(current_name,after);report_name='setup-qualification-'+stamp+'.json';save(report_name,{'io':io,'identity':identity,'source_sha256':hashes,'scope':'Initial setup only; main3hclock not started; allLVMS cases Not run'})
evidence+=['primary-initial-volume-contract.json','primary-initial-volume-identity.json','setup-io-contract.json','setup-io-observation.jsonl','setup-io-command-result.json'];evidence=sorted(set(evidence))
result={'schema':'lvms-primary-setup-qualified-v1','run':p['run'],'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'qualification_pass':True,'identity_contract':contract,'identity_capture_filename':current_name,'evidence_sha256':{name:hashlib.sha256((b/name).read_bytes()).hexdigest() for name in evidence},'read_only_mount_verified':True,'successful_setup_acknowledgements':30,'sequence_offset':1000000000,'io_report_filename':report_name,'scope':'Pre-baseline setup only; LVMS-01/02/03 Not run'}
receipt='primary-setup-qualified-'+stamp+'.json';save(receipt,result);print(json.dumps({'receipt':receipt,'sha256':hashlib.sha256((b/receipt).read_bytes()).hexdigest(),'setup_acknowledgements':30,'independent_reader_readonly':True,'pvc_uid':after['pvc']['metadata']['uid'],'pv_uid':after['pv']['metadata']['uid'],'volume_handle':after['pv']['spec']['csi']['volumeHandle'],'main_observation_started':False,'case_status':'Not run'}))
'''.replace('__REFRESH__',repr(args.refresh)).replace('__FILES__',payload),240)
with (HERE/('setup-qualified-'+r['receipt'])).open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
