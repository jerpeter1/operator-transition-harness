import argparse,base64,json,os
from remote import python,HERE,ROOT
os.umask(0o077)
a=argparse.ArgumentParser();a.add_argument('phase',choices=['create','inspect','approve']);a.add_argument('--device-receipt');args=a.parse_args()
files={'lvms_operator_install.py':base64.b64encode((ROOT/'repos/transition-readiness/lab/lvms_operator_install.py').read_bytes()).decode(),'release-candidate.json':base64.b64encode((ROOT/'repos/transition-readiness/fixtures/lvms-data/release-candidate.json').read_bytes()).decode()}
payload=base64.b64encode(json.dumps(files).encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,re,subprocess,sys,yaml
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());phase='__PHASE__';device_receipt=__DEVICE__
staged=b/'olm-setup-source-v2';staged.mkdir(mode=0o700,exist_ok=True);assert not staged.is_symlink() and staged.is_dir() and staged.resolve().parent==b.resolve(),'Staged source directory escaped run';hashes={}
for name,encoded in json.loads(base64.b64decode('__FILES__')).items():
 raw=base64.b64decode(encoded);target=staged/name
 assert not target.is_symlink() and target.resolve().parent==staged.resolve(),'Staged source path escaped'
 if target.exists():
  assert target.is_file(),'Staged source is not a regular file'
  fd=os.open(target,os.O_RDONLY|os.O_NOFOLLOW)
  with os.fdopen(fd,'rb') as checked:previous=checked.read()
  assert previous==raw,'Staged OLM source differs'
 else:
  with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 hashes[name]=hashlib.sha256(raw).hexdigest()
