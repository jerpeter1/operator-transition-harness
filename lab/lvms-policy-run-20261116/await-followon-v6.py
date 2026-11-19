"""Sequential, one-shot LVMS02/03 orchestration after the frozen original audit."""
from pathlib import Path
import datetime as dt,hashlib,json,os,subprocess,sys,time
os.umask(0o077)
if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
 raise RuntimeError("Optimized Python is not allowed for guarded orchestration")
b=Path('/home/ec2-user/lvms-full-20261116-policy1');d=Path(__file__).parent;s=b/'case-post-v6';sys.path.insert(0,str(s))
now=lambda:dt.datetime.now(dt.timezone.utc)
def save(name,obj):
 with (d/name).open('x') as f:json.dump(obj,f,indent=2);f.flush();os.fsync(f.fileno())
def progress(stage):
 p=d/'latest.json';q=d/'latest.tmp';q.write_text(json.dumps({'at':now().isoformat(),'stage':stage}));os.replace(q,p)
def phase(name,args,timeout=60,reserve=15):
 remaining=(parking-now()).total_seconds()
 if remaining<=timeout+reserve:raise ValueError('Full operational phase budget does not fit before parking: '+name)
 progress(name)
 try:
  r=subprocess.run(args,capture_output=True,timeout=timeout)
  code=r.returncode;out=r.stdout;err=r.stderr
 except subprocess.TimeoutExpired as exc:
  code=124;out=exc.stdout or b'';err=exc.stderr or b''
 for suffix,raw in [('stdout',out),('stderr',err)]:
  if isinstance(raw,str):raw=raw.encode()
  with (d/(name+'.'+suffix)).open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 save(name+'-command.json',{'at':now().isoformat(),'exit':code,'command':args,'timeout_seconds':timeout})
 if code!=0:raise ValueError(name+' refused or reached its operational cutoff; preserve one-shot intents and inspect output')
 return json.loads(out)
def common(script):
 return ['python3',str(s/script),'--state-dir',str(b),'--primary-archive',archive,'--platform-receipt',platform_name]
def refresh():
 global platform_name
 p=json.loads((b/platform_name).read_bytes());age=(now()-dt.datetime.fromisoformat(p['observed_utc'])).total_seconds()
 if age>150:
  name='platform-'+now().strftime('%H%M%S%f')
  budget=min(420,int((parking-now()).total_seconds())-60)
  if budget<60:raise ValueError('No operational reserve for a fresh read-only platform capture')
  p=phase(name,['python3',str(s/'lvms_platform_capture.py'),'--state-dir',str(b),'--expected-nodes','3','--phase','lvms-followon-ha','--require-ha'],budget)
  assert p.get('snapshot_prerequisites_pass') is True
  platform_name=Path(p['snapshot']).name+'-qualification.json'
def terminal(index):
 import lvms_added_probes as added
 plan=json.loads((b/'plan.json').read_bytes());resource=added.rendered(index,plan,s)
 names={p['metadata']['name'].split('-',1)[0]:p['metadata']['name'] for p in resource['items'] if p['kind']=='Pod'}
 limit=time.monotonic()+90;poll=0
 while time.monotonic()<limit and now()<parking:
  poll+=1
  writer=added.oc_json(b,['get','pod',names['writer'],'-n',added.NAMESPACE,'-o','json'])
  reader=added.oc_json(b,['get','pod',names['reader'],'-n',added.NAMESPACE,'-o','json'])
  save('probe-'+str(index)+'-poll-'+str(poll)+'.json',{'at':now().isoformat(),'writer':writer,'reader':reader})
  assert writer['status']['phase']!='Failed','Finite writer failed; no replay'
  if writer['status']['phase']=='Succeeded' and reader['status']['phase']=='Running' and any(c.get('type')=='Ready' and c.get('status')=='True' for c in reader['status'].get('conditions',[])):return
  time.sleep(2)
 raise ValueError('Finite writer/reader evidence not ready before bounded operational cutoff; no timing verdict')
