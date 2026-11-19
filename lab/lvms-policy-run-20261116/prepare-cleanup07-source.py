"""Seal checked Window07 source locally; performs no cloud, guest or disk action."""
from pathlib import Path
import hashlib,json,os,py_compile
p=Path(__file__).resolve().parent;project=p.parents[2];repo=project/'repos/transition-readiness/lab';stage=p/'window07-source-stage';os.umask(0o077)
sha=lambda raw:hashlib.sha256(raw).hexdigest()
def put(path,value):
 raw=(json.dumps(value,sort_keys=True,indent=2)+'\n').encode()
 if path.exists():assert path.read_bytes()==raw,'Sealed input changed: '+str(path)
 else:
  with path.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 return sha(raw)
checks_path=p/'window07-source-checks.json';checks=json.loads(checks_path.read_bytes());assert checks['review_complete'] is True
for name,digest in checks['files_sha256'].items():assert sha(Path(name).read_bytes())==digest,name
manifests={}
for dirname,required in [('ha-source-v1',{'resume-ha-window07.py','park-final-ha-window07-v3.py','lvms_closed_host_epochs.py'}),('cleanup-source-v1',{'lvms03_cleanup_successor_window07.py','cleanup-coordinator7.py','lvms_closed_host_epochs.py','lvms_closed_runtime.py'})]:
 d=stage/dirname;files={x.name:sha(x.read_bytes()) for x in d.glob('*.py') if x.is_file() and not x.is_symlink()};assert required<=set(files)
 for name in files:py_compile.compile(str(d/name),doraise=True)
 manifests[dirname]=put(d/'source-manifest.json',{'schema':'lvms-cleanup07-source-manifest-v1','files_sha256':files})
files={str(x.resolve()):sha(x.read_bytes()) for d in ('ha-source-v1','cleanup-source-v1') for x in (stage/d).iterdir() if x.is_file()}
for name in ('start-cleanup-window07.py','finalize-cleanup-window07.py','run-cleanup07-stages.py','park-cleanup07.py','stop-window07-cloud.py','collect-window07-evidence.py','monitor-cleanup07.py','prepare-cleanup07-source.py','remote.py','start-ha-followon-window.py'):
 files[str((p/name).resolve())]=sha((p/name).read_bytes())
files[str(repo/'serial_ssh_transport.py')]=sha((repo/'serial_ssh_transport.py').read_bytes())
for x in (p/'window07-history-sidecar').rglob('*'):
 if x.is_file():files[str(x.resolve())]=sha(x.read_bytes())
review={'schema':'lvms-cleanup07-reviewed-source-v1','review_complete':True,'controllers':{'resume':'resume-ha-window07.py','stop':'park-final-ha-window07-v3.py','cleanup':'lvms03_cleanup_successor_window07.py'},'files_sha256':files,'ha_source_manifest_sha256':manifests['ha-source-v1'],'cleanup_source_manifest_sha256':manifests['cleanup-source-v1'],'source_checks_sha256':sha(checks_path.read_bytes()),'scope':'Bounded cleanup continuation; closed guest03–06 and both host-only retrieval boots retained; fresh checks and exact one-shot patch required; no observation/writer replay'}
print(json.dumps({'source_review_sha256':put(p/'cleanup07-source-review.json',review),'source_files':len(files),'no_compute_started':True}))
