"""Read-only cross-check of the selected ISO against pinned installer metadata."""
import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import datetime,hashlib,json,os,pathlib,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');assert not (b/'rhcos-stream-command.json').exists(),'Preserve existing metadata result instead of replaying'
installer='/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install';result=subprocess.run([installer,'coreos','print-stream-json'],capture_output=True,text=True,timeout=45);record={'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'exit':result.returncode,'stdout':result.stdout,'stderr':result.stderr}
with (b/'rhcos-stream-command.json').open('x') as f:json.dump(record,f,indent=2)
assert result.returncode==0,'Inspect actual supported installer metadata command'
stream=json.loads(result.stdout);artifact=stream['architectures']['x86_64']['artifacts']['metal']['formats']['iso']['disk'];binding=json.loads((b/'rhcos-cache-binding.json').read_bytes());proof={'at':record['at'],'stream_sha256':hashlib.sha256(result.stdout.encode()).hexdigest(),'expected_iso_sha256':artifact['sha256'],'actual_cache_sha256':binding['cache_iso_sha256'],'pinned_release_digest':binding['pinned_release_digest'],'cache_binding_sha256':hashlib.sha256((b/'rhcos-cache-binding.json').read_bytes()).hexdigest(),'iso_hash_matches_pinned_installer_stream':artifact['sha256']==binding['cache_iso_sha256']}
with (b/'rhcos-stream-qualified.json').open('x') as f:json.dump(proof,f,indent=2)
print(json.dumps(proof))
''',70)
with (HERE/'rhcos-stream-qualified.json').open('x') as f:json.dump(r,f,indent=2)
assert r['iso_hash_matches_pinned_installer_stream'],'Actual cached ISO differs from pinned installer stream metadata'
print(json.dumps({'pinned_installer_stream_iso_hash_matches_actual_cache':True,'iso_sha256':r['actual_cache_sha256']}))
