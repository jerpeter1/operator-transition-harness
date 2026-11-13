import datetime as dt,json,time
from common import HERE,api,save
patch=json.loads((HERE/'gitops-03-patch.json').read_text());assert patch['patch_exit_code']==0;beg=dt.datetime.fromisoformat(patch['patch_started_utc']);end=time.monotonic()+900;last=None;n=0
while time.monotonic()<end:
 n+=1;r=api({'argo':['get','argocd','operator-lab','-n','operator-lab-gitops','-o','json'],'sts':['get','statefulset','operator-lab-redis-ha-server','-n','operator-lab-gitops','-o','json'],'proxy':['get','deployment','operator-lab-redis-ha-haproxy','-n','operator-lab-gitops','-o','json'],'app':['get','application','operator-lab-http','-n','operator-lab-gitops','-o','json']});save('gitops-ha-watch-%03d.json'%n,r);pending=[]
 for k,x in r['captures'].items():
  if x['exit']:pending.append(k+':notcaptured')
 if not pending:
  d={k:json.loads(x['stdout']) for k,x in r['captures'].items()};a=d['argo'];s=a.get('status',{})
  if a['spec']['ha']['enabled'] is not True or s.get('phase')!='Available' or s.get('redis')!='Running':pending.append('ArgoCD/Redis:notAvailable')
  for k in ['sts','proxy']:
   x=d[k];s=x.get('status',{});g=x['metadata']['generation']
   if x['spec'].get('replicas')!=3 or s.get('observedGeneration',0)<g or any(s.get(f)!=3 for f in ['replicas','readyReplicas','updatedReplicas']):pending.append(k+':3Ready/updated pending')
  app=d['app'];s=app.get('status',{});reconciled=s.get('reconciledAt')
  if s.get('sync',{}).get('status')!='Synced' or s.get('sync',{}).get('revision')!='96585cb6460c3f85142197a808fe51c577525e97' or s.get('health',{}).get('status')!='Healthy' or not reconciled or dt.datetime.fromisoformat(reconciled.replace('Z','+00:00'))<=beg:pending.append('Application:freshSynced/Healthy pending')
 state=json.dumps(pending)
 if state!=last:print({'observed_utc':r['observed_utc'],'pending':pending},flush=True);last=state
 if not pending:save('gitops-ha-candidate.json',{'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'elapsed_seconds':(dt.datetime.now(dt.timezone.utc)-beg).total_seconds(),'scope':'Candidate only; exactplacement/ownership/endpoints/platform/image/content/HTTP checks separate'});print('RedisHA and proxy3Ready with fresh healthy pinned Application; final placement/endpoint validation pending.',flush=True);raise SystemExit(0)
 time.sleep(min(10,max(0,end-time.monotonic())))
raise SystemExit('HA observation15minute bound exhausted; preserve before recovery; no deadline/SLA gradeinferred')
