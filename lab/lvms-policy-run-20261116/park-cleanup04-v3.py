"""Preview and gracefully park after both case workers have ended."""
from remote import python,HERE
import json
source=r'''from pathlib import Path
import datetime as dt,hashlib,json,os,subprocess,time
os.umask(0o077);b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-04';s=b/'case-final-stop-window04-v3'
for name in ('await-resumed-ha','cleanup-execution'):
 d=w/name;assert (d/'result.json').is_file(),name+' has not produced a terminal result'
 launch=json.loads((d/'launch.json').read_bytes());pid=launch['pid'];cmd=Path('/proc')/str(pid)/'cmdline'
 assert not cmd.exists() or str(d/'worker.py').encode() not in cmd.read_bytes(),'Owned case worker remains active'
# An honest fallback pin allows parking even when cleanup holds; never fake Observed.
case3=b/'lvms03-window04-outcome.json'
if not case3.exists():
 result=json.loads((w/'cleanup-execution/result.json').read_bytes())
 with case3.open('x') as f:json.dump({'schema':'lvms04-cleanup-held-v1','run':b.name,'assessment':'Blocked','reason':'Cleanup successor did not complete; original Blocked result and desired state retained','worker_result':result},f,indent=2)
case2=b/'lvms02-assessment.json'
if not case2.exists():
 candidates=[]
 for p in b.glob('lvms02-*.json'):
  try:
   v=json.loads(p.read_bytes())
   if v.get('assessment')=='Observed' and hashlib.sha256(p.read_bytes()).hexdigest()=='4f5dac535d2e1b29ccbc8d31ba25d52bdea01e516d4be314b73b6b0501a6114b':candidates.append(p)
  except ValueError:pass
 assert len(candidates)==1;case2=candidates[0]
assert hashlib.sha256(case2.read_bytes()).hexdigest()=='4f5dac535d2e1b29ccbc8d31ba25d52bdea01e516d4be314b73b6b0501a6114b'
args=['python3',str(s/'park-final-ha-window04-v3.py'),'--state-dir',str(b),'--window-dir',str(w),'--primary-archive','primary-final-archive-20261117T012126545560Z.jsonl']
for case,path in [('LVMS01',b/'lvms01-assessment.json'),('LVMS02',case2),('LVMS03',case3)]:args+=['--case-result',case+'='+path.name+':'+hashlib.sha256(path.read_bytes()).hexdigest()]
def invoke(label,cmd,timeout):
 r=subprocess.run(cmd,capture_output=True,text=True,timeout=timeout)
 for suffix,text in [('stdout',r.stdout),('stderr',r.stderr)]:
  with (w/(label+'.'+suffix)).open('x') as f:f.write(text)
 assert r.returncode==0,label+' refused: '+r.stderr[-700:]
 return json.loads(r.stdout)
preview=invoke('park-v3-preview',args,150);result=invoke('park-v3-apply',args+['--apply','--preview',preview['preview']],480)
# Preserve full offline capture using the exact reviewed controller's host inspector.
import sys,importlib.util
sys.path.insert(0,str(s));spec=importlib.util.spec_from_file_location('park04final',s/'park-final-ha-window04-v3.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
plan=json.loads((b/'plan.json').read_bytes());raw=mod.inspect_host(b,plan,mod.expected_uuids(b,plan),{name:'shut off' for name in mod.DOMAINS});raw['host_boot_id']=Path('/proc/sys/kernel/random/boot_id').read_text().strip();raw['captured_utc']=dt.datetime.now(dt.timezone.utc).isoformat();raw['auto_stop_timer']=mod.park.capture_timer(dt.datetime.now(dt.timezone.utc),required_remaining=0)
stop=json.loads((w/mod.RESULT_NAME).read_bytes());assert raw['backing_file_metadata']==stop['final_backing_file_metadata'];assert all(x['state']=='shut off' for x in raw['domains'].values())
with (w/'final-ha-offline-host-raw-v3.json').open('x') as f:json.dump(raw,f,indent=2)
for d in w.glob('resource-observer-*'):
 (d/'resource-stop').touch(exist_ok=False)
 for _ in range(40):
  if (d/'resource-monitor-finished.json').exists():break
  time.sleep(1)
 else:raise ValueError('Owned resource sampler has not finished')
print(json.dumps({'assessment':'Stopped gracefully','all_six_domains_off':True,'stop_result_sha256':hashlib.sha256((w/mod.RESULT_NAME).read_bytes()).hexdigest(),'resource_stream_closed':True}))
'''
r=python(source,720)
with (HERE/'case-window-04/parked.json').open('x') as f:json.dump(r,f,indent=2)
print(json.dumps(r))
