import json,datetime as dt
from common import host_python,save,HERE
topology=json.loads((HERE/'topology-completion-verified.json').read_text());assert topology['status']=='Observed within original convergence deadline' and topology['within_original_1800_second_limit'] is True
drift=json.loads((HERE/'gitops-02-result.json').read_text());assert drift['status']=='Observed' and not drift['blockers']
runtime=json.loads((HERE/'latest-runtime.json').read_text());assert runtime['status']=='Passed';assert (dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(runtime['observed_utc'])).total_seconds()<180
ingress=json.loads((HERE/'ingress-ha-qualification.json').read_text());assert ingress['status']=='Passed' and ingress['backend_selection_restored'] and ingress['configuration_bytes_preserved'];assert 0<=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(ingress['finished_utc'])).total_seconds()<600
s=r'''import json,subprocess,datetime,pathlib,hashlib
p=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111/attempt-20261112');base=['/usr/local/bin/oc','--kubeconfig=/home/ec2-user/gitops-fresh-gobase-20261111/install/auth/kubeconfig','--request-timeout=20s']
def get(args):return json.loads(subprocess.run(base+['get']+args+['-o','json'],capture_output=True,text=True,check=True,timeout=30).stdout)
h=p/'gitops-ha-http';proof=json.loads((h/'http-process.json').read_text());proc=pathlib.Path('/proc/'+str(proof['pid']));st=(proc/'stat').read_text().split();assert st[2]!='Z' and st[21]==proof['proc_start_ticks'] and hashlib.sha256((proc/'cmdline').read_bytes()).hexdigest()==proof['proc_cmdline_sha256'];assert hashlib.sha256((h/'probe-http.py').read_bytes()).hexdigest()==proof['probe_script_sha256']
rows=[json.loads(l) for l in (h/'http-continuous.jsonl').read_text().splitlines() if l.strip()];samples=[r for r in rows if r.get('type')=='sample'];assert len(samples)>=5 and all(r['ok'] is True and r['body_sha256']==proof['expected_sha256'] for r in samples[-5:]);assert 0<=(datetime.datetime.now(datetime.timezone.utc)-datetime.datetime.fromisoformat(samples[-1]['finished_utc'])).total_seconds()<10

before=get(['argocd','operator-lab','-n','operator-lab-gitops']);app=get(['application','operator-lab-http','-n','operator-lab-gitops']);assert before['spec']['ha']['enabled'] is False;assert app['status']['sync']['status']=='Synced' and app['status']['health']['status']=='Healthy'
record={'case':'GITOPS-03','before_argocd':before,'before_application':app,'patch_started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'interventions':[]}
with (p/'gitops-03-start.json').open('x') as f:json.dump(record,f,indent=2)
patch=[{'op':'test','path':'/metadata/uid','value':before['metadata']['uid']},{'op':'test','path':'/spec/ha/enabled','value':False},{'op':'replace','path':'/spec/ha/enabled','value':True}]
r=subprocess.run(base+['patch','argocd','operator-lab','-n','operator-lab-gitops','--type=json','-p',json.dumps(patch),'-o','json'],capture_output=True,text=True,timeout=35);record.update({'patch_exit_code':r.returncode,'patch_finished_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'patch_stderr':r.stderr})
if r.returncode==0:record['patched_argocd']=json.loads(r.stdout)
(p/'gitops-03-patch.json').write_text(json.dumps(record,indent=2));print(json.dumps(record))
'''
x=host_python(s,130);save('gitops-03-patch.json',x);assert x['patch_exit_code']==0
print('Separate GITOPS-03 requested HA on the existing test ArgoCD; unrelated settings preserved.',flush=True)
