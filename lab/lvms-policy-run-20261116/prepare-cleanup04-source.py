"""Freeze local reviewed source; no cloud actions."""
from pathlib import Path
import hashlib,json,os,shutil,py_compile
p=Path(__file__).resolve().parent;r=p.parents[2]/'repos/transition-readiness/lab'
sha=lambda x:hashlib.sha256(x).hexdigest()
def save(path,data):
 raw=json.dumps(data,sort_keys=True,indent=2).encode()
 if path.exists():assert path.read_bytes()==raw,path
 else:path.write_bytes(raw)
 return sha(raw)
def stage(name,files):
 d=p/name;d.mkdir(exist_ok=True)
 assert {x.name for x in d.glob('*.py')}<=set(files)
 for name,src in files.items():
  raw=src.read_bytes();py_compile.compile(str(src),doraise=True)
  if (d/name).exists():assert (d/name).read_bytes()==raw,name
  else:(d/name).write_bytes(raw)
 return save(d/'source-manifest.json',{'schema':'lvms-cleanup04-source-manifest-v1','files_sha256':{name:sha((d/name).read_bytes()) for name in sorted(files)}})
old=p/'closed-window03-evidence/ha-resume-source-v1';m=json.loads((old/'source-manifest.json').read_bytes())
for name,digest in m['files_sha256'].items():assert sha((old/name).read_bytes())==digest,name
ha={name:old/name for name,digest in m['files_sha256'].items() if name.endswith('.py')}
for name in ('resume-ha-window04.py','park-final-ha-window04.py'):ha[name]=r/'lvms-policy-run-20261116'/name
own={name:r/name for name in ('lvms03_cleanup_successor.py','lvms03_supplemental_offline.py','lvms_resume_guest_map.py')}
for name in ('check-cleanup-live4.py','create-cleanup-readers4.py','check-cleanup-original-data4.py','check-cleanup-added-readonly4.py','mint-cleanup-continuity4.py','cleanup-recovery4.py','cleanup-resource4.py','cleanup-coordinator4.py'):own[name]=p/name
ha_sha=stage('ha-cleanup-source-v1',ha);cleanup_sha=stage('cleanup-source-v1',own)
files={str(path.resolve()):sha(path.read_bytes()) for d in ('ha-cleanup-source-v1','cleanup-source-v1') for path in (p/d).iterdir() if path.is_file()}
for name in ('start-cleanup-window04.py','finalize-cleanup-window04.py','run-cleanup04-stages.py','park-cleanup04.py','stop-window04-cloud.py','collect-window04-evidence.py','monitor-cleanup04.py'):files[str(p/name)]=sha((p/name).read_bytes())
review={'schema':'lvms-cleanup04-reviewed-source-v1','review_complete':True,'controllers':{'resume':'resume-ha-window04.py','stop':'park-final-ha-window04.py','cleanup':'lvms03_cleanup_successor.py'},'files_sha256':files,'ha_source_manifest_sha256':ha_sha,'cleanup_source_manifest_sha256':cleanup_sha}
save(p/'cleanup04-source-review.json',review)
print(json.dumps({'ha_files':len(ha),'cleanup_files':len(own),'source_review_sha256':sha((p/'cleanup04-source-review.json').read_bytes())}))
