"""Run the first guarded addition under the original continuous HTTP observer."""
import subprocess,sys,json,os
from common import HERE
os.umask(0o077)
assert json.loads((HERE/'baseline-http-first600.json').read_text())['accepted'] is True
steps=[('capture.py',['before-first-add','1'],330),('check-etcd.py',['1'],100),('verify-fixture.py',[],150),('mark-first-addition.py',[],150),('prepare-join-media.py',['--stage'],1200),('boot-added.py',['--index','1'],700),('enroll-added.py',['--index','1'],1800),('await-two-node-health.py',[],1500)]
for name,args,limit in steps:
 print('Running '+name,flush=True);r=subprocess.run([sys.executable,str(HERE/name),*args],timeout=limit)
 if r.returncode:raise SystemExit('Step did not complete: '+name+'; preserve actual process/intents/clocks before any retry')
print('First added node has native certificates and exact two-node platform/database health.',flush=True)
