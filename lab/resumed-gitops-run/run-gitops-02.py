import json,datetime as dt
from common import host_python,save,HERE
assert (HERE/'topology-completion-verified.json').exists()
runtime=json.loads((HERE/'latest-runtime.json').read_text());assert runtime['status']=='Passed';assert (dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(runtime['observed_utc'])).total_seconds()<180
h=json.loads((HERE/'http-current-summary.json').read_text());assert h['process_owned_and_running'] and h['recent_last_five_ok']
assert 0<=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(h['observed_utc'])).total_seconds()<60
s=r'''import json,subprocess,datetime,time,pathlib
p=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111/attempt-20261112');base=['/usr/local/bin/oc','--kubeconfig=/home/ec2-user/gitops-fresh-gobase-20261111/install/auth/kubeconfig','--request-timeout=20s']
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat().replace('+00:00','Z')
def get(kind,name,namespace):return json.loads(subprocess.run(base+['get',kind,name,'-n',namespace,'-o','json'],capture_output=True,text=True,check=True,timeout=25).stdout)
d=get('deployment','operator-lab-http','operator-lab-app');a=get('application','operator-lab-http','operator-lab-gitops');assert d['spec']['replicas']==1 and a['status']['sync']['status']=='Synced' and a['status']['health']['status']=='Healthy' and a['spec']['syncPolicy']['automated']['selfHeal'] is True
out={'pre':{'captured_utc':now(),'deployment':d,'application':a},'events':{'interventions':[]}};patch={'spec':{'replicas':2}};event={'resource':'apps/v1/deployments/operator-lab-app/operator-lab-http','uid':d['metadata']['uid'],'started_utc':now(),'patch':patch}
with (p/'gitops-02-start.json').open('x') as f:json.dump(out,f,indent=2)
r=subprocess.run(base+['patch','deployment','operator-lab-http','-n','operator-lab-app','--type=merge','-p',json.dumps(patch),'-o','json'],capture_output=True,text=True,timeout=30);event.update({'finished_utc':now(),'exit_code':r.returncode});out['events']['drift_patch_receipt']=event
if r.returncode!=0:
 out['patch_stderr']=r.stderr;(p/'gitops-02-evidence.json').write_text(json.dumps(out,indent=2));print(json.dumps(out));raise SystemExit(0)
out['drift']={'captured_utc':now(),'deployment':json.loads(r.stdout)};assert out['drift']['deployment']['spec']['replicas']==2 and out['drift']['deployment']['metadata']['uid']==d['metadata']['uid']
end=time.monotonic()+600;observations=[]
while time.monotonic()<end:
 d=get('deployment','operator-lab-http','operator-lab-app');dtime=now();a=get('application','operator-lab-http','operator-lab-gitops');atime=now();op=a.get('status',{}).get('operationState',{})
 observations.append({'observed_utc':atime,'replicas':d['spec']['replicas'],'generation':d['metadata']['generation'],'sync':a.get('status',{}).get('sync',{}),'health':a.get('status',{}).get('health',{}),'operation_state':op})
 st=d.get('status',{});ready=d['spec']['replicas']==1 and all(st.get(k)==1 for k in ['replicas','readyReplicas','updatedReplicas','availableReplicas']) and st.get('observedGeneration',0)>=d['metadata']['generation']
 started=op.get('startedAt')
 if ready and a['status']['sync']['status']=='Synced' and a['status']['health']['status']=='Healthy' and op.get('phase')=='Succeeded' and started and datetime.datetime.fromisoformat(started.replace('Z','+00:00'))>=datetime.datetime.fromisoformat(event['started_utc'].replace('Z','+00:00')):
  out['restored']={'deployment':d,'deployment_captured_utc':dtime,'application':a,'application_captured_utc':atime};break
 time.sleep(2)
else:out['observation_timeout_seconds']=600
out['observations']=observations;(p/'gitops-02-evidence.json').write_text(json.dumps(out,indent=2));print(json.dumps(out))
'''
x=host_python(s,900);save('gitops-02-evidence.json',x);print({'drift_patch_exit':x['events']['drift_patch_receipt']['exit_code'],'restoration_observed':'restored' in x,'observation_timeout_seconds':x.get('observation_timeout_seconds')},flush=True)
