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
 return ['python3',str((b/'case-negative-window03-v1/lvms_negative_case_window03.py') if script=='lvms_negative_case.py' else s/script),'--state-dir',str(b),'--primary-archive',archive,'--platform-receipt',platform_name]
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
 negative=b/'case-negative-window03-v1';nm=negative/'source-manifest.json'
 assert hashlib.sha256(nm.read_bytes()).hexdigest()=='5fbae871e71f8168f585cd74d4ae81e5cacca0ca8e7b5a17e597d0642dbca9fd'
 for name,digest in json.loads(nm.read_bytes())['files_sha256'].items():assert Path(name).name==name and hashlib.sha256((negative/name).read_bytes()).hexdigest()==digest
 w=b/'case-window-03';window=json.loads((w/'window.json').read_bytes());parking=dt.datetime.fromisoformat(window['preparation_cutoff_utc'])
 assert Path('/proc/sys/kernel/random/boot_id').read_text().strip()==window['host_boot_id']
 checks=w/'fresh-readchecks-v2'
 live=json.loads((checks/'check-resumed-ha.stdout').read_bytes());data=json.loads((checks/'check-resumed-original-data.stdout').read_bytes())
 probe=json.loads((w/'resumed-probe1-supplemental-readonly.json').read_bytes())
 assert live['assessment']==data['assessment']==probe['assessment']=='Observed'
 assert data['acknowledged_records']==10524 and data['bad_records']==data['missing_acknowledged_records']==0
 archive='primary-final-archive-20261117T012126545560Z.jsonl';platform_name=live['platform_receipt']
 assert not (b/'lvms02-master-2-apply-intent.json').exists() and not (b/'lvms03-start-intent.json').exists()
 save('launch-binding.json',{'at':now().isoformat(),'window_sha256':hashlib.sha256((w/'window.json').read_bytes()).hexdigest(),'source_manifest_sha256':hashlib.sha256(manifest.read_bytes()).hexdigest(),'negative_source_manifest_sha256':hashlib.sha256(nm.read_bytes()).hexdigest(),'fresh_checks':{str(f.relative_to(b)):hashlib.sha256(f.read_bytes()).hexdigest() for f in (checks/'check-resumed-ha.stdout',checks/'check-resumed-original-data.stdout',w/'resumed-probe1-supplemental-readonly.json')},'scope':'Continue ONLY LVMS02 index2 then LVMS03; node1 writer, original natural observation and topology never replayed; timing ungraded'})
 refresh();phase('lvms02-apply-2',common('lvms_added_probes.py')+['--index','2','--apply'],120)
 terminal(2)
 refresh();phase('lvms02-capture-2',common('lvms_added_probes.py')+['--index','2','--capture'])
 refresh();r=phase('lvms02-evaluate',common('lvms_added_probes.py')+['--evaluate']);assert r.get('assessment')=='Observed'
 assert (parking-now()).total_seconds()>300,'LVMS02 preserved; insufficient negative-case reserve'
 refresh();preview=phase('lvms03-preview',common('lvms_negative_case.py')+['--index','2'])
 phase('lvms03-apply',common('lvms_negative_case.py')+['--index','2','--apply','--preview-receipt',preview['preview_filename']])
 refresh();case=phase('lvms03-capture',common('lvms_negative_case.py')+['--index','2','--capture'],150)
 assert case.get('result',{}).get('assessment')=='Observed','Negative case did not qualify; preserve adverse state'
 refresh();cleanup=phase('lvms03-cleanup-preview',common('lvms_negative_case.py')+['--index','2','--cleanup','--case-receipt',case['result_filename']])
 phase('lvms03-cleanup-apply',common('lvms_negative_case.py')+['--index','2','--cleanup','--apply','--case-receipt',case['result_filename'],'--preview-receipt',cleanup['cleanup_preview_filename']])
 progress('Both follow-on cases captured and temporary class restored')
 save('result.json',{'at':now().isoformat(),'exit':0,'lvms02':'Observed','lvms03_result_filename':case['result_filename'],'cleanup_restored':True,'timing_verdict':'Not graded','resource_gap_acceptance':'Pending user decision; no goal-complete claim'})
except Exception as exc:
 progress('Stopped for evidence review; no mutation replay')
 save('result.json',{'at':now().isoformat(),'exit':2,'reason':str(exc),'timing_verdict':'Not graded'});raise