sys.path.insert(0,str(staged));from lvms_operator_install import binding,render,check_plan,resolve_csv_manifest
candidate=binding(staged/'release-candidate.json');ns=candidate['installation_namespace'];base=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=20s']
def command(args,data=None):
 r=subprocess.run(base+args,input=json.dumps(data) if data is not None else None,capture_output=True,text=True,timeout=35)
 return {'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
def get(kind,name=None,namespace=None,missing=False):
 args=['get',kind]+([name] if name else [])+(['-n',namespace] if namespace else [])+['-o','json']+(['--ignore-not-found'] if missing else [])
 r=command(args);assert r['exit']==0,'Read-only OLM prerequisite query failed: '+kind
 return json.loads(r['stdout']) if r['stdout'].strip() else None
def save(name,value):
 with (b/name).open('x') as f:json.dump(value,f,indent=2);f.flush();os.fsync(f.fileno())
def conditions(obj,wanted):
 actual={c['type']:c['status'] for c in obj['status']['conditions']};assert all(actual.get(k)==v for k,v in wanted.items()),'Platform condition gate failed'
def healthy():
 window=json.loads((b/'window.json').read_bytes());remaining=(dt.datetime.fromisoformat(window['parking_start_utc'])-dt.datetime.now(dt.timezone.utc)).total_seconds();assert remaining>(2400 if phase=='create' else 1800),'Insufficient setup window; preserve healthy SNO for next window'
 assert not (b/'first-mutation.json').exists() and json.loads((b/'actual-image-policy-qualified-v2.json').read_bytes())['qualified'] is True
 assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
 cv=get('clusterversion','version');conditions(cv,{'Available':'True','Progressing':'False','Failing':'False'});assert cv['status']['desired']['image']==candidate['platform']['image'] and cv['status']['history'][0]['state']=='Completed'
 nodes=get('nodes')['items'];assert len(nodes)==1 and nodes[0]['metadata']['name']==p['nodes'][0]['hostname'];conditions(nodes[0],{'Ready':'True','MemoryPressure':'False','DiskPressure':'False','PIDPressure':'False'})
 operators=get('clusteroperators')['items'];assert operators
 for obj in operators:conditions(obj,{'Available':'True','Progressing':'False','Degraded':'False'})
 for node in p['nodes'][1:]:assert subprocess.check_output(['sudo','virsh','domstate',node['name']],text=True).strip()=='shut off'
 assert isinstance(device_receipt,str) and re.fullmatch(r'initial-device-[0-9TZ]+-qualified\.json',device_receipt)
 path=b/device_receipt;assert not path.is_symlink();device=json.loads(path.read_bytes());assert device['assessment']['assessment']=='Eligible snapshot'
 stamp=dt.datetime.fromisoformat(device['observed_at']);assert 0<=(dt.datetime.now(dt.timezone.utc)-stamp).total_seconds()<=300,'Fresh blank-device binding required'
 assert device['inventory']['nodes'][0]['guest_uuid']==p['nodes'][0]['uuid']
 return {'cv_uid':cv['metadata']['uid'],'cv_resource_version':cv['metadata']['resourceVersion'],'node_uid':nodes[0]['metadata']['uid'],'device_receipt':device_receipt,'device_receipt_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
if phase=='create':
 assert not (b/'olm-create-intent.json').exists(),'Inspect partial creation before resuming'
 gate=healthy();manifest=render(candidate)
 for obj in manifest['items']:obj['metadata'].setdefault('labels',{})['operator-lab/run']=p['run']
 for obj in manifest['items']:assert get(obj['kind'],obj['metadata']['name'],obj['metadata'].get('namespace'),True) is None,'Existing resource is not owned by this create action'
 save('olm-create-intent.json',{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'manifest':manifest,'source_sha256':hashes,'gate':gate})
 results=[]
 for index,obj in enumerate(manifest['items']):
  dry=command(['create','--dry-run=server','-f','-','-o','json'],obj);save('olm-create-'+str(index)+'-dry-run.json',dry);assert dry['exit']==0,'Server preview refused; inspect partial create'
  actual=command(['create','-f','-','-o','json'],obj);save('olm-create-'+str(index)+'-result.json',actual);assert actual['exit']==0,'Create failed; inspect exact resource before resuming'
  value=json.loads(actual['stdout']);assert value['metadata']['labels']['operator-lab/run']==p['run'];results.append({'kind':value['kind'],'name':value['metadata']['name'],'uid':value['metadata']['uid']})
 save('olm-create-complete.json',{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'resources':results,'source_sha256':hashes});print(json.dumps({'created':results,'approval':'Manual','operator_installed':False}))
else:
 sub=get('subscription','operator-lab-lvms',ns,True);csv=get('clusterserviceversion',candidate['csv'],ns,True)
 result={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'subscription':None if sub is None else {'uid':sub['metadata']['uid'],'state':sub.get('status',{}).get('state'),'currentCSV':sub.get('status',{}).get('currentCSV'),'installedCSV':sub.get('status',{}).get('installedCSV'),'installPlanRef':sub.get('status',{}).get('installPlanRef')},'csv_phase':None if csv is None else csv.get('status',{}).get('phase')}
 plan=None;configmaps={};resolved_csv=None;csv_evidence=None;catalog=get('catalogsource','operator-lab-lvms-catalog','openshift-marketplace')
 if sub and sub.get('status',{}).get('installPlanRef',{}).get('name'):
  ref=sub['status']['installPlanRef'];assert ref.get('namespace',ns)==ns;plan=get('installplan',ref['name'],ns)
  csv_steps=[v['resource'] for v in plan.get('status',{}).get('plan',[]) if v['resource']['kind']=='ClusterServiceVersion']
  if len(csv_steps)==1:
   manifest_ref=json.loads(csv_steps[0]['manifest'])
   if manifest_ref.get('kind')=='ConfigMap':
    assert manifest_ref.get('namespace')=='openshift-marketplace' and manifest_ref.get('catalogSourceName')=='operator-lab-lvms-catalog' and manifest_ref.get('catalogSourceNamespace')=='openshift-marketplace' and re.fullmatch('[a-z0-9.-]+',manifest_ref.get('name',''))
    cm=get('configmap',manifest_ref['name'],manifest_ref['namespace']);configmaps[(manifest_ref['namespace'],manifest_ref['name'])]=cm
  result['plan_check']=check_plan(plan,candidate,bundle_configmaps=configmaps,catalog_uid=catalog['metadata']['uid'],parse_manifest=yaml.safe_load);result['plan_name']=plan['metadata']['name'];result['approved']=plan['spec']['approved']
  if result['plan_check']['assessment']=='Eligible manual plan':resolved_csv,csv_evidence=resolve_csv_manifest(csv_steps[0],candidate,bundle_configmaps=configmaps,catalog_uid=catalog['metadata']['uid'],parse_manifest=yaml.safe_load)
 if phase=='inspect':
  stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');save('olm-inspect-'+stamp+'.json',{'summary':result,'subscription':sub,'csv':csv,'plan':plan,'bundle_configmaps':list(configmaps.values()),'resolved_csv':resolved_csv,'csv_evidence':csv_evidence});print(json.dumps(result))
 else:
  assert not (b/'olm-approve-intent.json').exists(),'Approval already attempted; inspect recorded/API result'
  gate=healthy();assert sub and plan and result['plan_check']['assessment']=='Eligible manual plan'
  expected_sub=next(x for x in render(candidate)['items'] if x['kind']=='Subscription');assert sub['spec']==expected_sub['spec'],'Subscription spec differs'
  assert sub['metadata']['labels']['operator-lab/run']==p['run'] and any(o.get('kind')=='Subscription' and o.get('uid')==sub['metadata']['uid'] for o in plan['metadata'].get('ownerReferences',[])),'Plan owner not this subscription'
  created=json.loads((b/'olm-create-complete.json').read_bytes());owned={(v['kind'],v['name']):v['uid'] for v in created['resources']}
  namespace=get('namespace',ns);group=get('operatorgroup','operator-lab-lvms',ns);catalog=get('catalogsource','operator-lab-lvms-catalog','openshift-marketplace')
  for obj in [namespace,group,catalog,sub]:assert obj['metadata']['uid']==owned[(obj['kind'],obj['metadata']['name'])] and obj['metadata']['labels']['operator-lab/run']==p['run'],'Created resource identity/ownership changed'
  assert namespace['metadata']['annotations']['workload.openshift.io/allowed']=='management'
  original_group=json.loads(json.loads((b/'olm-create-1-result.json').read_bytes())['stdout']);assert group['spec']==original_group['spec'] and group['spec']['targetNamespaces']==[ns],'OperatorGroup scope changed'
  assert catalog['spec']['image']==candidate['catalog_image']
  patch=[{'op':'test','path':path,'value':value} for path,value in [('/metadata/uid',plan['metadata']['uid']),('/metadata/resourceVersion',plan['metadata']['resourceVersion']),('/spec/approval','Manual'),('/spec/approved',False),('/spec/clusterServiceVersionNames',[candidate['csv']])]]+[{'op':'replace','path':'/spec/approved','value':True}]
  save('olm-approve-intent.json',{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'plan':plan,'subscription':sub,'patch':patch,'source_sha256':hashes,'gate':gate,'resolved_csv':resolved_csv,'csv_evidence':csv_evidence,'bundle_configmaps':list(configmaps.values())})
  args=['patch','installplan',plan['metadata']['name'],'-n',ns,'--type=json','-p',json.dumps(patch),'-o','json'];dry=command(args+['--dry-run=server']);save('olm-approve-dry-run.json',dry);assert dry['exit']==0,'Approval preview refused'
  for key,cm in configmaps.items():
   current_cm=get('configmap',key[1],key[0]);assert current_cm['metadata']['uid']==cm['metadata']['uid'] and current_cm['metadata']['resourceVersion']==cm['metadata']['resourceVersion'],'Bundle ConfigMap changed before approval'
  actual=command(args);save('olm-approve-result.json',actual);assert actual['exit']==0,'Approval failed; inspect API identity, do not retry blindly';value=json.loads(actual['stdout']);assert value['metadata']['uid']==plan['metadata']['uid'] and value['spec']['approved'] is True
  print(json.dumps({'approved_plan':value['metadata']['name'],'uid':value['metadata']['uid'],'csv':candidate['csv'],'operator_installed':False,'case_status':'Not run'}))
'''.replace('__PHASE__',args.phase).replace('__DEVICE__',repr(args.device_receipt)).replace('__FILES__',payload),350)
if args.phase!='inspect':
 with (HERE/('olm-'+args.phase+'-summary.json')).open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
