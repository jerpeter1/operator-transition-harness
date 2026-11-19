"""Bounded sampled readiness/identity gate; never changes Kubernetes resources."""
from pathlib import Path
import datetime as dt,hashlib,json,os,subprocess,sys,time,shutil
os.umask(0o077)

# Window08 300-GiB growth gate — must be present before any live mutation; not a separate previous boot
GROWTH_RECEIPT = 'lvms-retained-pool-growth-window08-receipt.json'
GROWTH_HOST_BOOT = '1ee01b00-bae0-447d-92fb-f916ba41cfb1'
def _require_growth_gate():
    p = BASE / GROWTH_RECEIPT if 'BASE' in globals() else Path('/home/ec2-user/lvms-full-20261116-policy1') / GROWTH_RECEIPT
    if not p.is_file() or p.is_symlink():
        raise ValueError('Window08 growth receipt missing: ' + GROWTH_RECEIPT)
    import json as _js
    r = _js.loads(p.read_bytes())
    if r.get('host_boot_id') != GROWTH_HOST_BOOT or r.get('new_size_gib') != 300 or r.get('old_size_gib') != 200:
        raise ValueError('Window08 growth receipt must bind 200→300 on host ' + GROWTH_HOST_BOOT + ' (same as current Window08 boot)')
    # Also require closed unqualified Window07 epoch still pinned
    q = (BASE / 'lvms-policy-run-20261116/closed-window07-inputs-v1.json') if 'BASE' in globals() else None
    if q is not None and q.is_file():
        import hashlib as _hl
        if _hl.sha256(q.read_bytes()).hexdigest() != 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b':
            raise ValueError('Closed Window07 inputs hash changed for Window08')

b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-08';s=b/'case-negative-window03-v3';d=w/'identity-stability-v1';d.mkdir(mode=0o700)
window=json.loads((w/'window.json').read_bytes());end=dt.datetime.fromisoformat(window['preparation_cutoff_utc'])-dt.timedelta(minutes=12);host=Path('/proc/sys/kernel/random/boot_id').read_text().strip();assert host==window['host_boot_id']
mraw=(s/'source-manifest.json').read_bytes();assert hashlib.sha256(mraw).hexdigest()=='122310f3e06cb4cdf172bce7f031da54e6833130971247129229188d5d0e0fcf'
for name,h in json.loads(mraw)['files_sha256'].items():assert Path(name).name==name and hashlib.sha256((s/name).read_bytes()).hexdigest()==h
sys.path.insert(0,str(s));import check_lvms_volume_identity as identity
plan=json.loads((b/'plan.json').read_bytes());contract=json.loads((b/'primary-initial-volume-contract.json').read_bytes());initial=json.loads((b/'primary-initial-volume-identity.json').read_bytes());oc=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=5s'];source_sha=hashlib.sha256(Path(__file__).read_bytes()).hexdigest();previous=None;since=None;count=0;attempt=0
now=lambda:dt.datetime.now(dt.timezone.utc)
def save(path,value):
 with path.open('x') as f:json.dump(value,f,indent=2);f.flush();os.fsync(f.fileno())
def latest(value):
 q=d/'latest.tmp';q.write_text(json.dumps(value));os.replace(q,d/'latest.json')
