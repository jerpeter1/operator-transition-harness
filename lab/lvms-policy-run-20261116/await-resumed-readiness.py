"""Wait on the same resumed SNO read-only, without repairing or resetting it."""
import argparse,base64,json,os
from remote import python,HERE
os.umask(0o077)
a=argparse.ArgumentParser();a.add_argument('--window-name',required=True,choices=['case-window-02']);args=a.parse_args()
r=python(r'''import datetime as dt,json,os,pathlib,subprocess,time
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-02';assert not (w/'readiness-wait-intent.json').exists();window=json.loads((w/'window.json').read_bytes());p=json.loads((b/'plan.json').read_bytes());now=dt.datetime.now(dt.timezone.utc);latest=dt.datetime.fromisoformat(window['parking_start_utc'])-dt.timedelta(seconds=11100);end=min(now+dt.timedelta(seconds=600),latest);assert (end-now).total_seconds()>60
with (w/'readiness-wait-intent.json').open('x') as f:json.dump({'at':now.isoformat(),'read_only':True,'deadline_utc':end.isoformat(),'scope':'Same resumed SNO natural readiness; no repair/restart/approval'},f,indent=2)
source="""import datetime as dt,json,os,pathlib,subprocess,time
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-02';intent=json.loads((w/'readiness-wait-intent.json').read_bytes());end=dt.datetime.fromisoformat(intent['deadline_utc']);oc=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=10s'];poll=0
while dt.datetime.now(dt.timezone.utc)<end:
 started=time.monotonic();captures={};ready=False
 def get(label,args):
  remaining=(end-dt.datetime.now(dt.timezone.utc)).total_seconds()
  if remaining<=0:raise TimeoutError('Read-only readiness budget ended')
  r=subprocess.run(oc+args+['-o','json'],capture_output=True,text=True,timeout=max(1,min(15,remaining)));captures[label]={'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
  return json.loads(r.stdout) if r.returncode==0 else None
 try:
  cv=get('version',['get','clusterversion','version'])
  if cv:
   ns=get('nodes',['get','nodes']);ops=get('operators',['get','clusteroperators']);cluster=get('lvmcluster',['get','lvmcluster','operator-lab','-n','openshift-lvm-storage']);pods=get('pods',['get','pods','-n','operator-lab-lvms'])
   def conditions(obj,wanted):
    actual={v['type']:v['status'] for v in obj['status'].get('conditions',[])};return all(actual.get(k)==v for k,v in wanted.items())
   ready=bool(ns and ops and cluster and pods and len(ns['items'])==1)
   if ready:
    node=ns['items'][0];boot=node['status']['nodeInfo']['bootID'];healthy=conditions(node,{'Ready':'True','MemoryPressure':'False','DiskPressure':'False','PIDPressure':'False'});ready=healthy and node['metadata']['uid']=='68cd2902-c54c-46df-a891-c688b6763760' and boot!='907e7d0f-cdf9-48d7-be80-98585059bb8d'
    ready=ready and node['status']['nodeInfo']['systemUUID'].lower()=='8b78ef9d-3ed7-49b1-be1c-afad7148dcba'
    heartbeat=next(v['lastHeartbeatTime'] for v in node['status']['conditions'] if v['type']=='Ready');age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(heartbeat.replace('Z','+00:00'))).total_seconds();ready=ready and 0<=age<=180
    ready=ready and cv['status']['desired']['image'].endswith('@sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c') and cv['status']['history'][0]['state']=='Completed' and conditions(cv,{'Available':'True','Progressing':'False','Failing':'False'})
    ready=ready and all(conditions(v,{'Available':'True','Progressing':'False','Degraded':'False'}) for v in ops['items'])
    ready=ready and cluster['metadata']['uid']=='61321bd3-0fb3-430b-acb6-f814f5be8189' and cluster['status'].get('ready') is True and cluster['status'].get('state')=='Ready'
    for app in ('lvms-io','lvms-reader'):
     selected=[v for v in pods['items'] if v['metadata'].get('labels',{}).get('app')==app and not v['metadata'].get('deletionTimestamp')];ready=ready and len(selected)==1 and selected[0]['status']['phase']=='Running' and conditions(selected[0],{'Ready':'True'})
 except (KeyError,ValueError,TypeError,StopIteration,subprocess.TimeoutExpired,TimeoutError) as exc:captures['pending']={'type':type(exc).__name__,'message':str(exc)}
 record={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'poll':poll,'ready':bool(ready),'captures':captures}
 with (w/('readiness-poll-'+str(poll).zfill(4)+'.json')).open('x') as f:json.dump(record,f,indent=2)
 if ready:
  with (w/'readiness-wait-result.json').open('x') as f:json.dump({'at':record['at'],'ready':True,'polls':poll+1,'scope':'Prequalification readiness only; full platform/runtime/data checks still required'},f,indent=2)
  break
 poll+=1;time.sleep(max(0,min(15-(time.monotonic()-started),(end-dt.datetime.now(dt.timezone.utc)).total_seconds())))
else:
 with (w/'readiness-wait-result.json').open('x') as f:json.dump({'at':dt.datetime.now(dt.timezone.utc).isoformat(),'ready':False,'polls':poll,'reason':'Read-only qualification window ended; preserve same SNO and inspect'},f,indent=2)
"""
worker=w/'await-readiness-worker.py'
with worker.open('x') as f:f.write(source);f.flush();os.fsync(f.fileno())
with (w/'readiness-driver.stdout').open('xb') as out,(w/'readiness-driver.stderr').open('xb') as err:
 child=subprocess.Popen(['python3',str(worker)],stdin=subprocess.DEVNULL,stdout=out,stderr=err,start_new_session=True)
print(json.dumps({'read_only_wait_started':True,'pid':child.pid,'deadline_utc':end.isoformat()}))
''',45)
with (HERE/'case-window-02/readiness-wait-launch.json').open('x') as f:json.dump(r,f,indent=2)
print(json.dumps(r))
