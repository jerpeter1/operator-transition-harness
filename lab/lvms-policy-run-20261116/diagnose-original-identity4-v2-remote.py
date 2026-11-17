"""Focused independently saved API reads; no mutation or failed-receipt overwrite."""
from pathlib import Path
import datetime as dt,hashlib,json,subprocess,sys,os
os.umask(0o077);b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-04';s=b/'case-negative-window03-v3';sys.path.insert(0,str(s));import check_lvms_volume_identity as identity
plan=json.loads((b/'plan.json').read_bytes());contract=json.loads((b/'primary-initial-volume-contract.json').read_bytes());initial=json.loads((b/'primary-initial-volume-identity.json').read_bytes());stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');d=w/('identity-diagnostic-v2-'+stamp);d.mkdir(mode=0o700);oc=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=5s'];values={};errors={}
for key,args in [('pvc',['get','pvc','continuity','-n','operator-lab-lvms','-o','json']),('pv',['get','pv',contract['pv_name'],'-o','json']),('storage_class',['get','sc','lvms-labvg','-o','json']),('pods',['get','pods','-n','operator-lab-lvms','-l','operator-lab/run='+plan['run'],'-o','json'])]:
 try:
  r=subprocess.run(oc+args,capture_output=True,text=True,timeout=8);v={'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
  if r.returncode==0:values[key]=json.loads(r.stdout)
  else:errors[key]=r.stderr[-300:]
 except subprocess.TimeoutExpired as exc:v={'exit':None,'stdout':(exc.stdout or b'').decode() if isinstance(exc.stdout,bytes) else exc.stdout,'stderr':(exc.stderr or b'').decode() if isinstance(exc.stderr,bytes) else exc.stderr,'timeout':True};errors[key]='bounded timeout'
 with (d/(key+'-raw.json')).open('x') as f:json.dump(v,f,indent=2)
result={'schema':'lvms04-volume-diagnostic-v2','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'errors':errors,'producer_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
if set(values)=={'pvc','pv','storage_class','pods'}:
 pods=values.pop('pods')['items'];consumers=[p for p in pods if p['metadata']['labels'].get('app')=='lvms-io' and not p['metadata'].get('deletionTimestamp')]
 result['pods']=[{'name':p['metadata']['name'],'uid':p['metadata']['uid'],'app':p['metadata']['labels'].get('app'),'phase':p.get('status',{}).get('phase'),'conditions':p.get('status',{}).get('conditions',[])} for p in pods]
 if len(consumers)==1:
  capture={'schema':'lvms-volume-identity-capture-v1','captured_at':result['observed_utc'],**values,'pod':consumers[0]};evaluation=identity.evaluate(contract,initial,capture);result['identity']=evaluation
  with (d/'capture.json').open('x') as f:json.dump(capture,f,indent=2)
with (d/'result.json').open('x') as f:json.dump(result,f,indent=2)
print(json.dumps({'receipt_directory':d.name,'errors':errors,'verdict':result.get('identity',{}).get('verdict'),'problems':result.get('identity',{}).get('problems'),'differences':result.get('identity',{}).get('differences'),'pods':result.get('pods')}))