try:
 while now()<end:
  attempt+=1;stamp=now().strftime('%Y%m%dT%H%M%S%fZ');rd=d/('round-'+stamp);rd.mkdir(mode=0o700);values={};errors={}
  assert Path('/proc/sys/kernel/random/boot_id').read_text().strip()==host
  assert not list(w.glob('resource-observer-*/resource-floor-breach.json')),'Resource breach recorded'
  for key,args in [('pvc',['get','pvc','continuity','-n','operator-lab-lvms','-o','json']),('pv',['get','pv',contract['pv_name'],'-o','json']),('storage_class',['get','sc','lvms-labvg','-o','json']),('pods',['get','pods','-n','operator-lab-lvms','-l','operator-lab/run='+plan['run'],'-o','json'])]:
   try:
    r=subprocess.run(oc+args,capture_output=True,text=True,timeout=8);raw={'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
    if r.returncode==0:values[key]=json.loads(r.stdout)
    else:errors[key]=r.stderr[-300:]
   except (subprocess.TimeoutExpired,ValueError) as exc:
    raw={'exit':None,'error':type(exc).__name__};errors[key]=type(exc).__name__
   save(rd/(key+'-raw.json'),raw)
  result={'schema':'lvms08-volume-diagnostic-v2','observed_utc':now().isoformat(),'errors':errors,'host_boot_id':host,'producer_sha256':source_sha};qualified=False
  if not errors and len(values)==4:
   pods=values.pop('pods')['items'];io=[p for p in pods if p.get('metadata',{}).get('labels',{}).get('app')=='lvms-io' and not p['metadata'].get('deletionTimestamp')]
   result['pods']=[{'name':p['metadata']['name'],'uid':p['metadata']['uid'],'app':p['metadata'].get('labels',{}).get('app'),'phase':p.get('status',{}).get('phase'),'conditions':p.get('status',{}).get('conditions',[])} for p in pods]
   if len(io)==1:
    capture={'schema':'lvms-volume-identity-capture-v1','captured_at':result['observed_utc'],**values,'pod':io[0]};evaluation=identity.evaluate(contract,initial,capture);result['identity']=evaluation;save(rd/'capture.json',capture)
    forbidden=[x for x in evaluation.get('differences',[]) if not (x.get('field')=='pod_uid' and x.get('allowed_replacement') is True)]
    assert not forbidden,'Actual durable identity difference observed'
    nonready=[x for x in evaluation.get('problems',[]) if not (x.get('problem','').startswith('after consumer phase:') or x.get('problem') in ('after consumer Pod is not Ready','after consumer Ready condition missing','after consumer scheduled hostname: missing evidence'))]
    assert not nonready,'Identity/placement discrepancy beyond readiness observed'
    owned=len(pods)==2 and {p['metadata'].get('labels',{}).get('app') for p in pods}=={'lvms-io','lvms-reader'}
    qualified=evaluation.get('verdict')=='Observed' and owned and all(p.get('status',{}).get('phase')=='Running' and p.get('spec',{}).get('nodeName')=='master-0' and not p['metadata'].get('deletionTimestamp') and any(c.get('type')=='Ready' and c.get('status')=='True' for c in p.get('status',{}).get('conditions',[])) for p in pods)
    if qualified:
     fingerprint=json.dumps({'volume':{k:evaluation['after'][k] for k in ('pvc_uid','pv_uid','storage_class_uid','volume_handle','node_affinity')},'pods':[{'uid':p['metadata']['uid'],'ready':[c.get('lastTransitionTime') for c in p['status']['conditions'] if c.get('type')=='Ready'],'containers':[{'imageID':c.get('imageID'),'restartCount':c.get('restartCount'),'state':c.get('state')} for c in p['status'].get('containerStatuses',[])]} for p in sorted(pods,key=lambda p:p['metadata']['name'])]},sort_keys=True)
     if fingerprint!=previous:previous=fingerprint;since=time.monotonic();count=0
     count+=1
  if not qualified:previous=None;since=None;count=0
  elapsed=0 if since is None else time.monotonic()-since;result['sampled_stability_seconds']=elapsed;result['stable_sample_count']=count;save(rd/'result.json',result);latest({'stage':'Sampling unchanged identity and natural workload readiness','attempt':attempt,'complete':not errors,'identity':result.get('identity',{}).get('verdict'),'stable_sample_count':count,'sampled_stability_seconds':elapsed,'observed_utc':now().isoformat()})
  if qualified and elapsed>=120 and count>=3:
   qname='qualified-identity-stability-'+stamp;q=w/qname;shutil.copytree(rd,q);summary={'receipt_directory':qname,'errors':{},'verdict':'Observed','problems':[],'differences':result['identity']['differences'],'pods':result['pods'],'stability_seconds':elapsed,'stable_sample_count':count,'stability_source_sha256':source_sha,'host_boot_id':host,'scope':'Sampled readiness gate only; not availability measurement or reconstruction of the earlier failed capture'};save(w/'identity-stability-qualified-summary.json',summary);save(d/'result.json',{'exit':0,**summary});print(json.dumps({'exit':0,'qualified':True,'stable_sample_count':count,'stability_seconds':elapsed,'receipt_directory':qname}));break
  time.sleep(min(20,max(0,(end-now()).total_seconds())))
 else:raise ValueError('No complete sampled readiness gate before the protected continuation cutoff')
except Exception as exc:
 if not (d/'result.json').exists():save(d/'result.json',{'exit':2,'observed_utc':now().isoformat(),'reason':str(exc),'mutation':False})
 print(json.dumps({'exit':2,'reason':str(exc),'mutation':False}));raise SystemExit(2)
