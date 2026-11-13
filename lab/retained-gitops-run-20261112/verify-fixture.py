import json,datetime as dt
from common import api,save,ROOT,HERE
x=api({'application':['get','application','operator-lab-http','-n','operator-lab-gitops','-o','json'],'argocd':['get','argocd','operator-lab','-n','operator-lab-gitops','-o','json'],'pods':['get','pods','-n','operator-lab-app','-l','app=operator-lab-http','-o','json'],'csv':['get','csv','openshift-gitops-operator.v1.22.3','-n','openshift-gitops-operator','-o','json']});save('resumed-fixture-capture.json',x)
assert all(v['exit']==0 for v in x['captures'].values())
d={k:json.loads(v['stdout']) for k,v in x['captures'].items()};a=d['application'];g=d['argocd'];s=a['status'];assert s['sync']['status']=='Synced' and s['sync']['revision']=='96585cb6460c3f85142197a808fe51c577525e97' and s['health']['status']=='Healthy'
for name,obj in [('application',a),('argocd',g)]:
 original=json.loads((HERE/(name+'.json')).read_text())
 assert obj['metadata']['uid']==original['metadata']['uid'] and obj['spec']==original['spec'],name+' identity or pinned specification changed'
reconciled=dt.datetime.fromisoformat(s['reconciledAt'].replace('Z','+00:00'));assert 0<=(dt.datetime.now(dt.timezone.utc)-reconciled).total_seconds()<600
assert g['spec']['ha']['enabled'] is False and d['csv']['status']['phase']=='Succeeded'
ps=d['pods']['items'];assert len(ps)==1;p=ps[0];assert any(c['type']=='Ready' and c['status']=='True' for c in p['status']['conditions'])
assert p['metadata']['annotations']['openshift.io/scc']=='restricted-v2'
cs=p['spec']['containers'];assert len(cs)==1 and cs[0]['image']==json.loads((ROOT/'lab/operator-bindings.json').read_text())['gitops_fixture_research']['selected']['image']
uid=cs[0].get('securityContext',{}).get('runAsUser',p['spec'].get('securityContext',{}).get('runAsUser'));assert isinstance(uid,int) and uid>0
r={'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'status':'Passed','operator':'1.22.3','revision':s['sync']['revision'],'application_sync':'Synced','application_health':'Healthy','ha_enabled':False,'immutable_image_verified':True,'scc':'restricted-v2','positive_arbitrary_uid':True};save('resumed-fixture-qualification.json',r);print(r)

fresh=json.loads((HERE/'fixture-ready.json').read_text());fresh['observed_utc']=r['observed_utc'];fresh['verification_receipt']='resumed-fixture-qualification.json';save('current-fixture-ready.json',fresh)
