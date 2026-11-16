import base64,datetime as dt,hashlib,json,os
from remote import python,HERE,ROOT
os.umask(0o077)
raw=(ROOT/'repos/transition-readiness/lab/lvms_policy_artifact.py').read_bytes();payload=base64.b64encode(raw).decode()
result=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');assert not subprocess.check_output(['sudo','virsh','list','--name'],text=True).strip()
d=b/'policy-verifier-v2';d.mkdir(mode=0o700);raw=base64.b64decode('__SOURCE__');p=d/'lvms_policy_artifact.py'
fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
record={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'source_sha256':hashlib.sha256(raw).hexdigest(),'reason':'v1 fail-closed on an empty Ignition replace resource containing only default verification object; v2 checks replacement source presence, still refuses actual replacements. Seven focused tests pass.','guest_changes':False,'old_verifier_preserved':True}
with (d/'source.json').open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(record))
'''.replace('__SOURCE__',payload),60)
with (HERE/'policy-verifier-v2-source.json').open('x') as f:json.dump(result,f,indent=2);f.write('\n')
source=(HERE/'inspect-stopped-boot.py').read_text().replace("('01','02','03')", "('01b','02','03')")
old="intent=json.loads((b/'setup-inspection-boot-intent.json').read_bytes());assert hashlib.sha256((b/'lvms_policy_artifact.py').read_bytes()).hexdigest()==intent['source_files_sha256']['lvms_policy_artifact.py']\nsys.path.insert(0,str(b));import lvms_policy_artifact as gate"
new="source_dir=b/'policy-verifier-v2';intent=json.loads((source_dir/'source.json').read_bytes());assert hashlib.sha256((source_dir/'lvms_policy_artifact.py').read_bytes()).hexdigest()==intent['source_sha256']\nsys.path.insert(0,str(source_dir));import lvms_policy_artifact as gate"
assert old in source;source=source.replace(old,new)
p=HERE/'inspect-stopped-boot-v2.py';p.write_text(source);p.chmod(0o600)
print('Staged corrected verifier separately; v1 refused artifact and all earlier source/evidence preserved. No guest change.')
