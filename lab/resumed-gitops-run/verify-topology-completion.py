import json,datetime as dt,importlib.util
from pathlib import Path
from common import HERE,ROOT,save,host_python
now=dt.datetime.now(dt.timezone.utc);q=json.loads((HERE/'latest-platform-qualification.json').read_text());assert q['snapshot_prerequisites_pass'] and q['expected_nodes']==3;post=Path(q['snapshot']);pre=Path(json.loads((HERE/'pre-topology-capture.json').read_text())['snapshot'])
candidate=json.loads((HERE/'topology-convergence-candidate.json').read_text());confirmation=json.loads((HERE/'topology-confirmation-result.json').read_text());assert confirmation['confirmation_exit_code']==0 and candidate['confirmed_utc']==confirmation['confirmed_utc']
start=dt.datetime.fromisoformat(confirmation['confirmed_utc']);converged=dt.datetime.fromisoformat(candidate['observed_utc']);elapsed=(converged-start).total_seconds();assert 0<=elapsed<=1800 and not candidate['interventions_during_topology']
s=importlib.util.spec_from_file_location('convergence',ROOT/'repos/transition-readiness/lab/check-gitops-01-convergence.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m);cco=m.check_pinned_cco_completion(post,now)
read=lambda path,name:json.loads((path/(name+'.json')).read_text())
for resource in ['clusterversion','argocds','applications','deployments']:
 a,b=read(pre,resource),read(post,resource)
 if resource=='clusterversion':assert a['spec']['clusterID']==b['spec']['clusterID'] and a['status']['history']==b['status']['history']
 else:
  name,ns={'argocds':('operator-lab','operator-lab-gitops'),'applications':('operator-lab-http','operator-lab-gitops'),'deployments':('operator-lab-http','operator-lab-app')}[resource]
  select=lambda obj:next(x for x in obj['items'] if x['metadata']['name']==name and x['metadata']['namespace']==ns)
  a,b=select(a),select(b);assert a['metadata']['uid']==b['metadata']['uid'] and a['spec']==b['spec'],resource+' identity/spec changed'
  if resource=='argocds':assert b['spec']['ha']['enabled'] is False
  if resource=='applications':assert 0<=(now-dt.datetime.fromisoformat(b['status']['reconciledAt'].replace('Z','+00:00'))).total_seconds()<600
etcd=json.loads((HERE/'latest-etcd-health.json').read_text());assert etcd['status']=='Passed' and etcd['members']==etcd['voters']==etcd['healthy_endpoints']==3 and etcd['learners']==0 and dt.datetime.fromisoformat(etcd['observed_utc'])>=converged
fixture=json.loads((HERE/'resumed-fixture-qualification.json').read_text());assert fixture['status']=='Passed' and fixture['ha_enabled'] is False
result={'status':'Observed within original convergence deadline','verified_utc':now.isoformat(),'converged_utc':candidate['observed_utc'],'confirmed_utc':confirmation['confirmed_utc'],'elapsed_seconds':elapsed,'within_original_1800_second_limit':True,'cco_completion':cco,'snapshot':str(post),'interventions_during_topology':[],'native_enrollment_operator_approvals':4,'certificate_method_exception_authorized':True,'gitops_configuration':'Unchanged pinned non-HA; original Application/ArgoCD/Deployment identities and specs preserved','full_GITOPS_01_status':'Not established across interrupted earlier provisioning; resumed membership transition observed separately','availability':'Not graded; recorded HTTP failures and missed slots retained','scope':'Resumed single-node baseline through native enrollment and HA membership transition; no retroactive earlier provisioning coverage'}
save('topology-completion-verified.json',result)
events=json.loads((HERE/'gitops-01-events-progress.json').read_text());assert events['confirmed_utc']==confirmation['confirmed_utc'] and events['first_mutation_utc']=='2026-11-11T23:47:52.624379Z';events['converged_utc']=candidate['observed_utc'];save('gitops-01-events-progress.json',events)
import base64
payload=base64.b64encode(json.dumps(events).encode()).decode();script="import pathlib,json,base64,os; p=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111/attempt-20261112/case-events-progress.json'); old=json.loads(p.read_text());new=json.loads(base64.b64decode('"+payload+"'));assert old['first_mutation_utc']==new['first_mutation_utc'] and old['confirmed_utc']==new['confirmed_utc'];tmp=p.with_suffix('.verified.tmp');tmp.write_text(json.dumps(new,indent=2));os.replace(tmp,p);print(json.dumps({'event_convergence_recorded':True}))"
assert host_python(script,45)['event_convergence_recorded'];print({k:result[k] for k in ['status','verified_utc','elapsed_seconds','within_original_1800_second_limit','full_GITOPS_01_status']})
