import json,datetime as dt
from pathlib import Path
from common import HERE,save
patch=json.loads((HERE/'gitops-03-patch.json').read_text());q=json.loads((HERE/'latest-platform-qualification.json').read_text());assert q['snapshot_prerequisites_pass'];p=Path(q['snapshot'])
read=lambda n:json.loads((p/(n+'.json')).read_text())
ns='operator-lab-gitops';name='operator-lab'
def select(n,target):return next(x for x in read(n)['items'] if x['metadata']['name']==target and x['metadata'].get('namespace')==ns)
# Use actual capture receipt bounds rather than inventing fresh collection times.
import csv
rows=list(csv.DictReader((p/'capture.tsv').open(),delimiter='\t'));needed=['nodes','argocds','applications','statefulsets','deployments','replicasets','workloads','services','endpointslices']
matched={x['resource']:x for x in rows if x['resource'] in needed};assert len(matched)==len(needed) and all(x['exit_code']=='0' for x in matched.values())
result={k:patch[k] for k in ['before_argocd','patched_argocd','before_application','patch_started_utc','patch_finished_utc','patch_exit_code','interventions']}
result.update({'capture_started_utc':min(x['started_utc'] for x in matched.values()),'capture_finished_utc':max(x['finished_utc'] for x in matched.values()),'capture_receipts':matched,'snapshot':str(p),'after_argocd':select('argocds',name),'application':select('applications','operator-lab-http'),'nodes':read('nodes'),'statefulset':select('statefulsets',name+'-redis-ha-server'),'haproxy_deployment':select('deployments',name+'-redis-ha-haproxy'),'replicasets':read('replicasets'),'services':read('services'),'endpointslices':read('endpointslices')})
pods=read('workloads')['items']
for key,label in [('redis_pods',name+'-redis-ha'),('haproxy_pods',name+'-redis-ha-haproxy')]:result[key]={'items':[x for x in pods if x['metadata'].get('namespace')==ns and x['metadata'].get('labels',{}).get('app.kubernetes.io/name')==label]}
save('gitops-03-evidence.json',result);print('HA evidence bound to fresh successful collector receipts.',flush=True)