try:
 manifest=s/'source-manifest.json';assert hashlib.sha256(manifest.read_bytes()).hexdigest()=='a37ab699c165d21067c482a4d4e1104d10462795c68fce5e9623233f1633b11c'
 for name,digest in json.loads(manifest.read_bytes())['files_sha256'].items():assert Path(name).name==name and hashlib.sha256((s/name).read_bytes()).hexdigest()==digest
 w=json.loads((b/'case-window-02/window.json').read_bytes());parking=dt.datetime.fromisoformat(w['parking_start_utc'])
 audit_owner=b/'case-window-02/await-final-audit-v5-20261117T004943736618Z/result.json'
 save('launch-binding.json',{'at':now().isoformat(),'audit_owner':str(audit_owner),'source_manifest_sha256':hashlib.sha256(manifest.read_bytes()).hexdigest(),'parking_start_utc':parking.isoformat(),'scope':'Sequential separately scoped LVMS02 and LVMS03 only after frozen full LVMS01; no observer reset, disk wipe, node restart, policy or timer change; mutation refusal stops without replay'})
 progress('Waiting for frozen full original LVMS01 audit')
 audit=None
 while now()<parking-dt.timedelta(minutes=3):
  if audit_owner.is_file():
   try:audit=json.loads(audit_owner.read_bytes())
   except (ValueError,UnicodeError):audit=None
   if isinstance(audit,dict) and 'exit' in audit:break
  time.sleep(1 if audit_owner.exists() else 10)
 assert isinstance(audit,dict),'Final audit not ready with three-minute case reserve'
 assert audit.get('exit')==0,'Final LVMS01 audit refused; no follow-on action'
 archive=audit['primary_archive'];platform_name=audit['platform_receipt']
 assert (parking-now()).total_seconds()>180,'Insufficient operational reserve for follow-on cases'
 refresh();phase('lvms02-preview-both',common('lvms_added_probes.py'))
 for index in (1,2):
  refresh();phase('lvms02-apply-'+str(index),common('lvms_added_probes.py')+['--index',str(index),'--apply'],120)
  terminal(index)
  refresh();phase('lvms02-capture-'+str(index),common('lvms_added_probes.py')+['--index',str(index),'--capture'])
 refresh();r=phase('lvms02-evaluate',common('lvms_added_probes.py')+['--evaluate']);assert r.get('assessment')=='Observed'
 assert (parking-now()).total_seconds()>240,'LVMS02 preserved; insufficient operational reserve to start negative case'
 refresh();preview=phase('lvms03-preview',common('lvms_negative_case.py')+['--index','2'])
 phase('lvms03-apply',common('lvms_negative_case.py')+['--index','2','--apply','--preview-receipt',preview['preview_filename']])
 refresh();case=phase('lvms03-capture',common('lvms_negative_case.py')+['--index','2','--capture'],150)
 assert case.get('result',{}).get('assessment')=='Observed','Negative case result is not Observed; preserve adverse state and raw evidence'
 refresh();cleanup=phase('lvms03-cleanup-preview',common('lvms_negative_case.py')+['--index','2','--cleanup','--case-receipt',case['result_filename']])
 phase('lvms03-cleanup-apply',common('lvms_negative_case.py')+['--index','2','--cleanup','--apply','--case-receipt',case['result_filename'],'--preview-receipt',cleanup['cleanup_preview_filename']])
 progress('Both follow-on cases captured and temporary class restored')
 save('result.json',{'at':now().isoformat(),'exit':0,'lvms02':'Observed','lvms03_result_filename':case['result_filename'],'cleanup_restored':True,'timing_verdict':'Not graded','resource_gap_acceptance':'Separate pending user decision; no goal-complete claim'})
except Exception as exc:
 progress('Stopped for evidence review; no mutation replay')
 save('result.json',{'at':now().isoformat(),'exit':2,'reason':str(exc),'timing_verdict':'Not graded'});raise
