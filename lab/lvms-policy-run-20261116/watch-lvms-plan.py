import datetime as dt,json,os,time
from remote import python,HERE
os.umask(0o077);deadline=time.monotonic()+1800;last=None
query=r'''import datetime as dt,hashlib,json,pathlib,subprocess,sys
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');staged=b/'olm-setup-source-v1';sys.path.insert(0,str(staged));from lvms_operator_install import binding,check_plan
candidate=binding(staged/'release-candidate.json');base=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=12s']
def get(kind,name,ns):
 r=subprocess.run(base+['get',kind,name,'-n',ns,'-o','json'],capture_output=True,text=True,timeout=18);assert r.returncode==0,'Read-only plan observation failed';return json.loads(r.stdout)
sub=get('subscription','operator-lab-lvms',candidate['installation_namespace']);catalog=get('catalogsource','operator-lab-lvms-catalog','openshift-marketplace');ref=sub.get('status',{}).get('installPlanRef',{});plan=get('installplan',ref['name'],candidate['installation_namespace']) if ref.get('name') else None
result={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'subscription_state':sub.get('status',{}).get('state'),'conditions':[{k:c.get(k) for k in ['type','status','reason','message']} for c in sub.get('status',{}).get('conditions',[])],'catalog_connection':catalog.get('status',{}).get('connectionState',{}).get('lastObservedState'),'plan_name':None if plan is None else plan['metadata']['name'],'plan_phase':None if plan is None else plan.get('status',{}).get('phase'),'check':None if plan is None else check_plan(plan,candidate)}
if result['check'] and result['check']['assessment']=='Eligible manual plan':
 name='manual-plan-ready-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json'
 with (b/name).open('x') as f:json.dump({'summary':result,'subscription':sub,'catalog':catalog,'plan':plan},f,indent=2)
 result['receipt']=name
print(json.dumps(result))
'''
while time.monotonic()<deadline:
 value=python(query,80)
 with (HERE/'manual-plan-observations.jsonl').open('a') as f:f.write(json.dumps(value)+'\n');f.flush();os.fsync(f.fileno())
 sig=json.dumps({k:v for k,v in value.items() if k not in ('at','receipt')},sort_keys=True)
 if sig!=last:print(json.dumps(value),flush=True);last=sig
 if value['check'] and value['check']['assessment']=='Eligible manual plan':break
 if value['plan_phase']=='Failed':raise SystemExit('Manual plan failed; no approval, inspect exact retained state')
 time.sleep(30)
else:raise SystemExit('Bounded catalog/plan observation ended; no approval. Inspect exact pending reason.')
print('Exact pinned manual LVMS plan ready for guarded approval; not installed yet.',flush=True)
