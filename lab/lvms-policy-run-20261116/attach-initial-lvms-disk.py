import argparse,base64,json,os
from remote import python,HERE,ROOT
os.umask(0o077)
parser=argparse.ArgumentParser();parser.add_argument('--apply',action='store_true');args=parser.parse_args()
files={name:base64.b64encode((ROOT/'repos/transition-readiness/lab'/('fresh-retained-run/safe_storage.py' if name=='safe_storage.py' else name)).read_bytes()).decode() for name in ['lvms_attach_sno_disk.py','safe_storage.py']}
payload=base64.b64encode(json.dumps(files).encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');apply=__APPLY__
assert json.loads((b/'actual-image-policy-qualified-v2.json').read_bytes())['qualified'] is True
assert json.loads((b/'install-followup-01-result.json').read_bytes())['exit']==0
assert not (b/'first-mutation.json').exists()
staged=b/'sno-storage-source-v1';staged.mkdir(mode=0o700,exist_ok=True);hashes={}
for name,encoded in json.loads(base64.b64decode('__FILES__')).items():
 raw=base64.b64decode(encoded);target=staged/name
 if target.exists():assert target.read_bytes()==raw,'Source differs from staged version; inspect before proceeding'
 else:
  with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 hashes[name]=hashlib.sha256(raw).hexdigest()
command=['python3',str(staged/'lvms_attach_sno_disk.py'),'--state-dir',str(b),'--install-wait-result','install-followup-01-result.json']
if apply:
 preview=json.loads((b/'initial-disk-preview.json').read_bytes());assert preview['source_sha256']==hashes and preview['preview']['mutation'] is False
 current=subprocess.run(command,capture_output=True,text=True,timeout=60);assert current.returncode==0 and json.loads(current.stdout)==preview['preview'],'Preview inputs changed; no attachment'
 # Native helper repeats every hardware/platform/storage/blank-path guard.
 command.append('--apply')
r=subprocess.run(command,capture_output=True,text=True,timeout=140)
record={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'source_sha256':hashes,'apply':apply}
phase='initial-disk-apply' if apply else 'initial-disk-preview'
if r.returncode==0:record['preview' if not apply else 'result']=json.loads(r.stdout)
with (b/(phase+'.json')).open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
assert r.returncode==0,'Initial disk operation refused/failed; inspect retained intent and actual attachments before retry'
print(json.dumps({k:v for k,v in record.items() if k not in ('stdout','stderr')}))
'''.replace('__APPLY__',repr(args.apply)).replace('__FILES__',payload),180)
name='initial-disk-apply.json' if args.apply else 'initial-disk-preview.json'
with (HERE/name).open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
