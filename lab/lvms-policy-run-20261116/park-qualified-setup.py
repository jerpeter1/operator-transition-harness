import argparse,base64,json,os
from remote import python,HERE,ROOT
os.umask(0o077);a=argparse.ArgumentParser();a.add_argument('--setup-receipt',required=True);a.add_argument('--apply',action='store_true');args=a.parse_args()
names=['lvms_park_setup.py','check_lvms_volume_identity.py','lvms_device_inventory.py','safe_storage.py'];files={n:base64.b64encode((ROOT/'repos/transition-readiness/lab'/('fresh-retained-run/safe_storage.py' if n=='safe_storage.py' else n)).read_bytes()).decode() for n in names};payload=base64.b64encode(json.dumps(files).encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');staged=b/'park-source-v1';staged.mkdir(mode=0o700,exist_ok=True);assert not staged.is_symlink() and staged.resolve().parent==b.resolve();hashes={}
for name,encoded in json.loads(base64.b64decode('__FILES__')).items():
 raw=base64.b64decode(encoded);path=staged/name;assert not path.is_symlink()
 if path.exists():assert path.read_bytes()==raw,'Park source changed; use a separate version'
 else:
  with path.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 hashes[name]=hashlib.sha256(raw).hexdigest()
command=['python3',str(staged/'lvms_park_setup.py'),'--state-dir',str(b),'--setup-receipt',__RECEIPT__]+(['--apply'] if __APPLY__ else [])
r=subprocess.run(command,capture_output=True,text=True,timeout=1200);record={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'source_sha256':hashes};phase='apply' if __APPLY__ else 'preview';stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
with (b/('park-'+phase+'-transport-'+stamp+'.json')).open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
assert r.returncode==0,'Park refused/failed; inspect retained intent, actual guest states and transport; never force/replay'
print(json.dumps(json.loads(r.stdout)))
'''.replace('__FILES__',payload).replace('__RECEIPT__',repr(args.setup_receipt)).replace('__APPLY__',repr(args.apply)),1250)
with (HERE/('park-'+('apply' if args.apply else 'preview')+'-summary.json')).open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
