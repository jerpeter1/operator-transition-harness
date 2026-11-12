import datetime as dt,time,json
from common import api,save,HERE
c=json.loads((HERE/'topology-confirmation-result.json').read_text());end=dt.datetime.fromisoformat(c['confirmed_utc']).timestamp()+1800;last=None;attempt=0
while time.time()<end:
 attempt+=1;r=api({'infra':['get','infrastructure','cluster','-o','json'],'operators':['get','co','-o','json'],'nodes':['get','nodes','-o','json'],'pools':['get','mcp','-o','json'],'apps':['get','applications','-A','-o','json'],'argocds':['get','argocds','-A','-o','json'],'config_operator':['get','config.operator.openshift.io','cluster','-o','json']});save('topology-watch-%03d.json'%attempt,r)
 pending=[]
 if any(x['exit']!=0 for x in r['captures'].values()):pending=[k+':capture failed' for k,x in r['captures'].items() if x['exit']!=0]
 else:
  d={k:json.loads(x['stdout']) for k,x in r['captures'].items()};infra=d['infra']
  for k in ['controlPlaneTopology','infrastructureTopology']:
   if infra['spec'].get(k)!='HighlyAvailable' or infra['status'].get(k)!='HighlyAvailable':pending.append(k+':notHA')
  for co in d['operators']['items']:
   m={x['type']:x for x in co['status']['conditions']}
   if any(m.get(k,{}).get('status')!=v for k,v in [('Available','True'),('Progressing','False'),('Degraded','False')]):pending.append(co['metadata']['name']+':unsettled')
  cm={x['type']:x for x in d['config_operator']['status']['conditions']}
  if any(cm.get(k,{}).get('reason')!='TopologyTransitionComplete' or cm.get(k,{}).get('status')!=v for k,v in [('TopologyTransitionControllerUpgradeable','True'),('TopologyTransitionControllerProgressing','False')]):pending.append('CCO:completion/soak pending')
  nodes=d['nodes']['items']
  if len(nodes)!=3:pending.append('node count differs')
  for n in nodes:
   m={x['type']:x['status'] for x in n['status']['conditions']}
   if any(m.get(k)!=v for k,v in [('Ready','True'),('MemoryPressure','False'),('DiskPressure','False'),('PIDPressure','False')]) or n.get('spec',{}).get('unschedulable',False):pending.append(n['metadata']['name']+':notReady/schedulable')
  master=next(x for x in d['pools']['items'] if x['metadata']['name']=='master')['status']
  if any(master.get(k)!=3 for k in ['machineCount','readyMachineCount','updatedMachineCount']) or any(master.get(k,0)!=0 for k in ['unavailableMachineCount','degradedMachineCount']):pending.append('masterMCP:unsettled')
  a=next(x for x in d['apps']['items'] if x['metadata']['name']=='operator-lab-http' and x['metadata']['namespace']=='operator-lab-gitops')
  if a['status'].get('sync',{}).get('status')!='Synced' or a['status'].get('sync',{}).get('revision')!='96585cb6460c3f85142197a808fe51c577525e97' or a['status'].get('health',{}).get('status')!='Healthy':pending.append('Application:notSynced/Healthy')
  argo=next(x for x in d['argocds']['items'] if x['metadata']['name']=='operator-lab' and x['metadata']['namespace']=='operator-lab-gitops')
  if argo['spec']['ha']['enabled'] is not False:pending.append('ArgoCD:unexpectedHAconfig')
 state=json.dumps(sorted(pending));now=dt.datetime.now(dt.timezone.utc).isoformat()
 if state!=last:print(json.dumps({'observed_utc':now,'pending':pending}),flush=True);last=state
 if not pending and time.time()>end:
  pending=['Candidate observed after original1800seconddeadline']
 if not pending:
  save('topology-convergence-candidate.json',{'observed_utc':now,'confirmed_utc':c['confirmed_utc'],'elapsed_seconds':time.time()-(end-1800),'scope':'Resumed single-node baseline and native joining observed continuously in this window; earlier provisioning interval remains interrupted','interventions_during_topology':[]});print('Topology and pinned CCO completion gates passed with healthy platform and unchanged non-HA GitOps.',flush=True);raise SystemExit(0)
 time.sleep(min(20,max(0,end-time.time())))
save('topology-convergence-timeout.json',{'deadline_utc':dt.datetime.fromtimestamp(end,dt.timezone.utc).isoformat(),'pending':pending,'status':'Failed exploratory1800second convergence; preserve before recovery'})
raise SystemExit('Topology convergence deadline exceeded; preserve diagnostics before recovery')
