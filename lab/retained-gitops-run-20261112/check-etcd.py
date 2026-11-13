import json,datetime as dt,sys
from common import api,save
queries={'members':['exec','-n','openshift-etcd','etcd-master-0','-c','etcd','--','etcdctl','--dial-timeout=5s','--command-timeout=8s','member','list','-w','json'],'health':['exec','-n','openshift-etcd','etcd-master-0','-c','etcd','--','etcdctl','--dial-timeout=5s','--command-timeout=8s','endpoint','health','--cluster','-w','json']}
d=api(queries);save('etcd-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json',d)
assert all(x['exit']==0 for x in d['captures'].values()),'Read-only etcd member/health capture incomplete'
m=json.loads(d['captures']['members']['stdout'])['members'];health=json.loads(d['captures']['health']['stdout']);voters=[x for x in m if not x.get('isLearner',False)];assert all(x.get('name') for x in voters) and all(x.get('health') is True for x in health) and len(health)>=len(voters)
expected=int(sys.argv[1]) if len(sys.argv)>1 else 1
assert len(m)==len(voters)==len(health)==expected and not any(x.get('isLearner',False) for x in m),'Expected healthy voter count not yet reached'
assert {u for x in m for u in x.get('clientURLs',[])}=={x['endpoint'] for x in health},'Health endpoints do not bind exact current members'
r={'status':'Passed','observed_utc':d['observed_utc'],'members':len(m),'voters':len(voters),'learners':sum(x.get('isLearner',False) for x in m),'healthy_endpoints':len(health),'member_names':[x['name'] for x in m]};save('latest-etcd-health.json',r);print(json.dumps(r),flush=True)
