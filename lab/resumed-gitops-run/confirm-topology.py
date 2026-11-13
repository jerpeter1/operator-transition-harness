import json,datetime as dt
from pathlib import Path
from common import HERE,host_python,save
q=json.loads((HERE/'pre-topology-capture.json').read_text());assert q['snapshot_prerequisites_pass'] and q['expected_nodes']==3 and q['failures']==[]
assert 0<=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(q['observed_utc'])).total_seconds()<600
for index in [1,2]:assert json.loads((HERE/('serving-consumed-master-'+str(index)+'.json')).read_text())['status']=='Passed'
et=json.loads((HERE/'latest-etcd-health.json').read_text());assert et['voters']==et['healthy_endpoints']==3 and et['learners']==0
assert 0<=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(et['observed_utc'])).total_seconds()<600
assert json.loads((HERE/'routing-qualification.json').read_text())['status']=='Passed'
assert json.loads((HERE/'topology-preview.json').read_text())['exit']==0
assert json.loads((HERE/'gitops-post-enrollment.json').read_text())['status']=='Passed'
assert json.loads((HERE/'http-start-receipt.json').read_text())['exit']==0
s=Path(q['snapshot']);cd=json.loads((s/'argocds.json').read_text())['items'];a=next(x for x in cd if x['metadata']['name']=='operator-lab' and x['metadata']['namespace']=='operator-lab-gitops');assert a['spec']['ha']['enabled'] is False
contract=json.loads((HERE/'execution-contract.json').read_text());assert contract['topology_confirmation_authorized'] is True
script=r'''import subprocess,json,os,datetime,pathlib,time,hashlib
p=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111/attempt-20261112');base=['/usr/local/bin/oc','--kubeconfig=/home/ec2-user/gitops-fresh-gobase-20261111/install/auth/kubeconfig','--request-timeout=30s']
def c(a):return subprocess.run(a,capture_output=True,text=True,check=True,timeout=45).stdout
assert json.loads(c(['/usr/local/bin/oc','version','--client','-o','json']))['clientVersion']['gitCommit']=='2f55121aecb29c388ce2f8a6aab1705d911c494a'
i=json.loads(c(base+['get','infrastructure','cluster','-o','json']));assert all(i['status'][k]=='SingleReplica' for k in ['controlPlaneTopology','infrastructureTopology'])
assert all(i['spec'].get(k) in [None,'SingleReplica'] for k in ['controlPlaneTopology','infrastructureTopology'])
conditions=i['status']['topologyTransitionStatus']['conditions'];assert any(x['type']=='TopologyTransitionsEvaluated' and x['status']=='True' and x['observedGeneration']==i['metadata']['generation'] for x in conditions)
env=os.environ.copy();env['OC_ENABLE_CMD_TRANSITION_TOPOLOGY']='true'
preview=subprocess.run(base+['adm','transition','topology','--control-plane=HighlyAvailable','--infrastructure=HighlyAvailable'],env=env,capture_output=True,text=True,timeout=60);assert preview.returncode==0
http=[json.loads(x) for x in (p/'http-continuous.jsonl').read_text().splitlines()];assert len(http)>600 and http[-1]['type']=='sample';assert (datetime.datetime.now(datetime.timezone.utc)-datetime.datetime.fromisoformat(http[-1]['finished_utc'].replace('Z','+00:00'))).total_seconds()<10
proof=json.loads((p/'http-process.json').read_text());proc=pathlib.Path('/proc/'+str(proof['pid']));st=(proc/'stat').read_text().split();assert st[2]!='Z' and st[21]==proof['proc_start_ticks'] and hashlib.sha256((proc/'cmdline').read_bytes()).hexdigest()==proof['proc_cmdline_sha256']
assert all(r['ok'] is True and r['body_sha256']==proof['expected_sha256'] for r in http[-5:])
assert (datetime.datetime.fromisoformat(http[0]['started_utc'])+datetime.timedelta(seconds=7200)-datetime.datetime.now(datetime.timezone.utc)).total_seconds()>1900
resources=json.loads((p/'resource-latest.json').read_text());assert resources['host_floor_breached'] is False and not (p/'resource-floor-breach.json').exists()
assert (datetime.datetime.now(datetime.timezone.utc)-datetime.datetime.fromisoformat(resources['observed_utc'])).total_seconds()<90
events=json.loads((p/'case-events-progress.json').read_text());assert events['confirmed_utc'] is None and events['first_mutation_utc']=='2026-11-11T23:47:52.624379Z' and events['prior_observation_interrupted'] is True
marker={'confirmed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'command':base+['adm','transition','topology','--control-plane=HighlyAvailable','--infrastructure=HighlyAvailable','--confirm'],'interventions_during_topology':[],'native_enrollment_operator_approvals':4,'enrollment_method_exception_authorized':True,'normal_certificate_rotation_unchanged':True,'prior_observation_interrupted':True,'full_original_case_verdict':'Earlier provisioning observation interrupted; resumed continuous membership transition graded separately'}
with (p/'topology-confirmation-start.json').open('x') as f:json.dump(marker,f,indent=2);f.flush();os.fsync(f.fileno())
events['confirmed_utc']=marker['confirmed_utc'];events['convergence_deadline_utc']=(datetime.datetime.fromisoformat(marker['confirmed_utc'])+datetime.timedelta(seconds=1800)).isoformat();tmp=p/'.case-events-confirmation.tmp'
with tmp.open('x') as f:json.dump(events,f,indent=2);f.flush();os.fsync(f.fileno())
os.replace(tmp,p/'case-events-progress.json');marker['events']=events
try:
 r=subprocess.run(marker['command'],env=env,capture_output=True,text=True,timeout=65);marker.update({'confirmation_exit_code':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
except subprocess.TimeoutExpired:marker.update({'confirmation_exit_code':124,'transport_or_timeout_uncertain':True})
marker['command_finished_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat();(p/'topology-confirmation-result.json').write_text(json.dumps(marker,indent=2));print(json.dumps(marker))
'''
x=host_python(script,200);save('topology-confirmation-result.json',x);print({'confirmation_exit':x['confirmation_exit_code'],'confirmed_utc':x['confirmed_utc'],'stdout':x.get('stdout'),'stderr':x.get('stderr')},flush=True)
if x['confirmation_exit_code']!=0:raise SystemExit('Confirmation result not successful; inspect actual spec/status before any retry')
