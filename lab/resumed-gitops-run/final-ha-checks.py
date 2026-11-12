import sys,subprocess,json,datetime as dt,os
from pathlib import Path
os.umask(0o077);p=Path(__file__).resolve().parent;root=p.parents[2]
steps=[('capture.py',['post-gitops-ha','3']),('verify-ha-fixture.py',[]),('build-ha-record.py',[])]
for f,args in steps:
 with (p/(f+'.ha-final.stdout')).open('x') as out,(p/(f+'.ha-final.stderr')).open('x') as err:r=subprocess.run([sys.executable,str(p/f)]+args,stdout=out,stderr=err,timeout=1000)
 print(f+' exit '+str(r.returncode),flush=True)
 if r.returncode:raise SystemExit('Final HA checks stopped; inspect private receipt before action')
r=subprocess.run([sys.executable,str(root/'repos/transition-readiness/lab/check-gitops-ha.py'),str(p/'gitops-03-evidence.json')],capture_output=True,text=True,timeout=20);(p/'gitops-03-result.json').write_text(r.stdout);(p/'gitops-03-result.stderr').write_text(r.stderr);print(r.stdout,flush=True);raise SystemExit(r.returncode)
