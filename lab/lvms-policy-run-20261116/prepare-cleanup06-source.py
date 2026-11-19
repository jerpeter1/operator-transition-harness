"""Freeze reviewed Window06 source locally; performs no cloud or guest action."""
from pathlib import Path
import hashlib,json,os,py_compile
p=Path(__file__).resolve().parent;project=p.parents[2];r=project/'repos/transition-readiness/lab';stage_root=p/'window06-source-stage';os.umask(0o077)
sha=lambda raw:hashlib.sha256(raw).hexdigest()
def save(path,value):
 raw=json.dumps(value,sort_keys=True,indent=2).encode()
 if path.exists():assert path.read_bytes()==raw,str(path)
 else:path.write_bytes(raw)
 return sha(raw)
def stage(dirname,files):
 d=stage_root/dirname;d.mkdir(exist_ok=True,parents=True,mode=0o700);assert {x.name for x in d.glob('*.py')}<=set(files)
 for name,source in files.items():
  raw=source.read_bytes();py_compile.compile(str(source),doraise=True)
  if (d/name).exists():assert (d/name).read_bytes()==raw,name
  else:(d/name).write_bytes(raw)
 return save(d/'source-manifest.json',{'schema':'lvms-cleanup06-source-manifest-v1','files_sha256':{name:sha((d/name).read_bytes()) for name in sorted(files)}})
old=p/'closed-window03-evidence/ha-resume-source-v1';manifest=json.loads((old/'source-manifest.json').read_bytes())
for name,digest in manifest['files_sha256'].items():assert sha((old/name).read_bytes())==digest,name
ha={name:old/name for name in manifest['files_sha256'] if name.endswith('.py')}
for name in ('resume-ha-window06.py','park-final-ha-window06-v3.py'):ha[name]=r/'lvms-policy-run-20261116'/name
own={name:r/name for name in ('lvms03_cleanup_successor_window06.py','lvms03_supplemental_offline.py','lvms_resume_guest_map.py')}
for name in ('check-cleanup-live6.py','create-cleanup-readers6.py','check-cleanup-original-data6.py','check-cleanup-added-readonly6.py','mint-cleanup-continuity6.py','cleanup-recovery6.py','cleanup-resource6.py','cleanup-coordinator6.py','cleanup06_bridge_inputs.py','cleanup06-identity-stability.py'):own[name]=p/name
checks=json.loads((p/'window06-source-checks.json').read_bytes());assert checks['review_complete'] is True
for path,digest in checks['files_sha256'].items():assert sha(Path(path).read_bytes())==digest,path
ha_sha=stage('ha-source-v1',ha);cleanup_sha=stage('cleanup-source-v1',own)
files={str(path.resolve()):sha(path.read_bytes()) for dirname in ('ha-source-v1','cleanup-source-v1') for path in (stage_root/dirname).iterdir() if path.is_file()}
for name in ('start-cleanup-window06.py','finalize-cleanup-window06.py','run-cleanup06-stages.py','park-cleanup06.py','stop-window06-cloud.py','collect-window06-evidence.py','monitor-cleanup06.py','prepare-cleanup06-source.py','remote.py','start-ha-followon-window.py'):files[str(p/name)]=sha((p/name).read_bytes())
files[str(r/'serial_ssh_transport.py')]=sha((r/'serial_ssh_transport.py').read_bytes())
review={'schema':'lvms-cleanup06-reviewed-source-v1','review_complete':True,'controllers':{'resume':'resume-ha-window06.py','stop':'park-final-ha-window06-v3.py','cleanup':'lvms03_cleanup_successor_window06.py'},'files_sha256':files,'ha_source_manifest_sha256':ha_sha,'cleanup_source_manifest_sha256':cleanup_sha,'source_checks_sha256':sha((p/'window06-source-checks.json').read_bytes()),'scope':'Separate bounded cleanup epoch; original observation, writers, windows, code and results preserved'}
review_sha=save(p/'cleanup06-source-review.json',review);print(json.dumps({'ha_files':len(ha),'cleanup_files':len(own),'source_review_sha256':review_sha,'no_compute_started':True}))
