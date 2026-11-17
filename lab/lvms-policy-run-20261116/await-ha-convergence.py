from pathlib import Path
import subprocess,json,datetime,time,os
b=Path('/home/ec2-user/lvms-full-20261116-policy1');d=Path(__file__).parent;oc=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=15s'];window=json.loads((b/'case-window-02/window.json').read_text());cutoff=datetime.datetime.fromisoformat(window['parking_start_utc'])-datetime.timedelta(minutes=2);deadline=time.monotonic()+max(0,(cutoff-datetime.datetime.now(datetime.timezone.utc)).total_seconds())
poll=0
while time.monotonic()<deadline:
 poll+=1;raw={};values={};error=None
 try:
  for key,args in [('infrastructure',['get','infrastructure','cluster','-o','json']),('operators',['get','co','-o','json']),('lvms',['get','lvmcluster','operator-lab','-n','openshift-lvm-storage','-o','json']),('members',['exec','-n','openshift-etcd','etcd-master-0','-c','etcd','--','etcdctl','--command-timeout=8s','member','list','-w','json']),('health',['exec','-n','openshift-etcd','etcd-master-0','-c','etcd','--','etcdctl','--command-timeout=8s','endpoint','health','--cluster','-w','json'])]:
   r=subprocess.run(oc+args,capture_output=True,text=True,timeout=25);raw[key]={'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
   if r.returncode==0:values[key]=json.loads(r.stdout)
  stable=all(all({c['type']:c['status'] for c in v['status']['conditions']}.get(k)==x for k,x in [('Available','True'),('Degraded','False'),('Progressing','False')]) for v in values.get('operators',{}).get('items',[])) and bool(values.get('operators',{}).get('items'))
  infrastructure=values.get('infrastructure',{});stable=stable and all(infrastructure.get(section,{}).get(k)=='HighlyAvailable' for section in ('spec','status') for k in ('controlPlaneTopology','infrastructureTopology'))
  lv=values.get('lvms',{});cl=lv.get('status',{}).get('deviceClassStatuses',[]);ready=lv.get('status',{}).get('ready') is True and len(cl)==1 and cl[0]['name']=='labvg' and {v['node'] for v in cl[0]['nodeStatus']}=={'master-0','master-1','master-2'} and all(v['status']=='Ready' and v['devices']==['/dev/vda'] for v in cl[0]['nodeStatus'])
  members=values.get('members',{}).get('members',[]);health=values.get('health',[]);voters=len(members)==3 and {v.get('name') for v in members}=={'master-0','master-1','master-2'} and not any(v.get('isLearner') for v in members) and len(health)==3 and all(v.get('health') is True for v in health)
 except Exception as exc:error=type(exc).__name__+': '+str(exc);stable=ready=voters=False
 at=datetime.datetime.now(datetime.timezone.utc).isoformat()
 with (d/('poll-'+str(poll)+'.json')).open('x') as f:json.dump({'at':at,'raw':raw,'stable':stable,'lvms_ready':ready,'exact3_ready':voters,'error':error},f)
 if stable and ready and voters:
  r=subprocess.run(['python3',str(b/'case-source-v2/lvms_platform_capture.py'),'--state-dir',str(b),'--expected-nodes','3','--require-ha','--phase','lvms01-ha-convergence'],capture_output=True,text=True,timeout=450)
  (d/'platform.stdout').write_text(r.stdout);(d/'platform.stderr').write_text(r.stderr)
  if r.returncode==0:
   with (d/'result.json').open('x') as f:json.dump({'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'exit':0,'polls':poll,'platform':json.loads(r.stdout)},f)
   break
 time.sleep(25)
else:
 with (d/'result.json').open('x') as f:json.dump({'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'exit':2,'polls':poll,'reason':'Readiness observation interval ended; no timing verdict or repairs'},f)
