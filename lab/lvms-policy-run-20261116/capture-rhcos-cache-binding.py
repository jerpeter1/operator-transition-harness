"""Read-only binding of the ISO actually selected by the successful initial build."""
import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import datetime,hashlib,json,os,pathlib,re,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');target=b/'rhcos-cache-binding.json';assert not target.exists() and not target.is_symlink()
result_raw=(b/'build-result.json').read_bytes();result=json.loads(result_raw);assert result['exit']==0
log_raw=(b/'image-build.log').read_bytes();log=log_raw.decode();pattern=r'/home/ec2-user/\.cache/agent/image_cache/[A-Za-z0-9_./-]+\.iso';paths=set(re.findall(pattern,log));assert len(paths)==1,'Actual successful build must select one unambiguous cached ISO'
path=pathlib.Path(next(iter(paths)));assert path.parent==pathlib.Path('/home/ec2-user/.cache/agent/image_cache') and not path.is_symlink() and path.is_file()
installer='/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install';version=subprocess.check_output([installer,'version'],text=True,timeout=30);release='sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c';assert release in version and '5.1.0-0.nightly-2026-11-04-060553' in version
before=path.stat();digest=hashlib.sha256()
with path.open('rb') as f:
 for block in iter(lambda:f.read(4*1024*1024),b''):digest.update(block)
after=path.stat();assert (before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns)
selection=[{'line_number':i+1,'line_sha256':hashlib.sha256(line.encode()).hexdigest(),'cache_path':str(path)} for i,line in enumerate(log.splitlines()) if str(path) in line]
value={'schema':'lvms-rhcos-cache-binding-v1','run':b.name,'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'build_result_sha256':hashlib.sha256(result_raw).hexdigest(),'image_build_log_sha256':hashlib.sha256(log_raw).hexdigest(),'cache_path':str(path),'cache_iso_sha256':digest.hexdigest(),'cache_iso_bytes':before.st_size,'pinned_release_digest':release,'source_release_digest':release,'source_selection_evidence':selection,'source_metadata_identity':{'installer_version_sha256':hashlib.sha256(version.encode()).hexdigest(),'build_worker_sha256':hashlib.sha256((b/'build_policy_image.py').read_bytes()).hexdigest()},'scope':'Actual successful initial Agent image build cache provenance only; no media creation or case start'}
with target.open('x') as f:json.dump(value,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(value))
''',180)
with (HERE/'rhcos-cache-binding.json').open('x') as f:json.dump(r,f,indent=2)
print(json.dumps({'cache_binding_saved':True,'cache_iso_bytes':r['cache_iso_bytes'],'cache_iso_sha256':r['cache_iso_sha256'],'source_selected_by_successful_build':True,'case_started':False}))
