import argparse,base64,json,os
from remote import python,HERE,ROOT
os.umask(0o077)
a=argparse.ArgumentParser();a.add_argument('--follow-preview');args=a.parse_args();names=['lvms_public_hostkey_capture.py','lvms_public_hostkey.py','render_lvms_fixture.py'];files={n:base64.b64encode((ROOT/'repos/transition-readiness/lab'/n).read_bytes()).decode() for n in names};payload=base64.b64encode(json.dumps(files).encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');staged=b/'public-hostkey-source-v2';staged.mkdir(mode=0o700,exist_ok=True);assert not staged.is_symlink() and staged.resolve().parent==b.resolve();hashes={}
for name,encoded in json.loads(base64.b64decode('__FILES__')).items():
 raw=base64.b64decode(encoded);target=staged/name;assert not target.is_symlink() and target.resolve().parent==staged.resolve()
 if target.exists():assert target.is_file() and target.read_bytes()==raw,'Public-key source changed; use separate version'
 else:
  with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 hashes[name]=hashlib.sha256(raw).hexdigest()
follow=__FOLLOW__;command=['python3',str(staged/'lvms_public_hostkey_capture.py'),'--state-dir',str(b),'--index','0','--compare-existing','known_hosts.master-0','--namespace','openshift-machine-config-operator']
command+=['--follow-preview',follow] if follow else ['--preview']
r=subprocess.run(command,capture_output=True,text=True,timeout=600);record={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'source_sha256':hashes};stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
with (b/('public-key-preflight-transport-'+stamp+'.json')).open('x') as f:json.dump(record,f,indent=2)
assert r.returncode==0,'Public-key reader refused/failed; inspect private transport/API captures, never change SCC/RBAC/trust to bypass'
print(json.dumps(json.loads(r.stdout)))
'''.replace('__FILES__',payload).replace('__FOLLOW__',repr(args.follow_preview)),650)
with (HERE/('public-key-'+('capture' if args.follow_preview else 'preview')+'-summary.json')).open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
