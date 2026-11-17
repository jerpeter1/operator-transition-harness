"""Bounded cheap HA readiness polling, followed by a full qualified snapshot."""
from pathlib import Path
import datetime as dt,json,os,subprocess,time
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

b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-08';d=Path(__file__).parent
window=json.loads((w/'window.json').read_bytes());plan=json.loads((b/'plan.json').read_bytes())
cutoff=dt.datetime.fromisoformat(window['preparation_cutoff_utc'])-dt.timedelta(minutes=10)
oc=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=10s']
now=lambda:dt.datetime.now(dt.timezone.utc)
def save(name,value):
 with (d/name).open('x') as f:json.dump(value,f,indent=2)
def status(stage,**extra):
 p=d/'latest.tmp';p.write_text(json.dumps({'at':now().isoformat(),'stage':stage,**extra}));os.replace(p,d/'latest.json')
def condition(value,kind,wanted):
 rows=[x for x in value.get('status',{}).get('conditions',[]) if x.get('type')==kind]
 return len(rows)==1 and rows[0].get('status')==wanted
try:
 assert Path('/proc/sys/kernel/random/boot_id').read_text().strip()==window['host_boot_id']
 save('launch-binding.json',{'at':now().isoformat(),'window_sha256':__import__('hashlib').sha256((w/'window.json').read_bytes()).hexdigest(),'scope':'Read-only readiness polling; full snapshot required; no repair or timing verdict'})
 attempt=0;full_attempts=0;stability_qualified=False
 while now()<cutoff:
  attempt+=1;values={};errors=[]
  for label,args in [('nodes',['get','nodes','-o','json']),('operators',['get','co','-o','json']),('version',['get','clusterversion','version','-o','json']),('pods',['get','pods','-n','operator-lab-lvms','-l','operator-lab/run='+plan['run'],'-o','json'])]:
   try:
    r=subprocess.run(oc+args,capture_output=True,text=True,timeout=15)
    save(f'poll-{attempt:03d}-{label}.json',{'at':now().isoformat(),'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
    if r.returncode:errors.append(label);continue
    values[label]=json.loads(r.stdout)
   except (subprocess.TimeoutExpired,ValueError) as exc:errors.append(label+':'+type(exc).__name__)
  nodes=values.get('nodes',{}).get('items',[]);operators=values.get('operators',{}).get('items',[]);version=values.get('version',{})
  nodes_ok=len(nodes)==3 and {x['metadata']['name'] for x in nodes}=={n['hostname'] for n in plan['nodes']} and all(condition(n,'Ready','True') for n in nodes)
  operators_ok=bool(operators) and all(condition(x,'Available','True') and condition(x,'Degraded','False') and condition(x,'Progressing','False') for x in operators)
  pods=values.get('pods',{}).get('items',[]);expected_apps={'lvms-io','lvms-reader'}
  workloads_ok=len(pods)==2 and {x.get('metadata',{}).get('labels',{}).get('app') for x in pods}==expected_apps and all(x.get('status',{}).get('phase')=='Running' and condition(x,'Ready','True') and x.get('spec',{}).get('nodeName')=='master-0' and not x.get('metadata',{}).get('deletionTimestamp') for x in pods)
  version_ok=condition(version,'Available','True') and condition(version,'Failing','False') and condition(version,'Progressing','False')
  status('Waiting for stable HA prerequisites',attempt=attempt,ready_nodes=sum(condition(n,'Ready','True') for n in nodes),operators_clear=operators_ok,version_clear=version_ok,capture_errors=errors,original_workloads_ready=workloads_ok)
  if not errors and nodes_ok and operators_ok and version_ok and workloads_ok:
   if not stability_qualified:
    status('Sampling original identities and workload readiness before full qualification',attempt=attempt)
    gate=b/'case-window-08/cleanup-source-v1/cleanup08-identity-stability.py'
    budget=int((cutoff-now()).total_seconds())
    assert budget>=150,'Insufficient bounded readiness-gate reserve'
    q=subprocess.run(['python3',str(gate)],capture_output=True,text=True,timeout=budget)
    (d/'identity-gate.stdout').write_text(q.stdout);(d/'identity-gate.stderr').write_text(q.stderr)
    assert q.returncode==0,'Sampled identity/readiness gate held; preserve exact capture without repair'
    qualified=json.loads(q.stdout);assert qualified.get('exit')==0 and qualified.get('stable_sample_count',0)>=3 and qualified.get('stability_seconds',0)>=120
    stability_qualified=True
   full_attempts+=1;status('Capturing full HA and exact-etcd qualification',attempt=attempt)
   r=subprocess.run(['python3',str(b/'case-post-v6/lvms_platform_capture.py'),'--state-dir',str(b),'--expected-nodes','3','--phase','lvms-cleanup08-ha','--require-ha'],capture_output=True,text=True,timeout=420)
   (d/f'full-{full_attempts}.stdout').write_text(r.stdout);(d/f'full-{full_attempts}.stderr').write_text(r.stderr)
   parsed=json.loads(r.stdout) if r.stdout.strip() else {}
   if r.returncode==0 and parsed.get('snapshot_prerequisites_pass') is True:
    result={'exit':0,'observed_utc':now().isoformat(),'platform_receipt':Path(parsed['snapshot']).name+'-qualification.json','cheap_polls':attempt,'full_captures':full_attempts,'timing_verdict':'Not graded'}
    save('result.json',result);status('Full HA and exact three healthy voters qualified');break
   assert full_attempts<3,'Three full qualification captures refused; inspect specific preserved failures'
  time.sleep(min(25,max(0,(cutoff-now()).total_seconds())))
 else:raise ValueError('HA readiness did not qualify before the protected case-preparation reserve; no timing verdict')
except Exception as exc:
 if not (d/'result.json').exists():save('result.json',{'exit':2,'at':now().isoformat(),'reason':str(exc),'timing_verdict':'Not graded'})
 status('Held for evidence review; no repair')
