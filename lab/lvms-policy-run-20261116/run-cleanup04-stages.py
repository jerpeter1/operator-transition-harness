"""Run exact previewed mounts/boots, with a real resource sample before guest boot."""
from remote import python,HERE
from pathlib import Path
import json,hashlib
code=r'''from pathlib import Path
import datetime as dt,hashlib,json,os,subprocess,time
os.umask(0o077);b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-04';s=b/'ha-cleanup-source-v1';own=b/'cleanup-source-v1';window=json.loads((w/'window.json').read_bytes())
assert Path('/proc/sys/kernel/random/boot_id').read_text().strip()==window['host_boot_id']
def invoke(label,args,timeout=90):
 r=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
 for suffix,text in [('stdout',r.stdout),('stderr',r.stderr)]:
  with (w/(label+'.'+suffix)).open('x') as f:f.write(text)
 assert r.returncode==0,label+' refused: '+r.stderr[-500:]
 return json.loads(r.stdout)
base=['python3',str(s/'resume-ha-window04.py'),'--state-dir',str(b),'--window',str(w/'window.json')]
preview=invoke('mount-preview',base+['--action','mount']);invoke('mount-apply',base+['--action','mount','--apply','--preview',preview['preview']],150)
d=w/('resource-observer-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));d.mkdir(mode=0o700);raw=(own/'cleanup-resource4.py').read_bytes();(d/'worker.py').write_bytes(raw)
f=(d/'worker.log').open('x');proc=subprocess.Popen(['python3',str(d/'worker.py')],stdout=f,stderr=subprocess.STDOUT,start_new_session=True);f.close();(d/'launch.json').write_text(json.dumps({'pid':proc.pid,'worker_sha256':hashlib.sha256(raw).hexdigest(),'window_sha256':hashlib.sha256((w/'window.json').read_bytes()).hexdigest()}))
for attempt in range(20):
 path=d/'resource-latest.json'
 if path.exists():
  sample=json.loads(path.read_bytes());assert sample['host_boot_id']==window['host_boot_id'];assert sample['pool_identity_verified'] is True and sample['host_floor_breached'] is False,'First actual resource sample failed';break
 assert proc.poll() is None,'Resource observer ended before first sample';time.sleep(2)
else:raise ValueError('No actual resource sample before guest boot')
preview=invoke('boot-preview',base+['--action','boot'],150);invoke('boot-apply',base+['--action','boot','--apply','--preview',preview['preview']],240)
# Recovery owner and execution coordinator use copied immutable bytes and separate logs.
for dirname,filename in [('await-resumed-ha','cleanup-recovery4.py'),('cleanup-execution','cleanup-coordinator4.py')]:
 d=w/dirname;d.mkdir(mode=0o700);raw=(own/filename).read_bytes();(d/'worker.py').write_bytes(raw)
 f=(d/'worker.log').open('x');proc=subprocess.Popen(['python3',str(d/'worker.py')],stdout=f,stderr=subprocess.STDOUT,start_new_session=True);f.close()
 (d/'launch.json').write_text(json.dumps({'pid':proc.pid,'source_filename':filename,'source_sha256':hashlib.sha256(raw).hexdigest(),'window_sha256':hashlib.sha256((w/'window.json').read_bytes()).hexdigest(),'at':dt.datetime.now(dt.timezone.utc).isoformat()}))
print(json.dumps({'assessment':'Exact guests started; actual resource sample preceded boot','workers_launched':True,'host_boot_id':window['host_boot_id']}))
'''
r=python(code,720)
with (HERE/'case-window-04/stages-launched.json').open('x') as f:json.dump(r,f,indent=2)
print(json.dumps(r))
