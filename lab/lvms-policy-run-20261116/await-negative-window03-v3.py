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
 return ['python3',str((b/'case-negative-window03-v3/lvms_negative_case_window03_v3.py') if script=='lvms_negative_case.py' else s/script),'--state-dir',str(b),'--primary-archive',archive,'--platform-receipt',platform_name]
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
 w=b/'case-window-03';window=json.loads((w/'window.json').read_bytes());parking=dt.datetime.fromisoformat(window['preparation_cutoff_utc'])
 assert Path('/proc/sys/kernel/random/boot_id').read_text().strip()==window['host_boot_id']
 negative=b/'case-negative-window03-v3';manifest=json.loads((negative/'source-manifest.json').read_bytes())
 for name,sha in manifest['files_sha256'].items():assert hashlib.sha256((negative/name).read_bytes()).hexdigest()==sha
 assert not (b/'lvms03-start-intent.json').exists(),'Negative action already started; no replay'
 assert json.loads((b/'lvms02-assessment.json').read_bytes())['assessment']=='Observed'
 archive='primary-final-archive-20261117T012126545560Z.jsonl'
 platform_name=json.loads((w/'fresh-readchecks-v2/check-resumed-ha.stdout').read_bytes())['platform_receipt']
 save('launch-binding.json',{'at':now().isoformat(),'scope':'ONLY LVMS03 after timestamp-only saved-result comparison correction; no02 or01 replay','negative_manifest_sha256':hashlib.sha256((negative/'source-manifest.json').read_bytes()).hexdigest(),'migration_sha256':hashlib.sha256((w/'negative-preaction-audit-binding-migration.json').read_bytes()).hexdigest()})
 refresh();preview=phase('lvms03-preview',common('lvms_negative_case.py')+['--index','2'])
 phase('lvms03-apply',common('lvms_negative_case.py')+['--index','2','--apply','--preview-receipt',preview['preview_filename']])
 refresh();case=phase('lvms03-capture',common('lvms_negative_case.py')+['--index','2','--capture'],150)
 assert case.get('result',{}).get('assessment')=='Observed','Negative case not Observed; preserve raw state'
 refresh();cleanup=phase('lvms03-cleanup-preview',common('lvms_negative_case.py')+['--index','2','--cleanup','--case-receipt',case['result_filename']])
 phase('lvms03-cleanup-apply',common('lvms_negative_case.py')+['--index','2','--cleanup','--apply','--case-receipt',case['result_filename'],'--preview-receipt',cleanup['cleanup_preview_filename']])
 progress('Missing mandatory device observed and exact owned class removed')
 save('result.json',{'exit':0,'at':now().isoformat(),'lvms03_result_filename':case['result_filename'],'cleanup_restored':True,'timing_verdict':'Not graded'})
except Exception as exc:
 progress('Held for evidence review; no replay');save('result.json',{'exit':2,'reason':str(exc),'at':now().isoformat()});raise
